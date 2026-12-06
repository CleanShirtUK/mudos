import tempfile
import unittest
from pathlib import Path

from mudosd import metadata
from mudosd.db import Database
from mudosd.library import merged_art, merged_info, public_game


class Titles(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(metadata.clean_title("Legend of Zelda, The (USA) [!]"), "The Legend of Zelda")
        self.assertEqual(metadata.clean_title("Portal™ 2"), "Portal 2")
        self.assertEqual(metadata.clean_title("BLOK Demo"), "BLOK")

    def test_match_exact_and_close(self):
        rows = [{"id": 1, "name": "Super Mario 64 DS"}, {"id": 2, "name": "Super Mario 64"}]
        self.assertEqual(metadata.best_match("Super Mario 64 (USA)", rows)["id"], 2)
        self.assertEqual(metadata.best_match("The Witcher 3: Wild Hunt",
                                             [{"name": "Witcher 3 - Wild Hunt"}])["name"], "Witcher 3 - Wild Hunt")

    def test_edition_match(self):
        rows = [{"id": 1, "name": "Among the Sleep"}]
        self.assertEqual(metadata.best_match("Among the Sleep - Enhanced Edition", rows)["id"], 1)

    def test_no_loose_match(self):
        self.assertIsNone(metadata.best_match("Halo", [{"name": "Halo Infinite"}, {"name": "Hello Neighbor"}]))

    def test_igdb_data(self):
        row = {"id": 7, "summary": "s", "first_release_date": 946684800, "genres": [{"name": "Platform"}],
               "total_rating": 81.6, "cover": {"image_id": "abc"}, "artworks": [{"image_id": "w1"}],
               "involved_companies": [{"developer": True, "company": {"name": "Dev"}},
                                      {"publisher": True, "company": {"name": "Pub"}}]}
        d = metadata.igdb_data(row)
        self.assertEqual((d["year"], d["developer"], d["publisher"], d["rating"]), (2000, "Dev", "Pub", 82))
        self.assertIn("t_cover_big_2x/abc.jpg", d["art"]["cover"])
        self.assertIn("t_1080p/w1.jpg", d["art"]["hero"])
        self.assertEqual((d["series"], d["modes"]), ("", []))

    def test_series_and_modes(self):
        row = {"id": 8, "franchises": [{"name": "Mario"}], "collections": [{"name": "Super Mario"}],
               "game_modes": [{"name": "Single player"}, {"name": "Co-operative"}]}
        d = metadata.igdb_data(row)
        self.assertEqual((d["series"], d["modes"]), ("Mario", ["Single player", "Co-op"]))
        self.assertEqual(metadata.igdb_data({"id": 9, "franchise": {"name": "Zelda"}})["series"], "Zelda")


class Merge(unittest.TestCase):
    def game(self, **kw):
        g = {"id": "steam:1", "provider": "steam", "title": "T", "platform": "windows", "installed": False,
             "install_size": 0, "download_size": 0, "last_played": 0, "playtime": 0, "added_at": 0,
             "art": {"cover": "store-cover"}, "extra": {},
             "user": {"favourite": False, "hidden": False, "art": {}}, "meta": {}}
        g.update(kw)
        return g

    def test_art_layers(self):
        g = self.game(meta={"art": {"cover": "igdb-cover", "hero": "igdb-hero", "logo": "igdb-logo"},
                            "sgdbArt": {"cover": "sgdb-cover", "hero": "sgdb-hero"}},
                      user={"favourite": True, "hidden": False, "art": {"hero": "mine"}})
        self.assertEqual(merged_art(g), {"cover": "sgdb-cover", "hero": "mine", "logo": "igdb-logo"})
        g["meta"]["sgdbArt"] = {}
        self.assertEqual(merged_art(g)["cover"], "store-cover")
        self.assertEqual(public_game(g)["customArt"], ["hero"])
        self.assertTrue(public_game(g)["favourite"])

    def test_store_info_wins(self):
        g = self.game(extra={"description": "store says", "info": {"genres": ["RPG"]}},
                      meta={"summary": "igdb says", "genres": ["Action"], "year": 1999})
        info = merged_info(g)
        self.assertEqual((info["genres"], info["year"]), (["RPG"], 1999))
        self.assertEqual(info["description"], "igdb says")      # too short to be a description
        long = "A store's own description of this game, long enough to say something."
        g["extra"]["description"] = long
        self.assertEqual(merged_info(g)["description"], long)
        g["extra"]["description"] = g["title"]
        self.assertEqual(merged_info(g)["description"], "igdb says")


class Tables(unittest.TestCase):
    def test_user_and_metadata_survive_resync(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "l.db")
            db.sync_provider("steam", [{"key": "1", "title": "A"}])
            db.set_user("steam:1", favourite=True, art={"cover": "https://x"})
            db.set_metadata("steam:1", {"igdbId": 5, "genres": ["Puzzle"]})
            db.sync_provider("steam", [])                     # signed out: the game leaves
            db.sync_provider("steam", [{"key": "1", "title": "A"}])
            g = db.game("steam:1")
            self.assertTrue(g["user"]["favourite"])
            self.assertEqual(g["user"]["art"], {"cover": "https://x"})
            self.assertEqual(g["meta"]["genres"], ["Puzzle"])
            self.assertGreater(g["meta_fetched"], 0)


if __name__ == "__main__":
    unittest.main()
