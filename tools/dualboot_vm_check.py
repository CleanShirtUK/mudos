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

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import time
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
    for left in ("/mnt", "/run/t/os", "/run/t/esp"):
        sh("umount", "-R", left, ok=(0, 1, 32))
    sh("wipefs", "-af", DISK)
    sh("sgdisk", "--zap-all", DISK, ok=(0, 2))
    for i, (size, code, name) in enumerate(layout, 1):
        sh("sgdisk", "-n", f"{i}:0:{size}", "-t", f"{i}:{code}", "-c", f"{i}:{name}", DISK)
    sh("partprobe", DISK)
    for i in range(1, len(layout) + 1):     # what an earlier scenario left there
        sh("wipefs", "-af", part(i))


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


class PowerCut(BaseException):
    """Stops the installer where it stands: nothing after it runs."""


EXISTING = [("+512M", "ef00", "EFI system partition"), ("0", "8300", "CachyOS root")]


def installed_by(inst, mode: list[str], fail_at: str) -> int:
    """The installer's own main() on the disk, its download step failing."""
    inst.recovery.recovery_source = lambda: None
    inst.recovery.live_payload = contextlib.nullcontext
    inst.stage_seed = inst.ensure_pacman_ready = lambda: None
    if hasattr(inst, "check_downloads"):
        inst.check_downloads = lambda *_a: None
    inst.InstallerShell.is_uefi = lambda _self: True
    real_run = inst.run

    def run(cmd, **kw):
        if cmd[0] == fail_at:
            raise subprocess.CalledProcessError(1, cmd)
        return real_run(cmd, **kw)
    inst.run = run
    return inst.main(["--target", DISK, "--yes", "--allow-battery", *mode])


def failed_install_check() -> None:
    """The network goes during the download: the drive can be chosen again."""
    for name, mode in (("F a failed erase install can be tried again", []),
                       ("F a failed alongside install can be tried again", ["--mode", "alongside"])):
        print(f"\n=== {name} ===", flush=True)
        try:
            fresh_disk([EXISTING[0], ("+40G", "8300", "CachyOS root")])
            esp_before, os_before = make_esp(), make_existing("ext4", 2, 0.1)
            inst = load_installer()
            assert installed_by(inst, mode, "pacstrap") == 1
            assert [d["path"] for d in inst.list_install_disks()] == [DISK], "the drive is no longer offered"
            vm = VmShell()
            info = dualboot.inspect(DISK, vm)
            assert not any(p.mounted for p in info.partitions)
            if mode:
                check_esp(esp_before)
                check_existing("ext4", part(2), os_before)
                assert dualboot.suggest(info, vm)["alongside"], "alongside is no longer offered"
            RESULTS.append((name, True, "drive offered again"))
        except Exception as err:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            RESULTS.append((name, False, str(err)[:400]))
        sh("umount", "-R", "/mnt", ok=(0, 1, 32))


def power_cut_check() -> None:
    """Power lost after each command that changes the drive while it is
    shrunk and partitioned: the other system must be whole every time."""
    for fstype in ("btrfs", "ext4", "ntfs"):
        name = f"P power cut at each step, {fstype} shrink"
        print(f"\n=== {name} ===", flush=True)
        try:
            cut, steps, offers = 0, [], []
            while True:
                fresh_disk(EXISTING)
                esp_before, os_before = make_esp(), make_existing(fstype, 2, 0.1)
                vm = VmShell()
                plan = dualboot.plan_alongside(dualboot.inspect(DISK, vm), vm, size_gib=48, shrink=part(2))
                done = 0
                real = vm.run

                def run(argv, **kw):
                    nonlocal done
                    rc = real(argv, **kw)
                    if argv[0] in ("btrfs", "resize2fs", "ntfsresize", "sfdisk", "sgdisk") and "--no-action" not in argv:
                        if done == cut:
                            steps.append(argv[0])
                            raise PowerCut
                        done += 1
                    return rc
                vm.run = run
                try:
                    dualboot.apply(plan, vm)
                    break                       # past the last step
                except PowerCut:
                    pass
                sh("partprobe", DISK)
                sh("sgdisk", "-v", DISK)
                check_esp(esp_before)
                check_existing(fstype, part(2), os_before)
                out = dualboot.suggest(dualboot.inspect(DISK, VmShell()), VmShell())
                offers.append("continue" if out["unfinished"] else "alongside" if out["alongside"] else out["reason"])
                cut += 1
            assert len(steps) == 5, steps       # filesystem, its partition, the marker, two new ones
            assert offers[1:] == ["alongside", "continue", "continue", "continue"], offers
            RESULTS.append((name, True, "intact after " + ", ".join(steps) + "; first offer then: " + offers[0]))
        except Exception as err:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            RESULTS.append((name, False, str(err)[:400]))


