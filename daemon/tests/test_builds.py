"""A game with a Linux and a Windows build: the player picks, now and later."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.library import Library
from mudosd.providers.base import ProviderError
from mudosd.providers.gog import GogProvider
from mudosd.rpc import RpcError


class Builds(unittest.TestCase):
    def setUp(self):
        self.game = {"id": "gog:1", "provider": "gog", "key": "1", "title": "Game", "extra": {},
                     "installed": 0, "platform": "", "storage_id": ""}
        self.kept, self.works = {}, []
        db = SimpleNamespace(game=lambda i: dict(self.game), set_setting=self.kept.__setitem__,
                             setting=lambda k, d=None: self.kept.get(k, d))

        def submit(game_id, title, kind, work):
            self.works.append(work)
            return SimpleNamespace(total=1, public=dict, storage_id="", update=mock.Mock())
        self.store = SimpleNamespace(id="gog", builds=mock.AsyncMock(return_value=["linux", "windows"]),
                                     uninstall=mock.AsyncMock(side_effect=lambda g: self.game.update(installed=0)))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(SimpleNamespace(paths=SimpleNamespace(data=Path(tmp.name)), db=db, jobs=SimpleNamespace(submit=submit), rpc=mock.Mock(),
                                           launcher=SimpleNamespace(current=None)), [self.store])
        self.lib.install_now = mock.AsyncMock()

    def install(self, **how):
        self.lib.queue_install("gog:1", **how)
        asyncio.run(self.works[-1](mock.Mock()))
        return self.lib.install_now.await_args.args[2]

    def test_asked_when_there_are_two(self):
        ask = lambda: asyncio.run(self.lib.rpc_builds("gog:1"))  # noqa: E731
        self.assertEqual(ask(), {"builds": ["linux", "windows"], "current": "", "chosen": ""})
        self.game.update(installed=1, platform="windows")
        self.assertEqual(ask()["current"], "windows")
        self.store.builds.assert_awaited_once()          # remembered
        self.lib._builds.clear()
        self.store.builds.return_value = ["windows"]
        self.assertEqual(ask()["builds"], [])

    def test_an_answer_that_failed_is_asked_for_again(self):
        self.store.builds.side_effect = ProviderError("away")
        self.assertEqual(asyncio.run(self.lib.rpc_builds("gog:1"))["builds"], [])
        self.store.builds.side_effect = None
        self.assertEqual(len(asyncio.run(self.lib.rpc_builds("gog:1"))["builds"]), 2)

    def test_the_other_build_replaces_it_on_its_drive(self):
        self.game.update(installed=1, platform="linux", storage_id="uuid:SD")
        self.assertEqual(self.install(platform="windows"), "uuid:SD")
        self.store.uninstall.assert_awaited_once()
        self.assertEqual(self.kept["install_platform"], {"gog:1": "windows"})

    def test_the_same_build_stays(self):
        self.game.update(installed=1, platform="windows")
        self.install(platform="windows")
        self.install()
        self.game["platform"] = ""                       # not known, nothing picked now
        self.install()
        self.store.uninstall.assert_not_awaited()

    def test_not_while_it_runs(self):
        self.game.update(installed=1, platform="linux")
        self.lib.ctx.launcher.current = {"gameId": "gog:1", "state": "running"}
        with self.assertRaises(RpcError):
            self.lib.queue_install("gog:1", platform="windows")

    def test_gog_lists_what_it_has(self):
        gog = GogProvider.__new__(GogProvider)
        self.assertEqual(asyncio.run(gog.builds({"extra": {"builds": ["linux", "windows"]}})), ["linux", "windows"])
        self.assertEqual(asyncio.run(gog.builds({"extra": {}})), [])


if __name__ == "__main__":
    unittest.main()
