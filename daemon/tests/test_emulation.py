"""Emulation: titles, disc identification and Inbox sorting.

Run: python3 -m unittest discover -s daemon/tests
"""

import struct
import sys
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.paths import Paths  # noqa: E402
from mudosd.providers import emulation  # noqa: E402
from mudosd.providers.emulation import EmulationProvider, clean_title, identify_disc  # noqa: E402


def make_iso(path: Path, files: dict[str, bytes], raw: bool = False) -> None:
    """A minimal ISO9660 image: PVD at sector 16, root directory at 18."""
    sectors: dict[int, bytes] = {}
    root = b""
    lba = 20
    for name, data in files.items():
        ident = (name + ";1").encode()
        rec = struct.pack("<BB", 33 + len(ident) + (len(ident) + 1) % 2, 0)
        rec += struct.pack("<I", lba) + struct.pack(">I", lba)
        rec += struct.pack("<I", len(data)) + struct.pack(">I", len(data))
        rec += bytes(7) + b"\x00" + bytes(2) + struct.pack("<HH", 1, 1)
        rec += bytes([len(ident)]) + ident + (b"\x00" if len(ident) % 2 == 0 else b"")
        root += rec
        sectors[lba] = data
        lba += 1
    pvd = bytearray(2048)
    pvd[0], pvd[1:6], pvd[6] = 1, b"CD001", 1
    rootrec = struct.pack("<BB", 34, 0) + struct.pack("<I", 18) + struct.pack(">I", 18)
    rootrec += struct.pack("<I", 2048) + struct.pack(">I", 2048) + bytes(14)
    pvd[156:156 + len(rootrec)] = rootrec
    sectors[16], sectors[18] = bytes(pvd), root
    with open(path, "wb") as fh:
        for i in range(lba):
            data = sectors.get(i, b"").ljust(2048, b"\x00")
            if raw:  # mode 2 form 1: sync, header (mode byte 2), subheader, data, edc/ecc
                fh.write(b"\x00" + b"\xff" * 10 + b"\x00" + b"\x00\x02\x00\x02"
                         + bytes(8) + data + bytes(280))
            else:
                fh.write(data)


def provider(home: Path) -> EmulationProvider:
    paths = Paths(home=home, runtime=home / "run")
    paths.ensure()
    p = EmulationProvider(SimpleNamespace(paths=paths))
    p.systems = emulation.load_systems()
    return p


class Titles(unittest.TestCase):
    def test_tags_and_articles(self):
        self.assertEqual(clean_title("Legend of Zelda, The - A Link to the Past (USA) [!]"),
                         "The Legend of Zelda - A Link to the Past")
        self.assertEqual(clean_title("Super Mario World (USA)"), "Super Mario World")
        self.assertEqual(clean_title("(Prototype)"), "(Prototype)")