CHANGES = ("btrfs", "resize2fs", "sfdisk", "sgdisk", "wipefs", "mkfs.fat", "mkfs.ext4", "mkfs.btrfs", "mount")


def cut_after(inst, steps: list[str], cut: int):
    """The installer's own run(), the power going after its cut-th change."""
    real = inst.run

    def run(cmd, **kw):
        out = real(cmd, **kw)
        if cmd[0] in CHANGES:
            steps.append(cmd[0])
            if len(steps) > cut:
                raise PowerCut
        return out
    inst.run = run


def finished_layout() -> list[str]:
    return [p.partlabel for p in dualboot.inspect(DISK, VmShell()).partitions]


def unfinished_check() -> None:
    """Power lost after each change of "install alongside", formatting
    included: continue it, or remove it, and the other system is whole."""
    for action in ("continue", "remove"):
        name = f"U cut at each change, then {action}"
        print(f"\n=== {name} ===", flush=True)
        try:
            cut, offered = 0, 0
            while True:
                fresh_disk(EXISTING)
                esp_before, os_before = make_esp(), make_existing("ext4", 2, 0.05)
                vm = VmShell()
                inst = load_installer()
                plan = dualboot.plan_alongside(dualboot.inspect(DISK, vm), vm, size_gib=64, shrink=part(2))
                steps: list[str] = []
                cut_after(inst, steps, cut)
                try:
                    inst.partition_and_format(DISK, plan=plan)
                    break
                except PowerCut:
                    pass
                sh("umount", "-R", "/mnt", ok=(0, 1, 32))
                sh("partprobe", DISK)
                check_esp(esp_before)
                check_existing("ext4", part(2), os_before)
                info = dualboot.inspect(DISK, vm)
                if any(p.partlabel == dualboot.MARKER_LABEL for p in info.partitions):
                    offered += 1
                    assert dualboot.suggest(info, vm)["unfinished"], f"not offered after {steps}"
                    inst = load_installer()
                    if action == "continue":
                        again = dualboot.plan_alongside(info, vm, resume=True)
                        assert [(n.start, n.end) for n in again.create] == [(n.start, n.end) for n in plan.create]
                        inst.partition_and_format(DISK, plan=again)
                        dualboot.finish(again, vm)      # with the new system still mounted, as the installer does
                        sh("umount", "-R", "/mnt")
                        assert finished_layout()[2:] == list(dualboot.MUDOS_LABELS), finished_layout()
                        assert not dualboot.suggest(dualboot.inspect(DISK, vm), vm)["unfinished"]
                    else:
                        inst.InstallerShell.is_uefi = lambda _self: True
                        inst.recovery.recovery_source = lambda: None
                        assert inst.main(["--target", DISK, "--remove-unfinished", "--yes"]) == 0
                        assert finished_layout() == [n for _s, _c, n in EXISTING], finished_layout()
                        assert dualboot.suggest(dualboot.inspect(DISK, vm), vm)["alongside"]
                    check_esp(esp_before)
                    check_existing("ext4", part(2), os_before)
                    sh("sgdisk", "-v", DISK)
                cut += 1
            sh("umount", "-R", "/mnt")
            root = next(p.path for p in dualboot.inspect(DISK, vm).partitions if p.partlabel == "MUDOS-ROOT")
            reused_partitions_check(vm, root)
            if action == "remove":
                # The last second: finished and used, its marker still there.
                make_root(root, dualboot.marked_unfinished(dualboot.inspect(DISK, vm), vm).filesystems["MUDOS-ROOT"])
                assert dualboot.suggest(dualboot.inspect(DISK, vm), vm)["unfinished"]
                mount(root, "/run/t/os", "subvol=@home")
                Path("/run/t/os/mudos/.local/share/mudos").mkdir(parents=True)
                umount("/run/t/os")
                assert not dualboot.suggest(dualboot.inspect(DISK, vm), vm)["unfinished"], "a used Mudos was offered"
                assert load_installer_main(["--target", DISK, "--remove-unfinished", "--yes"]) == 1
                assert "MUDOS-ROOT" in finished_layout()
            assert offered > 10, offered
            RESULTS.append((name, True, f"{cut} cuts, {offered} with new partitions"))
        except Exception as err:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            RESULTS.append((name, False, str(err)[:400]))
        sh("umount", "-R", "/mnt", ok=(0, 1, 32))


