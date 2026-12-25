"""PE Authenticode publisher signature verification for managed installers.

Verifies Windows PE32/PE32+ Authenticode signatures without weakening checks:

1. Parses the PE headers, section table, and Certificate Table
   (``IMAGE_DIRECTORY_ENTRY_SECURITY``) with strict bounds checks.
2. When ``osslsigncode`` is installed on the host, runs ``osslsigncode verify``
   and additionally verifies that a cryptographically valid SignerInfo matches
   the expected publisher identity.
3. Otherwise (the stock Arch/Mudos runtime, which ships ``python-cryptography``
   and ``openssl``), performs full RFC 2315 Authenticode verification directly:
   - Parses PKCS#7 ``SignedData`` and ``SpcIndirectDataContent`` (and nested
     signatures under ``1.3.6.1.4.1.311.2.4.1`` for dual-signed installers).
   - Requires a strong digest algorithm (SHA-256, SHA-384, or SHA-512).
   - Verifies ``signedAttrs`` (``contentType`` and ``messageDigest``) and the
     signer's cryptographic signature using ``cryptography``.
   - Verifies the signer's X.509 certificate chain against the system trust
     store (or caller-provided CA bundle) using ``openssl verify``.
   - Checks leaf certificate constraints (not a CA, ``digital_signature`` key
     usage if present, and ``CODE_SIGNING`` extended key usage).
   - Matches the signer certificate subject (``O`` when present, else ``CN``)
     against the expected publisher legal names.
   - Computes the PE Authenticode digest over headers, sections, and overlay
     (excluding ``CheckSum``, ``SECURITY`` data directory, and certificate
     table) and compares in constant time with ``hmac.compare_digest``.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import re
import shutil
import struct
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

# PE constants
_PE32_MAGIC = 0x010B
_PE32_PLUS_MAGIC = 0x020B
_WIN_CERT_REVISION_2_0 = 0x0200
_WIN_CERT_TYPE_PKCS_SIGNED_DATA = 0x0002

# ASN.1 / PKCS#7 / Authenticode OIDs
_OID_SIGNED_DATA = "1.2.840.113549.1.7.2"
_OID_SPC_INDIRECT_DATA = "1.3.6.1.4.1.311.2.1.4"
_OID_CONTENT_TYPE = "1.2.840.113549.1.9.3"
_OID_MESSAGE_DIGEST = "1.2.840.113549.1.9.4"
_OID_NESTED_SIGNATURE = "1.3.6.1.4.1.311.2.4.1"

_DIGEST_OIDS: dict[str, tuple[str, int]] = {
    "2.16.840.1.101.3.4.2.1": ("sha256", 32),
    "2.16.840.1.101.3.4.2.2": ("sha384", 48),
    "2.16.840.1.101.3.4.2.3": ("sha512", 64),
    "1.3.14.3.2.26": ("sha1", 20),
}
_STRONG_DIGESTS = frozenset(("sha256", "sha384", "sha512"))

_HASH_CLS = {
    "sha256": hashes.SHA256,
    "sha384": hashes.SHA384,
    "sha512": hashes.SHA512,
    "sha1": hashes.SHA1,
}

# Signature algorithm OIDs -> (family, optional fixed digest name)
_RSA_SIG_OIDS: dict[str, str | None] = {
    "1.2.840.113549.1.1.1": None,   # rsaEncryption (uses SignerInfo digestAlgorithm)
    "1.2.840.113549.1.1.11": "sha256",
    "1.2.840.113549.1.1.12": "sha384",
    "1.2.840.113549.1.1.13": "sha512",
    "1.2.840.113549.1.1.5": "sha1",
}
_ECDSA_SIG_OIDS: dict[str, str | None] = {
    "1.2.840.10045.2.1": None,      # id-ecPublicKey
    "1.2.840.10045.4.3.2": "sha256",
    "1.2.840.10045.4.3.3": "sha384",
    "1.2.840.10045.4.3.4": "sha512",
    "1.2.840.10045.4.1": "sha1",
}
_OID_RSA_PSS = "1.2.840.113549.1.1.10"

_MAX_CERT_TABLE_BYTES = 16 << 20
_MAX_NESTED_DEPTH = 2
_HASH_CHUNK = 1 << 20

EXPECTED_PUBLISHERS: dict[str, tuple[str, ...]] = {
    "battlenet": (
        "Blizzard Entertainment, Inc.",
        "Blizzard Entertainment",
    ),
    "ea": (
        "Electronic Arts, Inc.",
        "Electronic Arts",
    ),
    "ubisoft": (
        "Ubisoft Entertainment",
        "Ubisoft Entertainment Sweden AB",
        "Ubisoft Entertainment, Inc.",
        "Ubisoft",
    ),
}


@dataclass(frozen=True)
class SignatureResult:
    ok: bool
    reason: str
    publisher: str = ""
    digest_algorithm: str = ""
    method: str = ""


class _ParseError(ValueError):
    """Malformed PE or ASN.1 structure."""


@dataclass(frozen=True)
class _PeLayout:
    file_size: int
    checksum_offset: int
    cert_dir_offset: int
    size_of_headers: int
    cert_offset: int
    cert_size: int
    sections: tuple[tuple[int, int], ...]
    pkcs7_blobs: tuple[bytes, ...]


@dataclass(frozen=True)
class _DerNode:
    tag: int
    start: int
    value_start: int
    end: int

    def raw(self, data: bytes) -> bytes:
        return data[self.start:self.end]

    def value(self, data: bytes) -> bytes:
        return data[self.value_start:self.end]


def _normalise_publisher(name: str) -> str:
    cleaned = " ".join(str(name or "").strip().split()).casefold()
    cleaned = re.sub(r",\s*(inc|ltd|llc|corp|corporation|ab|s\.a\.|sa)\.?$", r" \1", cleaned)
    return cleaned.rstrip(".")


def _publisher_name(cert: x509.Certificate) -> str:
    """Return Organization (O) if present, else Common Name (CN)."""
    orgs = cert.subject.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    if orgs:
        return str(orgs[0].value).strip()
    cns = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if cns:
        return str(cns[0].value).strip()
    return ""


def _publisher_allowed(cert: x509.Certificate, expected_publishers: Sequence[str]) -> str | None:
    subject_name = _publisher_name(cert)
    if not subject_name:
        return None
    if not expected_publishers:
        return subject_name
    norm = _normalise_publisher(subject_name)
    allowed = {_normalise_publisher(p) for p in expected_publishers if p}
    return subject_name if norm in allowed else None


def _parse_pe(path: Path) -> _PeLayout:
    file_size = path.stat().st_size
    if file_size < 64:
        raise _ParseError("file is too small to be a Windows executable")

    with path.open("rb") as fh:
        dos = fh.read(64)
        if not dos.startswith(b"MZ"):
            raise _ParseError("file is not a valid Windows executable")
        pe_offset = struct.unpack_from("<I", dos, 60)[0]
        if pe_offset < 64 or pe_offset + 24 > file_size:
            raise _ParseError("invalid PE header offset")

        fh.seek(pe_offset)
        pe_coff = fh.read(24)
        if len(pe_coff) != 24 or not pe_coff.startswith(b"PE\x00\x00"):
            raise _ParseError("missing PE signature")

        _, num_sections, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", pe_coff, 4)
        opt_offset = pe_offset + 24
        if opt_size < 96 or opt_offset + opt_size > file_size:
            raise _ParseError("invalid PE optional header")

        fh.seek(opt_offset)
        opt = fh.read(opt_size)
        magic = struct.unpack_from("<H", opt, 0)[0]
        if magic == _PE32_MAGIC:
            rva_count_rel = 92
            data_dir_rel = 96
        elif magic == _PE32_PLUS_MAGIC:
            if opt_size < 112:
                raise _ParseError("truncated PE32+ optional header")
            rva_count_rel = 108
            data_dir_rel = 112
        else:
            raise _ParseError(f"unsupported PE optional header magic 0x{magic:04x}")

        size_of_headers = struct.unpack_from("<I", opt, 60)[0]
        checksum_offset = opt_offset + 64
        num_rva = struct.unpack_from("<I", opt, rva_count_rel)[0]
        cert_dir_rel = data_dir_rel + 4 * 8  # IMAGE_DIRECTORY_ENTRY_SECURITY
        if num_rva <= 4 or cert_dir_rel + 8 > opt_size:
            raise _ParseError("installer is not digitally signed (no certificate directory)")

        cert_dir_offset = opt_offset + cert_dir_rel
        cert_offset, cert_size = struct.unpack_from("<II", opt, cert_dir_rel)
        if cert_offset == 0 or cert_size == 0:
            raise _ParseError("installer is not digitally signed")
        if cert_size < 8 or cert_size > _MAX_CERT_TABLE_BYTES:
            raise _ParseError("invalid certificate table size")
        if size_of_headers < opt_offset + opt_size or size_of_headers > cert_offset:
            raise _ParseError("invalid PE header size")
        cert_end = cert_offset + cert_size
        if cert_end > file_size:
            raise _ParseError("certificate table extends past end of file")

        sec_table_offset = opt_offset + opt_size
        sec_table_size = num_sections * 40
        if sec_table_offset + sec_table_size > file_size:
            raise _ParseError("truncated PE section table")

        fh.seek(sec_table_offset)
        sec_bytes = fh.read(sec_table_size)
        raw_sections: list[tuple[int, int]] = []
        for idx in range(num_sections):
            base = idx * 40
            raw_size, raw_ptr = struct.unpack_from("<II", sec_bytes, base + 16)
            if raw_size == 0:
                continue
            raw_end = raw_ptr + raw_size
            if raw_ptr < size_of_headers or raw_end > file_size:
                raise _ParseError("section extends outside PE bounds")
            if raw_ptr < cert_end and raw_end > cert_offset:
                raise _ParseError("section overlaps certificate table")
            raw_sections.append((raw_ptr, raw_size))
        raw_sections.sort()
        for idx in range(1, len(raw_sections)):
            prev_ptr, prev_size = raw_sections[idx - 1]
            cur_ptr, _ = raw_sections[idx]
            if cur_ptr < prev_ptr + prev_size:
                raise _ParseError("overlapping PE sections")

        fh.seek(cert_offset)
        cert_table = fh.read(cert_size)

    blobs: list[bytes] = []
    pos = 0
    while pos + 8 <= cert_size:
        dw_length, revision, cert_type = struct.unpack_from("<IHH", cert_table, pos)
        if dw_length < 8 or pos + dw_length > cert_size:
            raise _ParseError("malformed WIN_CERTIFICATE entry")
        if revision == _WIN_CERT_REVISION_2_0 and cert_type == _WIN_CERT_TYPE_PKCS_SIGNED_DATA:
            raw_cert = cert_table[pos + 8:pos + dw_length]
            top = _read_der_node(raw_cert, 0)
            if top.tag != 0x30:
                raise _ParseError("invalid PKCS#7 ContentInfo")
            trailing = raw_cert[top.end:]
            if trailing:
                # Per PE spec, dwLength may include the zero bytes needed to
                # pad the WIN_CERTIFICATE entry to an 8-byte boundary.
                expected_padded = (8 + top.end + 7) & ~7
                if len(trailing) > 7 or any(trailing) or dw_length > expected_padded:
                    raise _ParseError("invalid PKCS#7 ContentInfo")
                raw_cert = raw_cert[:top.end]
            blobs.append(raw_cert)
        step = (dw_length + 7) & ~7
        if step <= 0:
            raise _ParseError("invalid WIN_CERTIFICATE alignment")
        pos += step

    if not blobs:
        raise _ParseError("installer has no PKCS#7 Authenticode signature")

    return _PeLayout(
        file_size=file_size,
        checksum_offset=checksum_offset,
        cert_dir_offset=cert_dir_offset,
        size_of_headers=size_of_headers,
        cert_offset=cert_offset,
        cert_size=cert_size,
        sections=tuple(raw_sections),
        pkcs7_blobs=tuple(blobs),
    )


def _hash_range(fh, hasher, start: int, end: int) -> None:
    if end < start:
        raise _ParseError("invalid hash byte range")
    if end == start:
        return
    fh.seek(start)
    remaining = end - start
    while remaining > 0:
        chunk = fh.read(min(_HASH_CHUNK, remaining))
        if not chunk:
            raise _ParseError("unexpected EOF while hashing installer")
        hasher.update(chunk)
        remaining -= len(chunk)


def compute_authenticode_digest(path: Path, algorithm: str, layout: _PeLayout | None = None) -> bytes:
    """Compute the PE Authenticode digest per Microsoft's PE specification."""
    if algorithm not in _STRONG_DIGESTS and algorithm != "sha1":
        raise _ParseError(f"unsupported digest algorithm: {algorithm}")
    pe = layout or _parse_pe(path)
    hasher = hashlib.new(algorithm)
    cert_end = pe.cert_offset + pe.cert_size

    with path.open("rb") as fh:
        # 1. Headers excluding CheckSum (4 bytes) and Certificate Table entry (8 bytes).
        _hash_range(fh, hasher, 0, pe.checksum_offset)
        _hash_range(fh, hasher, pe.checksum_offset + 4, pe.cert_dir_offset)
        _hash_range(fh, hasher, pe.cert_dir_offset + 8, pe.size_of_headers)

        # 2. Sections sorted by PointerToRawData.
        hashed = pe.size_of_headers
        for raw_ptr, raw_size in pe.sections:
            _hash_range(fh, hasher, raw_ptr, raw_ptr + raw_size)
            hashed += raw_size

        # 3. Trailing overlay bytes outside the certificate table.
        extra = (pe.file_size - pe.cert_size) - hashed
        if extra > 0:
            if hashed < pe.cert_offset:
                before_end = min(pe.cert_offset, hashed + extra)
                _hash_range(fh, hasher, hashed, before_end)
                extra -= before_end - hashed
            if extra > 0 and cert_end < pe.file_size:
                _hash_range(fh, hasher, cert_end, min(pe.file_size, cert_end + extra))

    return hasher.digest()


