"""P1-16 / P1-17 / P1-18: the USB writer only formats the partition it just
added, a failed seed still leaves a ready (ejected) stick, the disk written
is the one confirmed, and the staging daemon never outlives the app."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import runpy
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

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


ISO = [{"node": "/dev/sdzzx1", "start": 0, "size": 8000}, {"node": "/dev/sdzzx2", "start": 100, "size": 50}]


class SeedPartition(unittest.TestCase):
    def setUp(self):
        self.w = _writer()
        self.seed = Path(tempfile.mkdtemp()) / "seed.json"
        self.seed.write_text("{}")

    def _run(self, fake, tools=("sfdisk", "mkfs.vfat", "wipefs", "blockdev", "udevadm"), exists=True,
             extent=None):
        fn = self.w["write_seed_partition"]
        which = lambda name: f"/usr/bin/{name}" if name in tools else None

        def kernel_extent(node):
            if extent is not None:
                return extent
            for p in fake.after if fake.appended else fake.before:
                if p["node"] == node:
                    return (p["start"], p["size"])
            return None
        with patch.object(self.w["subprocess"], "run", fake.run), \
                patch.object(self.w["shutil"], "which", which), \
                patch.object(self.w["time"], "sleep", lambda *_: None), \
                patch.object(self.w["Path"], "exists", lambda *_: exists), \
                patch.dict(fn.__globals__, {"emit": Mock(), "kernel_extent": kernel_extent}):
            return fn("/dev/sdzzx", self.seed, None, iso_bytes=8000 * 512)

    def test_partprobe_missing_falls_back_and_never_formats_the_esp(self):
        # The kernel did not show the appended partition: the old code
        # formatted parts[-1], the ISO's own ESP (sdzzx2).
        fake = FakeSystem(ISO, ISO)
        with self.assertRaises(RuntimeError):
            self._run(fake)
        self.assertFalse(any(c[0] == "mkfs.vfat" for c in fake.calls))
        self.assertFalse(any(c[0] == "partprobe" for c in fake.calls))
        self.assertTrue(any(c[:2] == ["blockdev", "--rereadpt"] for c in fake.calls))

    def test_a_stale_seed_file_system_is_wiped_then_formatted(self):
        # B27: a rewritten stick keeps the last write's MUDOS-SEED bytes past
        # the ISO; the new partition lands on them. They are wiped, not refused.
        fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdzzx3", "start": 9000, "size": 131072}], signature="vfat")
        with patch.object(self.w["os"], "sync"), patch.object(self.w["Path"], "rmdir"):
            self.assertTrue(self._run(fake))
        wipe = fake.calls.index(["wipefs", "--all", "--quiet", "/dev/sdzzx3"])
        mkfs = fake.calls.index(["mkfs.vfat", "-F", "32", "-n", "MUDOS-SEED", "/dev/sdzzx3"])
        self.assertLess(wipe, mkfs)

    def test_a_node_the_kernel_places_elsewhere_is_not_touched(self):
        # The kernel's sdzzx3 is an older partition (table not re-read): refused.
        fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdzzx3", "start": 9000, "size": 131072}])
        with self.assertRaises(RuntimeError):
            self._run(fake, extent=(9500, 131072))
        self.assertFalse(any(c[0] in ("wipefs", "mkfs.vfat") for c in fake.calls))

    def test_overlapping_partition_is_refused(self):
        fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdzzx3", "start": 10, "size": 20}])
        with self.assertRaises(RuntimeError):
            self._run(fake)
        self.assertFalse(any(c[0] == "mkfs.vfat" for c in fake.calls))

    def test_the_new_partition_is_formatted(self):
        fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdzzx3", "start": 9000, "size": 131072}])
        with patch.object(self.w["shutil"], "copyfile"), patch.object(self.w["os"], "sync"), \
                patch.object(self.w["Path"], "rmdir"):
            self.assertTrue(self._run(fake))
        self.assertIn(["mkfs.vfat", "-F", "32", "-n", "MUDOS-SEED", "/dev/sdzzx3"], fake.calls)
        self.assertEqual(next(c for c in fake.calls if c[0] == "mount")[:4], ["mount", "-t", "vfat", "/dev/sdzzx3"])

    def test_a_failed_seed_still_ejects_a_ready_stick(self):
        w = self.w
        main = w["main"]
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"x")
        events = Mock()
        eject = Mock(return_value=True)
        argv = ["mudos-usb-writer", "--iso", str(src), "--device", "/dev/sdzzx", "--seed", str(self.seed)]
        with patch.object(sys, "argv", argv), patch.object(w["os"], "geteuid", return_value=0), \
                patch.object(w["os"], "sync"), \
                patch.dict(main.__globals__, {
                    "check_image": lambda *_: None, "verify_usb_target": lambda *_: None, "unmount_children": lambda *a, **k: None,
                    "open_target": lambda *_: os.open(os.devnull, os.O_RDWR),
                    "write_iso": lambda *_: (1, "d"), "verify_written_iso": lambda *a, **k: None,
                    "write_seed_partition": Mock(side_effect=FileNotFoundError("partprobe")),
                    "eject_usb": eject, "emit": events}):
            self.assertEqual(main(), 0)
        eject.assert_called_once()
        stages = [c.args[0] for c in events.call_args_list]
        self.assertIn("ISO ready; seed skipped", stages)
        self.assertEqual(stages[-1], "Done")
        self.assertIn("Wi-Fi and settings could not be added", events.call_args.args[2])


class ConfirmedDisk(unittest.TestCase):
    def _lsblk(self, size, serial):
        out = json.dumps({"blockdevices": [{"path": "/dev/sdzzx", "type": "disk", "tran": "usb", "rm": True,
                                             "hotplug": True, "size": size, "serial": serial,
                                             "mountpoint": None, "mountpoints": [None]}]})
        return lambda *a, **k: SimpleNamespace(returncode=0, stdout=out, stderr="")

    def test_writer_refuses_a_swapped_disk(self):
        w = _writer()
        verify = w["verify_usb_target"]
        with patch.object(w["subprocess"], "run", self._lsblk(16_000_000_000, "STICK1")):
            verify("/dev/sdzzx", 16_000_000_000, "STICK1")
            with self.assertRaises(RuntimeError):
                verify("/dev/sdzzx", 2_000_000_000_000, "STICK1")
            with self.assertRaises(RuntimeError):
                verify("/dev/sdzzx", 16_000_000_000, "BACKUP9")
            verify("/dev/sdzzx")       # the standalone CLI: no expectations

    def test_refused_before_writing_is_a_clean_exit(self):
        w = _writer()
        main = w["main"]
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"x")
        write = Mock()
        argv = ["mudos-usb-writer", "--iso", str(src), "--device", "/dev/sdzzx",
                "--expect-size", "1", "--expect-serial", ""]
        with patch.object(sys, "argv", argv), patch.object(w["os"], "geteuid", return_value=0), \
                patch.object(w["subprocess"], "run", self._lsblk(16_000_000_000, "")), \
                patch.dict(main.__globals__, {"write_iso": write, "emit": Mock(), "check_image": Mock()}):
            self.assertEqual(main(), 3)
        write.assert_not_called()

    def test_a_stick_swapped_during_the_scan_is_not_listed_under_the_old_description(self):
        out = json.dumps({"blockdevices": [{"name": "sdzzx", "path": "/dev/sdzzx", "type": "disk", "tran": "usb",
                                            "size": 16_000_000_000, "serial": "S1"}]})
        for numbers, listed in ((["7", "7"], 1), (["7", "8"], 0), (["7", ""], 0)):
            with patch.object(disks.os, "listdir", return_value=["sdzzx"]), \
                    patch.object(disks, "_diskseq", side_effect=numbers), \
                    patch.object(disks.subprocess, "run", return_value=SimpleNamespace(stdout=out)):
                self.assertEqual(len(disks.list_usb_drives()), listed, numbers)

    def test_a_serial_that_looks_like_an_option_is_still_a_serial(self):
        """Both windows pass it on as one argument: "-ABC" on its own was
        taken for an option, and the drive refused."""
        for source in ("desktop/mudos_desktop/usb_creator/view.py", "builds/common/mudos-installer-ui"):
            text = (Path(__file__).resolve().parents[2] / source).read_text()
            self.assertIn('"--expect-serial=" + ', text)
            self.assertNotIn('"--expect-serial",', text)

    def test_gui_recheck_matches_size_and_serial(self):
        d = disks.UsbDrive("/dev/sdzzx", "Stick", "Acme", 16_000_000_000, "usb", [], "S1")
        with patch.object(disks, "list_usb_drives", return_value=[d]):
            self.assertIsNotNone(disks.same_drive(d))
        backup = disks.UsbDrive("/dev/sdzzx", "Backup", "Acme", 2_000_000_000_000, "usb", ["/run/media/b"], "B9")
        with patch.object(disks, "list_usb_drives", return_value=[backup]):
            self.assertIsNone(disks.same_drive(d))
        with patch.object(disks, "list_usb_drives", return_value=[]):
            self.assertIsNone(disks.same_drive(d))
        swapped = disks.UsbDrive("/dev/sdzzx", "Stick", "Acme", 16_000_000_000, "usb", [], "S1", "9")
        with patch.object(disks, "list_usb_drives", return_value=[swapped]):
            self.assertIsNone(disks.same_drive(d))
        self.assertTrue(backup.large)
        self.assertFalse(d.large)


class SwappedDisk(unittest.TestCase):
    """The same model and size, no serial number, the same name: only the
    kernel's disk number differs."""

    def test_nothing_is_touched_when_the_number_differs(self):
        w = _writer()
        main = w["main"]
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"x")
        unmount, opened = Mock(), Mock()
        for asked, said in (("6", "not the drive you confirmed"), ("", "cannot tell")):
            argv = ["w", "--iso", str(src), "--device", os.devnull, "--expect-diskseq", asked]
            with patch.object(sys, "argv", argv), patch.object(w["os"], "geteuid", return_value=0), \
                    contextlib.redirect_stderr(io.StringIO()) as err, \
                    patch.dict(main.__globals__, {
                        "check_image": Mock(), "verify_usb_target": lambda *_: os.stat(os.devnull).st_rdev,
                        "disk_seq": lambda _r: "7", "unmount_children": unmount, "open_target": opened, "emit": Mock()}):
                self.assertEqual(main(), 3)
            self.assertIn(said, err.getvalue())
        unmount.assert_not_called()
        opened.assert_not_called()

    def test_swapped_while_the_seed_is_added(self):
        """Every step that changes the disk asks first."""
        w = _writer()
        fn = w["write_seed_partition"]
        changing = (["sfdisk", "--append"], ["wipefs", "--all"], ["mkfs.vfat", "-F"], ["mount", "-t"])
        for stop in range(4):
            fake = FakeSystem(ISO, ISO + [{"node": "/dev/sdzzx3", "start": 9000, "size": 131072}])
            asked = []

            def same():
                asked.append(1)
                if len(asked) > stop:
                    raise RuntimeError("not the drive you confirmed any more")
            with patch.object(w["subprocess"], "run", fake.run), \
                    patch.object(w["shutil"], "which", lambda n: f"/usr/bin/{n}"), \
                    patch.object(w["Path"], "exists", lambda *_: True), patch.object(w["os"], "sync"), \
                    patch.dict(fn.__globals__, {"emit": Mock(), "kernel_extent": lambda _n: (9000, 131072)}), \
                    self.assertRaisesRegex(RuntimeError, "not the drive"):
                fn("/dev/sdzzx", b"{}", None, 0, same)
            did = [c for c in changing if any(call[:2] == c for call in fake.calls)]
            self.assertEqual(did, list(changing[:stop]))

    def test_another_drive_is_not_ejected(self):
        w = _writer()
        main = w["main"]
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"x")
        seqs = iter(["7", "7", "8"])
        eject = Mock()
        with patch.object(sys, "argv", ["w", "--iso", str(src), "--device", os.devnull, "--expect-diskseq", "7"]), \
                patch.object(w["os"], "geteuid", return_value=0), patch.object(w["os"], "sync"), \
                patch.dict(main.__globals__, {
                    "check_image": Mock(), "check_fits": Mock(), "disk_seq": lambda _r: next(seqs),
                    "verify_usb_target": lambda *_: os.stat(os.devnull).st_rdev, "unmount_children": Mock(),
                    "open_target": lambda *_: os.open(os.devnull, os.O_RDWR), "write_iso": lambda *_: (1, "d"),
                    "verify_written_iso": Mock(), "eject_usb": eject, "emit": Mock()}):
            self.assertEqual(main(), 0)
        eject.assert_not_called()


