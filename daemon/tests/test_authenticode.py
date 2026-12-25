"""PE Authenticode signature verification tests (synthetic signed PE32/PE32+)."""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import authenticode
from mudosd.paths import Paths
from mudosd.providers import managed_launchers as managed

# ---- Minimal DER & PE builder helpers (test fixtures only) --------------------

def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _der_tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(value)) + value


def _der_oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.split(".")]
    out = bytearray([40 * parts[0] + parts[1]])
    for part in parts[2:]:
        buf = [part & 0x7F]
        part >>= 7
        while part:
            buf.append(0x80 | (part & 0x7F))
            part >>= 7
        out.extend(reversed(buf))
    return _der_tlv(0x06, bytes(out))


def _der_int(n: int) -> bytes:
    raw = n.to_bytes(max(1, (n.bit_length() + 8) // 8), "big", signed=False)
    return _der_tlv(0x02, raw)


def _alg_id(oid: str) -> bytes:
    return _der_tlv(0x30, _der_oid(oid) + _der_tlv(0x05, b""))


_DIGEST_OID = {
    "sha1": "1.3.14.3.2.26",
    "sha256": "2.16.840.1.101.3.4.2.1",
    "sha384": "2.16.840.1.101.3.4.2.2",
    "sha512": "2.16.840.1.101.3.4.2.3",
}
_HASH_CLS = {
    "sha1": hashes.SHA1,
    "sha256": hashes.SHA256,
    "sha384": hashes.SHA384,
    "sha512": hashes.SHA512,
}


def _make_ca():
    now = datetime.datetime.now(datetime.UTC)
    key = rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Mudos Test Root CA")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - datetime.timedelta(days=5))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    return cert, key


def _make_signer(
    ca_cert,
    ca_key,
    *,
    org: str | None = "Blizzard Entertainment, Inc.",
    cn: str | None = None,
    expired: bool = False,
    is_ca: bool = False,
    ekus: list | None = ...,
    digital_signature: bool = True,
    use_ec: bool = False,
):
    now = datetime.datetime.now(datetime.UTC)
    key = ec.generate_private_key(ec.SECP256R1()) if use_ec else rsa.generate_private_key(65537, 2048)
    attrs = []
    if org is not None:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org))
    if cn is not None:
        attrs.append(x509.NameAttribute(NameOID.COMMON_NAME, cn))
    subject = x509.Name(attrs)
    nb = now - datetime.timedelta(days=30) if expired else now - datetime.timedelta(days=1)
    na = now - datetime.timedelta(days=1) if expired else now + datetime.timedelta(days=10)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(2 if not expired else 3)
        .not_valid_before(nb)
        .not_valid_after(na)
        .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(digital_signature, False, False, False, False, is_ca, is_ca, False, False),
            critical=True,
        )
    )
    if ekus is ...:
        builder = builder.add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]), critical=False
        )
    elif ekus is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage(ekus), critical=False)
    cert = builder.sign(ca_key, hashes.SHA256())
    return cert, key


def _build_unsigned_pe(*, pe32_plus: bool = False, section_data: bytes = b"payload-section-bytes") -> bytearray:
    pe_offset = 0x40
    opt_size = 240 if pe32_plus else 224
    sec_table_offset = pe_offset + 24 + opt_size
    size_of_headers = 0x200
    sec_offset = 0x200
    padded_sec = section_data + b"\x00" * ((0x200 - len(section_data) % 0x200) % 0x200)

    buf = bytearray(size_of_headers + len(padded_sec))
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 60, pe_offset)
    buf[pe_offset:pe_offset + 4] = b"PE\x00\x00"
    # COFF: machine, num_sections=1, ts, ptr_sym, num_sym, opt_size, chars
    struct.pack_into("<HHIIIHH", buf, pe_offset + 4, 0x8664 if pe32_plus else 0x014C, 1, 0, 0, 0, opt_size, 0x0102)
    opt_off = pe_offset + 24
    struct.pack_into("<H", buf, opt_off, 0x020B if pe32_plus else 0x010B)
    struct.pack_into("<I", buf, opt_off + 60, size_of_headers)
    struct.pack_into("<I", buf, opt_off + 64, 0x12345678)  # CheckSum
    rva_rel = 108 if pe32_plus else 92
    struct.pack_into("<I", buf, opt_off + rva_rel, 16)
    # Section header ".text"
    buf[sec_table_offset:sec_table_offset + 5] = b".text"
    struct.pack_into("<II", buf, sec_table_offset + 16, len(padded_sec), sec_offset)
    buf[sec_offset:sec_offset + len(padded_sec)] = padded_sec
    return buf


