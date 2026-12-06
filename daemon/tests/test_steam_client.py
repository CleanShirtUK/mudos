import tempfile
import unittest
from pathlib import Path

from mudosd.providers.steam import _vdf_set

CONFIG = '''"InstallConfigStore"
{
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"SteamController_PSSupport"\t\t"2"
\t\t\t\t"Other"
\t\t\t\t{
\t\t\t\t\t"SteamController_PSSupport"\t\t"9"
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''


class VdfSetTest(unittest.TestCase):
    def test_sets_and_adds_in_the_named_block_only(self):
        path = Path(tempfile.mkdtemp()) / "config.vdf"
        path.write_text(CONFIG)
        _vdf_set(path, "Steam", {"SteamController_PSSupport": "0", "SteamController_XBoxSupport": "0"})
        text = path.read_text()
        self.assertIn('"SteamController_PSSupport"\t\t"0"', text)
        self.assertIn('"SteamController_XBoxSupport"\t\t"0"', text)
        self.assertIn('"SteamController_PSSupport"\t\t"9"', text)   # nested block untouched
        self.assertEqual(text.count("{"), text.count("}"))

    def test_missing_file_or_block_is_left_alone(self):
        path = Path(tempfile.mkdtemp()) / "config.vdf"
        _vdf_set(path, "Steam", {"a": "1"})
        self.assertFalse(path.exists())
        path.write_text('"Other"\n{\n}\n')
        _vdf_set(path, "Steam", {"a": "1"})
        self.assertEqual(path.read_text(), '"Other"\n{\n}\n')


if __name__ == "__main__":
    unittest.main()
