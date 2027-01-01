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

    def test_a_kept_answer_with_dots_is_read_with_commas(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            ctx.tuning._cache = {"steam:1": {"fetched": 1, "data": {"summary": "Proton-XO \u00b7 GameMode"}}}
            ctx.tuning._save_cache()
            self.assertEqual(TuningDatabase(ctx)._cache["steam:1"]["data"]["summary"], "Proton-XO, GameMode")

    def test_toggles_translate_to_env_and_gamemode(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td), profile="bc250")
            ctx.db.sync_provider("steam", [{"key": "620", "title": "Portal 2", "platform": "windows",
                                            "installed": True, "extra": {"appId": "620"}}])
            ctx.runners.rpc_set_game("steam:620", toggles={
                "wayland": True, "hdr": True, "sync": "ntsync", "gamemode": True, "protonLog": True
            })
            game = ctx.db.game("steam:620")
            with self.console(Path(td), ntsync=True):
                with patch("mudosd.tuning_db.display_supports_hdr", return_value=False):
                    self.assertNotIn("PROTON_ENABLE_HDR", ctx.tuning.env_for(game))
                with patch("mudosd.tuning_db.display_supports_hdr", return_value=True):
                    env = ctx.tuning.env_for(game)
            self.assertEqual(env["PROTON_ENABLE_WAYLAND"], "1")
            self.assertEqual(env["PROTON_ENABLE_HDR"], "1")
            self.assertEqual(env["PROTON_NO_NTSYNC"], "0")
            self.assertEqual(env["PROTON_LOG"], "1")

            spec = LaunchSpec(argv=["aurelia", "play", "620"])
            with patch("mudosd.tuning_db.shutil.which", return_value="/usr/bin/gamemoderun"):
                ctx.tuning.wrap_spec(game, spec)
            self.assertEqual(spec.argv[0], "/usr/bin/gamemoderun")

    def test_gamemode_is_off_on_a_handheld_until_it_is_turned_on(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td), profile="handheld")
            ctx.db.sync_provider("steam", [{"key": "1", "title": "A", "platform": "windows", "installed": True}])
            def started():
                spec = LaunchSpec(argv=["run"])
                with patch("mudosd.tuning_db.shutil.which", return_value="/usr/bin/gamemoderun"):
                    ctx.tuning.wrap_spec(ctx.db.game("steam:1"), spec)
                return spec.argv
            self.assertEqual(started(), ["run"])
            self.assertFalse(ctx.runners.game_options("steam:1")["toggleDefaults"]["gamemode"])
            with self.console(Path(td), ntsync=False):      # nothing left to recommend
                self.assertEqual(ctx.tuning._recommended_preset(ctx.db.game("steam:1"), None)["label"], "")
            ctx.runners.rpc_set_game("steam:1", toggles={"gamemode": True})
            self.assertEqual(started(), ["/usr/bin/gamemoderun", "run"])

    def test_gamemode_is_on_unless_turned_off_and_never_stops_a_start(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td), profile="bc250")
            for provider in ("steam", "romm"):
                ctx.db.sync_provider(provider, [{"key": "1", "title": "A", "platform": "windows", "installed": True}])
            def started(game_id, which="/usr/bin/gamemoderun"):
                spec = LaunchSpec(argv=["run", "a"])
                with patch("mudosd.tuning_db.shutil.which", return_value=which):
                    ctx.tuning.wrap_spec(ctx.db.game(game_id), spec)
                return spec.argv
            self.assertEqual(started("steam:1"), ["/usr/bin/gamemoderun", "run", "a"])
            self.assertEqual(started("steam:1", None), ["run", "a"])       # not installed
            self.assertEqual(started("romm:1"), ["run", "a"])              # no such switch
            ctx.runners.rpc_set_game("steam:1", toggles={"gamemode": False})
            self.assertEqual(started("steam:1"), ["run", "a"])

    def test_apply_recommended_with_sharedeck_and_protonfix(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td), profile="handheld")
            ctx.db.sync_provider("steam", [{"key": "1245620", "title": "Elden Ring", "platform": "windows",
                                            "installed": True, "extra": {"appId": "1245620"}}])
            with self.console(Path(td), ntsync=True), patch("mudosd.tuning_db._http_exists", return_value=True), \
                 patch("mudosd.tuning_db._http_json", return_value=[{"framerate_limit": 40, "tdp_limit": 12, "favourites_count": 50}]):
                info = asyncio.run(ctx.tuning.rpc_for_game("steam:1245620"))
                self.assertTrue(info["hasFix"])
                self.assertIn("40 FPS", info["recommended"]["label"])
                applied = asyncio.run(ctx.tuning.rpc_apply_recommended("steam:1245620"))
                self.assertEqual(applied["toggles"]["sync"], "ntsync")
                self.assertNotIn("gamemode", applied["toggles"])    # off by default on a handheld

    def console(self, tmp: Path, *, ntsync: bool):
        """A console with or without /dev/ntsync."""
        dev = tmp / "ntsync"
        dev.touch() if ntsync else dev.unlink(missing_ok=True)
        return patch("mudosd.tuning_db.NTSYNC_DEVICE", dev)

    def _sync_env(self, ctx, tmp: Path, choice: str, *, ntsync=True, server=b"WINEFSYNC PROTON_NO_NTSYNC") -> tuple:
        proton = tmp / f"proton-{len(server)}"
        (proton / "files/bin").mkdir(parents=True, exist_ok=True)
        (proton / "files/bin/wineserver").write_bytes(server)
        ctx.runners.rpc_set_game("steam:620", toggles={"sync": choice})
        opts = {**ctx.runners.game_options("steam:620"), "effectiveProton": {"path": str(proton)}}
        with self.console(tmp, ntsync=ntsync), patch.object(ctx.runners, "game_options", return_value=opts):
            env = ctx.tuning.env_for(ctx.db.game("steam:620"))
            return {k: v for k, v in env.items() if "SYNC" in k}, ctx.tuning._sync_state(opts)

    def _sync_ctx(self, tmp: Path) -> Context:
        ctx = self._make_ctx(tmp)
        ctx.db.sync_provider("steam", [{"key": "620", "title": "Portal 2", "platform": "windows",
                                        "installed": True, "extra": {"appId": "620"}}])
        return ctx

    def test_each_sync_choice_turns_off_what_comes_before_it(self):
        """B42: PROTON_USE_NTSYNC alone left ntsync on, whatever was chosen."""
        with tempfile.TemporaryDirectory() as td:
            ctx = self._sync_ctx(Path(td))
            old = b"WINEFSYNC WINEESYNC"
            want = {"ntsync": ("0", None, None), "fsync": ("1", "0", None), "esync": ("1", "1", "0"),
                    "none": ("1", "1", "1"), "auto": (None, None, None)}
            for choice, values in want.items():
                with self.subTest(choice=choice):
                    env, state = self._sync_env(ctx, Path(td), choice, server=old)
                    self.assertEqual(tuple(env.get(f"PROTON_NO_{n}") for n in ("NTSYNC", "FSYNC", "ESYNC")), values)
                    self.assertEqual(state["active"], choice)
                    self.assertEqual(state["choices"], ["auto", "ntsync", "fsync", "esync", "none"])

    def test_a_sync_choice_that_cannot_work_is_not_shown_as_active(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._sync_ctx(Path(td))
            env, state = self._sync_env(ctx, Path(td), "ntsync", ntsync=False)     # both consoles
            self.assertEqual((env, state), ({}, {"choices": ["auto", "fsync", "none"], "active": "auto"}))
            env, state = self._sync_env(ctx, Path(td), "esync")                    # Proton 11 has no esync
            self.assertEqual((env, state), ({}, {"choices": ["auto", "ntsync", "fsync", "none"], "active": "auto"}))

    def test_recommended_leaves_ntsync_out_where_there_is_none(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._sync_ctx(Path(td))
            ctx.profile = "bc250"
            with patch("mudosd.tuning_db._http_exists", return_value=False), \
                 patch("mudosd.tuning_db._http_json", return_value=[]):
                with self.console(Path(td), ntsync=True):
                    info = asyncio.run(ctx.tuning.rpc_for_game("steam:620"))
                self.assertIn("NTSYNC", info["recommended"]["label"])
                self.assertIn("ntsync", info["sync"]["choices"])
                with self.console(Path(td), ntsync=False):       # from the cache now
                    info = asyncio.run(ctx.tuning.rpc_for_game("steam:620"))
                    applied = asyncio.run(ctx.tuning.rpc_apply_recommended("steam:620"))
                self.assertEqual(info["recommended"]["label"], "BC-250: Wayland + GameMode")
                self.assertNotIn("ntsync", info["sync"]["choices"])
                self.assertNotIn("sync", applied["toggles"])
                self.assertTrue(applied["toggles"]["gamemode"])


if __name__ == "__main__":
    unittest.main()
