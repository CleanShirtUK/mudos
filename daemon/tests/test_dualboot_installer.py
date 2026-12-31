"""Live installer: disk inspection, dual-boot planning and PARTUUID lookups.

A fake shell models one GPT disk in memory, so planning, shrinking and
partition creation are checked without touching a real drive. The real
filesystems are exercised by tools/dualboot-vm-test.sh in a throwaway VM.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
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
import mudos_dualboot as dualboot
import mudos_recovery_media as recovery

GiB, MiB = dualboot.GiB, dualboot.MiB
SECTOR = 512
DISK = "/dev/mudostest0"


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class FakePart:
    def __init__(self, number, start, size, fstype="", partlabel="", parttype="0fc63daf-8483-4772-8e79-3d69d8477de4",
                 partuuid="", used=0, mounted=False, devices=1, state="clean", ntfs_ok=True):
        self.number, self.start, self.size = number, start, size
        self.fstype, self.partlabel, self.parttype = fstype, partlabel, parttype
        self.partuuid = partuuid or f"0000000{number}-1111-2222-3333-444444444444"
        self.used, self.mounted, self.devices, self.state, self.ntfs_ok = used, mounted, devices, state, ntfs_ok
        self.fs_size = size
        self.uuid = ""

    @property
    def path(self):
        return f"{DISK}p{self.number}"


class FakeDisk(dualboot.Shell):
    """Just enough of lsblk, blkid, parted, sgdisk, sfdisk and the filesystem
    tools for the planner; records every command that would write."""

    def __init__(self, size_gib=500, parts=(), table="gpt", uefi=True):
        super().__init__()
        self.size = size_gib * GiB
        self.parts = list(parts)
        self.table, self.uefi = table, uefi
        self.calls: list[list[str]] = []
        self.efi = {"0000": ("Limine", "HD(1,GPT,00000001-1111-2222-3333-444444444444)/\\EFI\\limine\\limine_x64.efi"),
                    "0001": ("Windows Boot Manager", "HD(1,GPT,abc)/\\EFI\\Microsoft\\Boot\\bootmgfw.efi")}
        self.order = ["0000", "0001"]
        self.fail_shrink = False
        self.written: dict[int, bytes] = {}     # byte offset on the drive: data
        self.holds: dict[str, list[str]] = {}   # partition name: the files in its file system
        self.text: dict[str, str] = {}          # what is in some of them

    # -- helpers
    def part(self, path):
        return next(p for p in self.parts if p.path == path)

    def is_uefi(self):
        return self.uefi

    def write_bytes(self, path, offset, data):      # never the real drive of that name
        assert path == DISK
        self.calls.append(["write", str(offset)])
        self.written[offset] = data

    @contextlib.contextmanager
    def mounted(self, device, options):
        if options.startswith("ro"):
            with tempfile.TemporaryDirectory() as top:
                for name in self.holds.get(self.part(device).partlabel, ()):
                    path = Path(top) / name
                    if name.endswith("/"):
                        path.mkdir(parents=True, exist_ok=True)
                    else:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(self.text.get(name, ""))
                yield Path(top)
            return
        self.calls.append(["mount", "-o", options, device, "/run/mudos/shrink"])
        yield Path("/run/mudos/shrink")
        self.calls.append(["umount", "/run/mudos/shrink"])

    def settle(self, disk):
        self.calls.append(["partprobe", disk])

    def read_bytes(self, path, offset, length):
        p = self.part(path)
        if p.start + offset in self.written:
            return self.written[p.start + offset][:length]
        if p.start in self.written:
            return self.written[p.start][offset:offset + length]
        boot = bytearray(512)
        boot[3:11] = b"NTFS    "
        boot[0x0B:0x0D] = (512).to_bytes(2, "little")
        boot[0x28:0x30] = (p.fs_size // 512).to_bytes(8, "little")
        return bytes(boot[offset:offset + length])

    # -- read-only commands
    def out(self, argv, *, ok=(0,)):
        cmd = argv[0]
        if cmd == "lsblk":
            children = [{"name": Path(p.path).name, "path": p.path, "type": "part", "start": p.start // 512,
                         "size": p.size, "partn": p.number, "mountpoints": ["/x"] if p.mounted else [None]}
                        for p in self.parts]
            return json.dumps({"blockdevices": [{"name": "mudostest0", "path": DISK, "type": "disk",
                                                 "size": self.size, "children": children}]})
        if cmd == "blkid":
            p = self.part(argv[-1])
            rows = {"PART_ENTRY_UUID": p.partuuid, "PART_ENTRY_NAME": p.partlabel.replace(" ", "\\ "),
                    "PART_ENTRY_TYPE": p.parttype, "PART_ENTRY_NUMBER": str(p.number)}
            if p.fstype:
                rows["TYPE"] = p.fstype
            if p.uuid:
                rows["UUID"] = p.uuid
            return "".join(f"{k}={v}\n" for k, v in rows.items())
        if cmd == "parted":
            lines = ["BYT;", f"{DISK}:{self.size}B:nvme:{SECTOR}:{SECTOR}:{self.table}:Fake:;"]
            pos = 17408
            for p in sorted(self.parts, key=lambda p: p.start):
                if p.start - pos > 0:
                    lines.append(f"1:{pos}B:{p.start - 1}B:{p.start - pos}B:free;")
                lines.append(f"{p.number}:{p.start}B:{p.start + p.size - 1}B:{p.size}B:{p.fstype}::;")
                pos = p.start + p.size
            end = self.size - 33 * SECTOR
            if end - pos > 0:
                lines.append(f"1:{pos}B:{end - 1}B:{end - pos}B:free;")
            return "\n".join(lines) + "\n"
        if cmd == "btrfs":
            p = self.part(argv[-1])
            return (f"bytes_used\t\t{p.used}\nnum_devices\t\t{p.devices}\n"
                    f"dev_item.total_bytes\t{p.fs_size}\ndev_item.devid\t\t1\n")
        if cmd == "dumpe2fs":
            p = self.part(argv[-1])
            return (f"Filesystem state:         {p.state}\nBlock count:              {p.fs_size // 4096}\n"
                    f"Free blocks:              {(p.fs_size - p.used) // 4096}\nBlock size:               4096\n")
        if cmd == "ntfsresize":
            p = self.part(argv[-1])
            if not p.ntfs_ok:
                return "ERROR: Windows is hibernated, refused to mount.\n"
            return f"Space in use       : {p.used // 1000000} MB (10%)\nYou might resize at {p.used} bytes or ...\n"
        if cmd == "sfdisk" and argv[1] == "--part-uuid":
            p = next(p for p in self.parts if str(p.number) == argv[3])
            return p.partuuid.upper() + "\n"
        if cmd == "efibootmgr":
            rows = ["BootCurrent: 0000", "BootOrder: " + ",".join(self.order)]
            rows += [f"Boot{k}* {label}\t{path}" for k, (label, path) in self.efi.items()]
            return "\n".join(rows) + "\n"
        raise AssertionError(f"unexpected read: {argv}")

    # -- writes
    def run(self, argv, *, ok=(0,), input_text=None):
        self.calls.append(list(argv))
        cmd = argv[0]
        if cmd == "sgdisk" and argv[1] == "-n" and not all(x.isdigit() for x in argv[2].split(":")):
            pass                                # erase mode's relative sizes: not modelled
        elif cmd == "sgdisk" and argv[1] == "-n":
            num = next(n for n in range(1, 129) if n not in {p.number for p in self.parts})
            _, first, last = argv[2].split(":")
            typecode = argv[4].split(":")[1]
            name = argv[6].split(":", 1)[1]
            guid = argv[8].split(":", 1)[1]
            start, end = int(first) * SECTOR, (int(last) + 1) * SECTOR
            for p in self.parts:
                assert end <= p.start or start >= p.start + p.size, f"overlap with {p.path}"
            self.parts.append(FakePart(num, start, end - start, partlabel=name, partuuid=guid,
                                       parttype=dualboot.ESP_GUID if typecode == "ef00" else "8300"))
        elif cmd == "sgdisk" and argv[1] == "-d":
            self.parts = [p for p in self.parts if str(p.number) != argv[2]]
        elif cmd == "sfdisk" and "-N" in argv:
            p = next(p for p in self.parts if str(p.number) == argv[argv.index("-N") + 1])
            p.size = int(input_text.strip().lstrip(",").strip()) * SECTOR
        elif cmd == "btrfs" and argv[1:3] == ["filesystem", "resize"]:
            p = self.part(self.calls[-2][3])
            if not self.fail_shrink:
                p.fs_size = int(argv[3].split(":")[1])
        elif cmd == "resize2fs":
            self.part(argv[1]).fs_size = int(argv[2].rstrip("M")) * MiB
        elif cmd == "ntfsresize" and "--force" in argv:
            self.part(argv[-1]).fs_size = int(argv[argv.index("--size") + 1])
        elif cmd == "efibootmgr" and "--create-only" in argv:
            label = argv[argv.index("--label") + 1]
            esp_num = argv[argv.index("--part") + 1]
            esp = next(p for p in self.parts if str(p.number) == esp_num)
            self.efi["0003"] = (label, f"HD({esp_num},GPT,{esp.partuuid})/\\EFI\\limine\\limine_x64.efi")
        elif cmd == "efibootmgr" and "--bootorder" in argv:
            self.order = argv[-1].split(",")
        return 0


def cachyos(free_gib=0, root_gib=None, fstype="btrfs", used_gib=30, **kw):
    """A typical CachyOS disk: 2 GiB ESP, then the root filesystem, then free space."""
    esp = FakePart(1, MiB, 2 * GiB, "vfat", "EFI", parttype=dualboot.ESP_GUID)
    size = 500
    root_gib = root_gib if root_gib is not None else size - 3 - free_gib
    root = FakePart(2, MiB + 2 * GiB, root_gib * GiB, fstype, "CachyOS", used=used_gib * GiB, **kw)
    return FakeDisk(size, [esp, root])


class DiskParsing(unittest.TestCase):
    def test_parted_free_and_table(self):
        text = ("BYT;\n/dev/mudostest1:1000204886016B:scsi:512:4096:gpt:Samsung:;\n"
                "1:17408B:1048575B:1031168B:free;\n1:1048576B:2148532223B:2147483648B:fat32:EFI:boot, esp;\n"
                "1:2148532224B:1000204869119B:998056336896B:free;\n")
        table, sector, free = dualboot.parse_parted(text)
        self.assertEqual((table, sector), ("gpt", 512))
        self.assertEqual(free[1], (2148532224, 1000204869120))

    def test_free_space_is_aligned_and_keeps_off_the_backup_gpt(self):
        size = 100 * GiB
        segs = dualboot.usable_free([(17408, 1048576), (5 * GiB + 4096, size - 16896)], size)
        self.assertEqual(len(segs), 1)                       # the 1 MiB gap is slack, not free space
        self.assertEqual(segs[0].start % MiB, 0)
        self.assertEqual(segs[0].end, size - MiB)

    def test_blkid_values_are_unescaped(self):
        kv = dualboot.parse_blkid_export("PART_ENTRY_NAME=Basic\\ data\\ partition\nTYPE=ntfs\n")
        self.assertEqual(kv["PART_ENTRY_NAME"], "Basic data partition")

    def test_inspect_uses_blkid_identity(self):
        sh = cachyos(free_gib=100)
        info = dualboot.inspect(DISK, sh)
        self.assertEqual([p.number for p in info.partitions], [1, 2])
        self.assertTrue(info.partitions[0].is_esp)
        self.assertEqual(info.partitions[1].fstype, "btrfs")
        self.assertEqual(info.largest_free.size // GiB, 100)


class FreeSpacePlans(unittest.TestCase):
    def test_free_space_of_48_gib_or_more_is_used_without_shrinking(self):
        sh = cachyos(free_gib=120)
        out = dualboot.suggest(dualboot.inspect(DISK, sh), sh)
        self.assertEqual(out["alongside"]["strategy"], "free")
        self.assertTrue(out["alongside"]["recovery"])
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        self.assertIsNone(plan.shrink)
        self.assertEqual([n.label for n in plan.create], ["MUDOS-ESP", "MUDOS-ROOT", "MUDOS-RECOVERY"])
        self.assertEqual(plan.create[0].size, 2 * GiB)
        self.assertEqual(plan.create[-1].size, 24 * GiB)
        root_end = sh.parts[1].start + sh.parts[1].size
        self.assertGreaterEqual(plan.create[0].start, root_end)

    def test_slice_under_64_gib_has_no_recovery_partition(self):
        sh = cachyos(free_gib=55)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        self.assertFalse(plan.recovery)
        self.assertEqual([n.label for n in plan.create], ["MUDOS-ESP", "MUDOS-ROOT"])
        self.assertTrue(any("No installer is kept" in n for n in plan.summary()["notes"]))

    def test_size_limit_inside_free_space(self):
        sh = cachyos(free_gib=200)
        info = dualboot.inspect(DISK, sh)
        self.assertEqual(dualboot.plan_alongside(info, sh, size_gib=100).slice_size, 100 * GiB)
        with self.assertRaises(dualboot.PlanError):
            dualboot.plan_alongside(info, sh, size_gib=300)
        with self.assertRaises(dualboot.PlanError):
            dualboot.plan_alongside(info, sh, size_gib=47)

    def test_blockers(self):
        cases = {
            "UEFI": {"uefi": False}, "GPT": {"table": "msdos"},
        }
        for word, kw in cases.items():
            sh = cachyos(free_gib=100)
            sh.uefi, sh.table = kw.get("uefi", True), kw.get("table", "gpt")
            with self.assertRaisesRegex(dualboot.PlanError, word):
                dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        sh = cachyos(free_gib=100)
        sh.parts.append(FakePart(3, 480 * GiB, 10 * GiB, "btrfs", "MUDOS-ROOT"))
        for holds, word in ((["@log/", "@home/"], "did not finish"),
                            (["@/usr/bin/mudos-shell", "@log/journal/0a1b/", "@home/mudos/"], "did not finish"),
                            ([], "may hold a Mudos with games and saves"),
                            (["@log/mudos-install.log"], "already has Mudos"),
                            (["@log/journal/0a1b/system.journal", "@home/"], "already has Mudos"),
                            (["@log/", "@home/mudos/.local/share/mudos/"], "already has Mudos")):
            sh.holds["MUDOS-ROOT"] = holds
            with self.subTest(holds), self.assertRaisesRegex(dualboot.PlanError, word):
                dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        with patch.object(sh, "mounted", side_effect=OSError("damaged")), \
                self.assertRaisesRegex(dualboot.PlanError, "may hold a Mudos"):
            dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        # Bad blocks: a folder that is there gives a read error.
        real = os.listdir
        for bad in ("@log", "0a1b", "mudos"):
            sh.holds["MUDOS-ROOT"] = ["@log/journal/0a1b/", "@home/mudos/"]

            def listdir(path, bad=bad):
                if Path(path).name == bad:
                    raise OSError(5, "Input/output error")
                return real(path)
            with self.subTest(bad), patch.object(dualboot.os, "listdir", listdir), \
                    self.assertRaisesRegex(dualboot.PlanError, "may hold a Mudos"):
                dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        for fstype in ("", "crypto_LUKS"):
            sh.parts[-1].fstype = fstype
            with self.subTest(fstype), self.assertRaisesRegex(dualboot.PlanError, "may hold a Mudos"):
                dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)

    def test_blank_disk_offers_only_erase(self):
        sh = FakeDisk(500, [], table="unknown")
        out = dualboot.suggest(dualboot.inspect(DISK, sh), sh)
        self.assertFalse(out["show_alongside"])


class ShrinkPlans(unittest.TestCase):
    def suggest(self, sh):
        return dualboot.suggest(dualboot.inspect(DISK, sh), sh)

    def test_btrfs_ext4_and_ntfs_can_be_shrunk(self):
        for fs in ("btrfs", "ext4", "ntfs"):
            with self.subTest(fs=fs):
                out = self.suggest(cachyos(fstype=fs, used_gib=100))
                a = out["alongside"]
                self.assertEqual((a["strategy"], a["partition"]), ("shrink", f"{DISK}p2"))
                # 497 GiB partition, 100 used + 20 kept free + margin: 376 GiB can go.
                self.assertEqual(a["max_gib"], 376)
                self.assertEqual(a["default_gib"], 128)
                self.assertEqual(a["presets"], [64, 128, 256, 376])

    def test_refused_filesystems(self):
        for fs, word in (("crypto_LUKS", "LUKS"), ("LVM2_member", "LVM"), ("xfs", "XFS"),
                         ("BitLocker", "BitLocker"), ("", "unknown"), ("zfs_member", "ZFS")):
            with self.subTest(fs=fs):
                sh = cachyos(fstype=fs)
                out = self.suggest(sh)
                self.assertIsNone(out["alongside"])
                self.assertIn(word, out["reason"])
                with self.assertRaisesRegex(dualboot.PlanError, word):
                    dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=64, shrink=f"{DISK}p2")

    def test_insufficient_headroom_is_refused(self):
        sh = cachyos(used_gib=440)          # 497 - 440 - 20 kept free = 36 GiB < 48
        out = self.suggest(sh)
        self.assertIsNone(out["alongside"])
        self.assertIn("keep 20 GiB free", out["reason"])

    def test_requested_size_above_the_safety_floor_is_refused(self):
        sh = cachyos(used_gib=400)          # at most 76 GiB
        info = dualboot.inspect(DISK, sh)
        with self.assertRaisesRegex(dualboot.PlanError, "At most 76 GiB"):
            dualboot.plan_alongside(info, sh, size_gib=80, shrink=f"{DISK}p2")
        plan = dualboot.plan_alongside(info, sh, size_gib=76, shrink=f"{DISK}p2")
        left_free = plan.shrink.fs_size - 400 * GiB
        self.assertGreaterEqual(left_free, 20 * GiB)

    def test_other_refusals(self):
        for kw, word in (({"mounted": True}, "in use"), ({"devices": 2}, "several devices"),
                         ({"ntfs_ok": False, "fstype": "ntfs"}, "Fast Startup"),
                         ({"state": "not clean", "fstype": "ext4"}, "cleanly")):
            with self.subTest(kw=kw):
                fstype = kw.pop("fstype", "btrfs")
                out = self.suggest(cachyos(fstype=fstype, **kw))
                self.assertIsNone(out["alongside"])
                self.assertIn(word, out["reason"])

    def test_esp_is_never_a_candidate(self):
        sh = cachyos(fstype="xfs")
        info = dualboot.inspect(DISK, sh)
        with self.assertRaisesRegex(dualboot.PlanError, "EFI system partition"):
            dualboot.plan_alongside(info, sh, size_gib=48, shrink=f"{DISK}p1")

    def test_shrink_plan_geometry(self):
        sh = cachyos(used_gib=50)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=128, shrink=f"{DISK}p2")
        old = sh.parts[1]
        self.assertEqual(plan.shrink.new_size, old.size - 128 * GiB)
        self.assertEqual(plan.shrink.fs_size, plan.shrink.new_size - dualboot.FS_MARGIN)
        self.assertEqual(plan.create[0].start, old.start + plan.shrink.new_size)
        self.assertEqual(plan.create[-1].end, plan.marker.start)
        self.assertEqual(plan.marker.end, old.start + old.size)
        self.assertTrue(plan.recovery)

    def test_free_space_after_the_partition_reduces_the_shrink(self):
        sh = cachyos(free_gib=30, used_gib=50)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=64, shrink=f"{DISK}p2")
        taken = sh.parts[1].size - plan.shrink.new_size
        # 64 GiB minus the ~31 GiB already free after it (the disk's last MiB stays unused).
        self.assertGreaterEqual(taken, 33 * GiB)
        self.assertLessEqual(taken, 33 * GiB + 2 * MiB)
        self.assertEqual(plan.slice_size, 64 * GiB)


class Applying(unittest.TestCase):
    def assert_drive_never_wiped(self, sh):
        for c in sh.calls:
            self.assertFalse(c[0] == "wipefs" and c[-1] == DISK, c)
            self.assertNotIn("--zap-all", c)

    def test_free_space_install_creates_partitions_by_partuuid(self):
        sh = cachyos(free_gib=100)
        before = [(p.partuuid, p.start, p.size) for p in sh.parts]
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        devices = dualboot.apply(plan, sh)
        self.assertEqual(devices, {"MUDOS-ESP": f"{DISK}p4", "MUDOS-ROOT": f"{DISK}p5",
                                   "MUDOS-RECOVERY": f"{DISK}p6"})
        self.assertEqual([(p.partuuid, p.start, p.size) for p in sh.parts[:2]], before)
        news = [c for c in sh.calls if c[0] == "sgdisk"]
        self.assertTrue(all(c[1] == "-n" and c[2].startswith("0:") and "-u" in c for c in news))
        self.assert_drive_never_wiped(sh)
        self.assertFalse(any(c[0] in ("sfdisk", "btrfs", "resize2fs", "ntfsresize") for c in sh.calls))

    def test_failed_install_takes_its_partitions_back_out(self):
        """P1-10: after a failure the retry is not blocked by "already has
        Mudos partitions", and nothing that was there before is touched."""
        sh = cachyos(free_gib=100)
        before = [(p.partuuid, p.start, p.size) for p in sh.parts]
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        dualboot.apply(plan, sh)
        self.assertEqual(len(plan.created), 4)
        self.assertTrue(dualboot.alongside_blocker(dualboot.inspect(DISK, sh), sh))
        removed = dualboot.remove_created(plan, sh)
        self.assertEqual(removed, [f"{DISK}p6", f"{DISK}p5", f"{DISK}p4", f"{DISK}p3"])     # the marker last
        self.assertEqual([(p.partuuid, p.start, p.size) for p in sh.parts], before)
        self.assertEqual(dualboot.alongside_blocker(dualboot.inspect(DISK, sh), sh), "")
        self.assertEqual(dualboot.remove_created(plan, sh), [])     # once only
        self.assert_drive_never_wiped(sh)

    def test_remove_created_ignores_erase_plans_and_old_partitions(self):
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        plan.created = [sh.parts[1].partuuid]     # never one that was there before
        self.assertEqual(dualboot.remove_created(plan, sh), [])
        self.assertEqual(len(sh.parts), 2)
        erase = dualboot.plan_erase(dualboot.inspect(DISK, sh))
        erase.created = ["x"]
        self.assertEqual(dualboot.remove_created(erase, sh), [])

    def test_partitions_resolve_whatever_their_numbers(self):
        sh = cachyos(free_gib=100)
        sh.parts[1].number = 6                 # a disk with gaps in its numbering
        sh.parts.append(FakePart(3, 300 * GiB, 0, "", "spare"))
        sh.parts[-1].size = MiB
        sh.parts[-1].start = sh.parts[1].start + sh.parts[1].size
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        devices = dualboot.apply(plan, sh)
        self.assertEqual(devices["MUDOS-ESP"], f"{DISK}p4")      # p2: the marker
        self.assertEqual(devices["MUDOS-ROOT"], f"{DISK}p5")

    def test_btrfs_shrink_order_and_invariants(self):
        sh = cachyos(used_gib=50)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=128, shrink=f"{DISK}p2")
        devices = dualboot.apply(plan, sh)
        names = [c[0] if c[0] != "btrfs" else "btrfs-resize" for c in sh.calls
                 if c[0] in ("btrfs", "sfdisk", "sgdisk", "mount")]
        self.assertEqual(names[:3], ["mount", "btrfs-resize", "sfdisk"])     # filesystem first, then the entry
        root = sh.parts[1]
        self.assertEqual(root.size, plan.shrink.new_size)
        self.assertLessEqual(root.fs_size, root.size - dualboot.FS_MARGIN)
        self.assertEqual(root.partuuid, "00000002-1111-2222-3333-444444444444")
        self.assertEqual(set(devices), {"MUDOS-ESP", "MUDOS-ROOT", "MUDOS-RECOVERY"})
        self.assert_drive_never_wiped(sh)

    def test_ext4_and_ntfs_commands(self):
        sh = cachyos(fstype="ext4", used_gib=50)
        dualboot.apply(dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=64, shrink=f"{DISK}p2"), sh)
        tools = [c[0] for c in sh.calls if c[0] in ("e2fsck", "resize2fs", "sfdisk")]
        self.assertEqual(tools, ["e2fsck", "resize2fs", "e2fsck", "sfdisk"])
        sh = cachyos(fstype="ntfs", used_gib=50)
        dualboot.apply(dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=64, shrink=f"{DISK}p2"), sh)
        nt = [c for c in sh.calls if c[0] == "ntfsresize"]
        self.assertIn("--no-action", nt[0])       # dry run first
        self.assertIn("--force", nt[1])

    def test_failed_filesystem_shrink_leaves_the_partition_alone(self):
        sh = cachyos(used_gib=50)
        sh.fail_shrink = True
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=64, shrink=f"{DISK}p2")
        size = sh.parts[1].size
        with self.assertRaisesRegex(dualboot.PlanError, "left unchanged"):
            dualboot.apply(plan, sh)
        self.assertEqual(sh.parts[1].size, size)
        self.assertFalse(any(c[0] in ("sfdisk", "sgdisk") for c in sh.calls))

    def test_partition_number_must_match_partuuid(self):
        sh = cachyos(used_gib=50)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, size_gib=64, shrink=f"{DISK}p2")
        sh.parts[1].partuuid = "deadbeef-1111-2222-3333-444444444444"
        plan.keep = list(dualboot.inspect(DISK, sh).partitions)
        with self.assertRaisesRegex(dualboot.PlanError, "nothing was changed"):
            dualboot.apply(plan, sh)
        self.assertFalse(any(c[0] == "sfdisk" and "-N" in c for c in sh.calls))

    def test_changed_drive_is_refused(self):
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        sh.parts[1].size -= GiB
        with self.assertRaisesRegex(dualboot.PlanError, "changed"):
            dualboot.apply(plan, sh)
        self.assertEqual(sh.calls, [])

    def test_erase_mode_keeps_its_layout(self):
        sh = FakeDisk(500, [])
        plan = dualboot.plan_erase(dualboot.inspect(DISK, sh))
        with patch.object(dualboot, "resolve", return_value={"x": "y"}) as res:
            dualboot.apply(plan, sh)
        self.assertEqual(sh.calls[0], ["wipefs", "-af", DISK])
        self.assertEqual(sh.calls[1], ["sgdisk", "--zap-all", DISK])
        labels = [c[c.index("-c") + 1] for c in sh.calls if c[0] == "sgdisk" and "-n" in c]
        self.assertEqual(labels, ["0:MUDOS-ESP", "0:MUDOS-ROOT", "0:MUDOS-RECOVERY"])
        self.assertEqual(set(res.call_args[0][1]), {"MUDOS-ESP", "MUDOS-ROOT", "MUDOS-RECOVERY"})

    def test_bitlocker_anywhere_on_the_drive_is_noted(self):
        """P2-17: a BitLocker volume that is kept (not shrunk) still gets the
        recovery-key warning on the free-space path."""
        sh = cachyos(free_gib=100)
        sh.parts.append(FakePart(3, 400 * GiB, 20 * GiB, "BitLocker", "Data"))
        sh.size = 520 * GiB
        notes = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh).summary()["notes"]
        self.assertTrue(any("BitLocker recovery key" in n for n in notes))
        notes = dualboot.plan_alongside(dualboot.inspect(DISK, cachyos(free_gib=100)), cachyos(free_gib=100)).summary()["notes"]
        self.assertFalse(any("BitLocker" in n for n in notes))

    def test_erase_refuses_another_disk_with_the_same_name(self):
        """P2-14: a hotplug between choosing and --yes must not wipe another disk."""
        sh = FakeDisk(500, [])
        plan = dualboot.plan_erase(dualboot.inspect(DISK, sh))
        sh.size = 1000 * GiB                      # another disk now has the name
        with self.assertRaisesRegex(dualboot.PlanError, "not the drive you chose"):
            dualboot.apply(plan, sh)
        self.assertEqual(sh.calls, [])
        sh.size = 500 * GiB
        plan.serial = "S123"                      # FakeDisk reports no serial
        with self.assertRaisesRegex(dualboot.PlanError, "not the drive you chose"):
            dualboot.apply(plan, sh)
        self.assertEqual(sh.calls, [])
        plan.serial = ""
        with patch.object(dualboot, "resolve", return_value={"x": "y"}):
            dualboot.apply(plan, sh)
        self.assertEqual(sh.calls[0], ["wipefs", "-af", DISK])


