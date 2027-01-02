"""Where Steam really keeps a game's pictures (steam_art)."""
import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import steam_art  # noqa: E402

ASSETS = {"asset_url_format": "steam/apps/10/${FILENAME}?t=5", "library_capsule": "abc/library_capsule.jpg",
          "library_capsule_2x": "abc/library_capsule_2x.jpg", "header": "def/header.jpg"}


class FakeHttp:
    def __init__(self, known):
        self.known, self.asked = known, []

    def call(self, url, headers=None, **_kw):
        ids = [i["appid"] for i in json.loads(urllib.parse.unquote(url.partition("input_json=")[2]))["ids"]]
        self.asked.append(ids)
        return {"response": {"store_items": [{"appid": i, "assets": self.known[i]} for i in ids if i in self.known]}}


class SteamArtTest(unittest.TestCase):
    def test_addresses(self):
        art = steam_art.from_assets(ASSETS)
        self.assertEqual(art["cover"], steam_art.BASE + "steam/apps/10/abc/library_capsule_2x.jpg?t=5")
        self.assertEqual(art["wide"], steam_art.BASE + "steam/apps/10/def/header.jpg?t=5")
        self.assertNotIn("hero", art)                  # left out: the guess stays
        for odd in (None, [], {}, {"asset_url_format": 3}, {"asset_url_format": "x", "header": "h"}):
            self.assertEqual(steam_art.from_assets(odd), {})

    def test_many_are_asked_in_parts_and_once_each(self):
        http = FakeHttp({10: ASSETS})
        found = steam_art.ask(http, [10, "10", "x"] + list(range(1000, 1150)))
        self.assertEqual([len(a) for a in http.asked], [100, 51])
        self.assertEqual(list(found), ["10"])

    def test_answers_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, http = Path(tmp) / "a.json", FakeHttp({10: ASSETS})
            art = steam_art.SteamArt(path)
            self.assertEqual(art.unknown(["10", "11"]), ["10", "11"])
            self.assertTrue(art.learn(http, ["10", "11"]))
            again = steam_art.SteamArt(path)
            self.assertEqual(again.unknown(["10", "11"]), [])
            self.assertIn("cover", again.of("10"))
            self.assertEqual(again.of("11"), {})
            self.assertFalse(again.learn(http, ["10"]))     # nothing new: no second refresh


if __name__ == "__main__":
    unittest.main()
