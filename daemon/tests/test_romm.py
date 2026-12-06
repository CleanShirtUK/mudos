"""RomM: sign-in input handling and platform mapping."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.emulation import EmulationProvider  # noqa: E402
import tempfile  # noqa: E402

from mudosd.providers.romm import (_find_token, _normalise_url, _served_name,  # noqa: E402
                                   _version_key, pick_boot)


class SignInInput(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(_normalise_url("romm.example.org/"), "https://romm.example.org")
        self.assertEqual(_normalise_url(" http://10.0.0.5:8080/api "), "http://10.0.0.5:8080")
        self.assertEqual(_normalise_url("https://"), "")
        self.assertEqual(_normalise_url(""), "")

    def test_served_name(self):
        header = "attachment; filename=\"A%20B.chd\"; filename*=UTF-8''A%20B.chd"
        self.assertEqual(_served_name(header), "A B.chd")
        self.assertEqual(_served_name('attachment; filename="../../x.bin"'), "x.bin")
        self.assertEqual(_served_name(""), "")

    def test_token_found_anywhere(self):
        self.assertEqual(_find_token({"token": {"raw": "rmm_abc"}}), "rmm_abc")
        self.assertEqual(_find_token({"name": "x", "id": 3}), "")


class Platforms(unittest.TestCase):
    def test_romm_slugs_map_to_systems(self):
        emu = EmulationProvider.__new__(EmulationProvider)
        emu.systems = {}
        cases = {("psx", "ps"): "psx", ("ngc", "ngc"): "gamecube", ("dc", "dc"): "dreamcast",
                 ("arcade", "mame"): "arcade", ("genesis", "genesis"): "genesis",
                 ("nds", "nds"): "nds", ("gbc", "gbc"): "gbc"}
        for names, system in cases.items():
            with self.subTest(names):
                self.assertEqual(emu.system_for(*names).id, system)
        self.assertIsNone(emu.system_for("3do", "3do"))
        for names, system in {("2600", "atari2600"): "atari2600", ("switch", "switch"): "switch",
                              ("ps3", "ps3"): "ps3"}.items():
            with self.subTest(names):
                self.assertEqual(emu.system_for(*names).id, system)


class Boot(unittest.TestCase):
    def systems(self):
        emu = EmulationProvider.__new__(EmulationProvider)
        emu.systems = {}
        return emu

    def make(self, root, files):
        for name, size in files.items():
            path = Path(root) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * size)
        return sorted(Path(root).rglob("*.*"))

    def test_ps3_folder_boots_eboot(self):
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"PS3_GAME/USRDIR/EBOOT.BIN": 1, "PS3_GAME/PARAM.SFO": 1,
                                    "PS3_DISC.SFB": 1})
            self.assertEqual(pick_boot(self.systems().system_for("ps3"), roms).name, "EBOOT.BIN")

    def test_switch_folder_boots_base_game(self):
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"MK8 [v0].nsp": 50, "MK8 [v1.7].nsp": 9, "MK8 DLC.nsp": 20})
            self.assertEqual(pick_boot(self.systems().system_for("switch"), roms).name, "MK8 [v0].nsp")

    def test_playlist_first(self):
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"G (Disc 1).chd": 5, "G.m3u": 1})
            self.assertEqual(pick_boot(self.systems().system_for("psx"), roms).name, "G.m3u")

    def test_firmware_versions_order(self):
        names = ["Firmware 9.2.0.zip", "Firmware 19.0.0.zip", "Firmware 17.0.1.zip"]
        self.assertEqual(max(names, key=_version_key), "Firmware 19.0.0.zip")


if __name__ == "__main__":
    unittest.main()
