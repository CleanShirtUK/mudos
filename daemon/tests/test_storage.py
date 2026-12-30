"""Tests for multi-storage discovery, install routing, move, and disconnected drives."""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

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

    def test_a_refused_drive_is_not_tried_again_until_it_changes(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, _ = self._make_ctx(Path(td))
            ctx.mode = "console"
            drive = {"id": "uuid:1", "name": "MUDOS-ROOT", "needsMount": True, "partName": "sdzzb1", "fstype": "btrfs",
                     "total": 100}
            st = ctx.storage
            helper = AsyncMock(side_effect=RpcError("Storage action failed: refusing a partition with another "
                                                    "operating system: /dev/sdzzb1"))

            def scans(*drives, n=3):
                async def go():
                    for _ in range(n):
                        st._drives_cache = list(drives) or [{"id": "internal", "name": "Internal"}]
                        await st._auto_mount_known()
                helper.reset_mock()
                asyncio.run(go())
                return helper.await_count
            with patch.object(st, "_run_helper", helper):
                self.assertEqual(scans(drive), 1)
                self.assertEqual(scans(drive), 0)
                self.assertEqual(scans({**drive, "total": 90}), 1)      # partitioned anew
                scans()                                                 # pulled out
                self.assertEqual(scans({**drive, "total": 90}), 1)
                helper.side_effect = RpcError("Storage action failed: timed out")
                scans()
                self.assertEqual(scans(drive), 3)                       # not a refusal: tried again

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
                 patch("mudosd.storage._root_disk_name", return_value="nvme90n1"):
                out = ctx.storage.rpc_list()
                sd = next(d for d in out["drives"] if d["id"] == "disk:mmcblk0")
                self.assertEqual(sd["kind"], "sdcard")
                self.assertTrue(sd["needsFormat"])
                self.assertFalse(sd["ready"])

    def test_windows_disk_is_never_offered_for_format(self):
        """P1-9: a second NVMe holding Windows is listed, not formattable."""
        def disk(name, rm, children, tran="nvme"):
            return {"name": name, "path": f"/dev/{name}", "size": 512_000_000_000, "type": "disk",
                    "fstype": None, "mountpoint": None, "label": None, "uuid": None, "model": "SSD",
                    "rm": rm, "tran": tran, "hotplug": rm, "pkname": None, "children": children}
        win = [
            {"name": "nvme91n1p1", "size": 100 << 20, "fstype": "vfat", "parttype": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"},
            {"name": "nvme91n1p2", "size": 16 << 20, "fstype": None, "parttype": "e3c9e316-0b5c-4db8-817d-f92df00215ae"},
            {"name": "nvme91n1p3", "size": 500 << 30, "fstype": "ntfs", "label": "Windows",
             "parttype": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"},
        ]
        usb_ntfs = [{"name": "sdzzz1", "size": 64 << 30, "fstype": "ntfs", "parttype": "0x7"}]
        with tempfile.TemporaryDirectory() as td:
            ctx, _ = self._make_ctx(Path(td))
            fake = [disk("nvme91n1", False, win), disk("sdzzz", True, usb_ntfs, tran="usb")]
            with patch("mudosd.storage._lsblk", return_value=fake), \
                 patch("mudosd.storage._root_disk_name", return_value="nvme90n1"):
                out = ctx.storage.rpc_list()
                nv = next(d for d in out["drives"] if d["id"] == "disk:nvme91n1")
                self.assertFalse(nv["needsFormat"])
                self.assertEqual(nv["osDisk"], "Windows")
                self.assertEqual([c["fstype"] for c in nv["contents"]], ["vfat", "", "ntfs"])
                usb = next(d for d in out["drives"] if d["id"] == "disk:sdzzz")
                self.assertTrue(usb["needsFormat"])          # removable: the player's to wipe
                self.assertEqual(usb["osDisk"], "")
                helper_calls = []

                async def helper(action):
                    helper_calls.append(action)
                ctx.storage._run_helper = helper
                with self.assertRaises(RpcError) as err:
                    asyncio.run(ctx.storage.rpc_format("nvme91n1", nv["formatId"], nv["total"]))
                self.assertIn("Windows", str(err.exception))
                self.assertEqual(helper_calls, [])

    def test_only_the_drive_the_player_chose_is_erased(self):
        def disk(serial="A1", seq="7", size=64 << 30, name="sdzzz", **more):
            return {"name": name, "path": f"/dev/{name}", "size": size, "type": "disk", "tran": "usb",
                    "rm": True, "serial": serial, "diskseq": seq, "children": [], **more}
        with tempfile.TemporaryDirectory() as td, patch("mudosd.storage._root_disk_name", return_value="nvme90n1"), \
                patch("mudosd.storage.asyncio.sleep", AsyncMock()):
            ctx, _ = self._make_ctx(Path(td))
            ctx.storage._run_helper = AsyncMock()

            def ask(there, before=None, **changes):
                with patch("mudosd.storage._lsblk", return_value=[before or disk()]):
                    d = next(d for d in ctx.storage.rpc_list()["drives"] if d["devName"])
                sent = {"device": "sdzzz", "id": d["formatId"], "total": d["total"], **changes}
                with patch("mudosd.storage._lsblk", return_value=there):
                    asyncio.run(ctx.storage.rpc_format(**sent))
            games = {"name": "sdzzz1", "fstype": "ext4", "size": 64 << 30, "uuid": "u"}
            for there, changes in (([disk(serial="B2", seq="8")], {}), ([disk(size=2 << 40)], {}),
                                   ([disk(seq="8")], {}),       # another card in the same reader
                                   ([disk(serial=None)], {}), ([disk(name="sdzzy")], {}), ([], {}),
                                   ([disk(children=[games])], {}),
                                   ([disk()], {"id": ""}), ([disk()], {"total": 0}), ([disk()], {"device": "sdzzy"}),
                                   ([disk()], {"id": "disk:sdzzz"}), ([disk(seq="")], {"before": disk(seq="")})):
                with self.subTest(there=there, changes=changes), self.assertRaises(RpcError):
                    ask(there, **changes)
            with self.assertRaises(RpcError):
                asyncio.run(ctx.storage.rpc_format("sdzzz"))
            ctx.storage._run_helper.assert_not_called()
            ask([disk()])
            ctx.storage._run_helper.assert_awaited_once_with(f"storage_format:sdzzz:MUDOS_GAMES:{64 << 30}:7")

    def test_mount_and_eject_look_again_at_which_drive_it_is(self):
        def disk(uuid):
            return {"name": "sdzzz", "size": 64 << 30, "type": "disk", "tran": "usb", "rm": True, "children": [
                {"name": "sdzzz1", "size": 64 << 30, "fstype": "ext4", "uuid": uuid}]}
        with tempfile.TemporaryDirectory() as td, patch("mudosd.storage._root_disk_name", return_value="nvme90n1"):
            ctx, _ = self._make_ctx(Path(td))
            ctx.storage._run_helper = AsyncMock()
            for call in (lambda: ctx.storage.rpc_mount("sdzzz1", "uuid:one"), lambda: ctx.storage.rpc_eject("uuid:one")):
                with patch("mudosd.storage._lsblk", return_value=[disk("one")]):
                    ctx.storage.rpc_list()
                with patch("mudosd.storage._lsblk", return_value=[disk("two")]), self.assertRaises(RpcError):
                    asyncio.run(call())
            ctx.storage._run_helper.assert_not_called()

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

    def test_disc_game_moves_with_its_tracks(self):
        """P2-10: a .cue moves with its .bin files; one from another folder refuses."""
        from types import SimpleNamespace

        from mudosd.storage import _disc_members, _move_copy
        with tempfile.TemporaryDirectory() as td:
            src_dir = Path(td) / "roms/psx"
            (src_dir / "tracks").mkdir(parents=True)
            cue = src_dir / "Game.cue"
            cue.write_text('FILE "Game (Track 1).bin" BINARY\nFILE "tracks/Game (Track 2).bin" BINARY\n')
            (src_dir / "Game (Track 1).bin").write_bytes(b"one")
            (src_dir / "tracks/Game (Track 2).bin").write_bytes(b"two")
            dst = Path(td) / "sd/roms/psx/Game.cue"
            extras = _disc_members(cue, dst)
            self.assertEqual(sorted(d.name for _, d in extras), ["Game (Track 1).bin", "Game (Track 2).bin"])
            job = SimpleNamespace(update=lambda **kw: None)
            with patch("mudosd.storage.os.sync") as sync:
                _move_copy(cue, dst, job, extras, Path(td) / "sd/work", threading.Event())
            sync.assert_called_once()
            self.assertEqual((dst.parent / "tracks/Game (Track 2).bin").read_bytes(), b"two")
            self.assertEqual((dst.parent / "Game (Track 1).bin").read_bytes(), b"one")
            outside = src_dir / "Outside.cue"
            outside.write_text('FILE "../../other.bin" BINARY\n')
            (Path(td) / "other.bin").write_bytes(b"x")
            with self.assertRaises(RpcError):
                _disc_members(outside, dst.parent / "Outside.cue")

    def test_move_copy_keeps_directory_links_and_syncs(self):
        """P2-11: a directory symlink is copied as a link, and the target is
        flushed before the source is deleted."""
        from types import SimpleNamespace

        from mudosd.storage import _move_copy
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "game"
            (src / "data").mkdir(parents=True)
            (src / "data/a.pak").write_bytes(b"a")
            (src / "linked").symlink_to("data")
            dst = Path(td) / "sd/game"
            with patch("mudosd.storage.os.sync") as sync:
                _move_copy(src, dst, SimpleNamespace(update=lambda **kw: None), [], Path(td) / "sd/work",
                           threading.Event())
            sync.assert_called_once()
            self.assertTrue((dst / "linked").is_symlink())
            self.assertEqual(os.readlink(dst / "linked"), "data")
            self.assertEqual((dst / "data/a.pak").read_bytes(), b"a")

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
                disk = {"name": "sdzzz", "path": "/dev/sdzzz", "type": "disk", "tran": "usb",
                        "size": 2_000_000_000, "children": [
                            {"name": "sdzzz1", "type": "part", "fstype": "ext4", "label": "MUDOS_GAMES",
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
                     patch("mudosd.storage._root_disk_name", return_value="nvme90n1"), \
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
                        self.assertEqual(calls, ["storage_mount:sdzzz1:hotplug"])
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
                     patch("mudosd.storage._root_disk_name", return_value="nvme90n1"), \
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

    def _setup_two_drive_game(self, tmp: Path):
        ctx, prov = self._make_ctx(tmp)
        self.addCleanup(ctx.db.conn.close)
        sd_mount = tmp / "sd"
        sd_root = sd_mount / "MudosLibrary"
        sd_root.mkdir(parents=True)
        src = ctx.paths.install_root("fake") / "game1"
        src.mkdir(parents=True)
        (src / "game.bin").write_bytes(b"payload")
        entry = {
            "key": "game1",
            "title": "Game One",
            "platform": "linux",
            "installed": True,
            "install_path": str(src),
            "install_size": 7,
            "art": {},
            "extra": {},
        }
        prov.entries = [entry]
        ctx.db.sync_provider("fake", [entry], mounted_storage_ids={"internal"})
        drives = [
            {
                "id": "internal", "name": "Internal", "kind": "internal",
                "mountPoint": str(ctx.paths.home), "gamesRoot": str(ctx.paths.games),
                "total": 100 << 30, "free": 50 << 30, "used": 50 << 30,
                "mounted": True, "ready": True, "removable": False,
                "needsFormat": False, "needsMount": False, "fstype": "ext4",
            },
            {
                "id": "sd-1", "name": "SD Card", "kind": "sdcard",
                "mountPoint": str(sd_mount), "gamesRoot": str(sd_root),
                "total": 100 << 30, "free": 50 << 30, "used": 50 << 30,
                "mounted": True, "ready": True, "removable": True,
                "needsFormat": False, "needsMount": False, "fstype": "ext4",
            },
        ]
        dst = sd_root / "fake" / "game1"
        return ctx, drives, src, dst, sd_root

    def _run_move_job(self, ctx: Context, game_id: str, target_sid: str) -> None:
        async def run():
            ctx.jobs.start()
            job = ctx.storage.rpc_move_game(game_id, target_sid)
            for _ in range(100):
                active = [j for j in ctx.jobs.active() if j["id"] == job["id"]]
                if active and active[0]["state"] in ("done", "failed"):
                    break
                await asyncio.sleep(0.02)
        asyncio.run(run())

    def test_move_game_records_and_clears_pending_move(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, drives, src, dst, sd_root = self._setup_two_drive_game(Path(td))
            seen_pending = []
            import json as _json
            import sqlite3 as _sqlite3

            from mudosd import storage as storage_mod
            real_copy = storage_mod._move_copy

            def spy_copy(*args, **kwargs):
                real_copy(*args, **kwargs)
                with _sqlite3.connect(ctx.paths.database) as conn:
                    row = conn.execute("SELECT value FROM settings WHERE key = 'storage.pendingMove'").fetchone()
                    seen_pending.extend(_json.loads(row[0]) if row else [])

            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True), \
                 patch.object(ctx.library, "refresh"), \
                 patch.object(storage_mod, "_move_copy", side_effect=spy_copy):
                self._run_move_job(ctx, "fake:game1", "sd-1")
            self.assertEqual(len(seen_pending), 1)
            self.assertEqual(seen_pending[0]["gameId"], "fake:game1")
            self.assertEqual(seen_pending[0]["src"], str(src))
            self.assertEqual(seen_pending[0]["dst"], str(dst))
            self.assertEqual(seen_pending[0]["provider"], "fake")
            self.assertEqual(seen_pending[0]["dstRoot"], str(sd_root))
            self.assertEqual(seen_pending[0]["targetStorageId"], "sd-1")
            self.assertEqual(len(seen_pending[0]["published"]), 1)
            pub = seen_pending[0]["published"][0]
            self.assertEqual(pub["dst"], str(dst))
            self.assertIsInstance(pub["dev"], int)
            self.assertIsInstance(pub["ino"], int)
            self.assertTrue(pub["isDir"])
            self.assertTrue(pub["manifest"])
            self.assertEqual(ctx.db.setting("storage.pendingMove", []), [])
            self.assertFalse(src.exists())
            self.assertTrue((dst / "game.bin").is_file())

    def test_move_game_rollback_clears_pending_move(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, drives, src, dst, _ = self._setup_two_drive_game(Path(td))
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True), \
                 patch.object(ctx.library, "refresh"), \
                 patch("mudosd.storage._move_copy", side_effect=OSError("disk full")):
                self._run_move_job(ctx, "fake:game1", "sd-1")
            self.assertEqual(ctx.db.setting("storage.pendingMove", []), [])
            self.assertTrue((src / "game.bin").is_file())
            self.assertFalse(dst.exists())

    def test_recover_pending_moves_abandoned_dst_and_leftover_src(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, drives, src, dst, sd_root = self._setup_two_drive_game(tmp)
            # Case A: DB still points at src -> remove abandoned dst matching journal identity, keep src.
            dst.mkdir(parents=True)
            (dst / "game.bin").write_bytes(b"half")
            st = dst.lstat()
            pending = [{
                "gameId": "fake:game1",
                "src": str(src),
                "dst": str(dst),
                "extras": [],
                "provider": "fake",
                "srcRoot": str(ctx.paths.games),
                "dstRoot": str(sd_root),
                "sourceStorageId": "internal",
                "targetStorageId": "sd-1",
                "published": [{
                    "src": str(src),
                    "dst": str(dst),
                    "dev": st.st_dev,
                    "ino": st.st_ino,
                    "isDir": True,
                    "manifest": [{"rel": "game.bin", "type": "file", "size": 4}],
                }],
            }]
            ctx.db.set_setting("storage.pendingMove", pending)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            self.assertTrue((src / "game.bin").is_file())
            self.assertFalse(dst.exists())
            self.assertEqual(ctx.db.setting("storage.pendingMove", []), [])

            # Case B: DB already moved to dst with intact manifest -> remove leftover src, keep dst.
            dst.mkdir(parents=True)
            (dst / "game.bin").write_bytes(b"payload")
            st = dst.lstat()
            pending[0]["published"] = [{
                "src": str(src),
                "dst": str(dst),
                "dev": st.st_dev,
                "ino": st.st_ino,
                "isDir": True,
                "manifest": [{"rel": "game.bin", "type": "file", "size": 7}],
            }]
            ctx.db.update_game("fake:game1", install_path=str(dst), storage_id="sd-1")
            ctx.db.set_setting("storage.pendingMove", pending)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            self.assertFalse(src.exists())
            self.assertTrue((dst / "game.bin").is_file())
            self.assertEqual(ctx.db.setting("storage.pendingMove", []), [])

    def test_recover_pending_moves_preserves_preexisting_destination_on_collision(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, drives, src, dst, sd_root = self._setup_two_drive_game(tmp)
            # Pre-existing game already sitting at dst.
            dst.mkdir(parents=True)
            (dst / "existing.bin").write_bytes(b"keep-me")
            # 1) Power cut before collision check / without published identity -> must preserve dst.
            pending_no_id = [{
                "gameId": "fake:game1",
                "src": str(src),
                "dst": str(dst),
                "extras": [],
                "provider": "fake",
                "srcRoot": str(ctx.paths.games),
                "dstRoot": str(sd_root),
                "sourceStorageId": "internal",
                "targetStorageId": "sd-1",
            }]
            ctx.db.set_setting("storage.pendingMove", pending_no_id)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            self.assertTrue((dst / "existing.bin").is_file())
            self.assertTrue((src / "game.bin").is_file())

            # 2) Mismatched inode identity -> must preserve dst.
            st = dst.lstat()
            pending_wrong_ino = [{
                **pending_no_id[0],
                "published": [{
                    "src": str(src),
                    "dst": str(dst),
                    "dev": st.st_dev,
                    "ino": st.st_ino + 99999,
                    "isDir": True,
                    "manifest": [{"rel": "game.bin", "type": "file", "size": 7}],
                }],
            }]
            ctx.db.set_setting("storage.pendingMove", pending_wrong_ino)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            self.assertTrue((dst / "existing.bin").is_file())

            # 3) Path replaced by symlink -> must preserve symlink and target untouched.
            real_target = tmp / "real_target"
            real_target.mkdir()
            (real_target / "safe.bin").write_bytes(b"safe")
            link_dst = sd_root / "fake" / "game_link"
            link_dst.symlink_to(real_target)
            pending_link = [{
                **pending_no_id[0],
                "dst": str(link_dst),
                "published": [{
                    "src": str(src),
                    "dst": str(link_dst),
                    "dev": real_target.lstat().st_dev,
                    "ino": real_target.lstat().st_ino,
                    "isDir": True,
                    "manifest": [{"rel": "safe.bin", "type": "file", "size": 4}],
                }],
            }]
            ctx.db.set_setting("storage.pendingMove", pending_link)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            self.assertTrue(link_dst.is_symlink())
            self.assertTrue((real_target / "safe.bin").is_file())

            # 4) Matching dev/ino directory where a new file was added after interruption -> preserve untouched!
            dst_mod = sd_root / "fake" / "game_modified"
            dst_mod.mkdir(parents=True)
            (dst_mod / "game.bin").write_bytes(b"payload")
            (dst_mod / "new-save.sav").write_bytes(b"precious")
            mod_st = dst_mod.lstat()
            pending_mod = [{
                **pending_no_id[0],
                "dst": str(dst_mod),
                "published": [{
                    "src": str(src),
                    "dst": str(dst_mod),
                    "dev": mod_st.st_dev,
                    "ino": mod_st.st_ino,
                    "isDir": True,
                    "manifest": [{"rel": "game.bin", "type": "file", "size": 7}],
                }],
            }]
            ctx.db.set_setting("storage.pendingMove", pending_mod)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            self.assertTrue((dst_mod / "new-save.sav").is_file())
            self.assertTrue((dst_mod / "game.bin").is_file())

    def test_recover_pending_moves_keeps_multidisc_source_when_track_missing(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, _ = self._make_ctx(tmp)
            self.addCleanup(ctx.db.conn.close)
            sd_mount = tmp / "sd"
            sd_root = sd_mount / "MudosLibrary"
            src_sys = ctx.paths.roms / "psx"
            dst_sys = sd_root / "roms" / "psx"
            src_sys.mkdir(parents=True)
            dst_sys.mkdir(parents=True)
            src_cue = src_sys / "game.cue"
            src_bin = src_sys / "game.bin"
            dst_cue = dst_sys / "game.cue"
            dst_bin = dst_sys / "game.bin"
            src_cue.write_text('FILE "game.bin" BINARY\n')
            src_bin.write_bytes(b"track-data-1234")
            # Simulate power cut leaving destination cue present, destination track MISSING.
            dst_cue.write_text('FILE "game.bin" BINARY\n')
            cue_st = dst_cue.lstat()
            entry = {
                "key": "game",
                "title": "Disc Game",
                "platform": "psx",
                "installed": True,
                "install_path": str(dst_cue),
                "install_size": 40,
                "art": {},
                "extra": {},
            }
            ctx.db.sync_provider("emulation", [entry], mounted_storage_ids={"internal", "sd-1"})
            drives = [
                {
                    "id": "internal", "name": "Internal", "kind": "internal",
                    "mountPoint": str(ctx.paths.home), "gamesRoot": str(ctx.paths.games),
                    "total": 100 << 30, "free": 50 << 30, "used": 50 << 30,
                    "mounted": True, "ready": True, "removable": False,
                    "needsFormat": False, "needsMount": False, "fstype": "ext4",
                },
                {
                    "id": "sd-1", "name": "SD Card", "kind": "sdcard",
                    "mountPoint": str(sd_mount), "gamesRoot": str(sd_root),
                    "total": 100 << 30, "free": 50 << 30, "used": 50 << 30,
                    "mounted": True, "ready": True, "removable": True,
                    "needsFormat": False, "needsMount": False, "fstype": "ext4",
                },
            ]
            pending = [{
                "gameId": "emulation:game",
                "src": str(src_cue),
                "dst": str(dst_cue),
                "extras": [[str(src_bin), str(dst_bin)]],
                "provider": "emulation",
                "srcRoot": str(ctx.paths.games),
                "dstRoot": str(sd_root),
                "sourceStorageId": "internal",
                "targetStorageId": "sd-1",
                "published": [
                    {
                        "src": str(src_bin),
                        "dst": str(dst_bin),
                        "dev": cue_st.st_dev,
                        "ino": 123456,
                        "isDir": False,
                        "manifest": [{"rel": "", "type": "file", "size": 15}],
                    },
                    {
                        "src": str(src_cue),
                        "dst": str(dst_cue),
                        "dev": cue_st.st_dev,
                        "ino": cue_st.st_ino,
                        "isDir": False,
                        "manifest": [{"rel": "", "type": "file", "size": dst_cue.stat().st_size}],
                    },
                ],
            }]
            ctx.db.set_setting("storage.pendingMove", pending)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            # Both intact source files and the journal entry must be kept!
            self.assertTrue(src_cue.is_file())
            self.assertTrue(src_bin.is_file())
            self.assertEqual(len(ctx.db.setting("storage.pendingMove", [])), 1)

    def test_mount_passes_identity_token_to_helper(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, _ = self._make_ctx(Path(td))
            self.addCleanup(ctx.db.conn.close)
            ctx.mode = "console"
            drives = [
                {
                    "id": "uuid:aaaa-1111", "uuid": "aaaa-1111", "partuuid": "pu-1", "serial": "READER-SERIAL",
                    "diskSeq": "3", "partSize": 100 << 30,
                    "name": "MUDOS-SD", "kind": "sdcard", "partName": "mmcblk0p1",
                    "needsMount": True, "mounted": False, "ready": False,
                    "fstype": "ext4", "total": 100 << 30, "free": 0, "used": 0, "mountPoint": "",
                },
                {
                    "id": "part:sdzzb1", "uuid": "", "partuuid": "pu-only-2", "serial": "READER-SERIAL",
                    "diskSeq": "4", "partSize": 50 << 30,
                    "name": "MUDOS-PU", "kind": "usb", "partName": "sdzzb1",
                    "needsMount": True, "mounted": False, "ready": False,
                    "fstype": "ext4", "total": 50 << 30, "free": 0, "used": 0, "mountPoint": "",
                },
                {
                    "id": "part:sdzzc1", "uuid": "", "partuuid": "", "serial": "READER-SERIAL",
                    "diskSeq": "9", "partSize": 64000000000,
                    "name": "MUDOS-SEQ", "kind": "usb", "partName": "sdzzc1",
                    "needsMount": True, "mounted": False, "ready": False,
                    "fstype": "ext4", "total": 64000000000, "free": 0, "used": 0, "mountPoint": "",
                },
                {
                    # Only a shared card-reader serial (no UUID, PARTUUID, or diskseq) -> must refuse!
                    "id": "part:sdzzd1", "uuid": "", "partuuid": "", "serial": "READER-SERIAL",
                    "diskSeq": "", "partSize": 0,
                    "name": "MUDOS-BAD", "kind": "usb", "partName": "sdzzd1",
                    "needsMount": True, "mounted": False, "ready": False,
                    "fstype": "ext4", "total": 0, "free": 0, "used": 0, "mountPoint": "",
                },
            ]
            ctx.storage._drives_cache = drives
            ctx.storage._cache_ts = 1e12
            helper = AsyncMock(return_value="")

            async def run():
                with patch.object(ctx.storage, "_run_helper", helper), \
                     patch.object(ctx.storage, "_refresh_drives", AsyncMock(return_value=drives)), \
                     patch.object(ctx.storage, "drives", return_value=drives), \
                     patch.object(ctx.storage, "_still_there", side_effect=lambda sid: next(d for d in drives if d["id"] == sid)), \
                     patch("asyncio.sleep", AsyncMock()):
                    await ctx.storage._auto_mount_known()
                    await ctx.storage.rpc_mount("mmcblk0p1", "uuid:aaaa-1111")
                    await ctx.storage.rpc_mount("sdzzb1", "part:sdzzb1")
                    await ctx.storage.rpc_mount("sdzzc1", "part:sdzzc1")
                    with self.assertRaisesRegex(RpcError, "safely identify"):
                        await ctx.storage.rpc_mount("sdzzd1", "part:sdzzd1")

            asyncio.run(run())
            calls = [c.args[0] for c in helper.await_args_list]
            self.assertEqual(calls, [
                "storage_mount:mmcblk0p1:aaaa-1111",
                "storage_mount:sdzzb1:pu-only-2",
                "storage_mount:sdzzc1:diskseq-9-64000000000",
                "storage_mount:mmcblk0p1:aaaa-1111",
                "storage_mount:sdzzb1:pu-only-2",
                "storage_mount:sdzzc1:diskseq-9-64000000000",
            ])
            for call in calls:
                self.assertNotIn("READER-SERIAL", call)

    def test_recover_pending_moves_skips_unmounted_and_refuses_outside_roots(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, drives, src, dst, sd_root = self._setup_two_drive_game(tmp)
            dst.mkdir(parents=True)
            (dst / "game.bin").write_bytes(b"half")
            pending = [{
                "gameId": "fake:game1",
                "src": str(src),
                "dst": str(dst),
                "extras": [],
                "provider": "fake",
                "srcRoot": str(ctx.paths.games),
                "dstRoot": str(sd_root),
                "sourceStorageId": "internal",
                "targetStorageId": "sd-1",
            }]
            ctx.db.set_setting("storage.pendingMove", pending)
            # Unmounted target drive -> skip cleanly, keep entry and files.
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "is_mounted", side_effect=lambda sid: sid == "internal"):
                ctx.storage.recover_pending_moves()
            self.assertTrue(dst.exists())
            self.assertEqual(len(ctx.db.setting("storage.pendingMove", [])), 1)

            # Unsafe dst outside dest_base -> never delete it, drop bad entry.
            outside = tmp / "outside_precious"
            outside.mkdir()
            (outside / "keep.txt").write_text("safe")
            bad_pending = [{**pending[0], "dst": str(outside)}]
            ctx.db.set_setting("storage.pendingMove", bad_pending)
            with patch.object(ctx.storage, "drives", return_value=drives), \
                 patch.object(ctx.storage, "drive", side_effect=lambda sid: next((d for d in drives if d["id"] == sid), None)), \
                 patch.object(ctx.storage, "is_mounted", return_value=True):
                ctx.storage.recover_pending_moves()
            self.assertTrue((outside / "keep.txt").is_file())
            self.assertTrue((src / "game.bin").is_file())
            self.assertEqual(ctx.db.setting("storage.pendingMove", []), [])

    def test_move_blocks_non_movable_and_exposes_can_move(self):
        from mudosd.library import public_game
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, _ = self._make_ctx(tmp)
            sd = tmp / "sd"
            sd.mkdir()
            with patch("mudosd.storage._lsblk", return_value=[]):
                ctx.storage.rpc_add_folder(str(sd), "SD")
                sd_id = f"folder:{sd.resolve()}"
            for pid in ("battlenet", "flatpak"):
                entry = {
                    "key": "demo", "title": f"{pid} Demo", "platform": "linux",
                    "installed": True, "install_path": str(ctx.paths.install_root(pid) / "demo"),
                    "install_size": 100,
                }
                ctx.db.sync_provider(pid, [entry], mounted_storage_ids={"internal"})
                game = ctx.db.game(f"{pid}:demo")
                pub = public_game(game, storage=ctx.storage)
                self.assertFalse(pub["canMove"])
                self.assertTrue(pub["moveReason"])
                with self.assertRaises(RpcError):
                    ctx.storage.rpc_move_game(f"{pid}:demo", sd_id)

    def test_move_calls_after_move_and_on_base_game_moved_and_checks_disk_size(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, prov = self._make_ctx(tmp)
            sd = tmp / "sd"
            sd.mkdir()
            src = ctx.paths.install_root("fake") / "biggame"
            src.mkdir(parents=True)
            (src / "data.bin").write_bytes(b"z" * 4096)
            entry = {
                "key": "biggame", "title": "Big Game", "platform": "linux",
                "installed": True, "install_path": str(src), "install_size": 0,
            }
            prov.entries = [entry]
            ctx.db.sync_provider("fake", [entry], mounted_storage_ids={"internal"})

            after_calls = []
            base_calls = []

            async def after_move(game, old_p, new_p):
                after_calls.append((game["id"], old_p, new_p))

            class FakePorts:
                id = "ports"

                async def available(self):
                    return False, "stub"

                async def catalogue(self):
                    return []

                async def on_base_game_moved(self, old_p, new_p):
                    base_calls.append((old_p, new_p))

            prov.after_move = after_move
            ctx.library.providers["ports"] = FakePorts()

            async def run_it():
                with patch("mudosd.storage._lsblk", return_value=[]):
                    ctx.storage.rpc_add_folder(str(sd), "SD")
                    sd_id = f"folder:{sd.resolve()}"
                    # Free space smaller than actual 4096 + 128 MiB margin -> refused.
                    fake_drive = {**ctx.storage.drive(sd_id), "free": 1000}
                    with patch.object(ctx.storage, "drive", return_value=fake_drive), \
                         self.assertRaises(RpcError):
                        ctx.storage.rpc_move_game("fake:biggame", sd_id)
                    prov.entries = [{**entry, "install_path": str(sd.resolve() / "fake" / "biggame")}]
                    ctx.jobs.start()
                    job = ctx.storage.rpc_move_game("fake:biggame", sd_id)
                    for _ in range(50):
                        active = [j for j in ctx.jobs.active() if j["id"] == job["id"]]
                        if active and active[0]["state"] in ("done", "failed"):
                            break
                        await asyncio.sleep(0.05)
                    return sd_id

            sd_id = asyncio.run(run_it())
            dst = sd.resolve() / "fake" / "biggame"
            self.assertEqual(after_calls, [("fake:biggame", src.resolve(), dst)])
            self.assertEqual(base_calls, [(src.resolve(), dst)])
            self.assertEqual(ctx.db.game("fake:biggame")["storage_id"], sd_id)

    def test_ubisoft_ea_local_after_move_and_roots(self):
        from mudosd.providers.ea import EaProvider
        from mudosd.providers.local import LocalGameProvider
        from mudosd.providers.ubisoft import UbisoftProvider

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            internal = root / "internal"
            sd = root / "sd"
            for d in (internal, sd):
                (d / "local").mkdir(parents=True, exist_ok=True)
            cfg = root / "cfg"
            cfg.mkdir()

            class Paths:
                home = root
                games = internal
                def install_root(self, pid):
                    return internal / pid
                def provider_config(self, pid):
                    return cfg / pid

            ctx = type("C", (), {
                "paths": Paths(),
                "storage": type("S", (), {"provider_roots": lambda _s, pid: [internal / pid, sd / pid]})(),
            })()

            # Ubisoft after_move updates installed.json
            ubi = UbisoftProvider.__new__(UbisoftProvider)
            ubi.id = "ubisoft"
            ubi.ctx = ctx
            ubi._catalogue_cache = (999.0, [{"key": "42"}])
            ubi.client_installed = lambda: False
            ubi._save_installed({"42": {"path": str(internal / "ubisoft" / "G"), "title": "G"}})
            asyncio.run(ubi.after_move({"key": "42", "title": "G"}, internal / "ubisoft" / "G", sd / "ubisoft" / "G"))
            self.assertEqual(ubi._load_installed()["42"]["path"], str(sd / "ubisoft" / "G"))

            # EA after_move updates installed.json
            ea = EaProvider.__new__(EaProvider)
            ea.id = "ea"
            ea.ctx = ctx
            ea._catalogue_cache = (999.0, [])
            ea._invalidate_catalogue = lambda: None
            ea._save_installed({"nfs": {"path": str(internal / "ea" / "NFS"), "title": "NFS"}})
            asyncio.run(ea.after_move({"key": "nfs", "title": "NFS", "extra": {"slug": "nfs"}},
                                      internal / "ea" / "NFS", sd / "ea" / "NFS"))
            self.assertEqual(ea._load_installed()["nfs"]["path"], str(sd / "ea" / "NFS"))

            # Local discovers & resolves moved game on SD root
            game_sd = sd / "local" / "my-game"
            game_sd.mkdir(parents=True)
            (game_sd / ".mudos-local.json").write_text('{"title": "My Game", "exe": "run.sh", "platform": "linux"}')
            loc = LocalGameProvider(ctx)
            found = {k: folder for k, folder, _ in loc._games()}
            self.assertEqual(found.get("my-game"), game_sd)
            self.assertEqual(loc.game_dir("my-game"), game_sd)

    def test_uninstall_refuses_disconnected_drive(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx, prov = self._make_ctx(tmp)
            entry = {
                "key": "remote", "title": "Remote Game", "platform": "linux",
                "installed": True, "install_path": "/mnt/sd/MudosLibrary/fake/remote",
                "storage_id": "uuid:missing-sd", "install_size": 100,
            }
            ctx.db.sync_provider("fake", [entry], mounted_storage_ids={"internal"})
            prov.uninstall = AsyncMock()
            with patch.object(ctx.storage, "is_mounted", return_value=False), \
                 patch.object(ctx.storage, "drive_name", return_value="MUDOS_GAMES"), \
                 self.assertRaises(RpcError) as err:
                ctx.library.rpc_uninstall("fake:remote")
            self.assertEqual(err.exception.code, 412)
            self.assertIn("Reconnect MUDOS_GAMES", str(err.exception))
            self.assertEqual(ctx.db.game("fake:remote")["installed"], 1)
            prov.uninstall.assert_not_called()


if __name__ == "__main__":
    unittest.main()
