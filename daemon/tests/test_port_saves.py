import tempfile
import unittest
from pathlib import Path

from mudosd.providers.ports import _move_saves


class MoveSavesTest(unittest.TestCase):
    def test_moves_only_saves_and_replaces_older_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dest = Path(tmp, "port"), Path(tmp, "kept")
            (src / "saves").mkdir(parents=True)
            (src / "saves" / "slot1.bin").write_text("new")
            (src / "default.sav").write_text("sav")
            (src / "Starship").write_text("binary")
            (dest / "saves").mkdir(parents=True)
            (dest / "saves" / "stale.bin").write_text("old")

            _move_saves(src, dest)

            self.assertEqual((dest / "saves" / "slot1.bin").read_text(), "new")
            self.assertFalse((dest / "saves" / "stale.bin").exists())
            self.assertEqual((dest / "default.sav").read_text(), "sav")
            self.assertFalse((dest / "Starship").exists())
            self.assertTrue((src / "Starship").exists())
            self.assertFalse((src / "default.sav").exists())

    def test_missing_source_is_fine(self):
        with tempfile.TemporaryDirectory() as tmp:
            _move_saves(Path(tmp, "nothing"), Path(tmp, "kept"))
            self.assertFalse(Path(tmp, "kept").exists())


if __name__ == "__main__":
    unittest.main()