class WrongImageOrDrive(unittest.TestCase):
    """The drive is whole after a refusal: it was erased first, and only then
    did the write fail (or "succeed" with half an image)."""

    def write(self, image: bytes, drive: int, *extra, during=None):
        w = _writer()
        main = w["main"]
        folder = Path(tempfile.mkdtemp())
        (folder / "a.iso").write_bytes(image)
        target = folder / "drive"
        target.write_bytes(b"P" * drive)
        argv = ["mudos-usb-writer", "--iso", str(folder / "a.iso"), "--device", str(target), *extra]
        if during:
            during = lambda stage, *_: stage.startswith("Flashing") and (folder / "a.iso").write_bytes(image[::-1])
        with patch.object(sys, "argv", argv), patch.object(w["os"], "geteuid", return_value=0), \
                contextlib.redirect_stderr(io.StringIO()) as err, \
                patch.dict(main.__globals__, {
                    "verify_usb_target": lambda *_: None, "unmount_children": lambda *a, **k: None,
                    "open_target": lambda path, _r: os.open(path, os.O_RDWR), "emit": during or Mock(),
                    "eject_usb": lambda _d: True}):
            rc = main()
        return rc, err.getvalue(), target.read_bytes() == b"P" * drive

    def image(self, size=1 << 20, claimed=0, name=b"MUDOS_PC"):
        data = bytearray(size)
        data[32768:32775] = b"\x01CD001\x01"
        data[510:512] = b"\x55\xaa"
        data[34816:34823] = b"\x00CD001\x01"
        data[34823:34846] = b"EL TORITO SPECIFICATION"
        data[34887:34891] = (20).to_bytes(4, "little")
        data[40960:40992] = b"\x01" + bytes(29) + b"\x55\xaa"
        data[32808:32840] = name.ljust(32)
        data[32848:32852] = ((claimed or size) // 2048).to_bytes(4, "little")
        return bytes(data)

    def test_refused_with_the_drive_untouched(self):
        for image, drive, said in ((self.image(3 << 20), 1 << 20, "too small"),
                                   (self.image(claimed=2 << 20), 4 << 20, "incomplete"),
                                   (self.image(name=b"WINDOWS"), 4 << 20, "not a Mudos image"),
                                   (b"x", 4 << 20, "not a Mudos image")):
            rc, err, untouched = self.write(image, drive)
            self.assertEqual((rc, untouched), (3, True), said)
            self.assertIn(said, err)

    def test_a_name_and_a_signature_do_not_make_an_image(self):
        whole = self.image()
        for at, said in ((510, "damaged"), (34823, "damaged"), (40990, "damaged"), (32768, "not a Mudos image"),
                         (slice(32848, 32852), "not a Mudos image")):
            broken = bytearray(whole)
            broken[at] = 0 if isinstance(at, int) and at != 32768 else 9 if at == 32768 else bytes(4)
            rc, err, untouched = self.write(bytes(broken), 4 << 20)
            self.assertEqual((rc, untouched), (3, True), at)
            self.assertIn(said, err)

    def test_an_image_that_changes_while_it_is_written_is_not_called_ready(self):
        rc, err, _ = self.write(self.image(), 4 << 20, during=True)
        self.assertEqual(rc, 1)
        self.assertIn("changed while it was being written", err)

    def test_a_download_is_checked_as_it_is_written(self):
        import hashlib
        image = self.image()
        good = hashlib.sha256(image).hexdigest()
        self.assertEqual(self.write(image, 4 << 20, "--expect-sha256", good)[0], 0)
        rc, err, _ = self.write(image, 4 << 20, "--expect-sha256", "0" * 64)
        self.assertEqual(rc, 1)
        self.assertIn("changed on this PC", err)

    def test_accounts_the_console_would_refuse_leave_the_drive_whole(self):
        """9 MiB were written to the stick; the installer then ignored them."""
        folder = Path(tempfile.mkdtemp())
        for option, limit in (("--accounts", 8 << 20), ("--seed", 1 << 20)):
            (folder / "f").write_bytes(b" " * (limit + 1))
            rc, err, untouched = self.write(self.image(), 4 << 20, option, str(folder / "f"))
            self.assertEqual((rc, untouched), (3, True), option)
            self.assertIn("too big", err)

    def test_every_side_has_the_same_limits(self):
        repo = DESKTOP.parent
        for name in ("MAX_SEED_BYTES", "MAX_ACCOUNTS_BYTES"):
            said = {re.search(rf"^{name} = (.+?)(?:  .*)?$", (repo / f).read_text(), re.M)[1] for f in
                    ("desktop/bin/mudos-usb-writer", "builds/common/mudos-live-installer", "builds/common/mudos-seed-apply")}
            self.assertEqual(len(said), 1, name)
        view = (DESKTOP / "mudos_desktop/usb_creator/view.py").read_text()
        self.assertIn("MAX_ACCOUNTS_BYTES = 8 << 20", view)

    def test_a_whole_image_is_written(self):
        rc, err, untouched = self.write(self.image(), 4 << 20)
        self.assertEqual((rc, err, untouched), (0, "", False))

    def test_a_failure_while_writing_is_one_plain_line(self):
        self.failure_reads(RuntimeError("USB drive disconnected."), "USB drive disconnected.")
        self.failure_reads(OSError(5, "Input/output error"), "[Errno 5] Input/output error.")

    def failure_reads(self, failure, said):
        w = _writer()
        main = w["main"]
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"x")
        # Without what other tests left open: Python would warn about it in stderr.
        with warnings.catch_warnings(action="ignore", category=ResourceWarning), \
                patch.object(sys, "argv", ["w", "--iso", str(src), "--device", "/dev/sdzzx"]), \
                patch.object(w["os"], "geteuid", return_value=0), contextlib.redirect_stderr(io.StringIO()) as err, \
                patch.dict(main.__globals__, {
                    "check_image": Mock(), "check_fits": Mock(), "verify_usb_target": lambda *_: None,
                    "unmount_children": Mock(), "open_target": lambda *_: os.open(os.devnull, os.O_RDWR),
                    "write_iso": Mock(side_effect=failure), "emit": Mock()}):
            self.assertEqual(main(), 1)
        self.assertEqual(err.getvalue(), f"{said} Create the stick again before using it.\n")