def make_root(dev: str, uuid: str = "", kind: str = "btrfs") -> None:
    sh("wipefs", "-a", dev)
    if kind == "ext4":
        sh("mkfs.ext4", "-F", dev)
        return
    sh("mkfs.btrfs", "-f", *(["-U", uuid] if uuid else []), dev)
    mount(dev, "/run/t/os")
    for sub in ("@", "@home"):
        sh("btrfs", "subvolume", "create", f"/run/t/os/{sub}")
    umount("/run/t/os")


def reused_partitions_check(vm: VmShell, root: str) -> None:
    """Another Linux in the leftover MUDOS-ROOT, whose entry in the partition
    table stays the same: neither offered, nor removed, nor installed over."""
    ours = dualboot.marked_unfinished(dualboot.inspect(DISK, vm), vm).filesystems["MUDOS-ROOT"]
    allowed = ("own partition tool", "may hold a Mudos")
    for kind, uuid, home in (("ext4", "", "home/alice"), ("btrfs", "", "@home/alice"), ("btrfs", ours, "@home/alice")):
        make_root(root, uuid, kind)
        mount(root, "/run/t/os")
        Path("/run/t/os", home).mkdir(parents=True)
        Path("/run/t/os", home, "letter.txt").write_text("keep")
        umount("/run/t/os")
        out = dualboot.suggest(dualboot.inspect(DISK, vm), vm)
        assert not out["unfinished"] and any(m in out["reason"] for m in allowed), (kind, uuid, out["reason"])
        assert load_installer_main(["--target", DISK, "--remove-unfinished", "--yes"]) == 1, (kind, uuid)
        try:
            dualboot.plan_alongside(dualboot.inspect(DISK, vm), vm, resume=True)
        except dualboot.PlanError as err:
            assert any(m in str(err) for m in allowed), err
        else:
            raise AssertionError(f"continue would install over it: {kind}, {uuid}")
        mount(root, "/run/t/os")
        assert Path("/run/t/os", home, "letter.txt").read_text() == "keep"
        umount("/run/t/os")


def load_installer_main(argv: list[str]) -> int:
    inst = load_installer()
    inst.recovery.recovery_source = lambda: None
    return inst.main(argv)


STATE = Path("/run/cut.json")       # on the host's side: it outlives the VM


def cut_for_real(cut: int) -> None:
    """First boot: the VM restarts without a sync after the cut-th change, so
    whatever had not reached the disk is lost, as with the power."""
    fresh_disk(EXISTING)
    esp, system = make_esp(), make_existing("ext4", 2, 0.05)
    vm = VmShell()
    inst = load_installer()
    plan = dualboot.plan_alongside(dualboot.inspect(DISK, vm), vm, size_gib=64, shrink=part(2))
    os.sync()
    real, steps = inst.run, []

    def run(cmd, **kw):
        out = real(cmd, **kw)
        if cmd[0] in CHANGES:
            steps.append(cmd[0])
            if len(steps) > cut:
                STATE.write_text(json.dumps({"esp": esp, "system": system, "steps": steps}))
                Path("/proc/sysrq-trigger").write_text("b")
                time.sleep(60)
        return out
    inst.run = run
    inst.partition_and_format(DISK, plan=plan)
    raise AssertionError(f"only {len(steps)} changes")


