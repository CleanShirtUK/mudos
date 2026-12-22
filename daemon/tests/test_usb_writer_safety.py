"""P1-16 / P1-17 / P1-18: the USB writer only formats the partition it just
added, a failed seed still leaves a ready (ejected) stick, the disk written
is the one confirmed, and the staging daemon never outlives the app."""

from __future__ import annotations

import json
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"
sys.path.insert(0, str(DESKTOP))

from mudos_desktop.usb_creator import disks


def _writer():
    return runpy.run_path(str(DESKTOP / "bin/mudos-usb-writer"))


class FakeSystem:
    """subprocess.run for the writer: sfdisk tables before and after the append."""

    def __init__(self, before, after, signature=""):
        self.before, self.after, self.signature = before, after, signature
        self.appended = False
        self.calls: list[list[str]] = []

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        out = ""
        if argv[:2] == ["sfdisk", "--json"]:
            parts = self.after if self.appended else self.before
            out = json.dumps({"partitiontable": {"sectorsize": 512, "partitions": parts}})
        elif argv[:2] == ["sfdisk", "--append"]:
            self.appended = True
        elif argv[0] == "blkid":
            return SimpleNamespace(returncode=0 if self.signature else 2, stdout=self.signature, stderr="")
        return SimpleNamespace(returncode=0, stdout=out, stderr="")


ISO = [{"node": "/dev/sdx1", "start": 0, "size": 8000}, {"node": "/dev/sdx2", "start": 100, "size": 50}]


class SeedPartition(unittest.TestCase):
    def setUp(self):
        self.w = _writer()
        self.seed = Path(tempfile.mkdtemp()) / "seed.json"
        self.seed.write_text("{}")

    def _run(self, fake, tools=("sfdisk", "mkfs.vfat", "blkid", "blockdev", "udevadm"), exists=True):
        fn = self.w["write_seed_partition"]
        which = lambda name: f"/usr/bin/{name}" if name in tools else None
        with patch.object(self.w["subprocess"], "run", fake.run), \
                patch.object(self.w["shutil"], "which", which), \
                patch.object(self.w["time"], "sleep", lambda *_: None), \
                patch.object(self.w["Path"], "exists", lambda *_: exists), \
                patch.dict(fn.__globals__, {"emit": Mock()}):
            return fn("/dev/sdx", self.seed, None, iso_bytes=8000 * 512)

    def test_partprobe_missing_falls_back_and_never_formats_the_esp(self):
        # The kernel did not show the appended partition: the old code
        # formatted parts[-1], the ISO's own ESP (sdx2).
        fake = FakeSystem(ISO, ISO)
        with self.assertRaises(RuntimeError):
            self._run(fake)
        self.assertFalse(any(c[0] == "mkfs.vfat" for c in fake.calls))
        self.assertFalse(any(c[0] == "partprobe" for c in fake.calls))
        self.assertTrue(any(c[:2] == ["blockdev", "--rereadpt"] for c in fake.calls))

    def test_a_partition_with_a_file_system_is_not_formatted(self):
        fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdx3", "start": 9000, "size": 131072}], signature="vfat")
        with self.assertRaises(RuntimeError):
            self._run(fake)
        self.assertFalse(any(c[0] == "mkfs.vfat" for c in fake.calls))

    def test_overlapping_partition_is_refused(self):
        fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdx3", "start": 10, "size": 20}])
        with self.assertRaises(RuntimeError):
            self._run(fake)
        self.assertFalse(any(c[0] == "mkfs.vfat" for c in fake.calls))

    def test_the_new_partition_is_formatted(self):
        fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdx3", "start": 9000, "size": 131072}])
        with patch.object(self.w["shutil"], "copyfile"), patch.object(self.w["os"], "sync"), \
                patch.object(self.w["Path"], "rmdir"):
            self.assertTrue(self._run(fake))
        self.assertIn(["mkfs.vfat", "-F", "32", "-n", "MUDOS-SEED", "/dev/sdx3"], fake.calls)

    def test_a_failed_seed_still_ejects_a_ready_stick(self):
        w = self.w
        main = w["main"]
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"x")
        events = Mock()
        eject = Mock(return_value=True)
        argv = ["mudos-usb-writer", "--iso", str(src), "--device", "/dev/sdx", "--seed", str(self.seed)]
        with patch.object(sys, "argv", argv), patch.object(w["os"], "geteuid", return_value=0), \
                patch.object(w["os"], "sync"), \
                patch.dict(main.__globals__, {
                    "verify_usb_target": lambda *_: None, "unmount_children": lambda *_: None,
                    "write_iso": lambda *_: (1, "d"), "verify_written_iso": lambda *_: None,
                    "write_seed_partition": Mock(side_effect=FileNotFoundError("partprobe")),
                    "eject_usb": eject, "emit": events}):
            self.assertEqual(main(), 0)
        eject.assert_called_once()
        stages = [c.args[0] for c in events.call_args_list]
        self.assertIn("ISO ready; seed skipped", stages)
        self.assertEqual(stages[-1], "Done")


