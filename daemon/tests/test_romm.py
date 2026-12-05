"""RomM: sign-in input handling and platform mapping."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.emulation import EmulationProvider  # noqa: E402
from mudosd.providers.romm import _find_token, _normalise_url, _served_name  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
