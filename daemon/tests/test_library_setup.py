"""First setup: nothing costly during onboarding, then one quiet build."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from mudosd.context import Context
from mudosd.db import Database
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers.base import Provider
from mudosd.system import library_built


class Store(Provider):
    id = "romm"
    name = "RomM"

    def __init__(self, ctx, n=50):
        super().__init__(ctx)
        self.n, self.reads = n, 0

    async def catalogue(self):
        self.reads += 1
        return [{"key": str(i), "title": f"Game {i}"} for i in range(self.n)]


class FakeMetadata:
    def __init__(self):
        self.scheduled = 0
        self.progress = {"done": 0, "total": 0}

    def schedule(self):
        self.scheduled += 1

    def busy(self):
        return False


class FakeRpc:
    def __init__(self):
        self.notes = []

    def notify(self, method, params=None):
        self.notes.append((method, params))


class LibrarySetup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        paths = Paths(home=Path(self.tmp.name) / "home", runtime=Path(self.tmp.name) / "run")
        paths.ensure()
        self.rpc = FakeRpc()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=self.rpc)
        self.ctx.metadata = FakeMetadata()
        self.store = Store(self.ctx)
        self.ctx.library = Library(self.ctx, [self.store])

    def tearDown(self):
        self.tmp.cleanup()

    def methods(self):
        return [m for m, _ in self.rpc.notes]

    def test_held_reads_nothing_until_build(self):
        lib = self.ctx.library

        async def go():
            lib.hold()
            lib.refresh()
            lib.refresh("romm")
            await asyncio.sleep(0.05)
            self.assertEqual(self.store.reads, 0)
            self.assertEqual(self.ctx.metadata.scheduled, 0)
            self.assertIn("provider.changed", self.methods())     # sign-ins still show
            states = [p["settled"] for m, p in self.rpc.notes if m == "provider.changed"]
            self.assertTrue(all(states))      # the boot screen has nothing to wait for
            await lib.build()
        asyncio.run(go())
        self.assertEqual(self.store.reads, 1)
        self.assertEqual(len(self.ctx.db.games()), 50)
        self.assertNotIn("library.changed", self.methods())       # one reset instead
        self.assertEqual(self.methods().count("library.reset"), 1)
        self.assertEqual(self.ctx.metadata.scheduled, 1)
        self.assertTrue(library_built(self.ctx.db))
        last = [p for m, p in self.rpc.notes if m == "library.setup"][-1]
        self.assertEqual((last["state"], last["games"], last["stores"]["romm"]["games"]), ("done", 50, 50))
        self.assertFalse(lib.held or lib.quiet)

    def test_after_build_changes_notify_again(self):
        lib = self.ctx.library

        async def go():
            lib.hold()
            await lib.build()
            self.rpc.notes.clear()
            self.store.n = 51
            lib.refresh("romm")
            await asyncio.sleep(0.05)
            while lib._refreshing:
                await asyncio.sleep(0.01)
        asyncio.run(go())
        self.assertIn("library.changed", self.methods())

    def test_continue_in_background_after_stores(self):
        lib = self.ctx.library
        self.ctx.metadata.busy = lambda: not getattr(self, "released", False)

        async def go():
            lib.hold()
            task = asyncio.ensure_future(lib.build())
            for _ in range(300):
                if lib.setup.get("stage") == "artwork":
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(lib.setup["stage"], "artwork")
            lib.rpc_setup_continue()
            self.assertFalse(lib.quiet)
            self.assertEqual(self.methods().count("library.reset"), 1)
            self.released = True
            await task
        asyncio.run(go())
        self.assertEqual(self.methods().count("library.reset"), 2)
        self.assertTrue(library_built(self.ctx.db))

    def test_finishing_onboarding_starts_the_build(self):
        from mudosd.system import System
        lib = self.ctx.library
        started = []
        lib.start_build = lambda: started.append(True)
        System.rpc_finish_onboarding(type("S", (), {"ctx": self.ctx})())
        self.assertEqual(started, [True])
        self.assertFalse(library_built(self.ctx.db))     # until build() ends
        self.assertTrue(self.ctx.db.setting("onboarding_done", False))
        started.clear()
        self.ctx.db.set_setting("library_built", True)
        System.rpc_finish_onboarding(type("S", (), {"ctx": self.ctx})())   # setup opened again later
        self.assertEqual(started, [])

    def test_existing_consoles_count_as_built(self):
        self.assertFalse(library_built(self.ctx.db))
        self.ctx.db.set_setting("onboarding_done", True)
        self.assertTrue(library_built(self.ctx.db))
        self.ctx.db.set_setting("library_built", False)
        self.assertFalse(library_built(self.ctx.db))


if __name__ == "__main__":
    unittest.main()
