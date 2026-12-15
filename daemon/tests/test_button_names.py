import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.providers import emulation


class Pad:
    def __init__(self, mode): self.mode = mode
    def buttons(self): return self.mode


class ButtonNamesTest(unittest.TestCase):
    def make(self, mode):
        tmp = Path(tempfile.mkdtemp())
        paths = SimpleNamespace(provider_config=lambda pid: tmp / pid)
        prov = emulation.EmulationProvider.__new__(emulation.EmulationProvider)
        prov.ctx = SimpleNamespace(paths=paths, gamepad=Pad(mode))
        return prov

    def system(self, sid):
        return SimpleNamespace(id=sid)

    def test_names_swaps_nintendo_faces(self):
        path = self.make("names")._button_names_config(self.system("snes"))
        text = path.read_text()
        self.assertIn('input_player1_a_btn = "0"', text)
        self.assertIn('input_player1_b_btn = "1"', text)
        self.assertIn('input_player4_y_btn = "3"', text)

    def test_positions_and_other_systems_untouched(self):
        self.assertIsNone(self.make("positions")._button_names_config(self.system("snes")))
        self.assertIsNone(self.make("names")._button_names_config(self.system("genesis")))


if __name__ == "__main__":
    unittest.main()