class RootOnlyForTheDisk(unittest.TestCase):
    """P2-2: inputs are opened as the pkexec caller, the device once and
    exclusively, a busy partition is a refusal, and no cached authorisation."""

    def test_inputs_are_opened_with_the_callers_rights(self):
        w = _writer()
        src = Path(tempfile.mkdtemp()) / "a.iso"
        src.write_bytes(b"iso")
        order = []
        fake_os = w["os"]
        user = SimpleNamespace(pw_name="someone", pw_uid=1000, pw_gid=1000)
        with patch.dict(os.environ, {"PKEXEC_UID": "1000"}), \
                patch.object(fake_os, "geteuid", return_value=0), \
                patch.object(fake_os, "getgroups", return_value=[0]), \
                patch.object(fake_os, "getgrouplist", return_value=[1000, 998]), \
                patch.object(fake_os, "setgroups", side_effect=lambda g: order.append(("groups", g))), \
                patch.object(fake_os, "setegid", side_effect=lambda g: order.append(("egid", g))), \
                patch.object(fake_os, "seteuid", side_effect=lambda u: order.append(("euid", u))), \
                patch("pwd.getpwuid", return_value=user):
            fd = w["open_as_caller"](str(src))
            os.close(fd)
        self.assertEqual(order, [("groups", [1000, 998]), ("egid", 1000), ("euid", 1000),
                                 ("euid", 0), ("egid", 0), ("groups", [0])])

    def test_a_directory_or_device_is_not_an_input(self):
        w = _writer()
        with self.assertRaises(RuntimeError):
            w["open_as_caller"](tempfile.mkdtemp())

    def test_target_must_be_the_checked_block_device(self):
        w = _writer()
        plain = Path(tempfile.mkdtemp()) / "not-a-disk"
        plain.write_bytes(b"")
        with self.assertRaises(RuntimeError):
            w["open_target"](str(plain), None)
        with self.assertRaises(RuntimeError):
            w["open_target"]("/nonexistent/sdzzx", None)

    def test_lsblk_device_number_is_returned(self):
        w = _writer()
        out = json.dumps({"blockdevices": [{"path": "/dev/sdzzx", "type": "disk", "tran": "usb", "rm": True,
                                             "hotplug": True, "size": 1, "serial": "S", "maj:min": "8:16",
                                             "mountpoint": None, "mountpoints": [None]}]})
        with patch.object(w["subprocess"], "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=out)):
            self.assertEqual(w["verify_usb_target"]("/dev/sdzzx"), os.makedev(8, 16))

    def test_busy_partition_refuses_instead_of_lazy_unmount(self):
        w = _writer()
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            if argv[0] == "lsblk":
                return SimpleNamespace(returncode=0, stdout="/dev/sdzzx1 /run/media/u/STICK\n")
            return SimpleNamespace(returncode=32 if argv[:1] == ["umount"] else 0, stdout="")

        with patch.object(w["subprocess"], "run", run), patch.object(w["time"], "sleep"):
            with self.assertRaises(RuntimeError):
                w["unmount_children"]("/dev/sdzzx", lazy=False)
            self.assertNotIn(["umount", "-l", "/dev/sdzzx1"], calls)
            w["unmount_children"]("/dev/sdzzx")          # the final eject may detach lazily
            self.assertIn(["umount", "-l", "/dev/sdzzx1"], calls)

    def test_policy_does_not_keep_the_authorisation(self):
        policy = (DESKTOP / "data/org.mudos.usbwriter.policy").read_text()
        self.assertNotIn("auth_admin_keep", policy)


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
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}), \
                patch.object(accounts, "_home_claimed", False):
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

    def _accounts(self):
        try:
            from mudos_desktop.usb_creator import accounts
        except (ImportError, ValueError) as err:     # no GTK/Adwaita here
            self.skipTest(str(err))
        return accounts

    def test_starting_again_after_a_write_keeps_the_sign_ins(self):
        # B28: collect() stops the daemon for the write; a write that did not
        # take the sign-ins starts it again (resume), which wiped them.
        accounts = self._accounts()
        cache = Path(tempfile.mkdtemp())
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}), \
                patch.object(accounts, "_home_claimed", False), \
                patch.object(accounts, "DaemonClient"):
            staging = accounts.StagingAccounts()
            staging.start()
            (staging.home / "token").write_text("signed in")
            staging.stop()                      # collect() before the write
            staging.start()                     # resume() after it
            self.assertTrue((staging.home / "token").exists())
            staging.client = None

    def test_uat_keep_setting_keeps_the_staging_home(self):
        accounts = self._accounts()
        cache = Path(tempfile.mkdtemp())
        env = {"XDG_CACHE_HOME": str(cache), accounts.KEEP_ENV: "1"}
        with patch.dict(os.environ, env), patch.object(accounts, "_home_claimed", False), \
                patch.object(accounts, "DaemonClient"):
            staging = accounts.StagingAccounts()
            staging.home.mkdir(parents=True)
            (staging.home / "token").write_text("restored")
            staging.start()                     # not treated as a crash's leftover
            staging.wipe()                      # after a write
            accounts.wipe_all()                 # on close
            self.assertTrue((staging.home / "token").exists())
            staging.client = None
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}):
            os.environ.pop(accounts.KEEP_ENV, None)
            accounts.wipe_all()
            self.assertFalse(staging.home.exists())
