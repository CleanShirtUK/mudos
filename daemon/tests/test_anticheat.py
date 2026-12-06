"""Anti-cheat table: blocked titles by store id, overrides, annotation."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.anticheat import annotate, build_table  # noqa: E402

DATA = [
    {"name": "Broken One", "status": "Broken", "anticheats": ["BattlEye"], "storeIds": {"steam": "10"}},
    {"name": "Denied One", "status": "Denied", "anticheats": ["Vanguard"],
     "storeIds": {"epic": {"namespace": "ns1", "slug": "x"}}},
    {"name": "Fine", "status": "Running", "anticheats": ["Easy Anti-Cheat"], "storeIds": {"steam": "20"}},
]


class AntiCheatTable(unittest.TestCase):
    def test_blocked_titles(self):
        table = build_table(DATA + [{"status": "Denied", "anticheats": ["Hyperion"],
                                     "storeIds": {"steam": "1172470"}}])
        self.assertEqual(table["steam:10"], ("BattlEye blocks online play on Linux. "
                                             "Single-player may still work.", False))
        self.assertFalse(table["epic:ns1"][1])
        self.assertNotIn("steam:20", table)
        self.assertTrue(table["steam:1172470"][1])   # Apex: online-only
        self.assertIn("Hyperion", table["steam:1172470"][0])
        self.assertTrue(table["epic:fn"][1])   # Fortnite: hardware this console lacks

    def test_annotate(self):
        entries = [{"extra": {"appId": "10"}}, {"extra": {"appId": "20"}}]
        annotate("steam", entries, build_table(DATA))
        self.assertTrue(entries[0]["extra"].get("warning"))
        self.assertNotIn("unsupported", entries[0]["extra"])
        self.assertEqual(entries[1]["extra"], {"appId": "20"})
        epic = [{"extra": {"appName": "Fortnite", "namespace": "fn"}}]
        annotate("epic", epic, build_table([]))
        self.assertIn("AVX-512", epic[0]["extra"]["unsupported"])


if __name__ == "__main__":
    unittest.main()