# ---- Minimal strict ASN.1 DER parser -------------------------------------------

def _read_der_node(data: bytes, offset: int, limit: int | None = None) -> _DerNode:
    end_limit = len(data) if limit is None else limit
    if offset >= end_limit:
        raise _ParseError("truncated ASN.1 DER element")
    tag = data[offset]
    pos = offset + 1
    if (tag & 0x1F) == 0x1F:
        # High-tag-number form not needed in Authenticode structures.
        raise _ParseError("unsupported ASN.1 high tag")
    if pos >= end_limit:
        raise _ParseError("truncated ASN.1 DER length")
    first = data[pos]
    pos += 1
    if first < 0x80:
        length = first
    else:
        num_octets = first & 0x7F
        if num_octets == 0 or num_octets > 4 or pos + num_octets > end_limit:
            raise _ParseError("invalid ASN.1 DER length encoding")
        length = int.from_bytes(data[pos:pos + num_octets], "big")
        pos += num_octets
    end = pos + length
    if end > end_limit:
        raise _ParseError("ASN.1 DER element exceeds bounds")
    return _DerNode(tag=tag, start=offset, value_start=pos, end=end)


def _der_children(data: bytes, node: _DerNode) -> list[_DerNode]:
    children: list[_DerNode] = []
    pos = node.value_start
    while pos < node.end:
        child = _read_der_node(data, pos, node.end)
        children.append(child)
        pos = child.end
    return children


