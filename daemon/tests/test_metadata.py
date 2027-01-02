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

    def test_mismatched_numbers_do_not_fuzzy_match(self):
        self.assertIsNone(metadata.best_match("Assassin's Creed 07", [{"name": "Assassin's Creed 2"}]))
        self.assertIsNone(metadata.best_match("Assassin's Creed 15", [{"name": "Assassin's Creed 2"}]))
        self.assertEqual(metadata.best_match("Assassin's Creed 2", [{"name": "Assassin's Creed 2"}])["name"],
                         "Assassin's Creed 2")

    def test_collided_and_renamed_metadata_are_stale(self):
        games = [
            {"id": "ubisoft:273", "title": "Assassin's Creed IV Black Flag", "extra": {},
             "meta": {"sgdbId": 1451, "sgdbArt": {"cover": "old"}}},
            {"id": "ubisoft:1875", "title": "Assassin's Creed Syndicate", "extra": {},
             "meta": {"sgdbId": 1451, "sgdbArt": {"cover": "old"}}},
            {"id": "ubisoft:5059", "title": "Assassin's Creed Odyssey", "extra": {},
             "meta": {"sgdbId": 26179, "sgdbArt": {"cover": "ok"}}},
            {"id": "ubisoft:46", "title": "Far Cry 3", "extra": {},
             "meta": {"sgdbId": 999, "lookupTitle": "Far Cry 03", "sgdbArt": {"cover": "old"}}},
        ]
        collided = metadata._collided_sgdb_ids(games)
        self.assertEqual(collided, {1451})
        self.assertTrue(metadata._stale_lookup(games[0], collided))
        self.assertTrue(metadata._stale_lookup(games[1], collided))
        self.assertFalse(metadata._stale_lookup(games[2], collided))
        self.assertTrue(metadata._stale_lookup(games[3], collided))

    def test_a_game_looked_up_before_icons_gets_only_its_icon(self):
        needs = metadata.Metadata._needs_icon
        self.assertTrue(needs({"meta": {"sgdbId": 5, "sgdbArt": {"cover": "c"}}}))
        self.assertFalse(needs({"meta": {"sgdbId": 5, "sgdbArt": {"cover": "c"}, "iconAsked": True}}))
        self.assertFalse(needs({"meta": {"sgdbId": None, "sgdbArt": {}}}))    # not on SteamGridDB: nothing to ask
        self.assertFalse(needs({"meta": {}}))
        asked = []

        class Sgdb:
            def assets(self, sid, kind):
                asked.append((sid, kind))
                return [{"url": "i"}]

        with tempfile.TemporaryDirectory() as tmp:
            ctx = type("C", (), {})()
            ctx.db = Database(Path(tmp) / "l.db")
            ctx.paths = type("P", (), {"config": Path(tmp), "data": Path(tmp)})()
            meta = metadata.Metadata(ctx)
            game = {"id": "romm:1", "title": "G", "provider": "romm", "extra": {}, "meta_fetched": 1,
                    "meta": {"sgdbId": 5, "sgdbArt": {"cover": "c"}}}
            self.assertEqual(meta._sgdb_batch([game], Sgdb()), {"romm:1": (5, {"cover": "c", "icon": "i"})})
        self.assertEqual(asked, [(5, "icon")])

    def test_a_source_turned_off_keeps_its_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = type("C", (), {})()
            ctx.db = Database(Path(tmp) / "l.db")
            ctx.paths = type("P", (), {"config": Path(tmp), "data": Path(tmp)})()
            meta = metadata.Metadata(ctx)
            meta._push = meta.schedule = lambda *a: None
            meta.keys.save({"sgdbKey": "k", "igdbClientId": "i", "igdbClientSecret": "s"})
            self.assertTrue(all(meta._clients()))
            st = meta.rpc_set_source("sgdb", False)
            self.assertEqual((st["sgdb"], st["sgdbOn"], st["igdbOn"]), (True, False, True))
            igdb, sgdb = meta._clients()
            self.assertTrue(igdb)
            self.assertIsNone(sgdb)
            self.assertTrue(meta.rpc_set_source("sgdb", True)["sgdbOn"])
            with self.assertRaises(metadata.RpcError):
                meta.rpc_set_source("other", True)

    def test_stale_lookup_batch_refreshes_sgdb_and_records_lookup_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "l.db")
            db.sync_provider("ubisoft", [
                {"key": "273", "title": "Assassin's Creed IV Black Flag"},
                {"key": "1875", "title": "Assassin's Creed Syndicate"},
            ])
            db.set_metadata("ubisoft:273", {"sgdbId": 1451, "sgdbArt": {"cover": "ac2"}})
            db.set_metadata("ubisoft:1875", {"sgdbId": 1451, "sgdbArt": {"cover": "ac2"}})

            class FakeCtx:
                pass

            ctx = FakeCtx()
            ctx.db = db
            ctx.paths = type("P", (), {"config": Path(tmp), "data": Path(tmp)})()
            meta = metadata.Metadata(ctx)
            meta.keys.save({"sgdbKey": "k"})
            pending = meta._pending()
            self.assertEqual({g["id"] for g in pending}, {"ubisoft:273", "ubisoft:1875"})

            class FakeSgdb:
                def game_id(self, title, steam_app="", known=0):
                    return 4001 if "Black Flag" in title else 4002

                def assets(self, sid, kind):
                    return [{"url": f"https://img/{sid}/{kind}.jpg"}] if kind == "cover" else []

            results = meta._lookup_batch(pending, None, FakeSgdb(), {})
            self.assertEqual(results["ubisoft:273"]["sgdbId"], 4001)
            self.assertEqual(results["ubisoft:273"]["lookupTitle"], "Assassin's Creed IV Black Flag")
            self.assertEqual(results["ubisoft:1875"]["sgdbId"], 4002)
            self.assertEqual(results["ubisoft:1875"]["lookupTitle"], "Assassin's Creed Syndicate")
            for gid, data in results.items():
                db.set_metadata(gid, data)
            # Next pass sees clean lookupTitle and no longer queues them.
            self.assertEqual(meta._pending(), [])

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

    def test_facts_stored_with_a_dot_are_shown_with_a_comma(self):
        g = public_game(self.game(extra={"source": "RomM \u00b7 Arcade", "subheading": "Harbour \u00b7 Native PC Port"}))
        self.assertEqual((g["source"], g["subheading"]), ("RomM, Arcade", "Harbour, Native PC Port"))

    def test_rom_file_hint_unique_normal_roms(self):
        for title, fs_name in (
            ("Super Mario Bros.", "Super Mario Bros. (World).zip"),
            ("Dr. Mario", "Dr. Mario (World) (Rev 1).zip"),
            ("Pokémon Blue", "Pokemon - Blue Version (USA).zip"),
        ):
            g = public_game(self.game(id="romm:1", provider="romm", platform="nes", title=title,
                                      extra={"fs_name": fs_name}), duplicate_title=False)
            self.assertEqual((g["fileHint"], g["subheading"]), ("", ""), title)

    def test_rom_file_hint_mismatched_hack(self):
        g = public_game(self.game(id="romm:3034", provider="romm", platform="nes",
                                  title="Super Mario Bros.",
                                  extra={"fs_name": "Extra Mario Bros.zip"}), duplicate_title=False)
        self.assertEqual((g["fileHint"], g["subheading"]), ("Extra Mario Bros.zip", "Extra Mario Bros"))
        g2 = public_game(self.game(id="romm:3016", provider="romm", platform="nes",
                                   title="Super Mario Bros. 3",
                                   extra={"fs_name": "Chaos Control.zip"}), duplicate_title=False)
        self.assertEqual((g2["fileHint"], g2["subheading"]), ("Chaos Control.zip", "Chaos Control"))

    def test_rom_file_hint_nkit_and_emulation_fallback(self):
        g = public_game(self.game(id="emulation:1", provider="emulation", platform="wii",
                                  title="Different Game",
                                  install_path="/games/wii/Cool Hack (USA).nkit.iso",
                                  extra={}), duplicate_title=False)
        self.assertEqual((g["fileHint"], g["subheading"]), ("Cool Hack (USA).nkit.iso", "Cool Hack (USA)"))

    def test_rom_file_hint_preserves_explicit_subheading(self):
        g = public_game(self.game(id="romm:3034", provider="romm", platform="nes",
                                  title="Super Mario Bros.",
                                  extra={"fs_name": "Extra Mario Bros.zip", "subheading": "Custom Label"}),
                        duplicate_title=False)
        self.assertEqual((g["fileHint"], g["subheading"]), ("Extra Mario Bros.zip", "Custom Label"))

    def test_rom_file_hint_non_rom_provider_ignored(self):
        g = public_game(self.game(id="steam:1", provider="steam", platform="windows",
                                  title="Super Mario Bros.",
                                  extra={"fs_name": "Extra Mario Bros.zip"}), duplicate_title=True)
        self.assertEqual((g["fileHint"], g["subheading"]), ("", ""))

    def test_rom_file_hint_duplicate_titles_via_library(self):
        from types import SimpleNamespace

        from mudosd.library import DUPLICATE_ROMS, Library
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "l.db")
            db.sync_provider("romm", [
                {"key": "1618", "title": "Super Mario Bros.", "platform": "nes",
                 "extra": {"fs_name": "Super Mario Bros. (World).zip"}},
                {"key": "186", "title": "Super Mario Bros.", "platform": "nes",
                 "extra": {"fs_name": "Super Mario Bros (E).nes"}},
                {"key": "459", "title": "Dr. Mario", "platform": "gb",
                 "extra": {"fs_name": "Dr. Mario (World) (Rev 1).zip"}},
            ])
            lib = Library(SimpleNamespace(db=db, paths=SimpleNamespace(data=Path(tmp))), [])
            saved = set(DUPLICATE_ROMS)
            try:
                changed = lib.update_duplicate_roms()
                self.assertEqual(changed, {"romm:1618", "romm:186"})
                by_id = {g["id"]: g for g in lib.rpc_list()}
                self.assertEqual(by_id["romm:1618"]["fileHint"], "Super Mario Bros. (World).zip")
                self.assertEqual(by_id["romm:1618"]["subheading"], "Super Mario Bros. (World)")
                self.assertEqual(by_id["romm:186"]["fileHint"], "Super Mario Bros (E).nes")
                self.assertEqual(by_id["romm:186"]["subheading"], "Super Mario Bros (E)")
                self.assertEqual(by_id["romm:459"]["fileHint"], "")
                self.assertEqual(by_id["romm:459"]["subheading"], "")
                # Removing one duplicate clears the flag on the remaining entry.
                db.sync_provider("romm", [
                    {"key": "1618", "title": "Super Mario Bros.", "platform": "nes",
                     "extra": {"fs_name": "Super Mario Bros. (World).zip"}},
                    {"key": "459", "title": "Dr. Mario", "platform": "gb",
                     "extra": {"fs_name": "Dr. Mario (World) (Rev 1).zip"}},
                ])
                changed2 = lib.update_duplicate_roms()
                self.assertEqual(changed2, {"romm:1618"})
                self.assertEqual(public_game(db.game("romm:1618"))["fileHint"], "")
            finally:
                DUPLICATE_ROMS.clear()
                DUPLICATE_ROMS.update(saved)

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

    def test_clean_title_strips_dump_tags(self):
        from mudosd.metadata import IGDB_PLATFORMS, clean_title
        cases = {
            "Super Mario 3D Land (USA) (En,Fr,Es) Decrypted": "Super Mario 3D Land",
            "Game (Europe) Encrypted": "Game",
            "Game (USA) Trimmed": "Game",
            "Game (USA) NKit": "Game",
            "Game (USA) Rev 1": "Game",
            "Game (USA) v1.2.3": "Game",
            "Super Mario 3D World": "Super Mario 3D World",
            "Half-Life 2": "Half-Life 2",
            "Need for Speed Carbon PC": "Need for Speed Carbon",
            "Game Win64 Repack": "Game",
            "Game Portable": "Game",
            "Sonic CD": "Sonic CD",
            "PC Building Simulator": "PC Building Simulator",
        }
        for raw, expected in cases.items():
            self.assertEqual(clean_title(raw), expected, raw)
        systems_dir = Path(__file__).resolve().parents[2] / "recipes" / "systems"
        for path in sorted(systems_dir.glob("*.toml")):
            self.assertIn(path.stem, IGDB_PLATFORMS, f"missing IGDB_PLATFORMS entry for {path.stem}")

    def test_stale_lookup_retries_cleaned_unmatched_title(self):
        from mudosd.metadata import _stale_lookup
        dirty_unmatched = {
            "id": "romm:3584",
            "title": "Super Mario 3D Land",
            "extra": {},
            "meta": {"lookupTitle": "Super Mario 3D Land (USA) (En,Fr,Es) Decrypted"},
        }
        self.assertTrue(_stale_lookup(dirty_unmatched, set()))
        already_matched = {
            **dirty_unmatched,
            "meta": {"igdbId": 1074, "lookupTitle": "Super Mario 3D Land (USA) (En,Fr,Es) Decrypted"},
        }
        self.assertFalse(_stale_lookup(already_matched, set()))
        already_clean = {
            **dirty_unmatched,
            "meta": {"lookupTitle": "Super Mario 3D Land"},
        }
        self.assertFalse(_stale_lookup(already_clean, set()))


if __name__ == "__main__":
    unittest.main()
