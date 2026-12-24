"""Safe removable USB drive discovery via `lsblk --json` (never exposes system/root drives)."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class UsbDrive:
    path: str          # e.g. /dev/sdb
    model: str
    vendor: str
    size_bytes: int
    transport: str
    mounted: list[str]
    serial: str = ""
    # The kernel's number for this disk; one plugged in later never has it.
    diskseq: str = ""

    @property
    def large(self) -> bool:
        """Bigger than any installer stick needs: likely a backup drive (P1-17)."""
        return self.size_bytes > 128 * 1000 ** 3

    @property
    def size_gb(self) -> str:
        return f"{self.size_bytes / (1024 ** 3):.1f} GB"

    @property
    def label(self) -> str:
        name = " ".join(p for p in (self.vendor.strip(), self.model.strip()) if p) or "USB Drive"
        return f"{name} ({self.size_gb}) — {self.path}"


def _collect_mounts(dev: dict) -> list[str]:
    mounts: list[str] = []
    if mp := dev.get("mountpoint"):
        mounts.append(str(mp))
    for mp in dev.get("mountpoints") or []:
        if mp:
            mounts.append(str(mp))
    for ch in dev.get("children") or []:
        mounts.extend(_collect_mounts(ch))
    return mounts


def _diskseq(name: str) -> str:
    try:
        return (Path("/sys/block") / name / "diskseq").read_text().strip()
    except OSError:
        return ""


def list_usb_drives() -> list[UsbDrive]:
    """Return removable USB whole-disk block devices safe to flash."""
    # The numbers from before lsblk are compared with those after it: a stick
    # swapped meanwhile must not go by the old one's description.
    try:
        before = {name: _diskseq(name) for name in os.listdir("/sys/block")}
    except OSError:
        before = {}
    try:
        res = subprocess.run(
            ["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,TRAN,RM,HOTPLUG,SIZE,VENDOR,MODEL,SERIAL,MOUNTPOINT,MOUNTPOINTS"],
            capture_output=True, text=True, timeout=10, check=True,
        )
        data = json.loads(res.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []

    drives: list[UsbDrive] = []
    for dev in data.get("blockdevices") or []:
        if dev.get("type") != "disk":
            continue
        tran = str(dev.get("tran") or "").lower()
        rm = bool(dev.get("rm"))
        hotplug = bool(dev.get("hotplug"))
        size = int(dev.get("size") or 0)
        # Strict safety filter: must be USB (or hotplug removable) and >= 2 GB
        if tran != "usb" and not (rm and hotplug):
            continue
        if size < 2 * (1024 ** 3):
            continue
        mounts = _collect_mounts(dev)
        # Never allow flashing a drive holding /, /boot, /home, or /nix
        if any(m in ("/", "/boot", "/boot/efi", "/home", "/usr", "/var") for m in mounts):
            continue
        name = str(dev.get("name") or "")
        seq = _diskseq(name)
        if seq != before.get(name, seq and "changed"):
            continue        # the next look finds it
        drives.append(UsbDrive(
            path=str(dev.get("path") or f"/dev/{dev.get('name')}"),
            model=str(dev.get("model") or ""),
            vendor=str(dev.get("vendor") or ""),
            size_bytes=size,
            transport=tran or "usb",
            mounted=mounts,
            serial=str(dev.get("serial") or "").strip(),
            diskseq=seq,
        ))
    return drives


def same_drive(drive: UsbDrive) -> UsbDrive | None:
    """The drive at `drive.path` now, if it is still the one that was chosen
    (same disk to the kernel, size and serial): a stick swapped for a USB backup disk while the
    ISO downloaded can be given the same /dev/sdX name (P1-17)."""
    for now in list_usb_drives():
        if now.path == drive.path:
            if (now.size_bytes, now.serial, now.diskseq) == (drive.size_bytes, drive.serial, drive.diskseq):
                return now
            return None
    return None
