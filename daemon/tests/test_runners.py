"""Tests for Proton/runner discovery and per-game launch options (F4)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import subprocess
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec, Provider
from mudosd import runners
from mudosd.rpc import RpcError, RpcServer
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

    def test_discover_orders_proton_xo_newest_mtime_first(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            compat = ctx.runners.user_compat_dir
            older = compat / "nexus-runtime-11.0-experimental-g58bca8b0"
            newer = compat / "nexus-runtime-11.0-experimental-g5659d1c0"
            for d, mtime in ((older, 1_700_000_000), (newer, 1_700_500_000)):
                d.mkdir(parents=True)
                (d / "proton").write_text("#!/bin/sh\n")
                os.utime(d, (mtime, mtime))

            ids = [r["id"] for r in ctx.runners.discover() if r["source"] == "proton-xo"]
            self.assertEqual(
                ids,
                [
                    "nexus-runtime-11.0-experimental-g5659d1c0",
                    "nexus-runtime-11.0-experimental-g58bca8b0",
                ],
            )

    def test_extract_archive_stamps_install_mtime(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            archive = tmp / "runner.tar.gz"
            dest = tmp / "compat"
            old_mtime = 1_000_000_000
            with tarfile.open(archive, "w:gz") as tf:
                dinfo = tarfile.TarInfo("nexus-runtime-11.0-experimental-g00000001")
                dinfo.type = tarfile.DIRTYPE
                dinfo.mode = 0o755
                dinfo.mtime = old_mtime
                tf.addfile(dinfo)
                data = b"#!/bin/sh\n"
                finfo = tarfile.TarInfo("nexus-runtime-11.0-experimental-g00000001/proton")
                finfo.size = len(data)
                finfo.mode = 0o755
                finfo.mtime = old_mtime
                tf.addfile(finfo, io.BytesIO(data))

            _extract_archive(archive, dest)
            installed = dest / "nexus-runtime-11.0-experimental-g00000001"
            self.assertTrue(installed.is_dir())
            self.assertGreater(installed.stat().st_mtime, old_mtime + 1_000_000)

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

    def test_a_download_without_a_checksum_is_never_unpacked(self):
        """Nothing published, or a file that names something else: nothing runs."""
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            rel = {"tag": "GE-Proton9-99", "familyName": "GE-Proton", "assetName": "GE-Proton9-99.tar.gz",
                   "url": "https://downloads.invalid/p", "shaUrl": "", "size": 1}
            ctx.runners._fetch_family = AsyncMock(return_value=[rel])
            with patch.object(runners, "_download_file") as download, \
                 patch.object(runners, "_extract_archive") as extract:
                with self.assertRaisesRegex(RpcError, "not installed"):
                    asyncio.run(ctx.runners.ensure_family("ge-proton"))

                with patch.object(ctx.jobs, "submit") as submit:
                    asyncio.run(ctx.runners.rpc_install("GE-Proton9-99"))
                with self.assertRaisesRegex(RpcError, "not installed"):
                    asyncio.run(submit.call_args.args[3](Mock()))
            download.assert_not_called()
            extract.assert_not_called()

    def test_two_installs_of_one_proton_do_not_share_a_download(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            root = ctx.paths.data / "tmp-runners"
            root.mkdir(parents=True)
            left, going = root / "GE-Proton1.tar.gz", root / "going"
            left.write_bytes(b"cut off")
            os.utime(left, (1, 1))
            going.mkdir()
            rel = {"tag": "GE-Proton9-99", "familyName": "GE-Proton", "assetName": "GE-Proton9-99.tar.gz",
                   "url": "u", "shaUrl": "s", "size": 1}
            ctx.runners._fetch_family = AsyncMock(return_value=[rel])
            both = threading.Barrier(2, timeout=5)
            seen = []

            def download(_url, archive, _job):
                archive.write_bytes(str(archive).encode())
                both.wait()                 # both are downloaded before either is unpacked

            def extract(archive, _dest):
                seen.append((archive, archive.read_bytes() == str(archive).encode()))

            async def install():
                with patch.object(ctx.jobs, "submit") as submit:
                    await ctx.runners.rpc_install("GE-Proton9-99")
                await asyncio.gather(ctx.runners.ensure_family("ge-proton"), submit.call_args.args[3](Mock()))
            with patch.object(runners, "_download_file", download), patch.object(runners, "_verify_checksum"), \
                 patch.object(runners, "_extract_archive", extract):
                asyncio.run(install())
            self.assertEqual([whole for _, whole in seen], [True, True])
            self.assertNotEqual(seen[0][0], seen[1][0])
            self.assertEqual({a.name for a, _ in seen}, {"GE-Proton9-99.tar.gz"})
            self.assertEqual(list(root.iterdir()), [going])       # nothing left, nor touched

    def test_launch_arguments_script_is_private(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            script = ctx.runners._write_aurelia_arg_script("steam:1", ["-login", "fake pass"])
            self.assertEqual(script.stat().st_mode & 0o777, 0o700)
            out = subprocess.run([script, "printf", "%s|"], capture_output=True, text=True, check=True).stdout
            self.assertEqual(out, "-login|fake pass|")


class Checksums(unittest.TestCase):
    NAME = "GE-Proton9-99-x86_64.tar.gz"

    def _verify(self, text: str) -> None:
        with tempfile.TemporaryDirectory() as td:
            archive = Path(td) / self.NAME
            archive.write_bytes(b"proton")
            with patch.object(runners.urllib.request, "urlopen", return_value=io.BytesIO(text.encode())):
                runners._verify_checksum(archive, "https://downloads.invalid/sum")

    def test_the_right_digest_passes(self):
        for algo in ("sha512", "sha256"):
            digest = hashlib.new(algo, b"proton").hexdigest()
            self._verify(f"{digest}  {self.NAME}\n")
            self._verify(f"{'0' * len(digest)}  other.tar.gz\n{digest} *./{self.NAME}\n")
            self._verify(digest + "\n")

    def test_anything_else_stops(self):
        good = hashlib.sha512(b"proton").hexdigest()
        for text in ("", "\n", f"{good}  another.tar.gz\n",          # no entry
                     f"{good}  {self.NAME}.sig\n",                    # not this file
                     f"{'0' * 128}  {self.NAME}\n",                   # wrong
                     f"{hashlib.md5(b'proton').hexdigest()}  {self.NAME}\n",   # not a kind we check
                     f"{'z' * 128}  {self.NAME}\n", "<html>Not found</html>"):
            with self.subTest(text=text[:20]), self.assertRaises(RpcError):
                self._verify(text)


if __name__ == "__main__":
    unittest.main()