@contextlib.contextmanager
def sh_errors(tool, broken, sh):
    """Read errors in the drive's file systems, not while the test makes them."""
    mounted = sh.mounted

    @contextlib.contextmanager
    def reading(device, options):
        with mounted(device, options) as top, patch.object(os, tool, broken):
            yield top
    with patch.object(sh, "mounted", reading):
        yield


class UnfinishedInstall(unittest.TestCase):
    """The power went partway through "install alongside"."""

    def cut(self, at: int, sh=None, **kw):
        """A drive whose install stopped after `at` of its new partitions."""
        sh = sh or cachyos(free_gib=100, **kw)
        real, made = sh.run, 0

        def run(argv, **k):
            nonlocal made
            if argv[0] == "sgdisk":
                if made == at:
                    raise KeyboardInterrupt
                made += 1
            return real(argv, **k)
        self.before = [(p.partuuid, p.start, p.size) for p in sh.parts]
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        sh.run = run
        with contextlib.suppress(KeyboardInterrupt):
            dualboot.apply(plan, sh)
        sh.run = real
        return sh, plan

    def look(self, sh):
        return dualboot.suggest(dualboot.inspect(DISK, sh), sh)

    def layout_of(self, sh):
        return [(p.partuuid, p.start, p.size) for p in sh.parts]

    def test_each_cut_can_be_continued_or_removed(self):
        for at in range(5):
            sh, plan = self.cut(at)
            out = self.look(sh)
            if at == 0:         # nothing made yet: an ordinary drive with free space
                self.assertTrue(out["alongside"])
                continue
            self.assertEqual(len(out["unfinished"]["partitions"]), at)
            again = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, resume=True)
            self.assertEqual([(n.label, n.start, n.end) for n in again.create],
                             [(n.label, n.start, n.end) for n in plan.create])
            self.assertEqual(len(again.keep), 2)
            dualboot.apply(again, sh)
            self.assertEqual(self.layout_of(sh)[:2], self.before)
            dualboot.finish(again, sh)
            self.assertEqual([p.partlabel for p in sh.parts[2:]], list(dualboot.MUDOS_LABELS))
            self.assertIsNone(self.look(sh)["unfinished"])      # a Mudos like any other

            sh, _ = self.cut(at)
            dualboot.remove_unfinished(DISK, sh)
            self.assertEqual(self.layout_of(sh), self.before)
            self.assertTrue(self.look(sh)["alongside"])

    def test_a_cut_while_removing_is_still_recognised(self):
        sh, _ = self.cut(4)
        real = sh.run
        while len(sh.parts) > 2:
            def run(argv, **k):
                real(argv, **k)
                if argv[:2] == ["sgdisk", "-d"]:
                    raise KeyboardInterrupt
            sh.run = run
            self.assertTrue(self.look(sh)["unfinished"])
            with contextlib.suppress(KeyboardInterrupt):
                dualboot.remove_unfinished(DISK, sh)
        self.assertEqual(self.layout_of(sh), self.before)

    def refused(self, sh):
        out = self.look(sh)
        self.assertIsNone(out["unfinished"])
        self.assertIsNone(out["alongside"])
        parts = self.layout_of(sh)
        with self.assertRaises(dualboot.PlanError):
            dualboot.remove_unfinished(DISK, sh)
        with self.assertRaises(dualboot.PlanError):
            dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, resume=True)
        self.assertEqual(self.layout_of(sh), parts)

    def test_anything_in_doubt_is_never_offered(self):
        def damaged(sh):
            at = next(p.start for p in sh.parts if p.partlabel == dualboot.MARKER_LABEL)
            sh.written[at] = sh.written[at].replace(b"MUDOS-ROOT", b"MUDOS-R00T")

        def only_the_name(sh):
            sh.written.clear()

        def resized(sh):
            sh.parts[-1].size -= MiB

        def renamed(sh):
            sh.parts[-1].partlabel = "Photos"

        def another_mudos(sh):
            sh.parts[1].partlabel = "MUDOS-ROOT"

        def made_there_since(sh):
            sh.parts[-1].partuuid = "99999999-1111-2222-3333-444444444444"

        def in_use(sh):
            sh.parts[-1].mounted = True

        def copied_marker(sh):
            sh.parts.append(FakePart(9, sh.size - 3 * MiB, MiB, partlabel=dualboot.MARKER_LABEL))
        for doubt in (damaged, only_the_name, resized, renamed, another_mudos, made_there_since, in_use,
                      copied_marker):
            with self.subTest(doubt.__name__):
                sh, _ = self.cut(4)
                doubt(sh)
                self.refused(sh)

    DEV_SSH_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMudosTestDevKey dev@mudos\n"

    WRITTEN = {
        "MUDOS-ESP": ["EFI/BOOT/BOOTX64.EFI", "EFI/limine/limine_x64.efi", "EFI/mudos/installer.efi", "limine.conf",
                      "limine.conf.old", "amd-ucode.img", f"{'ab' * 16}/linux-cachyos/vmlinuz",
                      f"EFI/Linux/{'ab' * 16}_linux-cachyos.efi"],
        "MUDOS-ROOT": ["@/usr/bin/bash", "@/etc/skel/.bashrc", "@/etc/skel/.config/fish/config.fish", "@/srv/http/",
                       "@/root/.ssh/authorized_keys", "@log/pacman.log", "@swap/swapfile", "@cache/", "@tmp/",
                       "@home/mudos/.bashrc", "@home/mudos/.config/fish/config.fish",
                       "@home/mudos/.local/share/flatpak/.changed",
                       "@home/mudos/.local/share/flatpak/repo/config",
                       "@home/mudos/.local/share/flatpak/repo/flathub.trustedkeys.gpg",
                       "@home/mudos/.local/share/flatpak/repo/tmp/cache/summaries/flathub.idx",
                       "@home/mudos/.local/share/flatpak/repo/tmp/cache/summaries/flathub.idx.sig",
                       f"@home/mudos/.local/share/flatpak/repo/tmp/cache/summaries/flathub-x86_64-{'ab' * 32}.sub",
                       "@home/mudos/.ssh/authorized_keys"],
        "MUDOS-RECOVERY": ["lost+found/", "versions/v1/manifest.json", "current", "installation.json"],
    }

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        dev_keys = Path(td.name) / "authorized_keys"
        dev_keys.write_text(self.DEV_SSH_KEY)
        p = patch.object(dualboot, "DEV_SSH_KEYS", dev_keys)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def write_flatpak_provenance(sh, *, files: dict[str, str] | None = None):
        import hashlib
        marker = next(p for p in sh.parts if p.partlabel == dualboot.MARKER_LABEL)
        if files is None:
            prefix = f"@home/{dualboot.CONSOLE_USER}/"
            files = {}
            for entry in sh.holds.get("MUDOS-ROOT", ()):
                if not entry.startswith(prefix):
                    continue
                rel = entry[len(prefix):]
                if rel in dualboot.HOME_WRITTEN_FLATPAK or dualboot.HOME_WRITTEN_FLATPAK_RE.fullmatch(rel):
                    files[rel] = hashlib.sha256(sh.text.get(entry, "").encode()).hexdigest()
        sh.written[marker.start + dualboot.PROVENANCE_OFFSET] = dualboot.provenance_block(files)

    def installed(self):
        """Cut off with everything on it but the boot entry."""
        sh, plan = self.cut(4)
        for p in sh.parts[2:]:
            if p.partlabel in dualboot.FS_TYPES:
                p.fstype, p.uuid = dualboot.FS_TYPES[p.partlabel], plan.filesystems[p.partlabel]
        sh.holds = {k: list(v) for k, v in self.WRITTEN.items()}
        sh.text = {"@/etc/machine-id": "ab" * 16 + "\n", "@/usr/share/limine/BOOTX64.EFI": "limine",
                   "EFI/BOOT/BOOTX64.EFI": "limine",
                   "@/root/.ssh/authorized_keys": self.DEV_SSH_KEY,
                   "@home/mudos/.ssh/authorized_keys": self.DEV_SSH_KEY}
        sh.holds["MUDOS-ROOT"] += ["@/etc/machine-id", "@/usr/share/limine/BOOTX64.EFI"]
        self.write_flatpak_provenance(sh)
        return sh

    def test_what_the_installer_wrote_itself_can_be_removed(self):
        sh = self.installed()
        self.assertEqual(len(self.look(sh)["unfinished"]["partitions"]), 4)
        dualboot.remove_unfinished(DISK, sh)
        self.assertEqual(self.layout_of(sh), self.before)

    def test_partitions_used_for_something_else_since_are_left_alone(self):
        def part(sh, name):
            return next(p for p in sh.parts if p.partlabel == name)

        def another_linux(sh):
            part(sh, "MUDOS-ROOT").fstype, part(sh, "MUDOS-ROOT").uuid = "ext4", "99999999-1111-2222-3333-444444444444"

        def formatted_again(sh):        # another Linux on Btrfs, with the same subvolumes
            part(sh, "MUDOS-ROOT").uuid = "99999999-1111-2222-3333-444444444444"

        def no_file_system_we_know(sh):
            p = part(sh, "MUDOS-ROOT")
            p.fstype = p.uuid = ""
            sh.written[p.start] = b"a virtual machine's disk"

        def holds(name, *files):
            def add(sh):
                sh.holds[name] += files
            add.__name__ = files[0]
            return add
        for since in (another_linux, formatted_again, no_file_system_we_know,
                      holds("MUDOS-ROOT", "photos/1.jpg"), holds("MUDOS-ROOT", "@/data/"),
                      holds("MUDOS-ROOT", "@/mnt/backup.tar"), holds("MUDOS-ROOT", "@home/alice/notes"),
                      holds("MUDOS-ROOT", "@home/mudos/Videos/1.mp4"), holds("MUDOS-ROOT", "@/root/notes"),
                      holds("MUDOS-ESP", "EFI/ubuntu/shimx64.efi"), holds("MUDOS-RECOVERY", "backup/1")):
            with self.subTest(since.__name__):
                sh = self.installed()
                since(sh)
                self.refused(sh)
                expect_mudos = since is no_file_system_we_know or since.__name__.startswith(
                    ("photos/", "@/", "@home/"))
                self.assertIn("may hold a Mudos" if expect_mudos else "own partition tool",
                              self.look(sh)["reason"])

    def test_another_system_that_boots_from_the_leftover_efi_partition(self):
        """It took it as its /boot without formatting it, and lost its kernels."""
        for name in ("vmlinuz-linux", f"{'cd' * 16}/linux-cachyos/vmlinuz", "backup.zip", "loader/entries/arch.conf",
                     "EFI/Linux/other.efi", f"EFI/Linux/{'cd' * 16}_linux.efi", "EFI/BOOT/grubx64.efi"):
            with self.subTest(name):
                sh = self.installed()
                sh.holds["MUDOS-ESP"].append(name)
                self.refused(sh)
        for name, text in (("EFI/BOOT/BOOTX64.EFI", "another boot loader"), ("@/etc/machine-id", "cd" * 16),
                           ("@/etc/machine-id", "")):
            with self.subTest(name, text=text):
                sh = self.installed()
                sh.text[name] = text
                self.refused(sh)
        sh = self.installed()
        sh.text["EFI/BOOT/BOOTX64.EFI"] = ""        # its copy was cut off
        self.assertTrue(self.look(sh)["unfinished"])

    def test_one_that_was_played_on_is_a_mudos_like_any_other(self):
        for made in ("library.db", ""):         # its folder alone, too
            sh = self.installed()
            sh.holds["MUDOS-ROOT"].append(f"@home/mudos/.local/share/mudos/{made}")
            self.refused(sh)
            self.assertIn("already has Mudos on it", self.look(sh)["reason"])

    def test_a_mudos_that_cannot_be_read_is_neither_continued_nor_removed(self):
        """Its marker stayed (the power went in the last second), and later the
        drive got bad blocks: exists() and is_dir() call those "not there"."""
        def failing(real, bad, only_in):
            def call(path, *a, **k):
                if Path(path).name == bad and (only_in is None or Path(path).parent.name == only_in):
                    raise OSError(5, "Input/output error")
                return real(path, *a, **k)
            return call
        for tool in ("lstat", "listdir", "stat"):
            for bad, only_in, played in (("mudos", "@home", True), (".local", "mudos", True), ("mudos", "share", True),
                                         ("@home", None, True), ("http", "srv", False), ("EFI", None, False)):
                if tool != "lstat" and bad == "http":
                    continue        # looked at with scandir, after lstat
                with self.subTest(tool=tool, bad=bad, parent=only_in):
                    sh = self.installed()
                    if played:
                        sh.holds["MUDOS-ROOT"].append("@home/mudos/.local/share/mudos/library.db")
                    parts = self.layout_of(sh)
                    with sh_errors(tool, failing(getattr(os, tool), bad, only_in), sh):
                        out = self.look(sh)
                        if tool == "stat" and not played:
                            continue            # only lstat is asked there
                        self.assertIsNone(out["unfinished"])
                        self.assertRegex(out["reason"], "may hold a Mudos with games and saves|already has Mudos on it")
                        with self.assertRaisesRegex(dualboot.PlanError, "games and saves"):
                            dualboot.remove_unfinished(DISK, sh)
                        with self.assertRaisesRegex(dualboot.PlanError, "games and saves"):
                            dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
                    self.assertEqual(self.layout_of(sh), parts)

    def test_what_lay_there_before_does_not_show_through(self):
        sh, plan = self.cut(4)
        for new in plan.create:
            self.assertEqual(sh.written[new.start], bytes(MiB))

    def test_a_partition_changed_since_the_plan_stops_continue(self):
        sh, _ = self.cut(4)
        again = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, resume=True)
        sh.parts[1].uuid = "99999999-1111-2222-3333-444444444444"
        parts = self.layout_of(sh)
        with self.assertRaisesRegex(dualboot.PlanError, "Nothing was changed"):
            dualboot.apply(again, sh)
        self.assertEqual(self.layout_of(sh), parts)

    def test_a_partition_still_in_use_keeps_the_marker(self):
        sh, plan = self.cut(4)
        root = next(p for p in sh.parts if p.partlabel == "MUDOS-ROOT")
        root.mounted = True
        with self.assertRaisesRegex(dualboot.PlanError, "still in use"):
            dualboot.remove_created(plan, sh)
        root.mounted = False
        self.assertTrue(self.look(sh)["unfinished"])

    def test_a_finished_or_older_mudos_is_never_offered(self):
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        dualboot.apply(plan, sh)
        dualboot.finish(plan, sh)
        next(p for p in sh.parts if p.partlabel == "MUDOS-ROOT").fstype = "btrfs"
        sh.holds["MUDOS-ROOT"] = ["@log/mudos-install.log"]
        self.assertEqual(len(sh.parts), 5)
        self.refused(sh)
        self.assertIn("already has Mudos on it", self.look(sh)["reason"])
        self.assertNotIn("delete the partitions", self.look(sh)["reason"])

    def test_marker_kept_after_finished_install_or_journal_is_never_removed(self):
        for marker_file in ("@log/mudos-install.log", "@log/journal/abcd1234/system.journal"):
            with self.subTest(marker_file=marker_file):
                sh = self.installed()
                sh.holds["MUDOS-ROOT"].append(marker_file)
                out = self.look(sh)
                self.assertIsNone(out["unfinished"])
                self.assertIn("already has Mudos on it", out["reason"])
                self.refused(sh)

    def test_a_failed_installs_log_is_not_a_finished_one(self):
        """RC2-6: the log is kept after a failure too; its last line says so."""
        log = "@log/mudos-install.log"
        for text, finished in ((f"12:00:00 pacstrap\n12:00:01 no\n12:00:01 {dualboot.INSTALL_FAILED}\n", False),
                               ("x\n" * 9000 + dualboot.INSTALL_FAILED + "\n\n", False),
                               ("12:00:00 install finished\n", True), ("", True),
                               # A second try, in the same log, that worked.
                               (f"{dualboot.INSTALL_FAILED}\n12:00:00 install finished\n", True)):
            with self.subTest(text[-60:]):
                sh = cachyos(free_gib=100)
                sh.parts.append(FakePart(3, 480 * GiB, 10 * GiB, "btrfs", "MUDOS-ROOT"))
                sh.holds["MUDOS-ROOT"], sh.text[log] = [log, "@home/"], text
                self.assertIs(dualboot.finished_install(dualboot.inspect(DISK, sh), sh), finished)
                # One with its marker is still offered to be continued or removed.
                sh = self.installed()
                sh.holds["MUDOS-ROOT"].append(log)
                sh.text[log] = text
                self.assertEqual(self.look(sh)["unfinished"] is None, finished)

    def test_player_files_without_marker_or_logs_warn_instead_of_saying_unfinished(self):
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        dualboot.apply(plan, sh)
        dualboot.finish(plan, sh)
        next(p for p in sh.parts if p.partlabel == "MUDOS-ROOT").fstype = "btrfs"
        sh.holds["MUDOS-ROOT"] = ["@home/mudos/Games/save.dat"]
        out = self.look(sh)
        self.assertIsNone(out["unfinished"])
        self.assertIn("may hold a Mudos with games and saves", out["reason"])
        self.assertNotIn("did not finish. Erase the drive", out["reason"])