class ConfirmedDisk(unittest.TestCase):
    def _lsblk(self, size, serial):
        out = json.dumps({"blockdevices": [{"path": "/dev/sdx", "type": "disk", "tran": "usb", "rm": True,
                                             "hotplug": True, "size": size, "serial": serial,
                                             "mountpoint": None, "mountpoints": [None]}]})
        return lambda *a, **k: SimpleNamespace(returncode=0, stdout=out, stderr="")

    def test_writer_refuses_a_swapped_disk(self):
        w = _writer()
        verify = w["verify_usb_target"]
        with patch.object(w["subprocess"], "run", self._lsblk(16_000_000_000, "STICK1")):
            verify("/dev/sdx", 16_000_000_000, "STICK1")
            with self.assertRaises(RuntimeError):
                verify("/dev/sdx", 2_000_000_000_000, "STICK1")
            with self.assertRaises(RuntimeError):
                verify("/dev/sdx", 16_000_000_000, "BACKUP9")
            verify("/dev/sdx")       # the standalone CLI: no expectations

    def test_refused_before_writing_is_a_clean_exit(self):
        w = _writer()
        main = w["main"]
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"x")
        write = Mock()
        argv = ["mudos-usb-writer", "--iso", str(src), "--device", "/dev/sdx",
                "--expect-size", "1", "--expect-serial", ""]
        with patch.object(sys, "argv", argv), patch.object(w["os"], "geteuid", return_value=0), \
                patch.object(w["subprocess"], "run", self._lsblk(16_000_000_000, "")), \
                patch.dict(main.__globals__, {"write_iso": write, "emit": Mock()}):
            self.assertEqual(main(), 3)
        write.assert_not_called()

    def test_gui_recheck_matches_size_and_serial(self):
        d = disks.UsbDrive("/dev/sdx", "Stick", "Acme", 16_000_000_000, "usb", [], "S1")
        with patch.object(disks, "list_usb_drives", return_value=[d]):
            self.assertIsNotNone(disks.same_drive(d))
        backup = disks.UsbDrive("/dev/sdx", "Backup", "Acme", 2_000_000_000_000, "usb", ["/run/media/b"], "B9")
        with patch.object(disks, "list_usb_drives", return_value=[backup]):
            self.assertIsNone(disks.same_drive(d))
        with patch.object(disks, "list_usb_drives", return_value=[]):
            self.assertIsNone(disks.same_drive(d))
        self.assertTrue(backup.large)
        self.assertFalse(d.large)


class StagingDaemonDiesWithTheApp(unittest.TestCase):
    def test_daemon_stops_when_its_parent_is_gone(self):
        import asyncio

        from mudosd import __main__ as dmain
        stop = asyncio.Event()

        async def go():
            with patch.dict(os.environ, {"MUDOS_PARENT_PID": str(os.getppid() + 100000)}):
                task = dmain._watch_parent(stop)
            self.assertIsNotNone(task)
            await asyncio.wait_for(stop.wait(), 3)
        asyncio.run(go())

        async def same_parent():
            with patch.dict(os.environ, {"MUDOS_PARENT_PID": str(os.getppid())}):
                task = dmain._watch_parent(stop2)
            await asyncio.sleep(1.2)
            self.assertFalse(stop2.is_set())
            task.cancel()
        stop2 = asyncio.Event()
        asyncio.run(same_parent())
        with patch.dict(os.environ, {"MUDOS_PARENT_PID": ""}):
            self.assertIsNone(dmain._watch_parent(asyncio.Event()))


class StagingWipe(unittest.TestCase):
    def test_wipe_all_stops_staging_and_removes_the_home(self):
        try:
            from mudos_desktop.usb_creator import accounts
        except (ImportError, ValueError) as err:     # no GTK/Adwaita here
            self.skipTest(str(err))
        cache = Path(tempfile.mkdtemp())
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}):
            staging = accounts.StagingAccounts()
            staging.home.mkdir(parents=True)
            (staging.home / "token").write_text("secret")
            client = Mock()
            staging.client = client
            accounts.wipe_all()
            client.stop.assert_called_once()
            self.assertIsNone(staging.client)
            self.assertFalse(staging.home.exists())
            # A home left by a crash is not signed in on top of.
            staging.home.mkdir(parents=True)
            (staging.home / "old-token").write_text("stale")
            with patch.object(accounts, "DaemonClient") as dc:
                staging.start()
                dc.return_value.start.assert_called_once()
                self.assertTrue(dc.call_args.kwargs["die_with_parent"])
            from mudos_desktop.daemon import DaemonClient
            self.assertTrue(DaemonClient(Path("/x"), die_with_parent=True).die_with_parent)
            self.assertFalse((staging.home / "old-token").exists())
            staging.client = None
