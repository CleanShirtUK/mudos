"""Emulation: titles, disc identification and Inbox sorting.

Run: python3 -m unittest discover -s daemon/tests
"""

import struct
import sys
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


if __name__ == "__main__":
    unittest.main()


def _ps3_iso(path: Path, eboot: bytes) -> Path:
    """A minimal ISO 9660 image holding PS3_GAME/USRDIR/EBOOT.BIN."""
    def record(name: bytes, lba: int, size: int) -> bytes:
        body = bytes([0]) + lba.to_bytes(4, "little") + lba.to_bytes(4, "big") \
            + size.to_bytes(4, "little") + size.to_bytes(4, "big") + bytes(14) + bytes([len(name)]) + name
        body = bytes([33 + len(name) + (len(name) + 1) % 2]) + body
        return body + bytes(body[0] - len(body))
    img = bytearray(2048 * 24)
    pvd = bytearray(2048)
    pvd[0:6] = b"\x01CD001"
    pvd[156:156 + 34] = record(b"\x00", 20, 2048)
    img[16 * 2048:17 * 2048] = pvd
    for lba, entry in ((20, record(b"PS3_GAME", 21, 2048)), (21, record(b"USRDIR", 22, 2048)),
                       (22, record(b"EBOOT.BIN;1", 23, len(eboot)))):
        img[lba * 2048:lba * 2048 + len(entry)] = entry
    img[23 * 2048:23 * 2048 + len(eboot)] = eboot
    path.write_bytes(bytes(img))
    return path


class DiscKeyTest(unittest.TestCase):
    def test_encrypted_disc_needs_its_key(self):
        tmp = Path(tempfile.mkdtemp())
        keys = tmp / "keys"
        keys.mkdir()
        iso = _ps3_iso(tmp / "Game (USA).iso", b"\xb2\xac\x1d\xd2" * 4)
        self.assertTrue(emulation.disc_key_missing(iso, keys))
        (keys / "Game (USA).dkey").write_text("0" * 32)
        self.assertFalse(emulation.disc_key_missing(iso, keys))

    def test_key_beside_the_image(self):
        tmp = Path(tempfile.mkdtemp())
        iso = _ps3_iso(tmp / "Game.iso", b"\xb2\xac\x1d\xd2")
        (tmp / "Game.key").write_bytes(bytes(16))
        self.assertFalse(emulation.disc_key_missing(iso, tmp / "keys"))

    def test_decrypted_disc_needs_nothing(self):
        tmp = Path(tempfile.mkdtemp())
        iso = _ps3_iso(tmp / "Game.iso", b"SCE\x00" + bytes(12))
        self.assertFalse(emulation.disc_key_missing(iso, tmp))