def _decode_oid(data: bytes, node: _DerNode) -> str:
    if node.tag != 0x06:
        raise _ParseError("expected ASN.1 OBJECT IDENTIFIER")
    raw = node.value(data)
    if not raw:
        raise _ParseError("empty ASN.1 OID")
    first = raw[0]
    if first < 40:
        parts = [0, first]
    elif first < 80:
        parts = [1, first - 40]
    else:
        parts = [2, first - 80]
    val = 0
    in_arc = False
    for byte in raw[1:]:
        in_arc = True
        val = (val << 7) | (byte & 0x7F)
        if not (byte & 0x80):
            parts.append(val)
            val = 0
            in_arc = False
    if in_arc:
        raise _ParseError("truncated ASN.1 OID arc")
    return ".".join(str(p) for p in parts)


def _decode_int(data: bytes, node: _DerNode) -> int:
    if node.tag != 0x02 or node.value_start == node.end:
        raise _ParseError("expected ASN.1 INTEGER")
    return int.from_bytes(node.value(data), "big", signed=True)


def _parse_algorithm_id(data: bytes, node: _DerNode) -> tuple[str, _DerNode | None]:
    if node.tag != 0x30:
        raise _ParseError("expected AlgorithmIdentifier SEQUENCE")
    children = _der_children(data, node)
    if not children:
        raise _ParseError("empty AlgorithmIdentifier")
    oid = _decode_oid(data, children[0])
    params = children[1] if len(children) > 1 else None
    return oid, params


