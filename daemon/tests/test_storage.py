"""Tests for multi-storage discovery, install routing, move, and disconnected drives."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.library import Library, public_game
from mudosd.paths import Paths
from mudosd.providers.base import Provider
from mudosd.rpc import RpcError, RpcServer
from mudosd.storage import StorageManager


class FakeProvider(Provider):
    id = "fake"
    name = "Fake"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.last_install_root: Path | None = None
        self.entries: list[dict] = []

    async def catalogue(self) -> list[dict]:
        return list(self.entries)

    async def install(self, game: dict, job, install_root=None) -> None:
        self.last_install_root = Path(install_root) if install_root else self.ctx.paths.install_root(self.id)
        target = self.last_install_root / game["key"]
        target.mkdir(parents=True, exist_ok=True)
        (target / "game.bin").write_bytes(b"hello-world")
        self.entries = [{
            "key": game["key"],
            "title": game["title"],
            "platform": "linux",
            "installed": True,
            "install_path": str(target),
            "install_size": 11,
            "art": {},
            "extra": {},
        }]


class StorageTests(unittest.TestCase):
    def _make_ctx(self, tmp: Path) -> tuple[Context, FakeProvider]:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.jobs = JobQueue(ctx)
        ctx.storage = StorageManager(ctx)
        prov = FakeProvider(ctx)
        ctx.library = Library(ctx, [prov])
        return ctx, prov

    def test_add_folder_and_install_routing(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, _ = self._make_ctx(tmp)
            sd = tmp / "sd"
            sd.mkdir()
            with patch("mudosd.storage._lsblk", return_value=[]):
                res = ctx.storage.rpc_add_folder(str(sd), "My SD")
                ids = [d["id"] for d in res["drives"]]
                self.assertIn("internal", ids)
                sd_id = f"folder:{sd.resolve()}"
                self.assertIn(sd_id, ids)

                ctx.storage.rpc_set_default(sd_id)
                self.assertEqual(ctx.storage.default_id(), sd_id)
                self.assertEqual(ctx.storage.install_root_for("fake"), sd.resolve() / "fake")
                self.assertEqual(ctx.storage.storage_id_for_path(sd.resolve() / "fake" / "g1"), sd_id)

    def test_disconnected_drive_preserves_installed_game(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, _ = self._make_ctx(Path(td))
            sd_id = "uuid:1234-ABCD"
            ctx.db.sync_provider("fake", [{
                "key": "hollow",
                "title": "Hollow Knight",
                "platform": "linux",
                "installed": True,
                "install_path": "/run/media/mudos/SD/MudosLibrary/fake/hollow",
                "storage_id": sd_id,
                "install_size": 5000,
            }], mounted_storage_ids={"internal", sd_id})

            # Simulate SD card unplugged: provider reports game not installed on disk
            ctx.db.sync_provider("fake", [{
                "key": "hollow",
                "title": "Hollow Knight",
                "platform": "linux",
                "installed": False,
            }], mounted_storage_ids={"internal"})

            g = ctx.db.game("fake:hollow")
            self.assertIsNotNone(g)
            self.assertTrue(g["installed"])
            self.assertEqual(g["storage_id"], sd_id)
            with patch("mudosd.storage._lsblk", return_value=[]):
                ctx.storage.drives()
                pub = public_game(g, ctx.storage)
                self.assertTrue(pub["driveDisconnected"])
                self.assertEqual(pub["storageId"], sd_id)
                with self.assertRaises(RpcError) as err:
                    asyncio.run(ctx.library._launch("fake:hollow"))
                self.assertIn("Reconnect", str(err.exception))

    def test_unformatted_sdcard_flagged_needs_format(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, _ = self._make_ctx(Path(td))
            fake_lsblk = [{
                "name": "mmcblk0",
                "path": "/dev/mmcblk0",
                "size": 256_000_000_000,
                "type": "disk",
                "fstype": "iso9660",
                "mountpoint": None,
                "label": "MUDOS_DECK",
                "uuid": "2026-12-12",
                "model": None,
                "rm": False,
                "tran": "mmc",
                "hotplug": True,
                "pkname": None,
                "children": [],
            }]
            with patch("mudosd.storage._lsblk", return_value=fake_lsblk), \
                 patch("mudosd.storage._root_disk_name", return_value="nvme0n1"):
                out = ctx.storage.rpc_list()
                sd = next(d for d in out["drives"] if d["id"] == "disk:mmcblk0")
                self.assertEqual(sd["kind"], "sdcard")
                self.assertTrue(sd["needsFormat"])
                self.assertFalse(sd["ready"])

    def test_move_game_between_drives(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, prov = self._make_ctx(tmp)
            sd = tmp / "sd"
            sd.mkdir()
            src = ctx.paths.install_root("fake") / "celeste"
            src.mkdir(parents=True)
            (src / "celeste.bin").write_bytes(b"mountain" * 100)
            entry = {
                "key": "celeste",
                "title": "Celeste",
                "platform": "linux",
                "installed": True,
                "install_path": str(src),
                "install_size": 800,
            }
            prov.entries = [entry]
            ctx.db.sync_provider("fake", [entry], mounted_storage_ids={"internal"})

            async def run_move():
                with patch("mudosd.storage._lsblk", return_value=[]):
                    ctx.storage.rpc_add_folder(str(sd), "SD")
                    sd_id = f"folder:{sd.resolve()}"
                    # Keep FakeProvider catalogue reporting the moved path on refresh
                    prov.entries = [{**entry, "install_path": str(sd.resolve() / "fake" / "celeste")}]
                    ctx.jobs.start()
                    job = ctx.storage.rpc_move_game("fake:celeste", sd_id)
                    for _ in range(50):
                        active = [j for j in ctx.jobs.active() if j["id"] == job["id"]]
                        if active and active[0]["state"] in ("done", "failed"):
                            break
                        await asyncio.sleep(0.05)
                    return sd_id

            sd_id = asyncio.run(run_move())
            moved = sd.resolve() / "fake" / "celeste" / "celeste.bin"
            self.assertTrue(moved.is_file())
            self.assertFalse(src.exists())
            g = ctx.db.game("fake:celeste")
            self.assertEqual(g["storage_id"], sd_id)
            self.assertEqual(g["install_path"], str(sd.resolve() / "fake" / "celeste"))

    def test_move_game_refuses_unsafe_install_paths(self):
        """P0-1: an empty, relative, root, home or store-root install path
        must be refused before any copy or rmtree, and nothing is deleted."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, _ = self._make_ctx(tmp)
            sd = tmp / "sd"
            sd.mkdir()
            # Something of every kind that a bad move used to destroy.
            store_root = ctx.paths.install_root("fake")
            (store_root / "other").mkdir(parents=True)
            (store_root / "other" / "keep.bin").write_bytes(b"x")
            (ctx.paths.home / "precious.sav").write_bytes(b"save")
            (sd / "fake").mkdir()
            (sd / "fake" / "sdgame.bin").write_bytes(b"sd")
            bad_paths = ["", "   ", "/", "~", "Games/fake/celeste", ".",
                         str(ctx.paths.home), str(ctx.paths.games), str(store_root),
                         str(store_root) + "/", str(store_root / "other" / ".."),
                         str(tmp), str(tmp / "elsewhere" / "celeste")]
            with patch("mudosd.storage._lsblk", return_value=[]):
                ctx.storage.rpc_add_folder(str(sd), "SD")
                sd_id = f"folder:{sd.resolve()}"
                for bad in bad_paths:
                    with self.subTest(install_path=bad):
                        entry = {"key": "celeste", "title": "Celeste", "platform": "linux",
                                 "installed": True, "install_path": bad, "install_size": 1}
                        ctx.db.sync_provider("fake", [entry], mounted_storage_ids={"internal"})
                        ctx.db.update_game("fake:celeste", install_path=bad)
                        with self.assertRaises(RpcError) as err:
                            ctx.storage.rpc_move_game("fake:celeste", sd_id)
                        self.assertNotIn("not installed", str(err.exception))
                        self.assertNotIn("already on", str(err.exception))
                        self.assertEqual(ctx.jobs.active(), [])
            self.assertTrue((store_root / "other" / "keep.bin").is_file())
            self.assertTrue((ctx.paths.home / "precious.sav").is_file())
            self.assertTrue((sd / "fake" / "sdgame.bin").is_file())

    def test_move_path_checks(self):
        from mudosd.storage import _check_move_dest, _check_move_source
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve() / "Games" / "fake"
            (root / "game").mkdir(parents=True)
            roots = [(root, 1)]
            prot = [Path(td), root.parent, root]
            self.assertEqual(_check_move_source(str(root / "game"), roots, prot), root / "game")
            for bad in ("", "~", "/", str(root), str(root.parent), str(Path(td)), "rel/game"):
                with self.subTest(src=bad), self.assertRaises(RpcError):
                    _check_move_source(bad, roots, prot)
            # ROMs sit two levels deep: roms/<system>/<file>; the system folder is not a game.
            roms = Path(td).resolve() / "Games" / "roms"
            (roms / "snes").mkdir(parents=True)
            with self.assertRaises(RpcError):
                _check_move_source(str(roms / "snes"), [(roms, 2)], prot)
            self.assertEqual(_check_move_source(str(roms / "snes" / "a.sfc"), [(roms, 2)], prot),
                             roms / "snes" / "a.sfc")
            dest = Path(td).resolve() / "sd" / "fake"
            _check_move_dest(dest / "game", root / "game", dest, prot)
            for bad in (dest, dest.parent, root / "game", root / "game" / "sub", root):
                with self.subTest(dst=bad), self.assertRaises(RpcError):
                    _check_move_dest(bad, root / "game", dest, prot)

    def test_watcher_mounts_hotplugged_drive_with_real_database(self):
        async def exercise():
            with tempfile.TemporaryDirectory() as td:
                tmp = Path(td)
                ctx, _ = self._make_ctx(tmp)
                self.addCleanup(ctx.db.conn.close)
                manager = ctx.storage
                disk = {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb",
                        "size": 2_000_000_000, "children": [
                            {"name": "sdb1", "type": "part", "fstype": "ext4", "label": "MUDOS_GAMES",
                             "uuid": "hotplug", "size": 2_000_000_000, "mountpoint": None}]}
                devices = []
                calls = []
                notifications = []
                mountpoint = tmp / "mnt"
                mountpoint.mkdir()

                async def mount(action):
                    calls.append(action)
                    disk["children"][0]["mountpoint"] = str(mountpoint)

                with patch("mudosd.storage._lsblk", side_effect=lambda: list(devices)), \
                     patch("mudosd.storage._root_disk_name", return_value="nvme0n1"), \
                     patch("mudosd.storage.WATCH_INTERVAL", 0.01), \
                     patch.object(manager, "_run_helper", side_effect=mount), \
                     patch.object(ctx.rpc, "notify", side_effect=lambda method, params: notifications.append(method)), \
                     patch.object(ctx.library, "refresh"):
                    manager.start()
                    try:
                        for _ in range(100):
                            if manager._last_ids:
                                break
                            await asyncio.sleep(0.01)
                        self.assertTrue(manager._last_ids)
                        devices.append(disk)
                        for _ in range(100):
                            if "storage.changed" in notifications:
                                break
                            await asyncio.sleep(0.01)
                        self.assertEqual(calls, ["storage_mount:sdb1"])
                        self.assertIn("storage.changed", notifications)
                        self.assertTrue(manager.drive("uuid:hotplug")["ready"])
                        self.assertEqual(ctx.db.setting("storage", {})["knownDrives"]["uuid:hotplug"]["mountPoint"],
                                         str(mountpoint))
                        self.assertFalse(manager._watch_task.done())
                    finally:
                        await manager.close()

        asyncio.run(exercise())

    def test_watcher_recovers_from_discovery_failure(self):
        async def exercise():
            with tempfile.TemporaryDirectory() as td:
                ctx, _ = self._make_ctx(Path(td))
                self.addCleanup(ctx.db.conn.close)
                manager = ctx.storage
                original = manager._scan_drives
                attempts = 0

                def unstable(*args):
                    nonlocal attempts
                    attempts += 1
                    if attempts == 1:
                        raise RuntimeError("scan failed")
                    return original(*args)

                with patch.object(manager, "_scan_drives", side_effect=unstable), \
                     patch("mudosd.storage._lsblk", return_value=[]), \
                     patch("mudosd.storage._root_disk_name", return_value="nvme0n1"), \
                     self.assertLogs("mudosd.storage", level="ERROR") as logs:
                    manager.start()
                    try:
                        for _ in range(150):
                            if manager._last_ids:
                                break
                            await asyncio.sleep(0.01)
                        self.assertTrue(manager._last_ids)
                        self.assertGreaterEqual(attempts, 2)
                        self.assertFalse(manager._watch_task.done())
                    finally:
                        await manager.close()
                self.assertIn("Traceback", logs.output[0])
                self.assertIn("retrying", logs.output[0])

        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
