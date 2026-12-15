import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.providers.emulation import EmulationProvider


class DiscFirmwareTest(unittest.TestCase):
    def test_disc_update_used(self):
        home = Path(tempfile.mkdtemp())
        game = home / "Games/romm/ps3/235"
        (game / "PS3_UPDATE").mkdir(parents=True)
        (game / "PS3_UPDATE/PS3UPDAT.PUP").write_bytes(b"SCEUF" + bytes(2 << 20))
        rom = game / "Skate 3.iso"
        rom.write_bytes(b"")
        p = EmulationProvider.__new__(EmulationProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(bios=home / "bios"))
        system = SimpleNamespace(id="ps3", emulator={"firmware_install": {"file": "{bios}/ps3/PS3UPDAT.PUP"}})
        p._bios_from_disc(system, rom)
        self.assertTrue((home / "bios/ps3/PS3UPDAT.PUP").is_file())


if __name__ == "__main__":
    unittest.main()