def _parse_spc_indirect_data(data: bytes, node: _DerNode) -> tuple[str, bytes]:
    """Return ``(digest_alg, digest_bytes)`` from SpcIndirectDataContent."""
    if node.tag != 0x30:
        raise _ParseError("expected SpcIndirectDataContent SEQUENCE")
    children = _der_children(data, node)
    if len(children) != 2:
        raise _ParseError("invalid SpcIndirectDataContent structure")
    digest_info = children[1]
    if digest_info.tag != 0x30:
        raise _ParseError("expected DigestInfo SEQUENCE")
    di_children = _der_children(data, digest_info)
    if len(di_children) != 2:
        raise _ParseError("invalid DigestInfo structure")
    alg_oid, _ = _parse_algorithm_id(data, di_children[0])
    alg_info = _DIGEST_OIDS.get(alg_oid)
    if not alg_info:
        raise _ParseError(f"unsupported PE digest OID: {alg_oid}")
    alg_name, expected_len = alg_info
    if di_children[1].tag != 0x04:
        raise _ParseError("expected DigestInfo OCTET STRING")
    digest = di_children[1].value(data)
    if len(digest) != expected_len:
        raise _ParseError("PE digest length does not match algorithm")
    return alg_name, digest


def _parse_attributes(data: bytes, node: _DerNode) -> dict[str, list[_DerNode]]:
    attrs: dict[str, list[_DerNode]] = {}
    for attr in _der_children(data, node):
        if attr.tag != 0x30:
            raise _ParseError("expected Attribute SEQUENCE")
        parts = _der_children(data, attr)
        if len(parts) != 2 or parts[1].tag != 0x31:
            raise _ParseError("invalid Attribute structure")
        oid = _decode_oid(data, parts[0])
        attrs.setdefault(oid, []).extend(_der_children(data, parts[1]))
    return attrs