class BootEntry(unittest.TestCase):
    def test_mudos_entry_goes_first_and_others_stay(self):
        sh = cachyos(free_gib=100)
        dualboot.apply(dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh), sh)
        esp = next(p for p in dualboot.inspect(DISK, sh).partitions if p.partlabel == "MUDOS-ESP")
        entry = dualboot.register_boot_entry(DISK, esp, sh)
        self.assertEqual(entry, "0003")
        self.assertEqual(sh.order, ["0003", "0000", "0001"])
        self.assertEqual(sh.efi["0000"][0], "Limine")       # CachyOS's entry is untouched
        create = next(c for c in sh.calls if "--create-only" in c)
        self.assertEqual(create[create.index("--part") + 1], str(esp.number))
        self.assertEqual(create[create.index("--label") + 1], "Mudos")
        # Running again reuses the entry instead of adding another.
        dualboot.register_boot_entry(DISK, esp, sh)
        self.assertEqual(sum("--create-only" in c for c in sh.calls), 1)


class InstallerCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_script("mudos_live_installer_test", REPO / "builds/common/mudos-live-installer")

    def args(self, **kw):
        base = {"mode": "erase", "shrink": None, "size_gib": None, "inspect": False, "plan": False, "target": "/dev/vda",
                "resume": False, "remove_unfinished": False, "profile": "pc", "hostname": "", "expect_layout": ""}
        base.update(kw)
        return argparse.Namespace(**base)

    def test_validation(self):
        v = self.mod.validate_args
        self.assertEqual(v(self.args()), "")
        self.assertEqual(v(self.args(mode="alongside")), "")
        self.assertEqual(v(self.args(mode="alongside", shrink="/dev/vda2", size_gib=64)), "")
        self.assertIn("--mode alongside", v(self.args(shrink="/dev/vda2", size_gib=64)))
        self.assertIn("--mode alongside", v(self.args(size_gib=64)))
        self.assertIn("needs --size-gib", v(self.args(mode="alongside", shrink="/dev/vda2")))
        self.assertIn("at least 48", v(self.args(mode="alongside", size_gib=20)))
        self.assertIn("partition device", v(self.args(mode="alongside", shrink="vda2", size_gib=64)))
        self.assertIn("--target", v(self.args(mode="alongside", target=None)))
        self.assertIn("either", v(self.args(inspect=True, plan=True)))
        self.assertEqual(v(self.args(mode="alongside", resume=True)), "")
        self.assertIn("--continue needs", v(self.args(resume=True)))
        self.assertIn("--continue needs", v(self.args(mode="alongside", resume=True, size_gib=64)))
        self.assertIn("alone", v(self.args(mode="alongside", remove_unfinished=True)))

    def test_parser_rejects_bad_combinations(self):
        with patch.object(self.mod, "list_install_disks", return_value=[]), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            self.mod.main(["--target", "/dev/vda", "--shrink", "/dev/vda2", "--size-gib", "64"])
        self.assertEqual(ctx.exception.code, 2)

    def test_confirmed_drive_is_checked_by_size_and_serial(self):
        """P2-14: the UI's --expect-size/--expect-serial must match the drive now there."""
        disk = {"path": "/dev/vda", "size": 500 * GiB, "serial": "S1", "size_gb": 500.0, "model": "D", "tran": "virt"}
        for extra in (["--expect-size", str(250 * GiB)], ["--expect-serial", "OTHER"]):
            with patch.object(self.mod, "list_install_disks", return_value=[disk]), \
                    patch.object(self.mod, "make_plan") as plan, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(self.mod.main(["--target", "/dev/vda", "--yes", *extra]), 1)
            plan.assert_not_called()
            self.assertIn("not the drive you chose", err.getvalue())

    def run_failing(self, install, **patches):
        """main() on an erase install whose install_system step is replaced."""
        disk = {"path": "/dev/vda", "size": 500 * GiB, "serial": "S1", "size_gb": 500.0, "model": "D", "tran": "virt"}
        ran: list[list[str]] = []
        done = self.mod.subprocess.CompletedProcess([], 0)
        with patch.object(self.mod, "list_install_disks", return_value=[disk]), \
                patch.object(self.mod, "make_plan", return_value=dualboot.Plan("/dev/vda", "erase", "erase")), \
                patch.object(self.mod.recovery, "needs_charger", return_value=False), \
                patch.object(self.mod.subprocess, "run", side_effect=lambda cmd, **_k: ran.append(cmd) or done), \
                patch.object(self.mod, "_log_line"), \
                patch.object(self.mod.dualboot, "DiskPin"), \
                patch.object(self.mod, "install_system", install), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            rc = self.mod.main(["--target", "/dev/vda", "--yes"])
        return rc, ran, err.getvalue()

    def test_a_failed_erase_install_lets_go_of_the_drive(self):
        """Still mounted at /mnt, the drive was not offered for a second try."""
        def stop(*_a):
            self.mod.MOUNTED = True
            raise self.mod.subprocess.CalledProcessError(1, ["pacstrap", "/mnt"])
        rc, ran, _err = self.run_failing(stop)
        self.assertEqual(rc, 1)
        self.assertEqual(ran, [["umount", "-R", "/mnt"]])       # swap and mounts of others stay

        def before_mounting(*_a):
            raise ValueError("no internet")
        self.assertEqual(self.run_failing(before_mounting)[1], [])

    def test_a_failed_installs_log_is_kept_before_the_drive_is_let_go(self):
        order = []
        with patch.object(self.mod, "keep_failed_log", lambda plan, why: order.append(str(why))), \
                patch.object(self.mod, "release_target", lambda: order.append("released")):
            def stop(*_a):
                raise ValueError("no space")
            self.run_failing(stop)
        self.assertEqual(order, ["no space", "released"])

    def test_the_kept_log_of_a_failure(self):
        mod, plan = self.mod, dualboot.Plan("/dev/vda", "erase", "erase")
        with tempfile.TemporaryDirectory() as tmp:
            root, live = Path(tmp) / "mnt", Path(tmp) / "live.log"
            logs = root / "var/log"
            logs.mkdir(parents=True)
            saved = logs / "mudos-install.log"
            live.write_text("12:00:00 pacstrap\n")
            with patch.object(mod, "MOUNT_ROOT", root), patch.object(mod, "LOG_FILE", live), \
                    patch.object(mod.os.path, "ismount", side_effect=lambda p: Path(p) == logs) as mounted:
                mod.keep_failed_log(plan, ValueError("no space\nleft"))
                text = saved.read_text()
                self.assertTrue(text.startswith("12:00:00 pacstrap\n"))
                self.assertIn(" no space left\n", text)
                self.assertNotIn("install finished", text)
                self.assertFalse(dualboot._log_of_finished_install(saved))
                self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
                # Tried again, and finished: the log says that.
                mod.keep_log()
                self.assertTrue(dualboot._log_of_finished_install(saved))
                # Failed after that, before it was committed: it did not finish.
                mod.keep_failed_log(plan, ValueError("limine"))
                self.assertFalse(dualboot._log_of_finished_install(saved))
                # A full drive: no half log that would pass for a finished one's.
                mod.keep_log()
                with patch.object(mod.os, "replace", side_effect=OSError(28, "full")):
                    mod.keep_failed_log(plan, ValueError("full"))
                self.assertEqual(list(logs.iterdir()), [])
                # Whole on the drive (only the PC's boot menu failed): as it is.
                mod.keep_log()
                plan.committed = True
                mod.keep_failed_log(plan, ValueError("boot menu"))
                self.assertTrue(dualboot._log_of_finished_install(saved))
                # Nothing mounted there: nothing written into the live system.
                saved.unlink()
                plan.committed = False
                mounted.side_effect = lambda _p: False
                mod.keep_failed_log(plan, ValueError("early"))
                mod.keep_failed_log(None, ValueError("early"))
                self.assertFalse(saved.exists())

    def test_another_mount_at_mnt_is_not_taken_away(self):
        with patch.object(self.mod.os.path, "ismount", return_value=True), \
                patch.object(self.mod.dualboot, "apply") as apply, \
                self.assertRaisesRegex(ValueError, "nothing on the drive was changed"):
            self.mod.partition_and_format("/dev/vda", plan=dualboot.Plan("/dev/vda", "erase", "erase"))
        apply.assert_not_called()

    def test_what_was_agreed_to_is_the_plan_that_was_shown(self):
        """Between the plan and Install, a partition got another system."""
        mod = self.mod
        for changed in (False, True):
            sh = cachyos(free_gib=100)
            shown = io.StringIO()
            with patch.object(mod.recovery, "recovery_source", return_value=None):
                args = self.args(mode="alongside", plan=True)
                with contextlib.redirect_stdout(shown):
                    self.assertEqual(mod.install_to(DISK, {}, args, sh), 0)
                layout = json.loads(shown.getvalue())["layout"]
                if changed:
                    sh.parts[1].uuid = "99999999-1111-2222-3333-444444444444"
                args = self.args(mode="alongside", expect_layout=layout)
                if changed:
                    with self.assertRaisesRegex(dualboot.PlanError, "changed after this was shown"):
                        mod.make_plan(DISK, args, sh)
                else:
                    mod.make_plan(DISK, args, sh)

    def test_the_file_systems_get_the_ids_that_were_written_down(self):
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        ran = []

        class Stop(Exception):
            pass

        def run(cmd, **_k):
            ran.append(cmd)
            if cmd[0] == "mkfs.btrfs":
                raise Stop
        with patch.object(self.mod, "InstallerShell", return_value=sh), patch.object(self.mod, "run", run), \
                self.assertRaises(Stop):
            self.mod.partition_and_format(DISK, plan=plan)
        made = {cmd[0]: cmd[cmd.index("-i" if cmd[0] == "mkfs.fat" else "-U") + 1] for cmd in ran if "mkfs" in cmd[0]}
        marker = next(p for p in sh.parts if p.partlabel == dualboot.MARKER_LABEL)
        noted = dualboot.read_marker(sh.written[marker.start])["filesystems"]
        self.assertEqual(made, {"mkfs.fat": noted["MUDOS-ESP"].replace("-", ""), "mkfs.ext4": noted["MUDOS-RECOVERY"],
                                "mkfs.btrfs": noted["MUDOS-ROOT"]})

    def test_a_drive_swapped_after_it_was_chosen_is_never_changed(self):
        """Another disk takes the name (same size, no serial): the next
        command that would change it does not run."""
        mod = self.mod
        with tempfile.NamedTemporaryFile() as disk:
            seq = ["7"]
            ran = []
            done = SimpleNamespace(stdout=iter(()), wait=lambda: 0)
            with patch.object(mod.dualboot, "disk_seq", lambda _d: seq[0]), \
                    patch.object(mod.subprocess, "Popen", side_effect=lambda cmd, **_k: ran.append(cmd) or done), \
                    patch.object(mod, "_log_line"), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(dualboot.PlanError):
                    dualboot.DiskPin(disk.name, "6")            # swapped before Install was pressed
                pin = dualboot.DiskPin(disk.name, "7")
                try:
                    with patch.object(mod, "PIN", pin):
                        mod.run(["wipefs", "-af", disk.name])
                        seq[0] = "8"
                        for cmd in mod.CHANGES_DISKS:
                            with self.assertRaises(dualboot.PlanError):
                                mod.run([cmd, disk.name])
                        with self.assertRaises(dualboot.PlanError):
                            mod.InstallerShell().write_bytes(disk.name, 0, b"x")
                        seq[0] = ""                             # not known: as good as swapped
                        with self.assertRaises(dualboot.PlanError):
                            mod.InstallerShell().run(["sgdisk", "-d", "1", disk.name])
                finally:
                    pin.close()
            self.assertEqual(ran, [["wipefs", "-af", disk.name]])
            self.assertEqual(Path(disk.name).read_bytes(), b"")

    def test_after_the_sync_nothing_takes_the_install_out_again(self):
        """The boot entry failed: the new partitions, whole by then, were
        deleted, with the PC's boot order pointing at them."""
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        dualboot.apply(plan, sh)
        plan.committed = True
        self.assertEqual(dualboot.remove_created(plan, sh), [])
        self.assertEqual(len(sh.parts), 6)
        # In install_system: synced, then committed, then the boot entry, and
        # the stick's sign-ins last of all.
        text = (REPO / "builds/common/mudos-live-installer").read_text()
        body = text[text.index("def install_system("):text.index("def validate_args(")]
        steps = [body.index(s) for s in ('run(["sync", "-f"', "plan.committed = True", "dualboot.register_boot_entry(",
                                         "dualboot.finish(", "clear_one_time_accounts()")]
        self.assertEqual(steps, sorted(steps))

    def test_a_failed_pacstrap_says_what_went_wrong(self):
        for said, told in (("error: failed retrieving file 'mesa.pkg' from mirror", "internet"),
                           ("error: Partition /mnt too full\nerror: not enough free disk space", "filled up"),
                           ("error: mesa: signature from \"X\" is invalid", "damaged"),
                           ("error: could not find or read package", "mudos-install.log")):
            def stop(*_a, said=said):
                raise self.mod.subprocess.CalledProcessError(1, ["pacstrap", "/mnt"], output=said)
            self.assertIn(told, self.run_failing(stop)[2])

    def test_a_stopped_download_is_tried_again_and_keeps_what_arrived(self):
        mod = self.mod
        slow = "error: failed retrieving file 'mesa.pkg' : Operation too slow. Less than 1 bytes/sec"
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            (cache / "linux.pkg").write_text("whole")
            half = cache / "mesa.pkg.part"
            half.write_text("half")
            said, kept = [slow, "error: mesa.pkg : HTTP server does not seem to support byte ranges. Cannot resume."], []

            def run(cmd, **_k):
                kept.append(half.exists())
                if said:
                    raise mod.subprocess.CalledProcessError(1, cmd, output=said.pop(0))
            with patch.object(mod, "run", run), patch.object(mod.time, "sleep") as slept, \
                    patch.object(mod, "_log_line"), contextlib.redirect_stdout(io.StringIO()):
                mod.run_downloading(["pacstrap"], cache)
                self.assertEqual(kept, [True, True, False])
                self.assertEqual([c.args[0] for c in slept.call_args_list], [5, 15])
                self.assertTrue((cache / "linux.pkg").exists())
                # Not for ever, and not for anything else.
                for text, tries in ((slow, 5), ("error: disk full", 1)):
                    said[:], kept[:] = [text] * 9, []
                    with self.assertRaises(mod.subprocess.CalledProcessError):
                        mod.run_downloading(["pacstrap"], cache)
                    self.assertEqual(len(kept), tries)

    def test_the_long_steps_show_how_far_they_are(self):
        mod = self.mod
        shown = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, patch.object(mod, "JSON_PROGRESS", True), \
                patch.object(mod, "_log_line"), contextlib.redirect_stdout(shown):
            (Path(tmp) / "old.pkg").write_bytes(bytes(1 << 20))
            mod.emit("Downloading…", 0.22)
            progress = mod.PackageProgress(Path(tmp))
            progress.line("Packages (2) linux-1  mesa-2")
            progress.line("Total Download Size:   3.00 MiB")
            (Path(tmp) / "download-x").mkdir()          # what is under way counts too
            (Path(tmp) / "download-x/mesa.pkg.part").write_bytes(bytes(1 << 20))
            progress.look()
            progress.look()
            progress.line("installing linux...")
            progress.look()
        said = [json.loads(ln) for ln in shown.getvalue().splitlines()]
        self.assertEqual([(e["stage"], e["progress"], e["detail"]) for e in said],
                         [("Downloading…", 0.22, ""), ("Downloading…", 0.32, "Downloaded 2 of 4 MB"),
                          ("Downloading…", 0.495, "Installing part 1 of 2")])

    def test_only_what_was_copied_is_named(self):
        words = self.mod.copied_words
        self.assertEqual(words(None, None), [])
        self.assertEqual(words(b'{"version": 1, "wifi": {"ssid": "Home", "psk": "x"}}', None), ["Wi-Fi"])
        self.assertEqual(words(b'{"version": 1, "wifi": null, "timezone": "Europe/London"}', b"x"),
                         ["settings", "sign-ins"])
        for damaged in (b"{", b"[]", b'{"wifi": "Home"}'):
            self.assertEqual(words(damaged, None), [])

    def test_a_cut_download_from_github_counts_as_stopped(self):
        for said, again in (("curl: (18) end of response with 999000 bytes missing", True),
                            ("curl: (28) Operation too slow.", True), ("curl: (35) TLS connect error", True),
                            ("curl: (23) Failure writing output to destination", False), ("gcc: error", False)):
            self.assertEqual(self.mod.download_stopped(said), again, said)

    def test_no_internet_is_found_before_the_drive_is_touched(self):
        mod = self.mod
        with patch.object(mod.recovery, "recovery_source", return_value=None), \
                patch.object(mod.recovery, "live_payload", contextlib.nullcontext), \
                patch.object(mod, "emit"), patch.object(mod, "stage_seed"), patch.object(mod, "ensure_pacman_ready"), \
                patch.object(mod, "run", return_value=mod.subprocess.CompletedProcess([], 1)) as ran, \
                patch.object(mod, "partition_and_format") as partition, \
                self.assertRaisesRegex(ValueError, "nothing on the drive was changed"):
            mod.install_system("/dev/vda", "pc", "mudos", dualboot.Plan("/dev/vda", "erase", "erase"))
        partition.assert_not_called()
        self.assertEqual(ran.call_args[0][0][:2], ["pacman", "-Sy"])

    def test_a_package_the_servers_do_not_have_is_found_before_the_drive_is_touched(self):
        mod = self.mod
        with patch.object(mod.recovery, "recovery_source", return_value=None), \
                patch.object(mod.recovery, "live_payload", contextlib.nullcontext), \
                patch.object(mod, "emit"), patch.object(mod, "stage_seed"), patch.object(mod, "ensure_pacman_ready"), \
                patch.object(mod, "run", return_value=mod.subprocess.CompletedProcess([], 0)), \
                patch.object(mod, "_log_line") as logged, \
                patch.object(mod.subprocess, "run", return_value=mod.subprocess.CompletedProcess(
                    [], 1, "", "error: target not found: limine")) as asked, \
                patch.object(mod, "partition_and_format") as partition, \
                self.assertRaisesRegex(ValueError, "nothing on the drive was changed"):
            mod.install_system("/dev/vda", "pc", "mudos", dualboot.Plan("/dev/vda", "erase", "erase"))
        partition.assert_not_called()
        self.assertIn("limine", asked.call_args[0][0])
        self.assertIn("target not found", logged.call_args[0][0])

    def test_the_swap_file_leaves_room_for_the_system(self):
        """The smallest drives offered: 48 GiB erased, 48 GiB alongside."""
        smallest = recovery.MIN_DISK_GIB - dualboot.ERASE_ESP_GIB - dualboot.RECOVERY_GIB
        for memory, root, swap in ((16, smallest, 4), (64, smallest, 4), (16, 46, 16), (16, 400, 16), (8, 400, 8), (2, 400, 4)):
            with patch("builtins.open", return_value=io.StringIO(f"MemTotal: {memory * 1048576} kB\n")):
                self.assertEqual(self.mod.swap_gib(root), swap)
        self.assertGreaterEqual(smallest - 4, self.mod.SYSTEM_GIB)

    def test_alongside_install_never_wipes_the_drive(self):
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        ran: list[list[str]] = []

        def fake_run(cmd, *, check=True, input_text=None):
            ran.append(list(cmd))
            return self.mod.subprocess.CompletedProcess(cmd, 0)

        with patch.object(self.mod, "run", fake_run), \
                patch.object(self.mod.dualboot, "apply", lambda plan, _sh: {
                    "MUDOS-ESP": f"{DISK}p3", "MUDOS-ROOT": f"{DISK}p4", "MUDOS-RECOVERY": f"{DISK}p5"}), \
                patch.object(self.mod.subprocess, "run"), \
                patch.object(self.mod, "MOUNT_ROOT", Path("/nonexistent-mudos-test")), \
                patch.object(self.mod.shutil, "disk_usage", return_value=SimpleNamespace(total=74 * GiB)), \
                patch.object(Path, "mkdir"):
            self.mod.partition_and_format(DISK, plan=plan)
        wipes = [c for c in ran if c[0] == "wipefs"]
        self.assertEqual(sorted(c[-1] for c in wipes), [f"{DISK}p3", f"{DISK}p4", f"{DISK}p5"])
        self.assertFalse(any("--zap-all" in c for c in ran))