def after_the_cut(action: str) -> str:
    """Second boot, on the same disk."""
    state = json.loads(STATE.read_text())
    vm = VmShell()
    check_esp(state["esp"])
    check_existing("ext4", part(2), state["system"])
    info = dualboot.inspect(DISK, vm)
    out = dualboot.suggest(info, vm)
    offered = bool(out["unfinished"])
    free = bool(out["alongside"]) and out["alongside"]["strategy"] == "free"
    marked = any(p.partlabel == dualboot.MARKER_LABEL for p in info.partitions)
    assert offered == marked, f"marker {marked}, offered {offered}"
    inst = load_installer()
    if marked and action == "remove":
        inst.InstallerShell.is_uefi = lambda _self: True
        inst.recovery.recovery_source = lambda: None
        assert inst.main(["--target", DISK, "--remove-unfinished", "--yes"]) == 0
        assert finished_layout() == [n for _s, _c, n in EXISTING], finished_layout()
        assert dualboot.suggest(dualboot.inspect(DISK, vm), vm)["alongside"]
    else:
        plan = dualboot.plan_alongside(info, vm, resume=True) if marked else \
            dualboot.plan_alongside(info, vm, size_gib=48, shrink=None if free else part(2))
        inst.partition_and_format(DISK, plan=plan)
        dualboot.finish(plan, vm)
        sh("umount", "-R", "/mnt")
        # The recovery partition only where the size asked for has room for it.
        assert finished_layout()[2:] == list(dualboot.MUDOS_LABELS)[:len(plan.create)], finished_layout()
    check_esp(state["esp"])
    check_existing("ext4", part(2), state["system"])
    sh("sgdisk", "-v", DISK)
    return f"after {len(state['steps'])} changes ({state['steps'][-1]}): " + (action if marked else "install again")


def odd_disks_check() -> None:
    """Drives an ordinary PC can have: each offers alongside or says why not."""
    def full_esp() -> None:
        make_existing("ext4", 2, 0.1)
        mount(part(1), "/run/t/esp")
        with contextlib.suppress(OSError):
            with open("/run/t/esp/full.bin", "wb") as f:
                while True:
                    f.write(b"\0" * (1 << 20))
        umount("/run/t/esp")

    def unclean_ext4() -> None:
        sh("debugfs", "-w", "-R", "set_super_value state 0", part(2))

    def luks() -> None:
        sh("cryptsetup", "luksFormat", "--batch-mode", "--type", "luks2", "--pbkdf", "pbkdf2",
           "--pbkdf-force-iterations", "1000", part(2), input_text="pw\n")
    cases = [("a full EFI partition", full_esp, True, ""),
             ("an ext4 system not shut down cleanly", unclean_ext4, False, "cleanly"),
             ("an encrypted system", luks, False, "encrypted")]
    for what, prepare, offered, said in cases:
        name = f"O {what}"
        print(f"\n=== {name} ===", flush=True)
        try:
            fresh_disk(EXISTING)
            make_esp()
            make_existing("ext4", 2, 0.1)
            prepare()
            esp_before = None
            vm = VmShell()
            info = dualboot.inspect(DISK, vm)
            out = dualboot.suggest(info, vm)
            assert bool(out["alongside"]) == offered and said in out["reason"], out
            if offered:
                mount(part(1), "/run/t/esp", "ro")
                esp_before = tree_digest(Path("/run/t/esp"))
                umount("/run/t/esp")
                load_installer().partition_and_format(
                    DISK, plan=dualboot.plan_alongside(info, vm, size_gib=48, shrink=part(2)))
                sh("umount", "-R", "/mnt")
                check_esp(esp_before)
            RESULTS.append((name, True, out["reason"][:160] or "offered, EFI partition unchanged"))
        except Exception as err:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            RESULTS.append((name, False, str(err)[:400]))


def main() -> int:
    # The VM's own scratch folder there: the installer refuses a /mnt in use.
    sh("umount", "/mnt", ok=(0, 1, 32))
    os.environ.setdefault("TMPDIR", "/run/t")
    Path("/run/t").mkdir(parents=True, exist_ok=True)
    if sys.argv[1:2] == ["cut"]:
        cut_for_real(int(sys.argv[2]))
    if sys.argv[1:2] == ["after"]:
        print("RESULT", after_the_cut(sys.argv[2]))
        return 0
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
    for letter, check in (("F", failed_install_check), ("P", power_cut_check), ("U", unfinished_check), ("O", odd_disks_check)):
        if not only or letter in only:
            check()
    print("\n=== Summary ===")
    for name, ok, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({detail})")
    return 0 if RESULTS and all(ok for _, ok, _ in RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
