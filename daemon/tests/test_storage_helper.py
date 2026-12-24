"""Exercise the root helper with fake block devices and harmless commands."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HELPER = Path(__file__).resolve().parents[2] / "system/lib/mudos-helper"


class StorageHelperTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "run/media/mudos"
        self.base.mkdir(parents=True)
        self.dev = self.root / "dev"
        self.dev.mkdir()
        for name in ("sdb", "sdb1"):
            (self.dev / name).touch()
        self.log = self.root / "commands"
        self.env = dict(os.environ, PATH=f"{self.root}:{os.environ['PATH']}",
                        LOG=str(self.log), DEV=str(self.dev), BASE=str(self.base),
                        ROOT_DISK="sda", LABEL="", MOUNTS="", EXISTING="")
        # Only substitute filesystem fixtures and the block-device test. Root
        # ownership is checked via the fake stat; no privileged command runs.
        self.script = self.root / "helper"
        self.script.write_text(HELPER.read_text()
                               .replace("/run/media", str(self.base.parent))
                               .replace("/dev/", str(self.dev) + "/")
                               .replace("/run/lock/mudos-storage.lock", str(self.root / "lock"))
                               .replace("[[ -b ", "[[ -f "))
        self.command("stat", '[[ $2 == %u ]] && echo 0 || echo 755')
        self.command("lsblk", '''
case "$*" in
    *RM,HOTPLUG*) echo "${RMHP:-0 0}";;
    *PARTTYPE*) printf '%b' "${PARTTYPES:-}";;
    *"-o FSTYPE"*) printf '%b' "${FSTYPES:-}";;
    *"-snro PATH"*) printf '%s/%s1\\n%s/%s\\n' "$DEV" "$ROOT_DISK" "$DEV" "$ROOT_DISK";;
    *PKNAME*) echo sdb;;
    *PARTLABEL*) echo "$LABEL";;
    *"-dnro MOUNTPOINTS"*) echo "$EXISTING";;
    *MOUNTPOINTS*) printf '%s\\n' "$MOUNTS";;
    *LABEL*) echo GAMES;;
    *PATH*) printf '%s/sdb\\n%s/sdb1\\n' "$DEV" "$DEV";;
esac
''')
        self.command("findmnt", '''
case "$*" in
    *"-o SOURCE"*) echo "$DEV/${ROOT_DISK}1";;
    *"-M"*) [[ -f "$LOG" ]] && grep -q '^mount ' "$LOG";;
    *) exit 1;;
esac
''')
        self.command("mountpoint", '[[ -n "$EXISTING" ]]')
        for name in ("mount", "chown", "runuser", "wipefs", "sfdisk", "parted",
                     "udevadm", "mkfs.ext4", "umount"):
            self.command(name, 'printf "%s %s\\n" "${0##*/}" "$*" >> "$LOG"')

    def command(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o755)

    def call(self, action, **env):
        return subprocess.run(["bash", str(self.script), action],
                              env=dict(self.env, **env), capture_output=True, text=True, check=False)

    def refused(self, action, message, **env):
        result = self.call(action, **env)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.log.exists(), "privileged operations ran")

    def test_invalid_devices(self):
        self.refused("storage-mount:../../sda1", "invalid partition")
        self.refused("storage-format:sdb1", "invalid block device")
        self.refused("storage-mount:sdc1", "partition not found")

    def test_system_disk_and_recovery(self):
        for action in ("storage-mount:sdb1", "storage-format:sdb"):
            self.refused(action, "system disk", ROOT_DISK="sdb")
            self.refused(action, "on-disk installer", LABEL="MUDOS-RECOVERY")

    def test_fixed_disk_with_another_os_is_never_formatted(self):
        """P1-9: Windows' ESP, MSR, recovery, NTFS or BitLocker on a fixed disk."""
        for env in ({"PARTTYPES": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b\\n"},
                    {"PARTTYPES": "E3C9E316-0B5C-4DB8-817D-F92DF00215AE\\n"},
                    {"PARTTYPES": "de94bba4-06d1-4d40-a16a-bfd50179d6ac\\n"},
                    {"FSTYPES": "vfat\\nntfs\\n"}, {"FSTYPES": "BitLocker\\n"}):
            self.refused("storage-format:sdb", "another operating system", **env)
        # A removable drive (SD card, USB stick) with NTFS is the player's to wipe.
        result = self.call("storage-format:sdb:GAMES", FSTYPES="ntfs\\n", RMHP="1 1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("wipefs", self.log.read_text())

    def test_mounts_outside_game_storage(self):
        for action in ("storage-mount:sdb1", "storage-format:sdb"):
            for target in ("/", "/boot/efi", "/home", "/var/log", "/usr", "/etc",
                           "/mnt/data", str(self.base / "GAMES") + r"\x0a/"):
                self.refused(action, "outside game storage", MOUNTS=target)

    def test_eject_checks_the_whole_disk(self):
        """P2-5: eject refuses the system disk and any mount outside game
        storage, and unmounts only game storage."""
        for dev in ("sdb", "sdb1"):
            self.refused(f"storage-eject:{dev}", "system disk", ROOT_DISK="sdb")
            self.refused(f"storage-eject:{dev}", "outside game storage", MOUNTS="/srv/data")
            self.refused(f"storage-eject:{dev}", "outside game storage",
                         MOUNTS=str(self.base / "GAMES") + r"\x0a/home")
        result = self.call("storage-eject:sdb1", MOUNTS=str(self.base / "GAMES"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), f"umount -- {self.base}/GAMES\n")

    def test_symlinks(self):
        other = self.root / "other"
        other.mkdir()
        self.base.rmdir()
        self.base.symlink_to(other)
        self.refused("storage-mount:sdb1", "refusing symlink")
        self.base.unlink()
        self.base.mkdir()
        target = self.base / "GAMES"
        target.symlink_to(other)
        self.refused("storage-mount:sdb1", "refusing storage symlink")
        self.refused("storage-format:sdb:GAMES", "refusing storage symlink")
        target.unlink()
        target.mkdir()
        (target / "MudosLibrary").symlink_to(other)
        self.refused("storage-mount:sdb1", "refusing storage symlink")
        self.refused("storage-format:sdb:GAMES", "refusing storage symlink")

    def test_mount_options_and_unprivileged_library(self):
        for action in ("storage-mount:sdb1", "storage-format:sdb:GAMES"):
            result = self.call(action)
            self.assertEqual(result.returncode, 0, result.stderr)
            log = self.log.read_text()
            self.assertIn("mount -o nosuid,nodev,noatime,exec", log)
            self.assertIn(f"chown -h mudos:mudos -- {self.base}/GAMES", log)
            self.assertNotIn("chown -R", log)
            self.assertIn("runuser -u mudos -- bash", log)
            self.log.unlink()

    def test_another_linux_system_is_never_taken_over(self):
        for at in (".", "@", "root"):
            target = self.base / "GAMES"
            release = target / at / "etc/os-release"
            self.command("mount", f'printf "mount %s\\n" "$*" >> "$LOG"; mkdir -p "{release.parent}"; '
                                  f'ln -sf ../usr/lib/os-release "{release}"')
            result = self.call("storage-mount:sdb1")
            self.assertNotEqual(result.returncode, 0, at)
            self.assertIn("another operating system", result.stderr)
            log = self.log.read_text()
            self.assertIn("umount", log)
            self.assertNotIn("chown", log)
            self.log.unlink()
            shutil.rmtree(target)

    def old_system(self, mark=None):
        """A drive with an old Linux on it; `mark`: what Mudos's marker holds."""
        target = self.base / "GAMES"
        shutil.rmtree(target, ignore_errors=True)
        self.log.unlink(missing_ok=True)
        (target / "etc").mkdir(parents=True)
        (target / "etc/os-release").touch()
        if mark is not None:
            (target / "MudosLibrary").mkdir()
            (target / "MudosLibrary/.mudos-storage.json").write_text(mark)
        return target

    def test_a_drive_mudos_already_uses_stays_usable(self):
        self.old_system('{"managedBy":"mudos","label":"GAMES"}\n')
        result = self.call("storage-mount:sdb1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("chown", self.log.read_text())
        for other in ("", "{}", '{"managedBy":"someone","label":"GAMES"}', "mudos"):
            self.old_system(other)
            self.assertNotEqual(self.call("storage-mount:sdb1").returncode, 0, other)
            self.assertNotIn("chown", self.log.read_text())
        target = self.old_system()
        (self.root / "real.json").write_text('{"managedBy":"mudos","label":"GAMES"}\n')
        (target / "MudosLibrary").mkdir()
        (target / "MudosLibrary/.mudos-storage.json").symlink_to(self.root / "real.json")
        self.assertNotEqual(self.call("storage-mount:sdb1").returncode, 0)

    def test_a_drive_is_looked_at_read_only_first(self):
        for fstype, option in (("ext4", "noload"), ("btrfs", "rescue=nologreplay"), ("xfs", "norecovery")):
            self.old_system()
            self.assertNotEqual(self.call("storage-mount:sdb1", FSTYPES=fstype).returncode, 0)
            mounts = [ln for ln in self.log.read_text().splitlines() if ln.startswith("mount ")]
            self.assertEqual(len(mounts), 1)
            self.assertIn(f"mount -o ro,nosuid,nodev,noexec,{option} ", mounts[0])

    def test_a_drive_already_mounted_is_looked_at_too(self):
        target = self.old_system()
        result = self.call("storage-mount:sdb1", MOUNTS=str(target), EXISTING=str(target))
        self.assertIn("another operating system", result.stderr)
        self.assertFalse(self.log.exists(), "it was changed or unmounted")

    def test_existing_mount_is_remounted_safely(self):
        target = self.base / "GAMES"
        target.mkdir()
        result = self.call("storage-mount:sdb1", MOUNTS=str(target), EXISTING=str(target))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mount -o remount,nosuid,nodev,noatime,exec", self.log.read_text())