class RecoveryLookups(unittest.TestCase):
    """Recovery finds MUDOS-* partitions by name and PARTUUID, not number."""

    LSBLK = json.dumps({"blockdevices": [{"path": DISK, "type": "disk", "pkname": None, "children": [
        {"path": f"{DISK}p1", "type": "part", "pkname": "mudostest0", "partuuid": "AAAAAAAA-0000-0000-0000-000000000001",
         "partlabel": "EFI system partition"},
        {"path": f"{DISK}p2", "type": "part", "pkname": "mudostest0", "partuuid": "aaaaaaaa-0000-0000-0000-000000000002",
         "partlabel": "CachyOS"},
        {"path": f"{DISK}p5", "type": "part", "pkname": "mudostest0", "partuuid": "aaaaaaaa-0000-0000-0000-000000000005",
         "partlabel": "MUDOS-ESP"},
        {"path": f"{DISK}p6", "type": "part", "pkname": "mudostest0", "partuuid": "aaaaaaaa-0000-0000-0000-000000000006",
         "partlabel": "MUDOS-ROOT"},
        {"path": f"{DISK}p7", "type": "part", "pkname": "mudostest0", "partuuid": "aaaaaaaa-0000-0000-0000-000000000007",
         "partlabel": "MUDOS-RECOVERY"},
    ]}]})

    def fake_get(self, *argv):
        if argv[:2] == ("lsblk", "-J"):
            return self.LSBLK
        if argv[:2] == ("lsblk", "-dnro"):
            name, dev = argv[2], argv[3]
            if name == "PKNAME":
                return "mudostest0"
            if name == "MOUNTPOINTS":
                return ""
            part = next(p for p in json.loads(self.LSBLK)["blockdevices"][0]["children"] if p["path"] == dev)
            return part[name.lower()]
        if argv[0] == "findmnt":
            return {"SOURCE": f"{DISK}p5", "UUID": "11111111-2222-3333-4444-555555555555"}[argv[3]]
        raise AssertionError(argv)

    def test_reinstall_target_by_label(self):
        ours = "aaaaaaaa-0000-0000-0000-000000000007"
        with patch.object(recovery, "get", self.fake_get), patch.object(recovery, "named_recovery", return_value=ours):
            esp, root = recovery.check_reinstall_target(DISK, f"{DISK}p7")
            self.assertEqual((esp, root), (f"{DISK}p5", f"{DISK}p6"))
            with self.assertRaisesRegex(ValueError, "not the installer source"):
                recovery.check_reinstall_target(DISK, f"{DISK}p6")

    def test_reinstall_never_formats_another_partition_of_that_name(self):
        """The kept installer went by the name: a partition made since in
        place of the console's, and called the same, was formatted."""
        root = "aaaaaaaa-0000-0000-0000-000000000006"
        with tempfile.TemporaryDirectory() as td, patch.object(recovery, "get", self.fake_get), \
                patch.object(recovery, "LIVE_MOUNT", Path(td)), \
                patch.object(recovery, "named_recovery", return_value="") as named:
            def check():
                return recovery.check_reinstall_target(DISK, f"{DISK}p7")
            record = Path(td) / recovery.INSTALLATION
            with self.assertRaisesRegex(ValueError, "nothing was changed"):
                check()                 # nothing recorded, and no Mudos of this recovery partition in it
            named.return_value = "aaaaaaaa-0000-0000-0000-000000000007"
            check()
            named.return_value = ""     # a damaged system can still be restored
            record.write_text(json.dumps({"MUDOS-ESP": root[:-1] + "5", "MUDOS-ROOT": root}))
            check()
            for text in (json.dumps({"MUDOS-ESP": root[:-1] + "5", "MUDOS-ROOT": root[:-1] + "9"}), "{}", "", "[]"):
                record.write_text(text)
                with self.assertRaisesRegex(ValueError, "nothing was changed"):
                    check()

    def test_the_installation_is_written_down_beside_the_kept_installer(self):
        with tempfile.TemporaryDirectory() as td:
            def get(*argv):
                return f"{DISK}p{5 if argv[-1].endswith('boot') else 6}" if argv[0] == "findmnt" else self.fake_get(*argv)
            with patch.object(recovery, "get", get):
                recovery.record_installation(Path(td), Path("/mnt"))
            self.assertEqual(json.loads((Path(td) / recovery.INSTALLATION).read_text()),
                             {"MUDOS-ESP": "aaaaaaaa-0000-0000-0000-000000000005",
                              "MUDOS-ROOT": "aaaaaaaa-0000-0000-0000-000000000006"})

    def test_partition_by_partuuid(self):
        with patch.object(recovery, "get", self.fake_get):
            self.assertEqual(recovery.partition_by_partuuid("AAAAAAAA-0000-0000-0000-000000000007"), f"{DISK}p7")
            with self.assertRaises(ValueError):
                recovery.partition_by_partuuid("bbbbbbbb-0000-0000-0000-000000000007")

    def test_mudos_recovery_finds_partition_7(self):
        mod = load_script("mudos_recovery_cli_test", REPO / "system/lib/mudos-recovery")
        with patch.object(recovery, "get", self.fake_get), \
                patch.object(mod.INSTALL_ID.__class__, "read_text",
                             lambda _self: "aaaaaaaa-0000-0000-0000-000000000007\n"):
            disk, device = mod.installed_partitions()
        self.assertEqual((disk, device), (DISK, f"{DISK}p7"))
        self.assertIsNone(re.search(r"partition_path\(disk, [123]\)", (REPO / "system/lib/mudos-recovery").read_text()))


