import asyncio
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from mudosd.mods import Mods
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec
from mudosd.rpc import RpcError


class ModsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.install = self.root / "installed"
        self.install.mkdir()
        self.game = {
            "id": "gog:example", "provider": "gog", "platform": "linux",
            "installed": True, "install_path": str(self.install),
        }
        self.ctx = SimpleNamespace(
            paths=Paths(self.root, self.root), mode="console",
            library=SimpleNamespace(game=lambda _id: self.game),
            launcher=SimpleNamespace(current=None),
        )
        self.mods = Mods(self.ctx)
        self.mods.rpc_status(self.game["id"])

    async def _import(self, name, filename, data):
        archive = name + ".zip"
        with zipfile.ZipFile(self.mods.inbox / archive, "w") as stream:
            stream.writestr(filename, data)
        return await self.mods.rpc_import(self.game["id"], archive)

    async def test_bad_paths_leave_profile_and_game_untouched(self):
        with self.assertRaisesRegex(RpcError, "outside the game"):
            await self._import("bad", "../outside", "bad")
        self.assertEqual(self.mods.rpc_status(self.game["id"])["mods"], [])
        self.assertEqual(list(self.install.iterdir()), [])
        self.assertFalse((self.root / "outside").exists())
        with self.assertRaises(RpcError):
            await self.mods.rpc_import(self.game["id"], local_path="/tmp/unmanaged.zip")

    async def test_profiles_keep_load_order_and_do_not_change_a_running_game(self):
        first = (await self._import("First", "example", "first"))["mods"][0]
        second = (await self._import("Second", "example", "second"))["mods"][1]
        game_id = self.game["id"]
        self.mods.rpc_edit(game_id, first["id"], "toggle")
        self.mods.rpc_edit(game_id, second["id"], "toggle")
        reordered = self.mods.rpc_edit(game_id, second["id"], "earlier")["mods"]
        self.assertEqual([entry["name"] for entry in reordered], ["Second", "First"])
        self.ctx.launcher.current = {"gameId": game_id}
        with self.assertRaisesRegex(RpcError, "Quit"):
            self.mods.rpc_edit(game_id, first["id"], "remove")
        self.ctx.launcher.current = None
        self.assertEqual([entry["id"] for entry in Mods(self.ctx).rpc_status(game_id)["mods"]],
                         [second["id"], first["id"]])

    async def test_cancelled_import_waits_for_extraction_before_removing_staging(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = Event()

        def extract(_archive, _dest, check):
            loop.call_soon_threadsafe(started.set)
            release.wait(timeout=5)
            check()

        with patch("mudosd.mods.extract_mod", extract):
            task = asyncio.create_task(self._import("Pending", "example", "data"))
            try:
                await asyncio.wait_for(started.wait(), timeout=5)
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task

        game_id = self.game["id"]
        self.assertEqual(self.mods.rpc_status(game_id)["mods"], [])
        self.assertEqual(list(self.mods._dir(game_id).iterdir()), [])
        self.assertEqual(len((await self._import("Retry", "example", "data"))["mods"]), 1)

    @unittest.skipUnless(shutil.which("bwrap"), "bubblewrap is required")
    async def test_overlay_keeps_base_and_retains_game_local_writes(self):
        game_id = self.game["id"]
        (self.install / "file").write_text("base")
        mod = (await self._import("Example", "file", "mod"))["mods"][0]
        self.mods.rpc_edit(game_id, mod["id"], "toggle")
        spec = LaunchSpec(["/bin/sh", "-c", "cat file && printf progress > save"], cwd=str(self.install))
        self.mods.prepare(self.game, spec)
        result = await asyncio.to_thread(subprocess.run, spec.argv, cwd=spec.cwd,
                                         capture_output=True, text=True, check=False)
        if result.returncode and ("Operation not permitted" in result.stderr or "Unknown option" in result.stderr):
            self.skipTest(result.stderr.strip())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "mod")
        self.assertEqual((self.install / "file").read_text(), "base")
        self.assertFalse((self.install / "save").exists())
        self.mods.rpc_edit(game_id, mod["id"], "toggle")
        clean = LaunchSpec(["/bin/sh", "-c", "cat file save"], cwd=str(self.install))
        self.mods.prepare(self.game, clean)
        output = await asyncio.to_thread(subprocess.check_output, clean.argv, cwd=clean.cwd, text=True)
        self.assertEqual(output, "baseprogress")
