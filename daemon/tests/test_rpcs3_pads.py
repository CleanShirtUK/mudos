"""RPCS3 gets a pad config binding connected controllers through SDL."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.providers import emulation
from mudosd.providers.emulation import rpcs3_pad_config


class Rpcs3PadConfigTest(unittest.TestCase):
    def test_no_pads_no_file(self):
        self.assertEqual(rpcs3_pad_config([]), "")

    def test_one_pad_is_player_one_on_sdl(self):
        text = rpcs3_pad_config(["Xbox Series X Controller"])
        self.assertIn("Player 1 Input:\n  Handler: SDL\n  Device: \"Xbox Series X Controller 1\"\n", text)
        self.assertNotIn("Player 2", text)

    def test_same_name_counts_up(self):
        text = rpcs3_pad_config(["Pad", "Other", "Pad"])
        self.assertIn('Player 1 Input:\n  Handler: SDL\n  Device: "Pad 1"', text)
        self.assertIn('Player 2 Input:\n  Handler: SDL\n  Device: "Other 1"', text)
        self.assertIn('Player 3 Input:\n  Handler: SDL\n  Device: "Pad 2"', text)

    def test_ps_button_off_guide(self):
        # Guide belongs to the console's menu; RPCS3's home menu is Back+Start.
        self.assertIn("    PS Button: Back&Start\n", rpcs3_pad_config(["Pad"]))

    def test_quotes_escaped(self):
        self.assertIn('Device: "My \\"Pad\\" 1"', rpcs3_pad_config(['My "Pad"']))

    def test_at_most_four_players(self):
        self.assertNotIn("Player 5", rpcs3_pad_config(["Pad"] * 6))


class SeedTest(unittest.TestCase):
    def _provider(self, home: Path):
        p = emulation.EmulationProvider.__new__(emulation.EmulationProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home))
        return p

    def test_written_and_kept_without_pads(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            target = home / ".var/app/net.rpcs3.RPCS3/config/rpcs3/input_configs/global/Default.yml"
            with mock.patch.object(emulation, "_pad_names", return_value=["Pad"]):
                self._provider(home)._seed_rpcs3_pads()
            self.assertIn('Device: "Pad 1"', target.read_text())
            with mock.patch.object(emulation, "_pad_names", return_value=[]):
                self._provider(home)._seed_rpcs3_pads()
            self.assertIn('Device: "Pad 1"', target.read_text())


if __name__ == "__main__":
    unittest.main()