if __name__ == "__main__":
    unittest.main()


class RetargetBootEntriesTest(unittest.TestCase):
    """Factory reset on the Steam Deck (2026-12-21): the restored limine.conf
    still named the reformatted root, so the console never booted."""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_script("mudos_live_installer_retarget", REPO / "builds/common/mudos-live-installer")

    def test_every_entry_points_at_the_new_root(self):
        old, new = "23cdeddb-d201-4bbb-9c56-16b78617dfaa", "11111111-2222-3333-4444-555555555555"
        with tempfile.TemporaryDirectory() as tmp:
            esp = Path(tmp)
            (esp / "limine.conf").write_text(
                "timeout: 0\n/+CachyOS\n//linux-cachyos\n    cmdline: quiet rw rootflags=subvol=/@ root=UUID=" + old + "\n"
                "//linux-cachyos-lts\n    cmdline: quiet rw root=UUID=" + old + "\n"
                "/+CachyOS (new machine-id)\n//linux-cachyos\n    cmdline: quiet rw root=UUID=" + new + "\n")
            self.assertEqual(self.mod.retarget_boot_entries(esp, new), 2)
            text = (esp / "limine.conf").read_text()
            self.assertNotIn(old, text)
            self.assertEqual(text.count("root=UUID=" + new), 3)
            self.assertEqual(self.mod.retarget_boot_entries(esp, new), 0)   # idempotent

    def test_a_failed_write_leaves_the_old_file_whole(self):
        """P2-16: limine.conf is replaced by rename, never truncated in place."""
        with tempfile.TemporaryDirectory() as tmp:
            esp = Path(tmp)
            conf = esp / "limine.conf"
            conf.write_text("cmdline: root=UUID=aaaa\n")
            with patch.object(self.mod.os, "fsync", side_effect=OSError("power cut")), \
                    self.assertRaises(OSError):
                self.mod.retarget_boot_entries(esp, "bbbb")
            self.assertEqual(conf.read_text(), "cmdline: root=UUID=aaaa\n")
            self.assertEqual(sorted(p.name for p in esp.iterdir()), ["limine.conf"])
            self.assertEqual(self.mod.retarget_boot_entries(esp, "bbbb"), 1)
            self.assertEqual(conf.read_text(), "cmdline: root=UUID=bbbb\n")

    def test_no_limine_conf_is_fine(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.mod.retarget_boot_entries(Path(tmp), "x"), 0)


