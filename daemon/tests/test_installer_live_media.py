"""P13 / P14: the live installer runs from RAM (copytoram), so it finds its
stick by the ISO's UUID and reads the boot payload from a fresh mount; and it
needs a charger on a device with a battery."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "builds/common"))

import mudos_recovery_media as recovery


def supplies(root: Path, **entries: dict[str, str]) -> Path:
    for name, files in entries.items():
        (root / name).mkdir(parents=True)
        for key, value in files.items():
            (root / name / key).write_text(value + "\n")
    return root


class NeedsCharger(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_steam_deck_on_battery(self):
        supplies(self.root, BAT1={"type": "Battery", "present": "1"}, ACAD={"type": "Mains", "online": "0"})
        self.assertTrue(recovery.needs_charger(self.root))

    def test_steam_deck_charging(self):
        supplies(self.root, BAT1={"type": "Battery", "present": "1"}, ACAD={"type": "Mains", "online": "1"})
        self.assertFalse(recovery.needs_charger(self.root))

    def test_usb_c_charger_counts(self):
        supplies(self.root, BAT0={"type": "Battery", "present": "1"},
                 ucsi={"type": "USB", "online": "1"})
        self.assertFalse(recovery.needs_charger(self.root))

    def test_a_pc_with_a_wireless_controller_battery_is_never_blocked(self):
        supplies(self.root, ps_controller_battery={"type": "Battery", "scope": "Device", "present": "1"})
        self.assertFalse(recovery.needs_charger(self.root))

    def test_no_power_supplies_at_all(self):
        self.assertFalse(recovery.needs_charger(self.root))
        self.assertFalse(recovery.needs_charger(self.root / "missing"))


class LiveMediaFromRam(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.etc = self.tmp / "etc"
        self.etc.mkdir()
        (self.etc / "mudos-recovery-version").write_text("v2026.12.22-dev.9\n")
        (self.etc / "mudos-recovery-paths").write_text("arch\nvmlinuz-linux\ninitramfs-linux.img\nquiet\n")
        self.stick = self.tmp / "stick"
        boot = self.stick / "arch/boot/x86_64"
        boot.mkdir(parents=True)
        (boot / "vmlinuz-linux").write_text("kernel")
        (boot / "initramfs-linux.img").write_text("initrd")
        (self.stick / "arch/x86_64").mkdir(parents=True)
        (self.stick / "arch/x86_64/airootfs.sfs").write_text("sfs on the stick")
        self.ram = self.tmp / "copytoram"
        self.ram.mkdir()
        (self.ram / "airootfs.sfs").write_text("sfs in RAM")
        self.real_path = Path

    def _path(self, value, *rest):
        mapping = {"/etc/mudos-recovery-version": self.etc / "mudos-recovery-version",
                   "/etc/mudos-recovery-paths": self.etc / "mudos-recovery-paths"}
        value = mapping.get(str(value), value)
        return self.real_path(value, *rest)

    def test_payload_reads_the_remounted_stick_and_the_ram_copy(self):
        mounts = []

        def run(argv, **_kw):
            if argv[0] == "mount":
                mounts.append(argv[-1])
                # bind the fake stick's contents into the mount point
                target = self.real_path(argv[-1])
                target.rmdir()
                target.symlink_to(self.stick)
            elif argv[0] == "umount":
                target = self.real_path(argv[-1])
                target.unlink()
                target.mkdir()
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch.object(recovery, "Path", side_effect=self._path), \
                patch.object(recovery, "LIVE_MOUNT", self.tmp / "bootmnt-gone"), \
                patch.object(recovery, "COPYTORAM", self.ram), \
                patch.object(recovery, "live_iso_device", return_value=self.real_path("/dev/sdzzx")), \
                patch.object(recovery.subprocess, "run", side_effect=run), \
                recovery.live_payload() as (version, linux, initrd, live_fs, options):
            self.assertEqual(version, "v2026.12.22-dev.9")
            self.assertEqual(linux.read_text(), "kernel")
            self.assertEqual(initrd.read_text(), "initrd")
            self.assertEqual(live_fs.read_text(), "sfs in RAM")
            self.assertEqual(options, "quiet")
        self.assertEqual(len(mounts), 1)
        self.assertFalse(self.real_path(mounts[0]).exists())     # unmounted and removed

    def test_a_disconnected_stick_says_so(self):
        with patch.object(recovery, "Path", side_effect=self._path), \
                patch.object(recovery, "LIVE_MOUNT", self.tmp / "bootmnt-gone"), \
                patch.object(recovery, "live_iso_device", return_value=None), \
                self.assertRaises(ValueError) as caught, recovery.live_payload():
            pass
        self.assertEqual(str(caught.exception), recovery.STICK_GONE)

    def test_stick_found_by_the_uuid_its_boot_entry_searched_for(self):
        cmdline = self.tmp / "cmdline"
        cmdline.write_text("archisobasedir=arch archisosearchuuid=2026-12-22-12-35-12-00 copytoram=y\n")
        by_uuid = self.tmp / "by-uuid"
        by_uuid.mkdir()
        dev = self.tmp / "sdzzc1"
        dev.write_text("")
        (by_uuid / "2026-12-22-12-35-12-00").symlink_to(dev)

        def path(value, *rest):
            value = {"/proc/cmdline": cmdline, "/dev/disk/by-uuid": by_uuid}.get(str(value), value)
            return self.real_path(value, *rest)
        with patch.object(recovery, "Path", side_effect=path):
            self.assertEqual(recovery.live_iso_device(), dev.resolve())
            (by_uuid / "2026-12-22-12-35-12-00").unlink()
            self.assertIsNone(recovery.live_iso_device())


class BootEntries(unittest.TestCase):
    def test_live_iso_boots_into_ram(self):
        script = (REPO / "builds/build-iso.sh").read_text()
        self.assertEqual(script.count("copytoram=y cow_spacesize"), 2)
        self.assertNotIn("copytoram=n cow_spacesize", script)
        # The on-disk installer's own entry stays on its disk.
        self.assertIn("copytoram=n", (REPO / "builds/common/mudos_recovery_media.py").read_text())


class CutOffImport(unittest.TestCase):
    def test_what_an_import_cut_off_by_the_power_left_goes_at_the_next(self):
        """Gigabytes on the recovery partition, which nothing removed."""
        import contextlib
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("mudos_recovery_cli", str(REPO / "system/lib/mudos-recovery"))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("mudos_recovery_cli", loader))
        loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            versions = Path(td) / "media/versions"
            (versions / ".staging-abc/v2").mkdir(parents=True)
            (versions / ".staging-abc/v2/live").write_bytes(b"x" * 100)
            (versions / "v2026.12.20").mkdir()
            source = Path(td) / "bundle"
            source.mkdir()
            (source / "live").write_text("new")
            with patch.object(mod, "profile", return_value="pc"), patch.object(mod.os, "sync"), \
                    patch.multiple(mod.recovery, validate_bundle=lambda *_a: {"files": {"live": "x"}},
                                   attr=lambda *_a: "id", get=lambda *_a: "id", rebind_bundle=lambda *_a: None,
                                   record_installation=lambda media, _root: (media / "installation.json").touch(),
                                   stage_efi=lambda *_a: None, keep_versions=lambda *_a: [],
                                   mount_partition=lambda *_a, **_k: contextlib.nullcontext(Path(td) / "media")):
                mod.import_version("disk", "device", source, "v2026.12.22")
            self.assertEqual(sorted(p.name for p in versions.iterdir()), ["v2026.12.20", "v2026.12.22"])
            self.assertTrue((Path(td) / "media/installation.json").exists())


if __name__ == "__main__":
    unittest.main()
