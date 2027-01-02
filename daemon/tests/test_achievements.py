import asyncio
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.achievements import Achievements, _when, ra_hash


class HashTest(unittest.TestCase):
    """RetroAchievements finds a game by its ROM, hashed as rcheevos does."""

    def write(self, data: bytes) -> Path:
        tmp = tempfile.NamedTemporaryFile(delete=False)
        tmp.write(data)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_nes_header_is_skipped(self):
        body = bytes(range(256)) * 64
        self.assertEqual(ra_hash("nes", self.write(b"NES\x1a" + bytes(12) + body)), hashlib.md5(body).hexdigest())

    def test_snes_copier_header_is_skipped(self):
        body = bytes(1024 * 4)
        self.assertEqual(ra_hash("snes", self.write(bytes(512) + body)), hashlib.md5(body).hexdigest())

    def test_n64_byte_orders_hash_alike(self):
        z64 = b"\x80\x37\x12\x40" + bytes(range(252))
        v64 = bytearray(z64)
        v64[0::2], v64[1::2] = z64[1::2], z64[0::2]
        n64 = bytearray(len(z64))
        for i in range(4):
            n64[i::4] = z64[3 - i::4]
        want = hashlib.md5(z64).hexdigest()
        self.assertEqual(ra_hash("n64", self.write(z64)), want)
        self.assertEqual(ra_hash("n64", self.write(bytes(v64))), want)
        self.assertEqual(ra_hash("n64", self.write(bytes(n64))), want)

    def test_zipped_rom(self):
        import zipfile
        body = bytes(range(256)) * 16
        path = self.write(b"")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("readme.txt", "x" * 9000)
            z.writestr("Game (USA).gb", body)
        self.assertEqual(ra_hash("gb", path), hashlib.md5(body).hexdigest())

    def test_disc_systems_are_not_hashed(self):
        self.assertEqual(ra_hash("psx", self.write(b"x")), "")