class DualbootVmCheckWording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_script("dualboot_vm_check_test", REPO / "tools/dualboot_vm_check.py")

    def run_check(self, reason: str, plan_err: str | None = None, unfinished=None):
        import shutil
        plan_msg = reason if plan_err is None else plan_err
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            def fake_path(*parts):
                if parts and parts[0] == "/run/t/os":
                    return base.joinpath(*parts[1:])
                return Path(*parts)

            def fake_make_root(*_args):
                for child in base.iterdir():
                    shutil.rmtree(child) if child.is_dir() else child.unlink()

            fake_marked = SimpleNamespace(filesystems={"MUDOS-ROOT": "ours-uuid"})
            with patch.object(self.mod, "Path", fake_path), \
                    patch.object(self.mod, "make_root", fake_make_root), \
                    patch.object(self.mod, "mount"), \
                    patch.object(self.mod, "umount"), \
                    patch.object(self.mod, "load_installer_main", return_value=1), \
                    patch.object(self.mod.dualboot, "inspect", return_value=object()), \
                    patch.object(self.mod.dualboot, "marked_unfinished", return_value=fake_marked), \
                    patch.object(self.mod.dualboot, "suggest", return_value={"unfinished": unfinished, "reason": reason}), \
                    patch.object(self.mod.dualboot, "plan_alongside", side_effect=dualboot.PlanError(plan_msg)):
                self.mod.reused_partitions_check(object(), "/dev/fake")

    def test_accepts_reused_and_may_hold_mudos_wording(self):
        self.run_check("If you do not need what is on them, remove them with your own partition tool, then try again.")
        self.run_check(
            "This drive may hold a Mudos with games and saves. Try to start it from the PC's boot menu first."
        )

    def test_rejects_unrelated_reason_and_unfinished_flag(self):
        with self.assertRaises(AssertionError):
            self.run_check("An earlier Mudos install on this drive did not finish. Erase the drive to start again.")
        with self.assertRaises(AssertionError):
            self.run_check(
                "This drive may hold a Mudos with games and saves.",
                unfinished={"size_gib": 64},
            )
        with self.assertRaises(AssertionError):
            self.run_check(
                "This drive may hold a Mudos with games and saves.",
                plan_err="Some other error",
            )


