"""Port first-start settings: only empty or missing keys are filled in."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.ports import seed_settings  # noqa: E402


class Seed(unittest.TestCase):
    def test_fills_empty_keeps_chosen(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "cfg.txt"
            path.write_text("fullscreen true\nlanguage \nvolume 5\n")
            seed_settings(path, {"language": "English", "volume": "9", "new": "1"})
            self.assertEqual(path.read_text(), "fullscreen true\nlanguage English\nvolume 5\nnew 1\n")


if __name__ == "__main__":
    unittest.main()