def _verify_cryptographic_sig(
    cert: x509.Certificate,
    sig_alg_oid: str,
    digest_alg: str,
    message: bytes,
    signature: bytes,
) -> bool:
    pub = cert.public_key()
    try:
        if sig_alg_oid in _RSA_SIG_OIDS:
            if not isinstance(pub, rsa.RSAPublicKey):
                return False
            effective = _RSA_SIG_OIDS[sig_alg_oid] or digest_alg
            if effective not in _STRONG_DIGESTS:
                return False
            pub.verify(signature, message, padding.PKCS1v15(), _HASH_CLS[effective]())
            return True
        if sig_alg_oid in _ECDSA_SIG_OIDS:
            if not isinstance(pub, ec.EllipticCurvePublicKey):
                return False
            effective = _ECDSA_SIG_OIDS[sig_alg_oid] or digest_alg
            if effective not in _STRONG_DIGESTS:
                return False
            pub.verify(signature, message, ec.ECDSA(_HASH_CLS[effective]()))
            return True
        if sig_alg_oid == _OID_RSA_PSS:
            if not isinstance(pub, rsa.RSAPublicKey) or digest_alg not in _STRONG_DIGESTS:
                return False
            hash_alg = _HASH_CLS[digest_alg]()
            pub.verify(
                signature,
                message,
                padding.PSS(mgf=padding.MGF1(hash_alg), salt_length=padding.PSS.AUTO),
                hash_alg,
            )
            return True
    except InvalidSignature:
        return False
    return False