class RootAndSkelSafetyTest(unittest.TestCase):
    """Regression tests for dev11 review #1 and #3."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        dev_keys = Path(td.name) / "authorized_keys"
        dev_keys.write_text(UnfinishedInstall.DEV_SSH_KEY)
        p = patch.object(dualboot, "DEV_SSH_KEYS", dev_keys)
        p.start()
        self.addCleanup(p.stop)

    def _installed_with_marker(self):
        sh = cachyos(free_gib=100)
        plan = dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh)
        dualboot.apply(plan, sh)
        for p in sh.parts[2:]:
            if p.partlabel in dualboot.FS_TYPES:
                p.fstype, p.uuid = dualboot.FS_TYPES[p.partlabel], plan.filesystems[p.partlabel]
        sh.holds = {k: list(v) for k, v in UnfinishedInstall.WRITTEN.items()}
        sh.text = {"@/etc/machine-id": "ab" * 16 + "\n", "@/usr/share/limine/BOOTX64.EFI": "limine",
                   "EFI/BOOT/BOOTX64.EFI": "limine",
                   "@/root/.ssh/authorized_keys": UnfinishedInstall.DEV_SSH_KEY,
                   "@home/mudos/.ssh/authorized_keys": UnfinishedInstall.DEV_SSH_KEY}
        sh.holds["MUDOS-ROOT"] += ["@/etc/machine-id", "@/usr/share/limine/BOOTX64.EFI"]
        UnfinishedInstall.write_flatpak_provenance(sh)
        return sh

    def _look(self, sh):
        return dualboot.suggest(dualboot.inspect(DISK, sh), sh)

    def _refused(self, sh):
        self.assertIsNone(self._look(sh)["unfinished"])
        parts = [(p.number, p.start, p.size, p.partuuid, p.partlabel) for p in sh.parts]
        with self.assertRaises(dualboot.PlanError):
            dualboot.remove_unfinished(DISK, sh)
        with self.assertRaises(dualboot.PlanError):
            dualboot.plan_alongside(dualboot.inspect(DISK, sh), sh, resume=True)
        self.assertEqual([(p.number, p.start, p.size, p.partuuid, p.partlabel) for p in sh.parts], parts)

    def test_root_unexpected_dotfiles_and_ssh_keys_block_removal(self):
        for entry in ("@/root/.ssh/id_ed25519", "@/root/.ssh/config", "@/root/.bashrc", "@/root/.gnupg/"):
            with self.subTest(entry=entry):
                sh = self._installed_with_marker()
                sh.holds["MUDOS-ROOT"].append(entry)
                self._refused(sh)
                out = self._look(sh)
                self.assertIn("may hold a Mudos with games and saves", out["reason"])
                self.assertNotIn("own partition tool", out["reason"])

    def test_root_and_home_symlinks_and_modified_skel_files_block_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            skel = top / "@/etc/skel"
            home = top / "@home/mudos"
            root_ssh = top / "@/root/.ssh"
            skel.mkdir(parents=True)
            home.mkdir(parents=True)
            root_ssh.mkdir(parents=True)
            (skel / ".bashrc").write_text("export FOO=1\n")
            (home / ".bashrc").write_text("export FOO=1\n")
            (root_ssh / "authorized_keys").write_text(UnfinishedInstall.DEV_SSH_KEY)
            self.assertEqual(dualboot._other_on_root(top), "")

            # Modified player .bashrc matching skel name only.
            (home / ".bashrc").write_text("export FOO=2\n")
            self.assertEqual(dualboot._other_on_root(top), "home/.bashrc")

            # Symlink replacing .bashrc (even pointing to skel file).
            (home / ".bashrc").unlink()
            (home / ".bashrc").symlink_to(skel / ".bashrc")
            self.assertEqual(dualboot._other_on_root(top), "home/.bashrc")

            # Restore matching .bashrc; verify unexpected home authorized_keys sibling.
            (home / ".bashrc").unlink()
            (home / ".bashrc").write_text("export FOO=1\n")
            (home / ".ssh").mkdir(parents=True)
            (home / ".ssh/authorized_keys2").write_text("ssh-ed25519 BBBB\n")
            self.assertEqual(dualboot._other_on_root(top), "home/.ssh/authorized_keys2")
            (home / ".ssh/authorized_keys2").unlink()

            # Symlink replacing @/root/.ssh/authorized_keys.
            (root_ssh / "authorized_keys").unlink()
            (root_ssh / "authorized_keys").symlink_to(skel / ".bashrc")
            self.assertEqual(dualboot._other_on_root(top), "root/.ssh/authorized_keys")

            # Symlink replacing @/root/.ssh directory itself.
            (root_ssh / "authorized_keys").unlink()
            root_ssh.rmdir()
            root_ssh.symlink_to(skel)
            self.assertEqual(dualboot._other_on_root(top), "root/.ssh")

    def test_unreadable_root_or_skel_file_is_treated_as_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            skel = top / "@/etc/skel"
            home = top / "@home/mudos"
            root_ssh = top / "@/root/.ssh"
            skel.mkdir(parents=True)
            home.mkdir(parents=True)
            root_ssh.mkdir(parents=True)
            (skel / ".bashrc").write_text("export FOO=1\n")
            (home / ".bashrc").write_text("export FOO=1\n")
            (root_ssh / "authorized_keys").write_text(UnfinishedInstall.DEV_SSH_KEY)

            real_open = os.open

            def fail_open(path, flags, *args):
                if Path(path).name == ".bashrc" and Path(path).parent == home:
                    raise OSError(5, "Input/output error")
                return real_open(path, flags, *args)

            with patch.object(dualboot.os, "open", side_effect=fail_open):
                with self.assertRaises(OSError):
                    dualboot._other_on_root(top)

            def fail_auth(path, flags, *args):
                if Path(path).name == "authorized_keys" and Path(path).parent == root_ssh:
                    raise OSError(5, "Input/output error")
                return real_open(path, flags, *args)

            with patch.object(dualboot.os, "open", side_effect=fail_auth):
                with self.assertRaises(OSError):
                    dualboot._other_on_root(top)

    def test_marked_player_files_with_empty_logs_warn_and_preserve_reason(self):
        sh = self._installed_with_marker()
        sh.holds["MUDOS-ROOT"] = [f for f in sh.holds["MUDOS-ROOT"] if not f.startswith("@log/")]
        sh.holds["MUDOS-ROOT"] += ["@log/", "@home/mudos/Games/save.dat"]
        out = self._look(sh)
        self.assertIsNone(out["unfinished"])
        self.assertIn("may hold a Mudos with games and saves", out["reason"])
        self.assertIn("home/Games/save.dat", out["reason"])
        self.assertNotIn("own partition tool", out["reason"])
        self._refused(sh)

    def test_modified_bashrc_under_marker_is_refused_with_games_warning(self):
        sh = self._installed_with_marker()
        sh.text["@/etc/skel/.bashrc"] = "# default\n"
        sh.text["@home/mudos/.bashrc"] = "# player edit\n"
        out = self._look(sh)
        self.assertIsNone(out["unfinished"])
        self.assertIn("may hold a Mudos with games and saves", out["reason"])
        self.assertIn("home/.bashrc", out["reason"])
        self.assertNotIn("own partition tool", out["reason"])
        self._refused(sh)

    def test_edited_or_unproven_authorized_keys_block_removal(self):
        for target in ("@/root/.ssh/authorized_keys", "@home/mudos/.ssh/authorized_keys"):
            with self.subTest(target=target):
                sh = self._installed_with_marker()
                sh.text[target] = "ssh-ed25519 AAAA user@laptop\n"
                out = self._look(sh)
                self.assertIsNone(out["unfinished"])
                self.assertIn("may hold a Mudos with games and saves", out["reason"])
                self._refused(sh)

    def test_edited_flatpak_file_and_missing_provenance_block_removal(self):
        # Edited allowlisted repo/config content differs from recorded SHA-256.
        sh = self._installed_with_marker()
        sh.text["@home/mudos/.local/share/flatpak/repo/config"] = "player secret data\n"
        out = self._look(sh)
        self.assertIsNone(out["unfinished"])
        self.assertIn("may hold a Mudos with games and saves", out["reason"])
        self.assertIn("repo/config", out["reason"])
        self._refused(sh)

        # Missing or corrupted provenance manifest refuses deletion when Flatpak files exist.
        sh_missing = self._installed_with_marker()
        marker = next(p for p in sh_missing.parts if p.partlabel == dualboot.MARKER_LABEL)
        sh_missing.written[marker.start + dualboot.PROVENANCE_OFFSET] = bytes(dualboot.PROVENANCE_BYTES)
        self.assertIsNone(self._look(sh_missing)["unfinished"])
        self._refused(sh_missing)

        sh_corrupt = self._installed_with_marker()
        marker = next(p for p in sh_corrupt.parts if p.partlabel == dualboot.MARKER_LABEL)
        sh_corrupt.written[marker.start + dualboot.PROVENANCE_OFFSET] = b"corrupt"
        self.assertIsNone(self._look(sh_corrupt)["unfinished"])
        self._refused(sh_corrupt)

        # Unrecorded allowlisted Flatpak file is rejected even when a manifest exists.
        sh_extra = self._installed_with_marker()
        UnfinishedInstall.write_flatpak_provenance(sh_extra, files={".local/share/flatpak/.changed": "0" * 64})
        self.assertIsNone(self._look(sh_extra)["unfinished"])
        self._refused(sh_extra)

        # record_flatpak_provenance writes hashes matching disk content and permits clean removal.
        sh_rec = self._installed_with_marker()
        marker = next(p for p in sh_rec.parts if p.partlabel == dualboot.MARKER_LABEL)
        sh_rec.written.pop(marker.start + dualboot.PROVENANCE_OFFSET)
        with tempfile.TemporaryDirectory() as tmp:
            home_dir = Path(tmp)
            cfg = home_dir / ".local/share/flatpak/repo/config"
            cfg.parent.mkdir(parents=True)
            cfg.write_text("[core]\nrepo_version=1\n")
            sh_rec.holds["MUDOS-ROOT"] = [
                f for f in sh_rec.holds["MUDOS-ROOT"] if ".local/share/flatpak/" not in f
            ] + ["@home/mudos/.local/share/flatpak/repo/config"]
            sh_rec.text["@home/mudos/.local/share/flatpak/repo/config"] = "[core]\nrepo_version=1\n"
            plan = SimpleNamespace(mode="alongside", disk=DISK, marker=marker, created={marker.partuuid: marker.path})
            recorded = dualboot.record_flatpak_provenance(plan, home_dir, sh_rec)
            self.assertEqual(list(recorded), [".local/share/flatpak/repo/config"])
            self.assertIsNotNone(self._look(sh_rec)["unfinished"])
            dualboot.remove_unfinished(DISK, sh_rec)

        # Release / non-dev image has no installer dev SSH key material: any key blocks removal.
        missing = Path("/nonexistent/mudos-dev-authorized-keys")
        with patch.object(dualboot, "DEV_SSH_KEYS", missing):
            sh = self._installed_with_marker()
            out = self._look(sh)
            self.assertIsNone(out["unfinished"])
            self.assertIn("may hold a Mudos with games and saves", out["reason"])
            self._refused(sh)

            # Without SSH keys on a non-dev image, clean installer files are still removable.
            sh_clean = self._installed_with_marker()
            sh_clean.holds["MUDOS-ROOT"] = [
                f for f in sh_clean.holds["MUDOS-ROOT"] if not f.endswith(".ssh/authorized_keys")
            ]
            self.assertIsNotNone(self._look(sh_clean)["unfinished"])
            dualboot.remove_unfinished(DISK, sh_clean)

    def test_unexpected_flatpak_files_block_removal(self):
        for entry in (
            "@home/mudos/.local/share/flatpak/save.dat",
            "@home/mudos/.local/share/flatpak/repo/save.dat",
            "@home/mudos/.local/share/flatpak/repo/tmp/cache/summaries/other.idx",
            "@home/mudos/.local/share/flatpak/repo/tmp/cache/summaries/flathub-x86_64-notahash.sub",
            "@home/mudos/.local/share/flatpak/overrides/global",
            "@home/mudos/.cache/flatpak/notes.txt",
        ):
            with self.subTest(entry=entry):
                sh = self._installed_with_marker()
                sh.holds["MUDOS-ROOT"].append(entry)
                sh.text[entry] = "player data"
                out = self._look(sh)
                self.assertIsNone(out["unfinished"])
                self.assertIn("may hold a Mudos with games and saves", out["reason"])
                self._refused(sh)

    def test_unexpected_system_dir_files_block_removal(self):
        for entry in (
            "@/opt/myapp/data.bin",
            "@/opt/notes.txt",
            "@/opt/mudos",
            "@/usr/local/bin/mytool",
            "@/usr/local/share/notes.txt",
            "@/usr/local/extra/file",
            "@/var/lib/myservice/state.db",
            "@/var/lib/secret.txt",
            "@/var/lib/mudos/state.json",
            "@/var/lib/games/save.dat",
            "@/var/lib/bluetooth/paired",
            "@/var/lib/samba/home/save.dat",
            "@/var/lib/machines/vm/disk.raw",
            "@/var/lib/private/data",
            "@/var/lib/logrotate.status/nested",
        ):
            with self.subTest(entry=entry):
                sh = self._installed_with_marker()
                sh.holds["MUDOS-ROOT"].append(entry)
                sh.text[entry] = "user data"
                out = self._look(sh)
                self.assertIsNone(out["unfinished"])
                self.assertIn("may hold a Mudos with games and saves", out["reason"])
                self._refused(sh)

    def test_allowed_installer_system_dirs_stay_removable(self):
        sh = self._installed_with_marker()
        sh.holds["MUDOS-ROOT"] += [
            "@/opt/mudos/install.sh",
            "@/opt/mudos-src/README.md",
            "@/usr/local/bin/bc250-fancurve",
            "@/usr/local/share/man/",
            "@/var/lib/pacman/local/base-1-1/desc",
            "@/var/lib/systemd/catalog/database",
            "@/var/lib/mudos/",
            "@/var/lib/games/",
            "@/var/lib/logrotate.status",
        ]
        self.assertIsNotNone(self._look(sh)["unfinished"])
        dualboot.remove_unfinished(DISK, sh)

        # Wrong entry types (regular file named /opt/mudos, symlink, dir named logrotate.status) block removal.
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            opt = top / "@/opt"
            local = top / "@/usr/local"
            var_lib = top / "@/var/lib"
            opt.mkdir(parents=True)
            local.mkdir(parents=True)
            var_lib.mkdir(parents=True)
            (local / "man").symlink_to("share/man")
            (var_lib / "logrotate.status").write_text("")
            (var_lib / "games").mkdir()
            self.assertEqual(dualboot._other_on_root(top), "")
            (opt / "mudos").write_text("user file")
            self.assertEqual(dualboot._other_on_root(top), "opt/mudos")
            (opt / "mudos").unlink()
            (opt / "mudos").symlink_to("/tmp/elsewhere")
            self.assertEqual(dualboot._other_on_root(top), "opt/mudos")
            (opt / "mudos").unlink()
            (local / "man").unlink()
            (local / "man").symlink_to("/tmp/other")
            self.assertEqual(dualboot._other_on_root(top), "usr/local/man")
            (local / "man").unlink()
            (var_lib / "games" / "save.dat").write_text("save")
            self.assertEqual(dualboot._other_on_root(top), "var/lib/games/save.dat")
            (var_lib / "games" / "save.dat").unlink()
            (var_lib / "logrotate.status").unlink()
            (var_lib / "logrotate.status").mkdir()
            self.assertEqual(dualboot._other_on_root(top), "var/lib/logrotate.status")

    def test_edited_flatpak_file_and_missing_provenance_block_removal(self):
        # Edited allowlisted repo/config content differs from recorded SHA-256.
        sh = self._installed_with_marker()
        sh.text["@home/mudos/.local/share/flatpak/repo/config"] = "player secret data\n"
        out = self._look(sh)
        self.assertIsNone(out["unfinished"])
        self.assertIn("may hold a Mudos with games and saves", out["reason"])
        self.assertIn("repo/config", out["reason"])
        self._refused(sh)

        # Missing or corrupted provenance manifest refuses deletion when Flatpak files exist.
        sh_missing = self._installed_with_marker()
        marker = next(p for p in sh_missing.parts if p.partlabel == dualboot.MARKER_LABEL)
        sh_missing.written[marker.start + dualboot.PROVENANCE_OFFSET] = bytes(dualboot.PROVENANCE_BYTES)
        self.assertIsNone(self._look(sh_missing)["unfinished"])
        self._refused(sh_missing)

        sh_corrupt = self._installed_with_marker()
        marker = next(p for p in sh_corrupt.parts if p.partlabel == dualboot.MARKER_LABEL)
        sh_corrupt.written[marker.start + dualboot.PROVENANCE_OFFSET] = b"corrupt"
        self.assertIsNone(self._look(sh_corrupt)["unfinished"])
        self._refused(sh_corrupt)

        # Unrecorded allowlisted Flatpak file is rejected even when a manifest exists.
        sh_extra = self._installed_with_marker()
        UnfinishedInstall.write_flatpak_provenance(sh_extra, files={".local/share/flatpak/.changed": "0" * 64})
        self.assertIsNone(self._look(sh_extra)["unfinished"])
        self._refused(sh_extra)

        # record_flatpak_provenance writes hashes matching disk content and permits clean removal.
        sh_rec = self._installed_with_marker()
        marker = next(p for p in sh_rec.parts if p.partlabel == dualboot.MARKER_LABEL)
        sh_rec.written.pop(marker.start + dualboot.PROVENANCE_OFFSET)
        with tempfile.TemporaryDirectory() as tmp:
            home_dir = Path(tmp)
            cfg = home_dir / ".local/share/flatpak/repo/config"
            cfg.parent.mkdir(parents=True)
            cfg.write_text("[core]\nrepo_version=1\n")
            sh_rec.holds["MUDOS-ROOT"] = [
                f for f in sh_rec.holds["MUDOS-ROOT"] if ".local/share/flatpak/" not in f
            ] + ["@home/mudos/.local/share/flatpak/repo/config"]
            sh_rec.text["@home/mudos/.local/share/flatpak/repo/config"] = "[core]\nrepo_version=1\n"
            plan = SimpleNamespace(mode="alongside", disk=DISK, marker=marker, created={marker.partuuid: marker.path})
            recorded = dualboot.record_flatpak_provenance(plan, home_dir, sh_rec)
            self.assertEqual(list(recorded), [".local/share/flatpak/repo/config"])
            self.assertIsNotNone(self._look(sh_rec)["unfinished"])
            dualboot.remove_unfinished(DISK, sh_rec)
