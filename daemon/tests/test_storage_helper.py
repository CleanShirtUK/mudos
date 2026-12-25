"""Exercise the root helper with fake block devices and harmless commands."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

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
        for name in ("sdzzb", "sdzzb1"):
            (self.dev / name).touch()
        self.log = self.root / "commands"
        self.env = dict(os.environ, PATH=disk_guard.safe_path(self.root),
                        LOG=str(self.log), DEV=str(self.dev), BASE=str(self.base),
                        ROOT_DISK="sdzza", LABEL="", MOUNTS="", EXISTING="", UUID="1a2b-3c4d")
        # Only substitute filesystem fixtures and the block-device test. Root
        # ownership is checked via the fake stat; no privileged command runs.
        self.script = self.root / "helper"
        self.script.write_text(HELPER.read_text()
                               .replace("/run/media", str(self.base.parent))
                               .replace("/dev/", str(self.dev) + "/")
                               .replace("/run/lock/mudos-storage.lock", str(self.root / "lock"))
                               .replace("/run/mudos-look.", str(self.root / "look."))
                               .replace("/sys/block/", str(self.root) + "/seq/")
                               .replace("[[ -b ", "[[ -f "))
        self.seq = self.root / "seq/sdzzb/diskseq"
        self.seq.parent.mkdir(parents=True)
        self.seq.write_text("7\n")
        (self.seq.parent / "size").write_text("2048\n")        # sectors: 1 MiB
        self.command("blkid", "exit 2")
        self.command("partprobe", "exit 1")
        self.command("sync", "exit 0")
        self.command("stat", 'case $2 in %u) echo 0;; %i) echo "${INODE:-256}";; *) echo 755;; esac')
        self.command("lsblk", '''
case "$*" in
    *RM,HOTPLUG*) echo "${RMHP:-0 0}";;
    *PARTTYPE*) printf '%b' "${PARTTYPES:-}";;
    *"-o FSTYPE"*) printf '%b' "${FSTYPES:-}";;
    *"-snro PATH"*) printf '%s/%s1\\n%s/%s\\n' "$DEV" "$ROOT_DISK" "$DEV" "$ROOT_DISK";;
    *PKNAME*) echo sdzzb;;
    *PARTLABEL*) echo "$LABEL";;
    *PARTUUID*) echo "${PARTUUID:-}";;
    *"-o UUID"*) echo "${UUID:-}";;
    *DISKSEQ*) echo "${DISKSEQ:-}";;
    *"-b -o SIZE"*) echo "${PART_SIZE:-}";;
    *SERIAL*) if [[ "$*" == *"sdzzb1"* ]]; then echo "${PART_SERIAL:-}"; else echo "${SERIAL:-}"; fi;;
    *"-dnro MOUNTPOINTS"*) echo "$EXISTING";;
    *MOUNTPOINTS*) printf '%s\\n' "$MOUNTS";;
    *LABEL*) echo GAMES;;
    *PATH*) printf '%s/sdzzb\\n%s/sdzzb1\\n' "$DEV" "$DEV";;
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
        if action.startswith("storage-format:"):        # as the daemon asks: <disk>:<label>:<size>:<number>
            dev, _, label = action.removeprefix("storage-format:").partition(":")
            action = f"storage-format:{dev}:{label or 'MUDOS_GAMES'}:{env.pop('SIZE', '1048576')}:{env.pop('SEQ', '7')}"
        elif action == "storage-mount:sdzzb1":
            action = "storage-mount:sdzzb1:1a2b-3c4d"
        return subprocess.run(["bash", str(self.script), action],
                              env=dict(self.env, **env), capture_output=True, text=True, check=False)

    def refused(self, action, message, **env):
        result = self.call(action, **env)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertFalse(self.log.exists(), "privileged operations ran")

    def test_invalid_devices(self):
        self.refused("storage-mount:../../sdzza1", "invalid partition")
        self.refused("storage-format:sdzzb1", "invalid block device")
        self.refused("storage-mount:sdzzc1:1a2b-3c4d", "partition not found")

    def test_system_disk_and_recovery(self):
        for action in ("storage-mount:sdzzb1", "storage-format:sdzzb"):
            self.refused(action, "system disk", ROOT_DISK="sdzzb")
            self.refused(action, "on-disk installer", LABEL="MUDOS-RECOVERY")

    def test_fixed_disk_with_another_os_is_never_formatted(self):
        """P1-9: Windows' ESP, MSR, recovery, NTFS or BitLocker on a fixed disk."""
        for env in ({"PARTTYPES": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b\\n"},
                    {"PARTTYPES": "E3C9E316-0B5C-4DB8-817D-F92DF00215AE\\n"},
                    {"PARTTYPES": "de94bba4-06d1-4d40-a16a-bfd50179d6ac\\n"},
                    {"FSTYPES": "vfat\\nntfs\\n"}, {"FSTYPES": "BitLocker\\n"}):
            self.refused("storage-format:sdzzb", "another operating system", **env)
        # A removable drive (SD card, USB stick) with NTFS is the player's to wipe.
        result = self.call("storage-format:sdzzb:GAMES", FSTYPES="ntfs\\n", RMHP="1 1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("wipefs", self.log.read_text())

    def test_mounts_outside_game_storage(self):
        for action in ("storage-mount:sdzzb1", "storage-format:sdzzb"):
            for target in ("/", "/boot/efi", "/home", "/var/log", "/usr", "/etc",
                           "/mnt/data", str(self.base / "GAMES") + r"\x0a/"):
                self.refused(action, "outside game storage", MOUNTS=target)

    def test_eject_checks_the_whole_disk(self):
        """P2-5: eject refuses the system disk and any mount outside game
        storage, and unmounts only game storage."""
        for dev in ("sdzzb", "sdzzb1"):
            self.refused(f"storage-eject:{dev}", "system disk", ROOT_DISK="sdzzb")
            self.refused(f"storage-eject:{dev}", "outside game storage", MOUNTS="/srv/data")
            self.refused(f"storage-eject:{dev}", "outside game storage",
                         MOUNTS=str(self.base / "GAMES") + r"\x0a/home")
        result = self.call("storage-eject:sdzzb1", MOUNTS=str(self.base / "GAMES"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), f"umount -- {self.base}/GAMES\n")

    def test_symlinks(self):
        other = self.root / "other"
        other.mkdir()
        self.base.rmdir()
        self.base.symlink_to(other)
        self.refused("storage-mount:sdzzb1", "refusing symlink")
        self.base.unlink()
        self.base.mkdir()
        target = self.base / "GAMES"
        target.symlink_to(other)
        self.refused("storage-mount:sdzzb1", "refusing storage symlink")
        self.refused("storage-format:sdzzb:GAMES", "refusing storage symlink")
        target.unlink()
        target.mkdir()
        (target / "MudosLibrary").symlink_to(other)
        self.refused("storage-mount:sdzzb1", "refusing storage symlink")
        self.refused("storage-format:sdzzb:GAMES", "refusing storage symlink")

    def test_mount_options_and_unprivileged_library(self):
        for action in ("storage-mount:sdzzb1", "storage-format:sdzzb:GAMES"):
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
            self.command("mount", f'printf "mount %s\\n" "$*" >> "$LOG"; mkdir -p "{release.parent}" "{release.parent.parent}/usr/bin"; '
                                  f'ln -sf ../usr/lib/os-release "{release}"')
            result = self.call("storage-mount:sdzzb1")
            self.assertNotEqual(result.returncode, 0, at)
            self.assertIn("another operating system", result.stderr)
            log = self.log.read_text()
            self.assertIn("umount", log)
            self.assertNotIn("chown", log)
            self.log.unlink()
            shutil.rmtree(target)

    def test_a_backup_folder_is_not_a_system(self):
        """Copies of /root or /etc, or a plain folder that only has the name
        of a system's subvolume."""
        for made, inode in (("root/etc/fstab", "256"), ("etc/fstab", "256"), ("etc/os-release", "256"),
                            ("root/etc/os-release root/usr/bin/ls", "4711")):
            target = self.base / "GAMES"
            for name in made.split():
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                (target / name).touch()
            result = self.call("storage-mount:sdzzb1", INODE=inode)
            self.assertEqual(result.returncode, 0, f"{made}: {result.stderr}")
            shutil.rmtree(target)

    def test_a_fixed_disk_with_linux_is_never_formatted(self):
        """It was wiped first and looked at afterwards."""
        look = {"FSTYPES": "btrfs\\n"}
        for at, mark in (("", False), ("/@", False), ("/root", False), ("", True)):
            self.command("mount", f"""printf 'mount %s\\n' "$*" >> "$LOG"
at="${{@: -1}}{at}"; mkdir -p "$at/etc" "$at/usr/bin"; touch "$at/etc/os-release"
{'mkdir "$at/MudosLibrary"; echo \'{"managedBy":"mudos","label":"X"}\' > "$at/MudosLibrary/.mudos-storage.json"'
 if mark else ''}""")
            result = self.call("storage-format:sdzzb:GAMES", **look)
            self.assertNotEqual(result.returncode, 0, at)
            self.assertIn("another operating system", result.stderr)
            log = self.log.read_text().splitlines()
            self.assertEqual([ln.split()[0] for ln in log], ["mount", "umount"], at)
            self.assertIn("mount -o ro,", log[0])
            self.log.unlink()
        # Not readable: not known to be empty, so not wiped.
        self.command("mount", 'printf "mount %s\\n" "$*" >> "$LOG"; exit 32')
        self.assertIn("could not be checked", self.call("storage-format:sdzzb:GAMES", **look).stderr)
        self.assertNotIn("wipefs", self.log.read_text())
        for fstype in ("crypto_LUKS", "LVM2_member"):
            self.assertIn("another operating", self.call("storage-format:sdzzb:GAMES", FSTYPES=fstype + "\\n").stderr)

    def test_a_mounted_game_drive_can_be_formatted_again(self):
        """It cannot be mounted a second time read-only: looked at in place."""
        target = self.base / "GAMES"
        target.mkdir()
        self.command("mount", """printf 'mount %s\\n' "$*" >> "$LOG"; [[ "$*" != *" ro,"* ]]""")
        env = {"FSTYPES": "ext4\\n", "EXISTING": str(target)}
        # (the fake unmount leaves it mounted, so it stops after the look)
        self.assertIn("already occupied", self.call("storage-format:sdzzb:GAMES", **env).stderr)
        self.old_system()
        self.assertIn("another operating system", self.call("storage-format:sdzzb:GAMES", **env).stderr)

    def test_a_second_drive_of_the_same_name_gets_its_own_folder(self):
        """Every drive is offered the name MUDOS_GAMES; with one in, the
        second was refused."""
        self.command("mountpoint", f'[[ "${{@: -1}}" == "{self.base}/GAMES" ]]')
        self.command("blkid", 'case "$*" in *UUID*) echo 1a2b3c4d-5e6f-7081;; *) exit 2;; esac')
        for action in ("storage-format:sdzzb:GAMES", "storage-mount:sdzzb1"):
            result = self.call(action)
            self.assertEqual(result.returncode, 0, result.stderr)
            mounts = [ln.split()[-1] for ln in self.log.read_text().splitlines() if ln.startswith("mount ")]
            self.assertEqual(set(mounts), {f"{self.base}/GAMES-1a2b3c4d"}, action)
            self.log.unlink()

    def test_a_swapped_disk_is_never_formatted(self):
        for asked in ("6", "", "x"):
            self.refused("storage-format:sdzzb:GAMES", "not the drive you chose", SEQ=asked)
        for size in ("2097152", "", "0", "1048576 "):
            self.refused("storage-format:sdzzb:GAMES", "not the drive you chose", SIZE=size)
        # An older service, and a label that would move the rest along.
        for spec in ("sdzzb", "sdzzb:GAMES", "sdzzb:GAMES:7", "sdzzb:GAMES:1048576", "sdzzb:A:B:1048576:7",
                     "sdzzb:A:1048576:7:1048576:7", "sdzzb::1048576:7"):
            result = subprocess.run(["bash", str(self.script), f"storage_format:{spec}"], env=self.env,
                                    capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0, spec)
            self.assertFalse(self.log.exists(), spec)
        # Swapped at any point after that: the next step that writes does not run.
        for step, never in (("umount", "wipefs"), ("wipefs", "sfdisk"), ("sfdisk", "mkfs.ext4"),
                            ("mkfs.ext4", "chown")):
            self.command(step, f'printf "%s %s\\n" "${{0##*/}}" "$*" >> "$LOG"; echo 8 > "{self.seq}"')
            env = {"RMHP": "1 1"}
            if step == "umount":
                self.command("findmnt", f"""case "$*" in
    *"-o SOURCE"*) echo "$DEV/${{ROOT_DISK}}1";;
    *"-S $DEV/sdzzb1"*) [[ ! -f "$LOG" ]];;
    *"-M"*) grep -q '^mount ' "$LOG";;
    *) exit 1;;
esac""")
            result = self.call("storage-format:sdzzb:GAMES", **env)
            self.assertNotEqual(result.returncode, 0, step)
            self.assertIn("not the drive you chose", result.stderr)
            log = self.log.read_text()
            self.assertIn(step, log)
            self.assertNotIn(never, log)
            self.command(step, 'printf "%s %s\\n" "${0##*/}" "$*" >> "$LOG"')
            self.seq.write_text("7\n")
            self.log.unlink()

    def old_system(self, mark=None):
        """A drive with an old Linux on it; `mark`: what Mudos's marker holds."""
        target = self.base / "GAMES"
        shutil.rmtree(target, ignore_errors=True)
        self.log.unlink(missing_ok=True)
        (target / "etc").mkdir(parents=True)
        (target / "usr/bin").mkdir(parents=True)
        (target / "etc/os-release").touch()
        if mark is not None:
            (target / "MudosLibrary").mkdir()
            (target / "MudosLibrary/.mudos-storage.json").write_text(mark)
        return target

    def test_a_drive_mudos_already_uses_stays_usable(self):
        self.old_system('{"managedBy":"mudos","label":"GAMES"}\n')
        result = self.call("storage-mount:sdzzb1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("chown", self.log.read_text())
        for other in ("", "{}", '{"managedBy":"someone","label":"GAMES"}', "mudos"):
            self.old_system(other)
            self.assertNotEqual(self.call("storage-mount:sdzzb1").returncode, 0, other)
            self.assertNotIn("chown", self.log.read_text())
        target = self.old_system()
        (self.root / "real.json").write_text('{"managedBy":"mudos","label":"GAMES"}\n')
        (target / "MudosLibrary").mkdir()
        (target / "MudosLibrary/.mudos-storage.json").symlink_to(self.root / "real.json")
        self.assertNotEqual(self.call("storage-mount:sdzzb1").returncode, 0)

    def test_a_drive_is_looked_at_read_only_first(self):
        for fstype, option in (("ext4", "noload"), ("btrfs", "rescue=nologreplay"), ("xfs", "norecovery")):
            self.old_system()
            self.assertNotEqual(self.call("storage-mount:sdzzb1", FSTYPES=fstype).returncode, 0)
            mounts = [ln for ln in self.log.read_text().splitlines() if ln.startswith("mount ")]
            self.assertEqual(len(mounts), 1)
            self.assertIn(f"mount -o ro,nosuid,nodev,noexec,{option} ", mounts[0])

    def test_a_drive_already_mounted_is_looked_at_too(self):
        target = self.old_system()
        result = self.call("storage-mount:sdzzb1", MOUNTS=str(target), EXISTING=str(target))
        self.assertIn("another operating system", result.stderr)
        self.assertFalse(self.log.exists(), "it was changed or unmounted")

    def test_existing_mount_is_remounted_safely(self):
        target = self.base / "GAMES"
        target.mkdir()
        result = self.call("storage-mount:sdzzb1", MOUNTS=str(target), EXISTING=str(target))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mount -o remount,nosuid,nodev,noatime,exec", self.log.read_text())

    def test_mount_device_identity_verification(self):
        # Matching UUID, PARTUUID (case-insensitive), or diskseq-<seq>-<size> succeeds.
        for action, env in (
            ("storage-mount:sdzzb1:1A2B-3C4D", {"UUID": "1a2b-3c4d"}),
            ("storage-mount:sdzzb1:DEADBEEF-0102-0304-0506-0708090A0B0C",
             {"PARTUUID": "deadbeef-0102-0304-0506-0708090a0b0c"}),
            ("storage-mount:sdzzb1:diskseq-7-1048576", {"DISKSEQ": "7", "PART_SIZE": "1048576"}),
        ):
            result = self.call(action, **env)
            self.assertEqual(result.returncode, 0, f"{action}: {result.stderr}")
            self.assertIn("mount -o nosuid,nodev,noatime,exec", self.log.read_text())
            self.log.unlink()

        # Bare mount without an identity token is refused.
        bare = subprocess.run(["bash", str(self.script), "storage-mount:sdzzb1"],
                              env=dict(self.env, UUID="1a2b-3c4d"), capture_output=True, text=True, check=False)
        self.assertNotEqual(bare.returncode, 0, bare.stderr)
        self.assertIn("missing device identity", bare.stderr)

        # Swapped/mismatched identity, missing identity, or shared reader SERIAL is refused.
        for action, env in (
            ("storage-mount:sdzzb1:WRONG-UUID", {"UUID": "1a2b-3c4d", "PARTUUID": "abcd-1234"}),
            ("storage-mount:sdzzb1:READER-SN", {"SERIAL": "READER-SN"}),
            ("storage-mount:sdzzb1:diskseq-8-1048576", {"DISKSEQ": "7", "PART_SIZE": "1048576"}),
            ("storage-mount:sdzzb1:diskseq-7-2097152", {"DISKSEQ": "7", "PART_SIZE": "1048576"}),
            ("storage-mount:sdzzb1:diskseq-7-1048576", {"DISKSEQ": "7"}),
            ("storage-mount:sdzzb1:1a2b-3c4d", {"UUID": ""}),
        ):
            self.refused(action, "not the drive you chose", **env)

        # Malformed or empty identity token after colon is refused.
        for action in ("storage-mount:sdzzb1:", "storage-mount:sdzzb1:bad;id", "storage-mount:sdzzb1:a:b"):
            self.refused(action, "invalid device identity")

        # Identity swapped during read-only inspection blocks the final rw mount and chown.
        uuid_file = self.root / "uuid"
        uuid_file.write_text("1a2b-3c4d\n")
        self.command("lsblk", f'''
case "$*" in
    *RM,HOTPLUG*) echo "${{RMHP:-0 0}}";;
    *PARTTYPE*) printf '%b' "${{PARTTYPES:-}}";;
    *"-o FSTYPE"*) printf '%b' "${{FSTYPES:-}}";;
    *"-snro PATH"*) printf '%s/%s1\\n%s/%s\\n' "$DEV" "$ROOT_DISK" "$DEV" "$ROOT_DISK";;
    *PKNAME*) echo sdzzb;;
    *PARTLABEL*) echo "$LABEL";;
    *PARTUUID*) echo "${{PARTUUID:-}}";;
    *"-o UUID"*) cat "{uuid_file}";;
    *DISKSEQ*) echo "${{DISKSEQ:-}}";;
    *"-b -o SIZE"*) echo "${{PART_SIZE:-}}";;
    *"-dnro MOUNTPOINTS"*) echo "$EXISTING";;
    *MOUNTPOINTS*) printf '%s\\n' "$MOUNTS";;
    *LABEL*) echo GAMES;;
    *PATH*) printf '%s/sdzzb\\n%s/sdzzb1\\n' "$DEV" "$DEV";;
esac
''')
        self.command("umount", f'printf "%s %s\\n" "${{0##*/}}" "$*" >> "$LOG"; echo SWAPPED > "{uuid_file}"')
        result = self.call("storage-mount:sdzzb1:1a2b-3c4d")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not the drive you chose", result.stderr)
        log = self.log.read_text()
        self.assertIn("umount", log)
        self.assertNotIn("chown", log)
        self.assertNotIn("mount -o nosuid,nodev,noatime,exec", log)
