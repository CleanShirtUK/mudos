#!/usr/bin/env python3
"""Dual-boot partitioning check, run as root inside a disposable VM.

Started by tools/dualboot-vm-test.sh, which boots the host kernel with the
host filesystem shared read-only and one blank virtio disk (/dev/vda). Each
scenario builds an "existing system" on that disk (an EFI partition holding
sentinel bootloader files and a Btrfs, ext4 or NTFS partition holding
sentinel user files), then runs the live installer's own partitioning code in
``alongside`` mode and checks that:

  * the existing EFI partition and its files are byte-for-byte unchanged;
  * the existing filesystem's files are unchanged and the filesystem checks clean;
  * only the planned partition was resized, keeping its PARTUUID and start;
  * the new MUDOS-* partitions exist, are found by PARTUUID, and are formatted.

Never run this outside the VM: it repartitions /dev/vda.
"""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(os.environ.get("MUDOS_REPO", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(REPO / "builds/common"))
import mudos_dualboot as dualboot

DISK = "/dev/vda"
GiB = dualboot.GiB
RESULTS: list[tuple[str, bool, str]] = []


def sh(*argv: str, ok: tuple[int, ...] = (0,), input_text: str | None = None) -> str:
    r = subprocess.run(argv, capture_output=True, text=True, input=input_text, check=False)
    if r.returncode not in ok:
        raise RuntimeError(f"{' '.join(argv)} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def load_installer():
    path = REPO / "builds/common/mudos-live-installer"
    loader = importlib.machinery.SourceFileLoader("mudos_live_installer", str(path))
    spec = importlib.util.spec_from_loader("mudos_live_installer", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    mod.LOG_FILE = Path("/tmp/mudos-install.log")
    return mod


class VmShell(dualboot.Shell):
    def is_uefi(self) -> bool:      # the VM boots without firmware; the installer requires UEFI
        return True


def tree_digest(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def mount(dev: str, where: str, *opts: str) -> None:
    Path(where).mkdir(parents=True, exist_ok=True)
    sh("mount", *([ "-o", ",".join(opts)] if opts else []), dev, where)


def umount(where: str) -> None:
    sh("umount", where)


def part(n: int) -> str:
    return f"{DISK}{n}"


def fresh_disk(layout: list[tuple[str, str, str]]) -> None:
    """layout: (size like '+512M' or '0', typecode, name)."""
    sh("umount", "-R", "/mnt", ok=(0, 1, 32))
    sh("wipefs", "-af", DISK)
    sh("sgdisk", "--zap-all", DISK, ok=(0, 2))
    for i, (size, code, name) in enumerate(layout, 1):
        sh("sgdisk", "-n", f"{i}:0:{size}", "-t", f"{i}:{code}", "-c", f"{i}:{name}", DISK)
    sh("partprobe", DISK)


def make_esp() -> dict[str, str]:
    sh("mkfs.fat", "-F32", "-n", "CACHYESP", part(1))
    mount(part(1), "/run/t/esp")
    for rel in ("EFI/limine/limine_x64.efi", "EFI/BOOT/BOOTX64.EFI", "limine.conf",
                "vmlinuz-linux-cachyos", "initramfs-linux-cachyos.img"):
        f = Path("/run/t/esp") / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(os.urandom(1 << 20) + rel.encode())
    digest = tree_digest(Path("/run/t/esp"))
    umount("/run/t/esp")
    return digest


def fill(root: Path, gib_of_data: float) -> None:
    (root / "home/user/Documents").mkdir(parents=True, exist_ok=True)
    (root / "home/user/Documents/sentinel.txt").write_text("CachyOS user data must survive\n")
    (root / "etc").mkdir(exist_ok=True)
    (root / "etc/os-release").write_text('NAME="CachyOS Linux"\n')
    big = root / "home/user/big"
    big.mkdir(parents=True, exist_ok=True)
    chunk = 64 << 20
    for i in range(max(1, int(gib_of_data * GiB / chunk))):
        (big / f"blob{i:03d}.bin").write_bytes(os.urandom(chunk))


def make_existing(fstype: str, n: int, data_gib: float) -> dict[str, str]:
    dev = part(n)
    if fstype == "btrfs":
        sh("mkfs.btrfs", "-f", "-L", "cachyos", dev)
        mount(dev, "/run/t/os")
        sh("btrfs", "subvolume", "create", "/run/t/os/@")
        sh("btrfs", "subvolume", "create", "/run/t/os/@home")
    elif fstype == "ext4":
        sh("mkfs.ext4", "-F", "-q", "-L", "cachyos", dev)
        mount(dev, "/run/t/os")
    elif fstype == "ntfs":
        sh("mkntfs", "-Q", "-F", "-L", "Windows", dev)
        sh("modprobe", "ntfs3")
        mount(dev, "/run/t/os")
        Path("/run/t/os/os").mkdir()
    root = Path("/run/t/os")
    fill(root / ("@" if fstype == "btrfs" else "os" if fstype == "ntfs" else ""), data_gib)
    digest = tree_digest(root)
    sh("sync")
    umount("/run/t/os")
    return digest


def check_existing(fstype: str, dev: str, before: dict[str, str]) -> None:
    if fstype == "btrfs":
        sh("btrfs", "check", "--readonly", dev)
    elif fstype == "ext4":
        sh("e2fsck", "-f", "-n", dev)
    mount(dev, "/run/t/os", "ro")
    try:
        after = tree_digest(Path("/run/t/os"))
    finally:
        umount("/run/t/os")
    assert after == before, f"{fstype} files changed: {set(before.items()) ^ set(after.items())}"


def check_esp(before: dict[str, str]) -> None:
    sh("fsck.fat", "-n", part(1))
    mount(part(1), "/run/t/esp", "ro")
    try:
        after = tree_digest(Path("/run/t/esp"))
    finally:
        umount("/run/t/esp")
    assert after == before, "existing ESP files changed"


def scenario(name: str, layout, fstype: str, data_gib: float, *, shrink: bool, size_gib: int | None,
             expect_recovery: bool) -> None:
    print(f"\n=== {name} ===", flush=True)
    try:
        fresh_disk(layout)
        esp_before = make_esp()
        os_before = make_existing(fstype, 2, data_gib)
        vm = VmShell()
        info = dualboot.inspect(DISK, vm)
        kept = {p.partuuid: (p.start, p.size) for p in info.partitions}
        suggestion = dualboot.suggest(info, vm)
        want = "shrink" if shrink else "free"
        assert suggestion["alongside"] and suggestion["alongside"]["strategy"] == want, suggestion
        plan = dualboot.plan_alongside(info, vm, size_gib=size_gib, shrink=part(2) if shrink else None)
        assert plan.recovery == expect_recovery, plan.summary()
        print(plan.summary(), flush=True)
        inst = load_installer()
        calls: list[list[str]] = []
        real_run = inst.run

        def spy(cmd, **kw):
            calls.append(list(cmd))
            return real_run(cmd, **kw)
        inst.run = spy
        efi, root, rec = inst.partition_and_format(DISK, plan=plan)
        sh("umount", "-R", "/mnt")
        # Invariant: alongside never wipes or zaps the whole drive.
        for c in calls:
            assert not (c[0] == "wipefs" and c[-1] == DISK), c
            assert "--zap-all" not in c, c
        after = dualboot.inspect(DISK, vm)
        by_id = {p.partuuid: p for p in after.partitions}
        for pid, (start, size) in kept.items():
            p = by_id[pid]
            assert p.start == start, f"{p.path} moved"
            if shrink and p.number == 2:
                assert p.size == plan.shrink.new_size and p.size < size, "shrink size wrong"
            else:
                assert p.size == size, f"{p.path} resized"
        labels = {p.partlabel: p for p in after.partitions}
        assert labels["MUDOS-ESP"].path == efi and labels["MUDOS-ESP"].fstype == "vfat"
        assert labels["MUDOS-ROOT"].path == root and labels["MUDOS-ROOT"].fstype == "btrfs"
        assert (rec is not None) == expect_recovery == ("MUDOS-RECOVERY" in labels)
        if rec:
            assert labels["MUDOS-RECOVERY"].fstype == "ext4"
        assert labels["MUDOS-ESP"].size == dualboot.ALONGSIDE_ESP_GIB * GiB
        check_esp(esp_before)
        check_existing(fstype, part(2), os_before)
        sh("sgdisk", "-v", DISK)
        RESULTS.append((name, True, f"{len(after.partitions)} partitions, Mudos slice {dualboot.gib(plan.slice_size)} GiB"))
    except Exception as err:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        RESULTS.append((name, False, str(err)[:400]))


def refusal_checks() -> None:
    print("\n=== Refusals ===", flush=True)
    try:
        fresh_disk([("+512M", "ef00", "EFI"), ("0", "8300", "data")])
        make_esp()
        dev = part(2)
        if Path("/usr/bin/mkfs.xfs").exists():
            sh("mkfs.xfs", "-f", dev)
        else:  # LUKS header stand-in when xfsprogs is missing
            sh("cryptsetup", "luksFormat", "--batch-mode", "--type", "luks2", dev, input_text="pw\n")
        vm = VmShell()
        info = dualboot.inspect(DISK, vm)
        out = dualboot.suggest(info, vm)
        assert out["show_alongside"] and out["alongside"] is None and out["reason"], out
        try:
            dualboot.plan_alongside(info, vm, size_gib=48, shrink=dev)
        except dualboot.PlanError as err:
            print("refused:", err)
        else:
            raise AssertionError("an unshrinkable filesystem was accepted")
        RESULTS.append(("Refuse XFS/LUKS shrink", True, out["reason"][:120]))
    except Exception as err:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        RESULTS.append(("Refuse XFS/LUKS shrink", False, str(err)[:400]))


def erase_check() -> None:
    """The original full-disk layout: ESP 1, root 2, 24 GiB recovery 3 at the end."""
    name = "E erase mode keeps the full-disk layout"
    print(f"\n=== {name} ===", flush=True)
    try:
        fresh_disk([("+512M", "ef00", "EFI system partition"), ("0", "8300", "CachyOS root")])
        vm = VmShell()
        plan = dualboot.plan_erase(dualboot.inspect(DISK, vm))
        inst = load_installer()
        efi, root, rec = inst.partition_and_format(DISK, plan=plan)
        sh("umount", "-R", "/mnt")
        assert (efi, root, rec) == (part(1), part(2), part(3)), (efi, root, rec)
        parts = {p.partlabel: p for p in dualboot.inspect(DISK, vm).partitions}
        # Recovery ends at the last usable sector, before the backup GPT, as it always has.
        assert parts["MUDOS-ESP"].size == 4 * GiB, parts
        assert 24 * GiB - dualboot.MiB < parts["MUDOS-RECOVERY"].size <= 24 * GiB, parts
        assert set(parts) == {"MUDOS-ESP", "MUDOS-ROOT", "MUDOS-RECOVERY"}, parts
        RESULTS.append((name, True, "1 ESP 4 GiB, 2 root, 3 recovery 24 GiB"))
    except Exception as err:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        RESULTS.append((name, False, str(err)[:400]))


def main() -> int:
    os.environ.setdefault("TMPDIR", "/run/t")
    Path("/run/t").mkdir(parents=True, exist_ok=True)
    only = set(sys.argv[1:])
    scenarios = [
        ("A free space (CachyOS ESP + Btrfs, 79 GiB unallocated)",
         [("+512M", "ef00", "EFI system partition"), ("+40G", "8300", "CachyOS root")], "btrfs", 0.5,
         {"shrink": False, "size_gib": None, "expect_recovery": True}),
        ("B Btrfs shrink, 64 GiB for Mudos (with recovery)",
         [("+512M", "ef00", "EFI system partition"), ("0", "8300", "CachyOS root")], "btrfs", 1.0,
         {"shrink": True, "size_gib": 64, "expect_recovery": True}),
        ("C ext4 shrink, 50 GiB for Mudos (no recovery)",
         [("+512M", "ef00", "EFI system partition"), ("0", "8300", "Linux root")], "ext4", 0.5,
         {"shrink": True, "size_gib": 50, "expect_recovery": False}),
        ("D NTFS shrink, 48 GiB for Mudos",
         [("+512M", "ef00", "EFI system partition"), ("0", "0700", "Basic data partition")], "ntfs", 0.5,
         {"shrink": True, "size_gib": 48, "expect_recovery": False}),
    ]
    for name, layout, fstype, data, kw in scenarios:
        if not only or name[0] in only:
            scenario(name, layout, fstype, data, **kw)
    if not only or "R" in only:
        refusal_checks()
    if not only or "E" in only:
        erase_check()
    print("\n=== Summary ===")
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({detail})")
    return 0 if RESULTS and all(ok for _, ok, _ in RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