def _build_pkcs7_authenticode(
    pe_digest: bytes,
    digest_alg: str,
    leaf_cert: x509.Certificate,
    leaf_key,
    *,
    extra_certs: tuple[x509.Certificate, ...] = (),
    nested_blob: bytes | None = None,
    tamper_digest: bool = False,
) -> bytes:
    shown_digest = (bytes([pe_digest[0] ^ 0xFF]) + pe_digest[1:]) if tamper_digest else pe_digest
    spc_data = _der_tlv(0x30, _der_oid("1.3.6.1.4.1.311.2.1.15") + _der_tlv(0x30, b""))
    alg = _alg_id(_DIGEST_OID[digest_alg])
    digest_info = _der_tlv(0x30, alg + _der_tlv(0x04, shown_digest))
    spc_body = spc_data + digest_info
    spc_seq = _der_tlv(0x30, spc_body)

    md = hashlib.new(digest_alg, spc_body).digest()
    attr_ct = _der_tlv(0x30, _der_oid("1.2.840.113549.1.9.3") + _der_tlv(0x31, _der_oid("1.3.6.1.4.1.311.2.1.4")))
    attr_md = _der_tlv(0x30, _der_oid("1.2.840.113549.1.9.4") + _der_tlv(0x31, _der_tlv(0x04, md)))
    attrs_sorted = sorted([attr_ct, attr_md])
    signed_attrs_set = _der_tlv(0x31, b"".join(attrs_sorted))

    if isinstance(leaf_key, ec.EllipticCurvePrivateKey):
        sig = leaf_key.sign(signed_attrs_set, ec.ECDSA(_HASH_CLS[digest_alg]()))
        sig_oid = {"sha256": "1.2.840.10045.4.3.2", "sha384": "1.2.840.10045.4.3.3",
                   "sha512": "1.2.840.10045.4.3.4", "sha1": "1.2.840.10045.4.1"}[digest_alg]
        sig_alg = _der_tlv(0x30, _der_oid(sig_oid))
    else:
        sig = leaf_key.sign(signed_attrs_set, padding.PKCS1v15(), _HASH_CLS[digest_alg]())
        sig_alg = _alg_id("1.2.840.113549.1.1.1")

    issuer_serial = _der_tlv(0x30, leaf_cert.issuer.public_bytes() + _der_int(leaf_cert.serial_number))
    si_parts = (
        _der_int(1)
        + issuer_serial
        + alg
        + _der_tlv(0xA0, b"".join(attrs_sorted))
        + sig_alg
        + _der_tlv(0x04, sig)
    )
    if nested_blob is not None:
        nested_attr = _der_tlv(0x30, _der_oid("1.3.6.1.4.1.311.2.4.1") + _der_tlv(0x31, nested_blob))
        si_parts += _der_tlv(0xA1, nested_attr)
    signer_info = _der_tlv(0x30, si_parts)

    cert_der = b"".join(c.public_bytes(serialization.Encoding.DER) for c in (leaf_cert, *extra_certs))
    econtent = _der_tlv(0x30, _der_oid("1.3.6.1.4.1.311.2.1.4") + _der_tlv(0xA0, spc_seq))
    signed_data = _der_tlv(
        0x30,
        _der_int(1)
        + _der_tlv(0x31, alg)
        + econtent
        + _der_tlv(0xA0, cert_der)
        + _der_tlv(0x31, signer_info),
    )
    return _der_tlv(0x30, _der_oid("1.2.840.113549.1.7.2") + _der_tlv(0xA0, signed_data))


