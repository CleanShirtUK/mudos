"""Artwork with no keys: Steam's public store fills covers a store left out."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import library  # noqa: E402
from mudosd.metadata import RETRY_MISS, FreeArt, steam_cdn_art  # noqa: E402


def game(gid, provider="gog", art=None, title="Braid"):
    return {"id": gid, "provider": provider, "title": title, "art": art or {}, "extra": {}, "meta": {}}


class FakeHttp:
    def __init__(self, items):
        self.items, self.urls = items, []

    def call(self, url, headers):
        self.urls.append(url)
        return {"items": self.items}


class FreeArtTest(unittest.TestCase):
    def setUp(self):
        library.FREE_ART.clear()
        self.free = FreeArt(Path(tempfile.mkdtemp()) / "store-art.json")

    def test_only_games_without_a_cover_from_pc_stores(self):
        games = [game("gog:1"), game("gog:2", art={"cover": "x"}), game("emulation:3", provider="emulation")]
        self.assertEqual([g["id"] for g in self.free.wanted(games)], ["gog:1"])

    def test_a_miss_waits_before_trying_again(self):
        self.free.known["gog:1"] = {"art": {}, "t": time.time()}
        self.assertEqual(self.free.wanted([game("gog:1")]), [])
        self.free.known["gog:1"]["t"] = time.time() - RETRY_MISS - 1
        self.assertEqual(len(self.free.wanted([game("gog:1")])), 1)

    def test_steam_search_match_gives_cdn_art(self):
        http = FakeHttp([{"id": 99, "name": "Something Else"}, {"id": 26800, "name": "Braid"}])
        self.assertEqual(FreeArt.find(game("gog:1"), http), steam_cdn_art(26800))
        self.assertEqual(FreeArt.find(game("gog:2", title="Nothing Like It"), FakeHttp([{"id": 1, "name": "Zzz"}])), {})

    def test_store_art_wins_over_free_art(self):
        self.free.remember("gog:1", steam_cdn_art(26800))
        merged = library.merged_art(game("gog:1", art={"cover": "store-cover"}))
        self.assertEqual(merged["cover"], "store-cover")            # the store's own first
        self.assertEqual(merged["hero"], steam_cdn_art(26800)["hero"])  # gaps filled

    def test_kept_across_restarts(self):
        self.free.remember("gog:1", {"cover": "c"})
        self.free.save()
        library.FREE_ART.clear()
        FreeArt(self.free.path)
        self.assertEqual(library.FREE_ART["gog:1"], {"cover": "c"})


if __name__ == "__main__":
    unittest.main()
