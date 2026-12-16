"""Build and validate the on-disk installer for a fresh Mudos installation.

Root and EFI payloads are captured from the clean target, before USB seed,
Wi-Fi profiles or dev SSH keys are copied. Recovery versions are separate
directories. Only a complete, verified version can be published.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

LIVE_MOUNT = Path("/run/archiso/bootmnt")
RECOVERY_LABEL = "MUDOS-RECOVERY"
RECOVERY_GIB = 24
MIN_DISK_GIB = RECOVERY_GIB + 24
RETENTION = 3
RUN_ARCHIVE = "system.tar.zst"
ROOT_EXCLUDES = (
    "./etc/machine-id", "./var/lib/dbus/machine-id", "./etc/ssh/ssh_host_*",
    "./etc/pacman.d/gnupg",
    "./var/cache/pacman/pkg/*", "./var/log/*", "./var/tmp/*", "./swap/*",
    "./etc/NetworkManager/system-connections/*",
)
VERSION_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}")
ID_RE = re.compile(r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}")


def get(*argv: str) -> str:
    return subprocess.check_output(argv, text=True).strip()


def attr(dev: str, name: str) -> str:
    return get("lsblk", "-dnro", name, dev)


def device_parent(dev: str) -> Path:
    parent = attr(dev, "PKNAME")
    if not parent or "/" in parent:
        raise ValueError("Cannot identify the parent of the installer partition.")
    return Path("/dev") / parent


def partition_path(disk: str, number: int) -> str:
    return f"{disk}{'p' if disk[-1].isdigit() else ''}{number}"


def recovery_boot() -> bool:
    return any(opt.startswith("mudos.recovery=") for opt in Path("/proc/cmdline").read_text().split())


def recovery_source() -> tuple[str, str, Path] | None:
    """Return (boot partition, version, bundle) when this is on-disk media."""
    cmdline = Path("/proc/cmdline").read_text().split()
    marker = next((opt.split("=", 1)[1] for opt in cmdline if opt.startswith("mudos.recovery=")), "")
    if not marker:
        if recovery_boot():
            raise ValueError("The on-disk installer boot entry has no source.")
        return None
    part_id, sep, version = marker.partition("/")
    if not sep or not ID_RE.fullmatch(part_id) or not VERSION_RE.fullmatch(version):
        raise ValueError("Invalid on-disk installer boot entry.")
    device = get("findmnt", "-n", "-o", "SOURCE", "--mountpoint", str(LIVE_MOUNT))
    if (not device.startswith("/dev/") or attr(device, "PARTUUID").casefold() != part_id.casefold()
            or attr(device, "PARTLABEL") != RECOVERY_LABEL):
        raise ValueError("The on-disk installer is on an unexpected partition.")
    return device, version, LIVE_MOUNT / "versions" / version


def check_reinstall_target(disk: str, boot: str) -> None:
    if Path(disk).resolve() != device_parent(boot).resolve():
        raise ValueError("Recovery can only reinstall to its own disk.")
    for number, label in ((1, "MUDOS-ESP"), (2, "MUDOS-ROOT"), (3, RECOVERY_LABEL)):
        partition = partition_path(disk, number)
        if attr(partition, "PARTLABEL") != label or device_parent(partition).resolve() != Path(disk).resolve():
            raise ValueError("The disk does not match the Mudos partition layout.")
        if number != 3 and attr(partition, "MOUNTPOINTS"):
            raise ValueError("A partition to be restored is still mounted.")
    if Path(partition_path(disk, 3)).resolve() != Path(boot).resolve():
        raise ValueError("The recovery partition is not the installer source.")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


FILES = (RUN_ARCHIVE, "installer.efi", "live/x86_64/airootfs.sfs", "vmlinuz", "initrd", "options")


def read_manifest(folder: Path, profile: str) -> dict:
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest["profile"] != profile or not ID_RE.fullmatch(manifest["root_uuid"]):
        raise ValueError("The recovery image is for a different system.")
    if set(manifest["files"]) != set(FILES) or any(
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
        for value in manifest["files"].values()
    ):
        raise ValueError("The recovery image is incomplete.")
    return manifest


def validate_bundle(folder: Path, profile: str) -> dict:
    manifest = read_manifest(folder, profile)
    for name, checksum in manifest["files"].items():
        path = folder / name
        if not path.is_file() or path.is_symlink() or digest(path) != checksum:
            raise ValueError(f"Could not verify recovery file {name}.")
    return manifest


def keep_versions(versions: Path, active: str) -> list[Path]:
    """List versions eligible for pruning only after switching successfully."""
    old = sorted((p for p in versions.iterdir() if p.name != active and p.is_dir()
                  and not p.is_symlink() and VERSION_RE.fullmatch(p.name)
                  and (p / "manifest.json").is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    return old[RETENTION - 1:]


@contextlib.contextmanager
def mount_partition(device: str, writable: bool = False):
    with tempfile.TemporaryDirectory(prefix="mudos-recovery-") as folder:
        options = "nosuid,nodev,noexec" if writable else "ro,noload,nosuid,nodev,noexec"
        subprocess.run(["mount", "-o", options, device, folder], check=True)
        try:
            yield Path(folder)
        finally:
            subprocess.run(["umount", folder], check=True)


def live_payload() -> tuple[str, Path, Path, Path, str]:
    """Check fresh installer media before touching a destination disk."""
    version = Path("/etc/mudos-recovery-version").read_text().strip()
    if not VERSION_RE.fullmatch(version):
        raise ValueError("The installer has no valid recovery version.")
    source = Path("/etc/mudos-recovery-paths").read_text().splitlines()
    if len(source) != 4:
        raise ValueError("The installer has no recovery boot payload.")
    base, linux, initrd, options = source
    linux_path = LIVE_MOUNT / base / "boot" / "x86_64" / linux
    initrd_path = linux_path.with_name(initrd)
    live_fs = LIVE_MOUNT / base / "x86_64" / "airootfs.sfs"
    if not all(path.is_file() for path in (linux_path, initrd_path, live_fs)):
        raise ValueError("Required recovery boot files were not found on the installer.")
    return version, linux_path, initrd_path, live_fs, options


def capture(device: str, clean_root: Path, profile: str, root_uuid: str) -> None:
    """Create the initial complete offline image on a freshly formatted disk."""
    version, linux_path, initrd_path, live_fs, options = live_payload()
    part_id, fs_uuid = attr(device, "PARTUUID"), attr(device, "UUID")
    if not ID_RE.fullmatch(part_id) or not ID_RE.fullmatch(fs_uuid) or not ID_RE.fullmatch(root_uuid):
        raise ValueError("Could not identify the recovery and system partitions.")
    with mount_partition(device, writable=True) as media:
        versions = media / "versions"
        versions.mkdir(exist_ok=True)
        target = versions / version
        if target.exists():
            raise ValueError("An installer of this version is already here.")
        with tempfile.TemporaryDirectory(dir=versions, prefix=".staging-") as stage:
            work = Path(stage) / version
            fs = work / "live/x86_64/airootfs.sfs"
            fs.parent.mkdir(parents=True)
            shutil.copyfile(live_fs, fs)
            shutil.copyfile(linux_path, work / "vmlinuz")
            shutil.copyfile(initrd_path, work / "initrd")
            (work / "options").write_text(options + "\n")
            archive = work / RUN_ARCHIVE
            # Capture @ and explicitly include the separate home and EFI
            # mounts. Separate logs, cache, swap and /tmp start empty.
            paths = [".", "home", "boot"]
            subprocess.run(["tar", "--create", "--zstd", "--numeric-owner", "--xattrs", "--acls",
                            "--one-file-system", *["--exclude=" + item for item in ROOT_EXCLUDES],
                            "-f", str(archive), "-C", str(clean_root), *paths], check=True)
            rebind_bundle(work, profile, version, part_id, fs_uuid, root_uuid)
            validate_bundle(work, profile)
            work.rename(target)
        # Keep a duplicate of the boot payload on the existing ESP so the
        # firmware can load it. The version itself stays on recovery.
        stage_efi(clean_root / "boot", target)
        (media / "current").write_text(version + "\n")
        os.sync()


def stage_efi(esp: Path, bundle: Path) -> None:
    destination = esp / "EFI/mudos/installer.efi"
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = destination.with_suffix(".new")
    try:
        shutil.copyfile(bundle / "installer.efi", staged)
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)


def rebind_bundle(folder: Path, profile: str, version: str, part_id: str, fs_id: str, root_id: str) -> None:
    """Rebuild the installer boot image for the receiving disk."""
    if not all(ID_RE.fullmatch(value) for value in (part_id, fs_id, root_id)):
        raise ValueError("Recovery volumes must have UUIDs.")
    options = (folder / "options").read_text().strip()
    cmdline = (f"archisobasedir=versions/{version}/live archisosearchuuid={fs_id} "
               f"mudos.recovery={part_id}/{version} copytoram=n cow_spacesize=4G quiet loglevel=3 {options}")
    ukify = shutil.which("ukify") or "/usr/lib/systemd/ukify"
    subprocess.run([ukify, "build", "--linux", str(folder / "vmlinuz"), "--initrd", str(folder / "initrd"),
                    "--cmdline", cmdline, "--output", str(folder / "installer.efi")], check=True)
    manifest = {"profile": profile, "root_uuid": root_id, "files": {name: digest(folder / name) for name in FILES}}
    (folder / "manifest.json").write_text(json.dumps(manifest) + "\n")