class WhenTest(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(_when(1700000000), 1700000000.0)
        self.assertEqual(_when("1700000000"), 1700000000.0)
        self.assertEqual(_when("2023-11-14T22:13:20Z"), 1700000000.0)
        self.assertEqual(_when("2023-11-14 22:13:20+00:00"), 1700000000.0)
        self.assertEqual(_when(None), 0.0)


class SteamTest(unittest.TestCase):
    def _library(self, provider, key, answer=None, kept=None):
        game = {"provider": provider, "key": key, "id": f"{provider}:{key}", "installed": False, "extra": {}}
        db = mock.Mock()
        db.game.return_value = game
        db.achievements.return_value = kept
        steam = SimpleNamespace(_json=mock.AsyncMock(return_value=answer))
        ctx = SimpleNamespace(db=db, library=SimpleNamespace(providers={"steam": steam}))
        return Achievements(ctx), game["id"], steam

    def test_unplayed_steam_game_retries_an_empty_cache_and_keeps_locked_rows(self):
        rows = {"total": 1, "unlocked": 0, "achievements": [{"achievement_key": "A", "name": "First", "unlocked": False}]}
        ach, gid, steam = self._library("steam", "381210", rows, {"total": 0, "items": [], "fetched": 1})
        result = asyncio.run(ach.rpc_for_game(gid))
        steam._json.assert_awaited_once_with("achievements", "381210", timeout=60)
        self.assertEqual((result["total"], result["unlocked"]), (1, 0))

    def test_empty_and_failed_steam_responses_and_xbox_show_public_definitions(self):
        public = {"response": {"achievements": [
            {"internal_name": "A", "localized_name": "First", "localized_desc": "Try it",
             "icon": "a.jpg", "icon_gray": "b.jpg", "player_percent_unlocked": "25.5"},
            {"internal_name": "old", "archived": True}]}}
        for provider, key, answer in (("steam", "381210", {"achievements": []}), ("steam", "381210", None),
                                      ("xodus", "9NMS4SFNBGBH", None)):
            ach, gid, steam = self._library(provider, key, answer)
            if answer is None:
                steam._json.side_effect = OSError("offline")
            with mock.patch("mudosd.achievements._http", return_value=public) as http:
                result = asyncio.run(ach.rpc_for_game(gid))
            self.assertIn("appid=381210", http.call_args.args[0])
            self.assertEqual((result["total"], result["unlocked"]), (1, 0))
            self.assertIn("list only", result["sourceName"])
            self.assertEqual(result["items"][0]["rarity"], 25.5)
            if provider == "xodus":
                steam._json.assert_not_awaited()

    def test_failed_refresh_preserves_unlocks_and_empty_replies_are_retryable(self):
        kept = {"total": 1, "unlocked": 1, "items": [{"unlocked": True}]}
        ach, gid, _ = self._library("steam", "381210", {"error": "busy"}, kept)
        self.assertEqual(asyncio.run(ach.rpc_for_game(gid, refresh=True))["unlocked"], 1)
        ach.ctx.db.set_achievements.assert_not_called()
        ach.ctx.db.achievements.return_value = None
        with mock.patch("mudosd.achievements._http", return_value={"response": {}}):
            self.assertTrue(asyncio.run(ach.rpc_for_game(gid))["error"])
        ach.ctx.db.set_achievements.assert_not_called()

    def test_rows_become_items(self):
        rows = {"achievements": [
            {"achievement_key": "A", "name": "First", "description": "d", "unlocked": True, "unlock_time": 5,
             "image_url_unlocked": "u", "image_url_locked": "l", "rarity": 50.0, "visible": True},
            {"achievement_key": "B", "name": "Secret", "unlocked": False, "visible": False}]}

        class Steam:
            async def _json(self, *args, **kw):
                return rows
        ctx = SimpleNamespace(library=SimpleNamespace(providers={"steam": Steam()}))
        items = asyncio.run(Achievements(ctx)._steam({"key": "1"}))
        self.assertEqual([(i["id"], i["unlocked"], i["hidden"]) for i in items], [("A", True, False), ("B", False, True)])
        self.assertEqual(items[0]["unlockedAt"], 5.0)
        self.assertEqual(items[1]["rarity"], -1)

    def test_provider_without_json_or_raising_attribute_error_falls_back_to_catalogue(self):
        public = {"response": {"achievements": [
            {"internal_name": "DBD_1", "localized_name": "First Hook", "localized_desc": "Desc",
             "icon": "a.jpg", "icon_gray": "b.jpg", "player_percent_unlocked": "12.5"}]}}

        for steam_obj in (
            SimpleNamespace(),  # DesktopSteamProvider without _json or achievements
            SimpleNamespace(_json=mock.AsyncMock(side_effect=AttributeError("missing _json"))),
            SimpleNamespace(achievements=mock.AsyncMock(return_value=[])),
        ):
            game = {"provider": "steam", "key": "381210", "id": "steam:381210", "installed": True, "extra": {"appId": "381210"}}
            db = mock.Mock()
            db.game.return_value = game
            db.achievements.return_value = None
            ctx = SimpleNamespace(db=db, library=SimpleNamespace(providers={"steam": steam_obj}))
            ach = Achievements(ctx)
            with mock.patch("mudosd.achievements._http", return_value=public) as http:
                res = asyncio.run(ach.rpc_for_game("steam:381210"))
            self.assertIn("appid=381210", http.call_args.args[0])
            self.assertEqual((res["total"], res["unlocked"]), (1, 0))
            self.assertEqual(res["items"][0]["id"], "DBD_1")

    def test_achievements_method_preferred_over_json(self):
        steam = SimpleNamespace(
            achievements=mock.AsyncMock(return_value=[
                {"achievement_key": "K1", "name": "Done", "unlocked": True, "unlock_time": 42}
            ]),
            _json=mock.AsyncMock(side_effect=AssertionError("should not call _json")),
        )
        ctx = SimpleNamespace(library=SimpleNamespace(providers={"steam": steam}))
        items = asyncio.run(Achievements(ctx)._steam({"provider": "steam", "key": "381210", "extra": {"appId": "381210"}}))
        steam.achievements.assert_awaited_once_with("381210")
        steam._json.assert_not_awaited()
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["unlocked"])
        self.assertEqual(items[0]["unlockedAt"], 42.0)

    def test_retro_handles_list_payloads(self):
        ctx = SimpleNamespace(library=SimpleNamespace(providers={}))
        ach = Achievements(ctx)
        ach._ra_account = lambda: {"username": "u", "apiKey": "k"}
        ach._ra_game_id = mock.AsyncMock(return_value=123)
        with mock.patch("mudosd.achievements._http", return_value=[]):
            self.assertEqual(asyncio.run(ach._retro({"key": "1", "title": "T", "extra": {}})), [])
        with mock.patch("mudosd.achievements._http", return_value={"NumDistinctPlayers": 0, "Achievements": []}):
            self.assertEqual(asyncio.run(ach._retro({"key": "1", "title": "T", "extra": {}})), [])


if __name__ == "__main__":
    unittest.main()
