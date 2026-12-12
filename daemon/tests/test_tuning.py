"""Tests for online compatibility tuning database and common runner toggles (F3)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec, Provider
from mudosd.rpc import RpcServer
from mudosd.runners import RunnerManager
from mudosd.tuning_db import TuningDatabase


class DummyProv(Provider):
    id = "steam"
    name = "Steam"


class TuningTests(unittest.TestCase):
    def _make_ctx(self, tmp: Path, profile: str = "handheld") -> Context:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket), profile=profile)
        ctx.runners = RunnerManager(ctx)
        ctx.tuning = TuningDatabase(ctx)
        ctx.library = Library(ctx, [DummyProv(ctx)])
        return ctx

    def test_toggles_translate_to_env_and_gamemode(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td), profile="bc250")
            ctx.db.sync_provider("steam", [{"key": "620", "title": "Portal 2", "platform": "windows",
                                            "installed": True, "extra": {"appId": "620"}}])
            ctx.runners.rpc_set_game("steam:620", toggles={
                "wayland": True, "hdr": True, "sync": "ntsync", "gamemode": True, "protonLog": True
            })
            game = ctx.db.game("steam:620")
            env = ctx.tuning.env_for(game)
            self.assertEqual(env["PROTON_ENABLE_WAYLAND"], "1")
            self.assertEqual(env["PROTON_ENABLE_HDR"], "1")
            self.assertEqual(env["PROTON_USE_NTSYNC"], "1")
            self.assertEqual(env["PROTON_LOG"], "1")

            spec = LaunchSpec(argv=["aurelia", "play", "620"])
            with patch("mudosd.tuning_db.shutil.which", return_value="/usr/bin/gamemoderun"):
                ctx.tuning.wrap_spec(game, spec)
            self.assertEqual(spec.argv[0], "/usr/bin/gamemoderun")

    def test_apply_recommended_with_sharedeck_and_protonfix(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td), profile="handheld")
            ctx.db.sync_provider("steam", [{"key": "1245620", "title": "Elden Ring", "platform": "windows",
                                            "installed": True, "extra": {"appId": "1245620"}}])
            with patch("mudosd.tuning_db._http_exists", return_value=True), \
                 patch("mudosd.tuning_db._http_json", return_value=[{"framerate_limit": 40, "tdp_limit": 12, "favourites_count": 50}]):
                info = asyncio.run(ctx.tuning.rpc_for_game("steam:1245620"))
                self.assertTrue(info["hasFix"])
                self.assertIn("40 FPS", info["recommended"]["label"])
                applied = asyncio.run(ctx.tuning.rpc_apply_recommended("steam:1245620"))
                self.assertEqual(applied["toggles"]["sync"], "ntsync")
                self.assertTrue(applied["toggles"]["gamemode"])


if __name__ == "__main__":
    unittest.main()