def _attach_signature(pe_bytes: bytearray, pkcs7: bytes, *, pe32_plus: bool = False) -> bytes:
    buf = bytearray(pe_bytes)
    pe_offset = struct.unpack_from("<I", buf, 60)[0]
    opt_off = pe_offset + 24
    data_dir_rel = 112 if pe32_plus else 96
    cert_dir_off = opt_off + data_dir_rel + 4 * 8

    cert_offset = len(buf)
    dw_length = 8 + len(pkcs7)
    padded_len = (dw_length + 7) & ~7
    win_cert = struct.pack("<IHH", dw_length, 0x0200, 0x0002) + pkcs7 + b"\x00" * (padded_len - dw_length)
    struct.pack_into("<II", buf, cert_dir_off, cert_offset, len(win_cert))
    buf.extend(win_cert)
    return bytes(buf)


def _pe_hash_for_signing(pe_bytes: bytes, algorithm: str, *, pe32_plus: bool = False) -> bytes:
    pe_offset = struct.unpack_from("<I", pe_bytes, 60)[0]
    opt_off = pe_offset + 24
    checksum_off = opt_off + 64
    cert_dir_off = opt_off + (112 if pe32_plus else 96) + 4 * 8
    h = hashlib.new(algorithm)
    h.update(pe_bytes[:checksum_off])
    h.update(pe_bytes[checksum_off + 4:cert_dir_off])
    h.update(pe_bytes[cert_dir_off + 8:])
    return h.digest()


class AuthenticodeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.ca_cert, self.ca_key = _make_ca()
        self.ca_file = self.dir / "ca.pem"
        self.ca_file.write_bytes(self.ca_cert.public_bytes(serialization.Encoding.PEM))
        self.leaf_cert, self.leaf_key = _make_signer(self.ca_cert, self.ca_key)
        # Ensure tests exercise the pure-Python verifier regardless of host tools.
        p = patch.object(authenticode.shutil, "which", side_effect=lambda name: None if name == "osslsigncode" else f"/usr/bin/{name}")
        p.start()
        self.addCleanup(p.stop)

    def _write_signed_pe(
        self,
        name: str = "setup.exe",
        *,
        pe32_plus: bool = False,
        digest_alg: str = "sha256",
        cert=None,
        key=None,
        tamper_digest: bool = False,
        dual_sign_sha256: bool = False,
        overlay: bytes = b"",
    ) -> Path:
        raw = _build_unsigned_pe(pe32_plus=pe32_plus)
        if overlay:
            raw.extend(overlay)
        cert = cert or self.leaf_cert
        key = key or self.leaf_key
        if dual_sign_sha256:
            pe_d256 = _pe_hash_for_signing(bytes(raw), "sha256", pe32_plus=pe32_plus)
            nested = _build_pkcs7_authenticode(pe_d256, "sha256", cert, key)
            pe_d1 = _pe_hash_for_signing(bytes(raw), "sha1", pe32_plus=pe32_plus)
            pkcs7 = _build_pkcs7_authenticode(pe_d1, "sha1", cert, key, nested_blob=nested)
        else:
            pe_d = _pe_hash_for_signing(bytes(raw), digest_alg, pe32_plus=pe32_plus)
            pkcs7 = _build_pkcs7_authenticode(pe_d, digest_alg, cert, key, tamper_digest=tamper_digest)
        path = self.dir / name
        path.write_bytes(_attach_signature(raw, pkcs7, pe32_plus=pe32_plus))
        return path

    def test_valid_pe32_and_pe32_plus_pass(self):
        for name, is64 in (("bnet32.exe", False), ("bnet64.exe", True)):
            exe = self._write_signed_pe(name, pe32_plus=is64, overlay=b"installer-overlay")
            res = authenticode.verify_pe_signature(
                exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )
            self.assertTrue(res.ok, res.reason)
            self.assertEqual(res.digest_algorithm, "sha256")
            self.assertEqual(res.publisher, "Blizzard Entertainment, Inc.")

    def test_valid_ecdsa_signature_passes(self):
        ec_cert, ec_key = _make_signer(self.ca_cert, self.ca_key, org="Ubisoft Entertainment", use_ec=True)
        exe = self._write_signed_pe("ubi.exe", cert=ec_cert, key=ec_key)
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["ubisoft"],
            ca_file=self.ca_file,
        )
        self.assertTrue(res.ok, res.reason)

    def test_dual_signed_sha1_with_nested_sha256_passes(self):
        exe = self._write_signed_pe("dual.exe", dual_sign_sha256=True)
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertTrue(res.ok, res.reason)
        self.assertEqual(res.digest_algorithm, "sha256")

    def test_unsigned_pe_rejected(self):
        exe = self.dir / "unsigned.exe"
        exe.write_bytes(_build_unsigned_pe())
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertFalse(res.ok)
        self.assertIn("not digitally signed", res.reason)

    def test_tampered_section_and_overlay_rejected(self):
        exe = self._write_signed_pe("tamper.exe", overlay=b"good-tail")
        data = bytearray(exe.read_bytes())
        data[0x200] ^= 0x01  # flip one byte in .text section
        exe.write_bytes(data)
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertFalse(res.ok)
        self.assertIn("digest", res.reason)

    def test_tampered_spc_digest_rejected(self):
        exe = self._write_signed_pe("bad_spc.exe", tamper_digest=True)
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertFalse(res.ok)

    def test_untrusted_ca_rejected(self):
        other_ca, _ = _make_ca()
        other_ca_file = self.dir / "other-ca.pem"
        other_ca_file.write_bytes(other_ca.public_bytes(serialization.Encoding.PEM))
        exe = self._write_signed_pe("untrusted.exe")
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=other_ca_file,
        )
        self.assertFalse(res.ok)
        self.assertIn("untrusted", res.reason)

    def test_expired_signer_cert_rejected(self):
        exp_cert, exp_key = _make_signer(self.ca_cert, self.ca_key, expired=True)
        exe = self._write_signed_pe("expired.exe", cert=exp_cert, key=exp_key)
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertFalse(res.ok)
        self.assertIn("untrusted", res.reason)

    def test_wrong_publisher_and_cn_spoofing_rejected(self):
        for org, cn in (
            ("Evil Corp", "Evil Corp"),
            ("Evil Corp", "Blizzard Entertainment, Inc."),
        ):
            bad_cert, bad_key = _make_signer(self.ca_cert, self.ca_key, org=org, cn=cn)
            exe = self._write_signed_pe("spoof.exe", cert=bad_cert, key=bad_key)
            res = authenticode.verify_pe_signature(
                exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )
            self.assertFalse(res.ok, f"should reject O={org}, CN={cn}")
            self.assertIn("unexpected publisher", res.reason)

    def test_non_code_signing_and_ca_leaf_certs_rejected(self):
        for label, kwargs in (
            ("tls_eku", {"ekus": [ExtendedKeyUsageOID.SERVER_AUTH]}),
            ("no_eku", {"ekus": None}),
            ("ca_cert", {"is_ca": True}),
            ("no_digsig", {"digital_signature": False}),
        ):
            bad_cert, bad_key = _make_signer(self.ca_cert, self.ca_key, **kwargs)
            exe = self._write_signed_pe(f"{label}.exe", cert=bad_cert, key=bad_key)
            res = authenticode.verify_pe_signature(
                exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )
            self.assertFalse(res.ok, f"{label} must fail")

    def test_sha1_only_signature_rejected(self):
        exe = self._write_signed_pe("sha1.exe", digest_alg="sha1")
        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertFalse(res.ok)
        self.assertIn("weak digest", res.reason)

    def test_malformed_certificate_table_rejected(self):
        raw = _build_unsigned_pe()
        pe_offset = struct.unpack_from("<I", raw, 60)[0]
        cert_dir_off = pe_offset + 24 + 96 + 4 * 8
        struct.pack_into("<II", raw, cert_dir_off, len(raw), 32)
        raw.extend(struct.pack("<IHH", 999, 0x0200, 0x0002) + b"\x00" * 24)
        exe = self.dir / "malformed.exe"
        exe.write_bytes(raw)
        res = authenticode.verify_pe_signature(exe, ca_file=self.ca_file)
        self.assertFalse(res.ok)

    def test_osslsigncode_failure_is_not_bypassed(self):
        exe = self._write_signed_pe("ossl.exe")
        with patch.object(authenticode.shutil, "which", return_value="/usr/bin/osslsigncode"), patch.object(
            authenticode.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["osslsigncode"], 1, "", "Signature verification: failed"),
        ):
            res = authenticode.verify_pe_signature(
                exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )
        self.assertFalse(res.ok)
        self.assertIn("failed", res.reason)

    def test_osslsigncode_success_still_enforces_publisher_match(self):
        bad_cert, bad_key = _make_signer(self.ca_cert, self.ca_key, org="Other Publisher")
        exe = self._write_signed_pe("ossl_other.exe", cert=bad_cert, key=bad_key)
        with patch.object(authenticode.shutil, "which", return_value="/usr/bin/osslsigncode"), patch.object(
            authenticode.subprocess,
            "run",
            return_value=subprocess.CompletedProcess(["osslsigncode"], 0, "Succeeded", ""),
        ):
            res = authenticode.verify_pe_signature(
                exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )
        self.assertFalse(res.ok)
        self.assertIn("unexpected publisher", res.reason)

    def test_dw_length_alignment_padding_accepted_and_bad_padding_rejected(self):
        raw = _build_unsigned_pe()
        pe_d = _pe_hash_for_signing(bytes(raw), "sha256")
        pkcs7 = None
        for cn in (None, "A", "AB", "ABC", "ABCD"):
            cert, key = _make_signer(self.ca_cert, self.ca_key, cn=cn)
            cand = _build_pkcs7_authenticode(pe_d, "sha256", cert, key)
            if (8 + len(cand)) % 8 != 0:
                pkcs7 = cand
                break
        self.assertIsNotNone(pkcs7)
        dw_unpadded = 8 + len(pkcs7)
        padded_len = (dw_unpadded + 7) & ~7
        pad_bytes = padded_len - dw_unpadded
        self.assertGreater(pad_bytes, 0)

        def _attach_custom(dw_len: int, trail: bytes) -> Path:
            buf = bytearray(raw)
            pe_offset = struct.unpack_from("<I", buf, 60)[0]
            cert_dir_off = pe_offset + 24 + 96 + 4 * 8
            cert_offset = len(buf)
            entry = struct.pack("<IHH", dw_len, 0x0200, 0x0002) + pkcs7 + trail
            struct.pack_into("<II", buf, cert_dir_off, cert_offset, len(entry))
            buf.extend(entry)
            out = self.dir / f"pad_{dw_len}_{len(trail)}_{trail.hex()}.exe"
            out.write_bytes(bytes(buf))
            return out

        good = _attach_custom(padded_len, b"\x00" * pad_bytes)
        res_ok = authenticode.verify_pe_signature(
            good,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertTrue(res_ok.ok, res_ok.reason)

        bad_nonzero = _attach_custom(padded_len, b"\x00" * (pad_bytes - 1) + b"\x01")
        self.assertFalse(
            authenticode.verify_pe_signature(
                bad_nonzero,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            ).ok
        )

        bad_overpad = _attach_custom(padded_len + 8, b"\x00" * (pad_bytes + 8))
        self.assertFalse(
            authenticode.verify_pe_signature(
                bad_overpad,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            ).ok
        )

    def test_osslsigncode_mixed_trust_dual_signature_rejected(self):
        untrusted_ca, untrusted_ca_key = _make_ca()
        untrusted_bnet, untrusted_bnet_key = _make_signer(
            untrusted_ca, untrusted_ca_key, org="Blizzard Entertainment, Inc."
        )
        trusted_other, trusted_other_key = _make_signer(
            self.ca_cert, self.ca_key, org="Other Publisher"
        )
        raw = _build_unsigned_pe()
        pe_d = _pe_hash_for_signing(bytes(raw), "sha256")
        nested = _build_pkcs7_authenticode(pe_d, "sha256", untrusted_bnet, untrusted_bnet_key)
        outer = _build_pkcs7_authenticode(
            pe_d, "sha256", trusted_other, trusted_other_key, nested_blob=nested
        )
        exe = self.dir / "mixed_dual.exe"
        exe.write_bytes(_attach_signature(raw, outer))

        real_run = subprocess.run

        def fake_run(cmd, *args, **kwargs):
            if cmd and Path(cmd[0]).name == "osslsigncode":
                return subprocess.CompletedProcess(cmd, 0, "Succeeded", "")
            return real_run(cmd, *args, **kwargs)

        with patch.object(authenticode.shutil, "which", side_effect=lambda n: f"/usr/bin/{n}"), patch.object(
            authenticode.subprocess,
            "run",
            side_effect=fake_run,
        ):
            res = authenticode.verify_pe_signature(
                exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )
        self.assertFalse(res.ok)
        self.assertIn("untrusted", res.reason)

    def test_purpose_restricted_intermediate_ca_rejected(self):
        inter_cert, inter_key = _make_signer(
            self.ca_cert,
            self.ca_key,
            org="Restricted Intermediate",
            is_ca=True,
            ekus=[ExtendedKeyUsageOID.SERVER_AUTH],
        )
        leaf_cert, leaf_key = _make_signer(
            inter_cert, inter_key, org="Blizzard Entertainment, Inc."
        )
        raw = _build_unsigned_pe()
        pe_d = _pe_hash_for_signing(bytes(raw), "sha256")
        pkcs7 = _build_pkcs7_authenticode(
            pe_d, "sha256", leaf_cert, leaf_key, extra_certs=(inter_cert,)
        )
        exe = self.dir / "bad_inter_eku.exe"
        exe.write_bytes(_attach_signature(raw, pkcs7))

        res = authenticode.verify_pe_signature(
            exe,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertFalse(res.ok)
        self.assertIn("untrusted", res.reason)

    def test_openssl_without_codesign_purpose_falls_back_to_any_and_keeps_inter_eku_check(self):
        real_run = subprocess.run
        seen_cmds: list[list[str]] = []

        def fake_run(cmd, *args, **kwargs):
            seen_cmds.append(list(cmd))
            if cmd and Path(cmd[0]).name == "openssl" and "-help" in cmd:
                return subprocess.CompletedProcess(
                    cmd, 0, "Recognized certificate chain purposes:\n  sslclient\n  any\n", ""
                )
            return real_run(cmd, *args, **kwargs)

        good_exe = self._write_signed_pe("openssl30_good.exe")
        inter_cert, inter_key = _make_signer(
            self.ca_cert,
            self.ca_key,
            org="Restricted Intermediate",
            is_ca=True,
            ekus=[ExtendedKeyUsageOID.SERVER_AUTH],
        )
        bad_leaf, bad_leaf_key = _make_signer(
            inter_cert, inter_key, org="Blizzard Entertainment, Inc."
        )
        raw = _build_unsigned_pe()
        pe_d = _pe_hash_for_signing(bytes(raw), "sha256")
        bad_pkcs7 = _build_pkcs7_authenticode(
            pe_d, "sha256", bad_leaf, bad_leaf_key, extra_certs=(inter_cert,)
        )
        bad_exe = self.dir / "openssl30_bad_inter.exe"
        bad_exe.write_bytes(_attach_signature(raw, bad_pkcs7))

        authenticode._openssl_verify_purpose.cache_clear()
        self.addCleanup(authenticode._openssl_verify_purpose.cache_clear)
        with patch.object(authenticode.subprocess, "run", side_effect=fake_run):
            ok_res = authenticode.verify_pe_signature(
                good_exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )
            bad_res = authenticode.verify_pe_signature(
                bad_exe,
                expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
                ca_file=self.ca_file,
            )

        self.assertTrue(ok_res.ok, ok_res.reason)
        self.assertFalse(bad_res.ok)
        self.assertIn("untrusted", bad_res.reason)
        verify_cmds = [c for c in seen_cmds if "verify" in c and "-purpose" in c]
        self.assertTrue(verify_cmds)
        self.assertTrue(all(c[c.index("-purpose") + 1] == "any" for c in verify_cmds))

    def test_missing_signed_attrs_rejected_and_falls_back_to_valid_nested(self):
        raw = _build_unsigned_pe()
        pe_d = _pe_hash_for_signing(bytes(raw), "sha256")

        def _build_no_signed_attrs(nested_blob: bytes | None = None) -> bytes:
            spc_data = _der_tlv(0x30, _der_oid("1.3.6.1.4.1.311.2.1.15") + _der_tlv(0x30, b""))
            alg = _alg_id(_DIGEST_OID["sha256"])
            digest_info = _der_tlv(0x30, alg + _der_tlv(0x04, pe_d))
            spc_body = spc_data + digest_info
            spc_seq = _der_tlv(0x30, spc_body)
            sig = self.leaf_key.sign(spc_body, padding.PKCS1v15(), hashes.SHA256())
            issuer_serial = _der_tlv(
                0x30, self.leaf_cert.issuer.public_bytes() + _der_int(self.leaf_cert.serial_number)
            )
            si_parts = (
                _der_int(1) + issuer_serial + alg + _alg_id("1.2.840.113549.1.1.1") + _der_tlv(0x04, sig)
            )
            if nested_blob is not None:
                nested_attr = _der_tlv(0x30, _der_oid("1.3.6.1.4.1.311.2.4.1") + _der_tlv(0x31, nested_blob))
                si_parts += _der_tlv(0xA1, nested_attr)
            econtent = _der_tlv(0x30, _der_oid("1.3.6.1.4.1.311.2.1.4") + _der_tlv(0xA0, spc_seq))
            signed_data = _der_tlv(
                0x30,
                _der_int(1)
                + _der_tlv(0x31, alg)
                + econtent
                + _der_tlv(0xA0, self.leaf_cert.public_bytes(serialization.Encoding.DER))
                + _der_tlv(0x31, _der_tlv(0x30, si_parts)),
            )
            return _der_tlv(0x30, _der_oid("1.2.840.113549.1.7.2") + _der_tlv(0xA0, signed_data))

        solo = self.dir / "no_attrs.exe"
        solo.write_bytes(_attach_signature(raw, _build_no_signed_attrs()))
        res_solo = authenticode.verify_pe_signature(
            solo,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertFalse(res_solo.ok)
        self.assertIn("signed attributes", res_solo.reason)

        valid_nested = _build_pkcs7_authenticode(pe_d, "sha256", self.leaf_cert, self.leaf_key)
        with_nested = self.dir / "no_attrs_nested.exe"
        with_nested.write_bytes(_attach_signature(raw, _build_no_signed_attrs(nested_blob=valid_nested)))
        res_nested = authenticode.verify_pe_signature(
            with_nested,
            expected_publishers=authenticode.EXPECTED_PUBLISHERS["battlenet"],
            ca_file=self.ca_file,
        )
        self.assertTrue(res_nested.ok, res_nested.reason)


class ManagedInstallerSignatureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.ctx = SimpleNamespace(paths=Paths(home, home / "run"))

    async def test_download_rejects_unsigned_installer_and_discards_invalid_cache(self):
        provider = managed.ManagedLauncher(self.ctx, "battlenet")
        provider.prefix.mkdir(parents=True, exist_ok=True)
        cached = provider.prefix / provider.installer
        unsigned_pe = bytes(_build_unsigned_pe())
        cached.write_bytes(unsigned_pe)

        class FakeProc:
            returncode = 0

            async def communicate(self):
                return b"", b""

            def kill(self):
                pass

            async def wait(self):
                return 0

        async def fake_curl(*args, **_kwargs):
            out_idx = args.index("--output") + 1
            Path(args[out_idx]).write_bytes(unsigned_pe)
            return FakeProc()

        with (
            patch.object(managed.shutil, "which", return_value="/usr/bin/curl"),
            patch.object(asyncio, "create_subprocess_exec", side_effect=fake_curl),
            self.assertRaisesRegex(managed.ProviderError, "publisher signature"),
        ):
            await provider.download_installer()

        # Invalid cached copy must have been removed and not replaced with unsigned bytes.
        self.assertFalse(cached.exists())


if __name__ == "__main__":
    unittest.main()