def _check_leaf_cert_constraints(cert: x509.Certificate) -> str | None:
    """Return an error message if leaf cert is unsuitable for code signing."""
    try:
        bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        if bc.ca:
            return "signer certificate is a CA certificate"
    except x509.ExtensionNotFound:
        pass

    try:
        ku = cert.extensions.get_extension_for_class(x509.KeyUsage).value
        if not ku.digital_signature:
            return "signer certificate lacks digital_signature key usage"
    except x509.ExtensionNotFound:
        pass

    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return "signer certificate lacks code-signing extended key usage"
    if ExtendedKeyUsageOID.CODE_SIGNING not in eku:
        return "signer certificate is not valid for code signing"
    return None


def _intermediate_allows_codesign(cert: x509.Certificate) -> bool:
    """Return True if an intermediate cert does not forbid code signing via EKU."""
    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return True
    return (
        ExtendedKeyUsageOID.CODE_SIGNING in eku
        or ExtendedKeyUsageOID.ANY_EXTENDED_KEY_USAGE in eku
    )


@functools.lru_cache(maxsize=4)
def _openssl_verify_purpose(openssl: str) -> str:
    """Return 'codesign' when OpenSSL supports it (3.2+), else 'any' (3.0/3.1)."""
    try:
        proc = subprocess.run(
            [openssl, "verify", "-help"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        help_text = f"{proc.stdout}\n{proc.stderr}"
    except (OSError, subprocess.SubprocessError):
        return "any"
    return "codesign" if re.search(r"^\s*codesign\b", help_text, re.MULTILINE) else "any"


def _verify_cert_chain(
    leaf: x509.Certificate,
    all_certs: Sequence[x509.Certificate],
    ca_file: Path | None = None,
) -> str | None:
    """Verify ``leaf`` chains to a trusted CA using ``openssl verify``."""
    openssl = shutil.which("openssl")
    if not openssl:
        return "openssl is required to verify certificate chains"

    purpose = _openssl_verify_purpose(openssl)
    with tempfile.TemporaryDirectory() as temp:
        td = Path(temp)
        leaf_pem = td / "leaf.pem"
        leaf_pem.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        cmd = [openssl, "verify", "-purpose", purpose]
        if ca_file is not None:
            cmd += ["-no-CAfile", "-no-CApath", "-CAfile", str(ca_file)]
        intermediates = [
            c.public_bytes(serialization.Encoding.PEM)
            for c in all_certs
            if c.fingerprint(hashes.SHA256()) != leaf.fingerprint(hashes.SHA256())
            and _intermediate_allows_codesign(c)
        ]
        if intermediates:
            untrusted = td / "chain.pem"
            untrusted.write_bytes(b"".join(intermediates))
            cmd += ["-untrusted", str(untrusted)]
        cmd.append(str(leaf_pem))
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            msg = detail[-1] if detail else "certificate chain verification failed"
            return msg
    return None


def _verify_pkcs7_blob(
    blob: bytes,
    path: Path,
    layout: _PeLayout,
    expected_publishers: Sequence[str],
    *,
    ca_file: Path | None,
    used_ossl: bool,
    digest_cache: dict[str, bytes],
    depth: int = 0,
) -> SignatureResult:
    if depth > _MAX_NESTED_DEPTH:
        return SignatureResult(False, "nested signature depth exceeded")

    try:
        top = _read_der_node(blob, 0)
        if top.tag != 0x30 or top.end != len(blob):
            return SignatureResult(False, "invalid PKCS#7 ContentInfo")
        top_children = _der_children(blob, top)
        if len(top_children) != 2:
            return SignatureResult(False, "invalid PKCS#7 ContentInfo structure")
        if _decode_oid(blob, top_children[0]) != _OID_SIGNED_DATA:
            return SignatureResult(False, "PKCS#7 content is not SignedData")
        if top_children[1].tag != 0xA0:
            return SignatureResult(False, "missing SignedData content wrapper")
        sd_children = _der_children(blob, top_children[1])
        if len(sd_children) != 1 or sd_children[0].tag != 0x30:
            return SignatureResult(False, "invalid SignedData structure")

        fields = _der_children(blob, sd_children[0])
        if len(fields) < 4:
            return SignatureResult(False, "truncated SignedData fields")

        # version, digestAlgorithms, encapContentInfo
        encap = fields[2]
        if encap.tag != 0x30:
            return SignatureResult(False, "invalid encapContentInfo")
        encap_children = _der_children(blob, encap)
        if len(encap_children) != 2:
            return SignatureResult(False, "missing Authenticode encapsulated content")
        if _decode_oid(blob, encap_children[0]) != _OID_SPC_INDIRECT_DATA:
            return SignatureResult(False, "signed content is not SpcIndirectDataContent")
        if encap_children[1].tag != 0xA0:
            return SignatureResult(False, "invalid SpcIndirectDataContent wrapper")
        econtent_inner = _der_children(blob, encap_children[1])
        if len(econtent_inner) != 1:
            return SignatureResult(False, "invalid SpcIndirectDataContent encoding")
        content_node = econtent_inner[0]
        if content_node.tag == 0x04:
            # Handle CMS-style OCTET STRING wrapper around SpcIndirectDataContent.
            wrapped = content_node.value(blob)
            spc_node = _read_der_node(wrapped, 0)
            if spc_node.end != len(wrapped):
                return SignatureResult(False, "trailing bytes inside SpcIndirectDataContent")
            pe_digest_alg, pe_digest = _parse_spc_indirect_data(wrapped, spc_node)
            hashed_content = wrapped
        else:
            pe_digest_alg, pe_digest = _parse_spc_indirect_data(blob, content_node)
            # RFC 2315 Authenticode hashes the content octets of the SEQUENCE.
            hashed_content = content_node.value(blob)

        certs: list[x509.Certificate] = []
        idx = 3
        if idx < len(fields) and fields[idx].tag == 0xA0:
            for cert_node in _der_children(blob, fields[idx]):
                if cert_node.tag == 0x30:
                    certs.append(x509.load_der_x509_certificate(cert_node.raw(blob)))
            idx += 1
        if idx < len(fields) and fields[idx].tag == 0xA1:
            idx += 1  # crls
        if idx >= len(fields) or fields[idx].tag != 0x31:
            return SignatureResult(False, "missing PKCS#7 signerInfos")
        signer_infos = _der_children(blob, fields[idx])
    except (_ParseError, ValueError) as err:
        return SignatureResult(False, str(err))

    cert_by_id = {(c.issuer.public_bytes(), c.serial_number): c for c in certs}
    last_reason = "no valid signature found"
    nested_blobs: list[bytes] = []

    for si_node in signer_infos:
        try:
            if si_node.tag != 0x30:
                continue
            si = _der_children(blob, si_node)
            if len(si) < 5:
                continue
            version = _decode_int(blob, si[0])
            if version != 1 or si[1].tag != 0x30:
                last_reason = "unsupported SignerIdentifier form"
                continue
            sid_parts = _der_children(blob, si[1])
            if len(sid_parts) != 2:
                continue
            issuer_der = sid_parts[0].raw(blob)
            serial = _decode_int(blob, sid_parts[1])
            digest_oid, _ = _parse_algorithm_id(blob, si[2])
            digest_info = _DIGEST_OIDS.get(digest_oid)
            signer_digest = digest_info[0] if digest_info else ""

            pos = 3
            signed_attrs_node: _DerNode | None = None
            if pos < len(si) and si[pos].tag == 0xA0:
                signed_attrs_node = si[pos]
                pos += 1
            if pos + 1 >= len(si):
                continue
            sig_alg_oid, _ = _parse_algorithm_id(blob, si[pos])
            if si[pos + 1].tag != 0x04:
                continue
            signature = si[pos + 1].value(blob)
            pos += 2
            if pos < len(si) and si[pos].tag == 0xA1:
                unauth = _parse_attributes(blob, si[pos])
                for nested_node in unauth.get(_OID_NESTED_SIGNATURE, ()):
                    nested_blobs.append(nested_node.raw(blob))

            if signer_digest not in _STRONG_DIGESTS or pe_digest_alg not in _STRONG_DIGESTS:
                last_reason = f"unsupported weak digest algorithm ({signer_digest or pe_digest_alg or 'unknown'})"
                continue

            leaf = cert_by_id.get((issuer_der, serial))
            if leaf is None:
                last_reason = "signer certificate not found in PKCS#7 bundle"
                continue

            if signed_attrs_node is None:
                last_reason = "missing required signed attributes"
                continue
            attrs = _parse_attributes(blob, signed_attrs_node)
            ct_vals = attrs.get(_OID_CONTENT_TYPE, ())
            md_vals = attrs.get(_OID_MESSAGE_DIGEST, ())
            if len(ct_vals) != 1 or _decode_oid(blob, ct_vals[0]) != _OID_SPC_INDIRECT_DATA:
                last_reason = "signed contentType does not match Authenticode"
                continue
            if len(md_vals) != 1 or md_vals[0].tag != 0x04:
                last_reason = "missing signed messageDigest attribute"
                continue
            claimed_md = md_vals[0].value(blob)
            computed_md = hashlib.new(signer_digest, hashed_content).digest()
            if not hmac.compare_digest(claimed_md, computed_md):
                last_reason = "signed messageDigest does not match SpcIndirectDataContent"
                continue
            # DER rule: implicit [0] tag becomes SET (0x31) when verifying.
            verify_payload = b"\x31" + blob[signed_attrs_node.start + 1:signed_attrs_node.end]

            if not _verify_cryptographic_sig(leaf, sig_alg_oid, signer_digest, verify_payload, signature):
                last_reason = "invalid cryptographic signature"
                continue

            constraint_err = _check_leaf_cert_constraints(leaf)
            if constraint_err:
                last_reason = constraint_err
                continue

            matched_publisher = _publisher_allowed(leaf, expected_publishers)
            if not matched_publisher:
                found = _publisher_name(leaf) or "unknown"
                last_reason = f"unexpected publisher '{found}'"
                continue

            chain_err = _verify_cert_chain(leaf, certs, ca_file=ca_file)
            if chain_err:
                last_reason = f"untrusted signer certificate ({chain_err})"
                continue

            if pe_digest_alg not in digest_cache:
                digest_cache[pe_digest_alg] = compute_authenticode_digest(path, pe_digest_alg, layout)
            if not hmac.compare_digest(digest_cache[pe_digest_alg], pe_digest):
                last_reason = "installer digest does not match its signature"
                continue

            return SignatureResult(
                ok=True,
                reason="ok",
                publisher=matched_publisher,
                digest_algorithm=pe_digest_alg,
                method="osslsigncode+python-authenticode" if used_ossl else "python-authenticode",
            )
        except (_ParseError, ValueError) as err:
            last_reason = str(err)

    for nested in nested_blobs:
        nested_result = _verify_pkcs7_blob(
            nested,
            path,
            layout,
            expected_publishers,
            ca_file=ca_file,
            used_ossl=used_ossl,
            digest_cache=digest_cache,
            depth=depth + 1,
        )
        if nested_result.ok:
            return nested_result
        last_reason = nested_result.reason

    return SignatureResult(False, last_reason)


def verify_pe_signature(
    path: Path,
    *,
    expected_publishers: Sequence[str] = (),
    ca_file: Path | None = None,
) -> SignatureResult:
    """Verify a Windows PE installer's Authenticode signature and publisher."""
    try:
        layout = _parse_pe(path)
    except (OSError, _ParseError) as err:
        return SignatureResult(False, str(err))

    ossl = shutil.which("osslsigncode")
    use_ossl = False
    if ossl:
        cmd = [ossl, "verify", "-in", str(path)]
        if ca_file is not None:
            cmd += ["-CAfile", str(ca_file)]
        try:
            proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as err:
            return SignatureResult(False, f"osslsigncode failed: {err}")
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip().splitlines()
            msg = detail[-1] if detail else "osslsigncode rejected signature"
            return SignatureResult(False, msg)
        use_ossl = True

    digest_cache: dict[str, bytes] = {}
    last = SignatureResult(False, "no valid Authenticode signature found")
    for blob in layout.pkcs7_blobs:
        result = _verify_pkcs7_blob(
            blob,
            path,
            layout,
            expected_publishers,
            ca_file=ca_file,
            used_ossl=use_ossl,
            digest_cache=digest_cache,
        )
        if result.ok:
            return result
        last = result
    return last