class Discs(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_ps1_raw_bin(self):
        make_iso(self.tmp / "a.bin", {"SYSTEM.CNF": b"BOOT = cdrom:\\SLUS_000.01;1\r\n"}, raw=True)
        self.assertEqual(identify_disc(self.tmp / "a.bin"), "psx")

    def test_ps2_iso(self):
        make_iso(self.tmp / "a.iso", {"SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLUS_200.02;1\r\n"})
        self.assertEqual(identify_disc(self.tmp / "a.iso"), "ps2")

    def test_psp_iso(self):
        make_iso(self.tmp / "a.iso", {"PSP_GAME": b"", "UMD_DATA.BIN": b"x"})
        self.assertEqual(identify_disc(self.tmp / "a.iso"), "psp")

    def test_gamecube_and_wii(self):
        (self.tmp / "gc.iso").write_bytes(bytes(0x1C) + b"\xc2\x33\x9f\x3d" + bytes(64))
        (self.tmp / "wii.iso").write_bytes(bytes(0x18) + b"\x5d\x1c\x9e\xa3" + bytes(64))
        self.assertEqual(identify_disc(self.tmp / "gc.iso"), "gamecube")
        self.assertEqual(identify_disc(self.tmp / "wii.iso"), "wii")

    def test_unknown(self):
        (self.tmp / "x.iso").write_bytes(bytes(40000))
        self.assertIsNone(identify_disc(self.tmp / "x.iso"))


class Inbox(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.p = provider(self.home)
        self.inbox = self.p.ctx.paths.inbox
        self.roms = self.p.ctx.paths.roms

    def test_sorting(self):
        (self.inbox / "Super Game (USA).sfc").write_bytes(b"snes")
        (self.inbox / "gba").mkdir()
        (self.inbox / "gba" / "odd.bin").write_bytes(b"hinted")      # folder hint wins
        with zipfile.ZipFile(self.inbox / "Zipped (EU).zip", "w") as zf:
            zf.writestr("Zipped (EU).gb", b"gb")
        make_iso(self.inbox / "Disc (USA).bin", {"SYSTEM.CNF": b"BOOT = cdrom:\\X;1"}, raw=True)
        (self.inbox / "Disc (USA).cue").write_text('FILE "Disc (USA).bin" BINARY\n  TRACK 01 MODE2/2352\n')
        (self.inbox / "mystery.chd").write_bytes(b"?")                 # ambiguous: stays
        (self.inbox / "notes.txt").write_text("hi")                    # not a ROM: stays
        self.p.sort_inbox()
        self.assertTrue((self.roms / "snes" / "Super Game (USA).sfc").exists())
        self.assertTrue((self.roms / "gba" / "odd.bin").exists())
        self.assertTrue((self.roms / "gb" / "Zipped (EU).zip").exists())
        self.assertTrue((self.roms / "psx" / "Disc (USA).cue").exists())
        self.assertTrue((self.roms / "psx" / "Disc (USA).bin").exists())
        self.assertTrue((self.inbox / "mystery.chd").exists())
        self.assertTrue((self.inbox / "notes.txt").exists())
        # The .bin belongs to the .cue: one game, not two.
        games = emulation._games_in(self.roms / "psx")
        self.assertEqual([g.name for g in games], ["Disc (USA).cue"])

    def test_bios_by_hash_is_renamed(self):
        req = next(r for r in self.p.systems["psx"].bios if r.dest == "scph5501.bin")
        content = b"fake bios"
        req.md5.append(__import__("hashlib").md5(content).hexdigest())
        (self.inbox / "PS1 BIOS (US).bin").write_bytes(content)
        self.assertEqual(self.p._missing_bios(self.p.systems["psx"]), [
            " or ".join(r.name for r in self.p.systems["psx"].bios)])
        self.p.sort_inbox()
        self.assertTrue((self.p.ctx.paths.bios / "scph5501.bin").exists())
        self.assertEqual(self.p._missing_bios(self.p.systems["psx"]), [])

    def test_switch2_keys_do_not_collide_and_overwrite(self):
        sw1 = self.p.ctx.paths.bios / "switch" / "keys" / "prod.keys"
        sw1.parent.mkdir(parents=True)
        sw1.write_bytes(b"switch1-keys")
        sw2_in = self.inbox / "bios" / "switch2"
        sw2_in.mkdir(parents=True)
        (sw2_in / "prod.keys").write_bytes(b"switch2-v1")
        self.p.sort_inbox()
        sw2 = self.p.ctx.paths.bios / "switch2" / "keys" / "prod.keys"
        self.assertEqual(sw1.read_bytes(), b"switch1-keys")
        self.assertEqual(sw2.read_bytes(), b"switch2-v1")
        # Duplicate browser filename overwrites cleanly on explicit re-upload.
        (sw2_in / "prod (2).keys").write_bytes(b"switch2-v2")
        self.p.sort_inbox()
        self.assertEqual(sw2.read_bytes(), b"switch2-v2")
        self.assertEqual(sw1.read_bytes(), b"switch1-keys")
        self.assertFalse((sw2_in / "prod (2).keys").exists())

    def test_switch_firmware_zip_unpacks_and_never_routes_as_rom(self):
        # Flat firmware zip in Inbox is NOT misidentified as a Switch ROM.
        flat_fw = self.inbox / "Firmware 22.1.0.zip"
        with zipfile.ZipFile(flat_fw, "w") as zf:
            zf.writestr("Firmware 22.1.0/aaa.cnmt.nca", b"meta")
            zf.writestr("Firmware 22.1.0/bbb.nca", b"data")
        self.p.sort_inbox()
        self.assertTrue(flat_fw.exists())
        self.assertFalse((self.roms / "switch" / "Firmware 22.1.0.zip").exists())

        # Explicitly declared firmware zip unpacks flattened into bios/switch2/firmware/.
        sw2_in = self.inbox / "bios" / "switch2"
        sw2_in.mkdir(parents=True)
        fw2 = sw2_in / "23.6.0.zip"
        with zipfile.ZipFile(fw2, "w") as zf:
            zf.writestr("nested/one.cnmt.nca", b"m1")
            zf.writestr("nested/two.nca", b"d2")
        old_nca = self.p.ctx.paths.bios / "switch2" / "firmware" / "stale.nca"
        old_nca.parent.mkdir(parents=True)
        old_nca.write_bytes(b"old")
        self.p.sort_inbox()
        self.assertFalse(fw2.exists())
        self.assertFalse(old_nca.exists())
        fw_dir = self.p.ctx.paths.bios / "switch2" / "firmware"
        self.assertEqual((fw_dir / "one.cnmt.nca").read_bytes(), b"m1")
        self.assertEqual((fw_dir / "two.nca").read_bytes(), b"d2")
        self.assertEqual((fw_dir / ".mudos-firmware").read_text().strip(), "23.6.0.zip")

    def test_xbox_bios_by_hash_and_by_name(self):
        xb_in = self.inbox / "bios" / "xbox"
        xb_in.mkdir(parents=True)
        req = next(r for r in self.p.systems["xbox"].bios if r.dest == "xbox/xbox-bios.bin")
        self.assertIn("ec00e31e746de2473acfe7903c5a4cb7", req.md5)
        fake = b"complex-4627-test"
        req.md5.append(__import__("hashlib").md5(fake).hexdigest())
        (xb_in / "Complex_4627.bin").write_bytes(fake)
        self.p.sort_inbox()
        dest = self.p.ctx.paths.bios / "xbox" / "xbox-bios.bin"
        self.assertEqual(dest.read_bytes(), fake)
        # Named xbox-bios.bin also routes and replaces regardless of hash.
        (xb_in / "xbox-bios.bin").write_bytes(b"other-bios")
        self.p.sort_inbox()
        self.assertEqual(dest.read_bytes(), b"other-bios")

    def test_3ds_extension_supported_for_azahar(self):
        from mudosd.providers.romm import pick_boot
        sys_3ds = self.p.systems["3ds"]
        self.assertIn("3ds", sys_3ds.extensions)
        in_dir = self.inbox / "3ds"
        in_dir.mkdir(parents=True)
        (in_dir / "Game.3ds").write_bytes(b"fake-3ds")
        self.p.sort_inbox()
        dest = self.roms / "3ds" / "Game.3ds"
        self.assertTrue(dest.exists())
        self.assertEqual(pick_boot(sys_3ds, [dest]), dest)

    def test_switch2_nup_extension_supported_for_lichii(self):
        from mudosd.providers.romm import pick_boot
        sys_sw2 = self.p.systems["switch2"]
        self.assertIn("nup", sys_sw2.emulator["launch_extensions"])
        rom_dir = self.roms / "switch2"
        rom_dir.mkdir(parents=True)
        rom = rom_dir / "Mario Kart World (v1.8.0).nup"
        rom.write_bytes(b"fake-nup")
        self.assertEqual(pick_boot(sys_sw2, [rom]), rom)

    def test_xbox_and_switch2_launch_defaults(self):
        from unittest import mock

        from mudosd import native_emulators

        bios_xb = self.p.ctx.paths.bios / "xbox"
        bios_xb.mkdir(parents=True)
        for name in ("mcpx_1.0.bin", "xbox-bios.bin", "xbox_hdd.qcow2"):
            (bios_xb / name).write_bytes(b"x")
        xb_rom = self.roms / "xbox" / "jsrf.iso"
        xb_rom.parent.mkdir(parents=True)
        xb_rom.write_bytes(b"iso")
        fake_app = Path(tempfile.mkdtemp()) / "emulator.AppImage"
        fake_app.write_bytes(b"\x7fELF")
        with mock.patch.object(native_emulators, "binary", return_value=fake_app):
            self.p._launch_native(self.p.systems["xbox"], xb_rom, {})
        xemu_cfg = (self.p.ctx.paths.games / "emulator-data/xbox/config/mudos-xemu.toml").read_text()
        self.assertIn("show_welcome = false", xemu_cfg)
        self.assertIn("eeprom_path =", xemu_cfg)

        bios_sw2 = self.p.ctx.paths.bios / "switch2"
        (bios_sw2 / "keys").mkdir(parents=True)
        (bios_sw2 / "firmware").mkdir(parents=True)
        sw2_rom = self.roms / "switch2" / "mkw.nup"
        sw2_rom.parent.mkdir(parents=True, exist_ok=True)
        sw2_rom.write_bytes(b"nup")
        with mock.patch.object(native_emulators, "binary", return_value=fake_app):
            self.p._launch_native(self.p.systems["switch2"], sw2_rom, {})
        lichii_cfg = (self.p.ctx.paths.games / "emulator-data/switch2/config/lichii/qt-config.ini").read_text()
        self.assertIn("check_for_updates=false", lichii_cfg.replace(" ", ""))
        self.assertIn("calloutFlags=4294967295", lichii_cfg.replace(" ", ""))
        self.assertIn("confirmStop=2", lichii_cfg.replace(" ", ""))

    def test_psvita_rolling_binary_path_and_live_sha(self):
        import asyncio
        import hashlib
        from unittest import mock

        from mudosd import native_emulators
        from mudosd.providers.base import ProviderError

        vita = self.p.systems["psvita"]
        self.assertTrue(vita.emulator["native"].get("rolling"))
        target = native_emulators.binary(self.p.ctx.paths, vita)
        self.assertEqual(target.parts[-3:], ("psvita", "rolling", "emulator.AppImage"))

        payload = b"\x7fELF\x02\x01\x01\x00AI\x02\x00" + b"x" * 32
        good_sha = hashlib.sha256(payload).hexdigest()

        async def fake_curl(argv, timeout=900):
            out_path = Path(argv[argv.index("--output") + 1])
            out_path.write_bytes(payload)
            return ""

        job = mock.Mock()
        with mock.patch.object(native_emulators, "_rolling_sha256", return_value=good_sha), \
                mock.patch.object(native_emulators.procutil, "run", side_effect=fake_curl):
            asyncio.run(native_emulators.install(self.p.ctx.paths, vita, job))
        self.assertTrue(target.is_file())
        target.unlink()
        with mock.patch.object(native_emulators, "_rolling_sha256", return_value="0" * 64), \
                mock.patch.object(native_emulators.procutil, "run", side_effect=fake_curl), \
                self.assertRaises(ProviderError):
            asyncio.run(native_emulators.install(self.p.ctx.paths, vita, job))


if __name__ == "__main__":
    unittest.main()


KEY = bytes(range(16))


def _encrypt_sector(data: bytes, lba: int, key: bytes = KEY) -> bytes:
    """AES-128-CBC with the LBA as IV, as on a PS3 disc."""
    iv = bytes(12) + lba.to_bytes(4, "big")
    out = subprocess.run(["openssl", "enc", "-aes-128-cbc", "-nopad", "-K", key.hex(), "-iv", iv.hex()],
                         input=data.ljust(2048, b"\x00"), capture_output=True, check=True)
    return out.stdout


def _ps3_iso(path: Path, eboot: bytes, encrypted: bool = True) -> Path:
    """A minimal PS3 disc image: ISO 9660 with PS3_GAME/USRDIR/EBOOT.BIN at
    sector 23 and a region table making sector 23 an encrypted region."""
    def record(name: bytes, lba: int, size: int) -> bytes:
        body = bytes([0]) + lba.to_bytes(4, "little") + lba.to_bytes(4, "big") \
            + size.to_bytes(4, "little") + size.to_bytes(4, "big") + bytes(14) + bytes([len(name)]) + name
        body = bytes([33 + len(name) + (len(name) + 1) % 2]) + body
        return body + bytes(body[0] - len(body))
    img = bytearray(2048 * 24)
    # Region table: 0-22 plain, 23 encrypted, 24-99 plain.
    img[0:4] = (2).to_bytes(4, "big")
    img[12:24] = b"".join(v.to_bytes(4, "big") for v in (22, 24, 99))
    pvd = bytearray(2048)
    pvd[0:6] = b"\x01CD001"
    pvd[80:84] = (24).to_bytes(4, "little")          # volume size in blocks
    pvd[128:130] = (2048).to_bytes(2, "little")
    pvd[156:156 + 34] = record(b"\x00", 20, 2048)
    img[16 * 2048:17 * 2048] = pvd
    for lba, entry in ((20, record(b"PS3_GAME", 21, 2048)), (21, record(b"USRDIR", 22, 2048)),
                       (22, record(b"EBOOT.BIN;1", 23, len(eboot)))):
        img[lba * 2048:lba * 2048 + len(entry)] = entry
    img[23 * 2048:24 * 2048] = _encrypt_sector(eboot, 23) if encrypted else eboot.ljust(2048, b"\x00")
    path.write_bytes(bytes(img))
    return path


class DiscKeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.keys = self.tmp / "keys"
        self.keys.mkdir()
        self.iso = _ps3_iso(self.tmp / "Game (USA).iso", b"SCE\x00" + bytes(12))

    def test_encrypted_disc_needs_its_key(self):
        self.assertEqual(emulation.disc_key_problem(self.iso, self.keys)[0], emulation.KEY_MISSING)

    def test_right_key_in_the_keys_folder(self):
        (self.keys / "Game (USA).dkey").write_text(KEY.hex().upper() + "\n")
        self.assertEqual(emulation.disc_key_problem(self.iso, self.keys)[0], emulation.KEY_OK)

    def test_right_binary_key_beside_the_image(self):
        (self.tmp / "Game (USA).key").write_bytes(KEY)
        self.assertEqual(emulation.disc_key_problem(self.iso, self.keys)[0], emulation.KEY_OK)

    def test_wrong_key(self):
        (self.keys / "Game (USA).dkey").write_text("ff" * 16)
        problem, key_file = emulation.disc_key_problem(self.iso, self.keys)
        self.assertEqual(problem, emulation.KEY_WRONG)
        self.assertEqual(key_file.name, "Game (USA).dkey")

    def test_not_a_key(self):
        (self.keys / "Game (USA).dkey").write_text("not a key")
        self.assertEqual(emulation.disc_key_problem(self.iso, self.keys)[0], emulation.KEY_UNREADABLE)

    def test_decrypted_disc_needs_nothing(self):
        iso = _ps3_iso(self.tmp / "Plain.iso", b"SCE\x00" + bytes(12), encrypted=False)
        self.assertEqual(emulation.disc_key_problem(iso, self.keys)[0], emulation.KEY_OK)

    def test_message_says_what_to_do(self):
        text = emulation.ps3_key_message(emulation.KEY_MISSING, "Game", "Game (USA)", None, "install it again")
        self.assertIn("Game (USA).dkey", text)
        self.assertIn("redump.org", text)
        self.assertIn("Files from your phone", text)
