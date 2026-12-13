"""Tests for Proton/runner discovery and per-game launch options (F4)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec, Provider
from mudosd.rpc import RpcServer
from mudosd.runners import RunnerManager


class DummyProvider(Provider):
    id = "epic"
    name = "Epic"


class RunnersTests(unittest.TestCase):
    def _make_ctx(self, tmp: Path) -> Context:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.jobs = JobQueue(ctx)
        ctx.runners = RunnerManager(ctx)
        ctx.library = Library(ctx, [DummyProvider(ctx)])
        return ctx

    def test_discover_and_set_default_proton(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx = self._make_ctx(tmp)
            compat = ctx.runners.user_compat_dir
            for name in ("GE-Proton9-20", "GE-Proton10-1", "Proton-CachyOS-9.0"):
                d = compat / name
                d.mkdir(parents=True)
                (d / "proton").write_text("#!/bin/sh\n")

            res = ctx.runners.rpc_list()
            ids = [r["id"] for r in res["installed"]]
            self.assertIn("GE-Proton10-1", ids)
            self.assertIn("Proton-CachyOS-9.0", ids)

            ctx.runners.rpc_set_default("Proton-CachyOS-9.0")
            self.assertEqual(ctx.runners.default_runner()["id"], "Proton-CachyOS-9.0")

    def test_apply_proton_env_and_command_wrapper_to_spec(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx = self._make_ctx(tmp)
            compat = ctx.runners.user_compat_dir
            pdir = compat / "GE-Proton10-4"
            pdir.mkdir(parents=True)
            (pdir / "proton").write_text("#!/bin/sh\n")

            ctx.db.sync_provider("epic", [{"key": "hades", "title": "Hades", "platform": "windows", "installed": True}])
            ctx.runners.rpc_set_game(
                "epic:hades",
                proton="GE-Proton10-4",
                launch_args="DXVK_HUD=fps gamemoderun %command% -dx11 --fullscreen",
                env={"PROTON_ENABLE_WAYLAND": "1"},
            )
            game = ctx.db.game("epic:hades")
            spec = LaunchSpec(
                argv=["legendary", "launch", "hades", "--wine", "umu-run"],
                env={"PROTONPATH": "/old/proton"},
            )
            ctx.runners.apply_to_spec(game, spec)
            self.assertEqual(spec.env["PROTONPATH"], str(pdir))
            self.assertEqual(spec.env["PROTON_ENABLE_WAYLAND"], "1")
            self.assertEqual(spec.env["DXVK_HUD"], "fps")
            self.assertEqual(spec.argv[0], "gamemoderun")
            self.assertEqual(spec.argv[-3:], ["--", "-dx11", "--fullscreen"])

    def test_aurelia_gets_proton_only_with_an_explicit_choice(self):
        """--proton for an Aurelia launch: never from the auto-picked newest
        build (Steam DRM titles need Aurelia's own), always from a default the
        user chose in Runners (stored by rpc_set_default)."""
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            for name in ("GE-Proton10-5", "GE-Proton10-9"):
                d = ctx.runners.user_compat_dir / name
                d.mkdir(parents=True)
                (d / "proton").write_text("#!/bin/sh\n")
            ctx.db.sync_provider("epic", [{"key": "s2", "title": "Braid", "platform": "windows", "installed": True}])
            game = ctx.db.game("epic:s2")

            spec = LaunchSpec(argv=["aurelia", "play", "26800", "--steam"])
            ctx.runners.apply_to_spec(game, spec)
            self.assertNotIn("--proton", spec.argv)

            ctx.runners.rpc_set_default("GE-Proton10-5")
            spec = LaunchSpec(argv=["aurelia", "play", "26800", "--steam"])
            ctx.runners.apply_to_spec(game, spec)
            self.assertEqual(spec.argv[2:4], ["--proton", "GE-Proton10-5"])

    def test_aurelia_proton_and_script_args(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx = self._make_ctx(tmp)
            pdir = ctx.runners.user_compat_dir / "GE-Proton10-5"
            pdir.mkdir(parents=True)
            (pdir / "proton").write_text("#!/bin/sh\n")

            ctx.db.sync_provider("epic", [{"key": "s1", "title": "Portal", "platform": "windows", "installed": True}])
            ctx.runners.rpc_set_game("epic:s1", proton="GE-Proton10-5", launch_args="-novid -console")
            game = ctx.db.game("epic:s1")
            spec = LaunchSpec(argv=["aurelia", "play", "400"])
            ctx.runners.apply_to_spec(game, spec)
            self.assertIn("--proton", spec.argv)
            self.assertIn("GE-Proton10-5", spec.argv)
            self.assertIn("--script", spec.argv)
            script_path = Path(spec.argv[spec.argv.index("--script") + 1])
            self.assertTrue(script_path.is_file())
            content = script_path.read_text()
            self.assertIn("-novid", content)
            self.assertIn("-console", content)


if __name__ == "__main__":
    unittest.main()
