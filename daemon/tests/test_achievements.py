import asyncio
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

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

    def test_retro_handles_list_payloads(self):
        from unittest import mock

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
