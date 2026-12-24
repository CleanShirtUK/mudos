"""What impatient players, power cuts, bad networks and bad data did to a real
daemon (breakage test, 24 December 2026), each kept from coming back."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.compat import CompatibilityService
from mudosd.db import Database
from mudosd.homesaves import HomeSaves
from mudosd.jobs import JobQueue
from mudosd.library import Library
from mudosd.providers.romm import RommProvider
from mudosd.rpc import RpcError


class FilesInUse(unittest.TestCase):
    """A game is not started while its files go, nor removed while it runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = {"id": "epic:1", "provider": "epic", "title": "Hades", "installed": True, "extra": {}}
        ctx = SimpleNamespace(paths=SimpleNamespace(data=Path(tmp.name)), rpc=mock.Mock(),
                              launcher=SimpleNamespace(current=None),
                              db=SimpleNamespace(game=lambda _id: self.game))
        ctx.jobs = JobQueue(ctx)
        self.ctx, self.lib = ctx, Library(ctx, [SimpleNamespace(id="epic")])

    def test_no_play_while_being_removed(self):
        self.lib.rpc_uninstall("epic:1")
        with self.assertRaisesRegex(RpcError, "being uninstalled"):
            asyncio.run(self.lib.rpc_launch("epic:1"))

    def test_no_uninstall_while_running(self):
        self.ctx.launcher.current = {"gameId": "epic:1", "state": "running"}
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.rpc_uninstall("epic:1")
        self.assertEqual(self.ctx.jobs.jobs, [])

    def test_no_uninstall_of_the_port_playing_it(self):
        self.ctx.launcher.current = {"gameId": "romm:9", "via": "epic:1", "state": "running"}
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.rpc_uninstall("epic:1")


class DamagedFiles(unittest.TestCase):
    """A file cut short or overwritten never stops the console from starting."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_damaged_library_is_carried_over(self):
        path = self.dir / "library.db"
        db = Database(path)
        for n in range(400):
            db.set_setting(f"key{n}", "x" * 200)
        db.set_user("epic:1", favourite=True)
        db.sync_provider("epic", [{"key": "1", "title": "Hades"}])
        db.record_play("epic:1", 100, 700)
        db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        root = db.conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'settings'").fetchone()[0]
        db.conn.close()
        raw = bytearray(path.read_bytes())
        # A page of the settings table lost, not its first (the table's root).
        page = next(p for p in range(root + 3, len(raw) // 4096) if b"key200" in raw[p * 4096:(p + 1) * 4096]
                    and raw[p * 4096] == 13)
        raw[page * 4096:(page + 1) * 4096] = bytes(4096)
        path.write_bytes(raw)
        with self.assertLogs("mudosd.db", "WARNING"):
            db = Database(path)
        self.addCleanup(db.conn.close)
        self.assertEqual(db.setting("key0"), "x" * 200)
        self.assertEqual(db.setting("key399"), "x" * 200)
        self.assertEqual(db.game("epic:1")["playtime"], 600)
        self.assertTrue(db.game("epic:1")["user"]["favourite"])
        self.assertTrue((self.dir / "library.db.damaged").is_file())

    def test_library_that_cannot_be_read_comes_from_the_last_starts_copy(self):
        path = self.dir / "library.db"
        db = Database(path)
        db.set_setting("onboarding_done", True)
        db.conn.close()
        Database(path).conn.close()
        for left in (b"garbage" * 3000, b""):
            path.write_bytes(left)
            with self.assertLogs("mudosd.db", "WARNING"):
                db = Database(path)
            self.assertTrue(db.setting("onboarding_done"))
            db.conn.close()

    def test_library_that_is_not_a_database(self):
        path = self.dir / "library.db"
        path.write_bytes(b"garbage" * 3000)
        with self.assertLogs("mudosd.db", "WARNING"):
            db = Database(path)
        self.addCleanup(db.conn.close)
        self.assertEqual(db.games(), [])

    def test_compatibility_cache_is_made_again(self):
        (self.dir / "compat.db").write_bytes(b"garbage" * 3000)
        CompatibilityService(SimpleNamespace(paths=SimpleNamespace(data=self.dir))).close()

    def test_home_saves_settings_of_another_shape(self):
        paths = SimpleNamespace(config=self.dir, games=self.dir)
        (self.dir / "home-saves").mkdir()
        for text in ("null", "[]", '"x"', "", "{"):
            (self.dir / "home-saves/settings.json").write_text(text)
            self.assertEqual(HomeSaves(SimpleNamespace(paths=paths)).settings(), {})

    def test_romm_sign_in_of_another_shape(self):
        path = self.dir / "romm/auth.json"
        path.parent.mkdir()
        romm = RommProvider(SimpleNamespace(paths=SimpleNamespace(provider_config=lambda p: self.dir / p)))
        for text in ("null", "[]", "3"):
            path.write_text(text)
            self.assertIsNone(romm._auth())


if __name__ == "__main__":
    unittest.main()
