"""Tests for Proton/runner discovery and per-game launch options (F4)."""

from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec, Provider
from mudosd.rpc import RpcServer
from mudosd.runners import RunnerManager, _extract_archive, _release_installed
from mudosd.updates import Updates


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

    def test_release_installed_matches_arch_suffix_and_updates_skips(self):
        import asyncio
        rel = {"tag": "GE-Proton11-19", "assetName": "GE-Proton11-19-x86_64.tar.gz"}
        self.assertTrue(_release_installed(rel, {"GE-Proton11-19-x86_64"}))
        self.assertTrue(_release_installed(rel, {"GE-Proton11-19"}))
        self.assertFalse(_release_installed(rel, {"GE-Proton11-18-x86_64"}))

        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            pdir = ctx.runners.user_compat_dir / "GE-Proton11-19-x86_64"
            pdir.mkdir(parents=True)
            (pdir / "proton").write_text("#!/bin/sh\n")
            ctx.runners._fetch_family = AsyncMock(return_value=[rel])
            upd = Updates(ctx)
            self.assertEqual(asyncio.run(upd._check_proton()), "")

            newer = {"tag": "GE-Proton11-20", "assetName": "GE-Proton11-20-x86_64.tar.gz"}
            ctx.runners._fetch_family = AsyncMock(return_value=[newer])
            self.assertEqual(asyncio.run(upd._check_proton()), "GE-Proton11-20")

    def test_extract_archive_uses_the_data_filter(self):
        """P2-8: a link out of the runner folder is refused whatever the
        Python version's default."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            dest = tmp / "compat"
            dest.mkdir()
            archive = tmp / "GE-Proton-evil.tar.gz"
            with tarfile.open(archive, "w:gz") as tf:
                info = tarfile.TarInfo("GE-Proton-evil/escape")
                info.type = tarfile.SYMTYPE
                info.linkname = "../../../outside"
                tf.addfile(info)
            with self.assertRaises(tarfile.FilterError):
                _extract_archive(archive, dest)
            self.assertEqual(list(dest.iterdir()), [])

    def test_extract_archive_stages_and_preserves_existing_runner(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            dest = tmp / "compat"
            dest.mkdir()
            existing = dest / "GE-Proton11-19-x86_64"
            existing.mkdir()
            marker = existing / "proton"
            marker.write_text("KEEP-EXISTING")

            archive = tmp / "GE-Proton11-19-x86_64.tar.gz"
            with tarfile.open(archive, "w:gz") as tf:
                data = b"NEW-CONTENT"
                info = tarfile.TarInfo("GE-Proton11-19-x86_64/proton")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
            _extract_archive(archive, dest)
            self.assertEqual(marker.read_text(), "KEEP-EXISTING")
            self.assertEqual([p.name for p in dest.iterdir()], ["GE-Proton11-19-x86_64"])

            fresh_archive = tmp / "GE-Proton11-20-x86_64.tar.gz"
            with tarfile.open(fresh_archive, "w:gz") as tf:
                data = b"#!/bin/sh\n"
                info = tarfile.TarInfo("GE-Proton11-20-x86_64/proton")
                info.size = len(data)
                info.mode = 0o644
                tf.addfile(info, io.BytesIO(data))
            _extract_archive(fresh_archive, dest)
            fresh_proton = dest / "GE-Proton11-20-x86_64" / "proton"
            self.assertTrue(fresh_proton.is_file())
            self.assertTrue(fresh_proton.stat().st_mode & 0o111)
            self.assertFalse(any(p.name.startswith(".extract-") for p in dest.iterdir()))


if __name__ == "__main__":
    unittest.main()
