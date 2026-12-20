"""Anti-cheat table: blocked titles by store id, overrides, annotation."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.anticheat import JAVELIN, annotate, build_table, by_title, title_key  # noqa: E402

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



AWACY_EA = [
    {"name": "Battlefield™ 2042", "status": "Denied", "anticheats": ["EA anticheat"],
     "storeIds": {"steam": "1517290", "epic": {"namespace": "52f57f57120c440fad9bfa0e6c279317", "slug": "battlefield-2042"}}},
    {"name": "EA SPORTS FC™ 26", "status": "Denied", "anticheats": ["EA anticheat"], "storeIds": {}},
    {"name": "Battlefield 1", "status": "Denied", "anticheats": ["FairFight", "EA anticheat"], "storeIds": {"steam": "1238840"}},
    {"name": "Rogue Company", "status": "Denied", "anticheats": ["Easy Anti-Cheat"], "storeIds": {"steam": "1"}},
]


class EaJavelin(unittest.TestCase):
    def test_awacy_ea_anticheat_is_refused_not_warned(self):
        table = build_table(AWACY_EA)
        self.assertEqual(table["steam:1517290"], (JAVELIN, True))
        self.assertEqual(table["epic:52f57f57120c440fad9bfa0e6c279317"], (JAVELIN, True))
        self.assertEqual(table["steam:1238840"], (JAVELIN, True))         # with FairFight too
        self.assertTrue(table["title:" + title_key("EA SPORTS FC 26")][1])
        self.assertEqual(table["steam:1"][1], False)                      # other anti-cheats: a warning

    def test_curated_list_works_without_awacy(self):
        table = build_table([])
        for appid in ("1517290", "2807960", "2669320", "2140330", "2488620", "1849250"):
            self.assertEqual(table[f"steam:{appid}"], (JAVELIN, True), appid)

    def test_titles_across_ea_xodus_steam_epic(self):
        table = build_table([])
        for provider, title in [("ea", "Battlefield™ 2042"), ("xodus", "EA SPORTS FC™ 25"),
                                ("ea", "EA SPORTS™ WRC"), ("xodus", "Madden NFL 25"),
                                ("ea", "F1® 24"), ("epic", "Battlefield 2042 Gold Edition"),
                                ("ea", "skate."), ("xodus", "Battlefield™ V"),
                                ("ea", "EA SPORTS FC™ 25 Ultimate Edition")]:
            with self.subTest(provider=provider, title=title):
                entries = [{"title": title, "extra": {}}]
                annotate(provider, entries, table)
                self.assertEqual(entries[0]["extra"]["unsupported"], JAVELIN)
                self.assertEqual(entries[0]["extra"]["anticheat"], "javelin")

    def test_no_false_positives(self):
        table = build_table([])
        for title in ("Skater XL", "Skate 3", "Battlefield 4", "Battlefield 1942", "F1 22", "Battlefield Bad Company 2",
                      "Mass Effect Legendary Edition", "It Takes Two", "Madden NFL 23", "Plants vs. Zombies"):
            with self.subTest(title=title):
                self.assertIsNone(by_title(title, table))
                entries = [{"title": title, "extra": {}}]
                annotate("ea", entries, table)
                self.assertNotIn("unsupported", entries[0]["extra"])

    def test_title_matching_only_for_listed_stores(self):
        entries = [{"title": "Battlefield 2042", "extra": {}}]
        annotate("gog", entries, build_table([]))
        self.assertNotIn("unsupported", entries[0]["extra"])

    def test_refusal_replaces_a_warning(self):
        table = build_table([{"name": "Battlefield 2042", "status": "Broken", "anticheats": ["BattlEye"],
                              "storeIds": {"steam": "1517290"}}])
        self.assertEqual(table["steam:1517290"], (JAVELIN, True))          # curated wins: it cannot start
        entries = [{"title": "Battlefield 2042", "extra": {"appId": "1517290", "warning": "old"}}]
        annotate("steam", entries, table)
        self.assertNotIn("warning", entries[0]["extra"])


if __name__ == "__main__":
    unittest.main()
