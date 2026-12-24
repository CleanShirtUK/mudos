"""Refuse by default: no test reaches a disk of the PC it runs on.

Importing this turns it on for the whole test process, whatever a test forgot
to replace: a command that can change a disk runs only on paths in the test's
own temporary folder, and nothing under /dev is opened but the harmless few.
Shell scripts under test start their commands themselves, out of its sight:
give them only `safe_path()` to find them in.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

DISK_TOOLS = {"dd", "wipefs", "sgdisk", "gdisk", "sfdisk", "fdisk", "parted", "partprobe", "partx", "blockdev",
              "blkdiscard", "cryptsetup", "mkswap", "swapon", "swapoff", "mount", "umount", "btrfs", "resize2fs",
              "e2fsck", "tune2fs", "ntfsresize", "ntfsfix", "efibootmgr", "udisksctl", "eject", "arch-chroot",
              "pacstrap", "limine-install", "losetup", "pkexec", "sudo", "mudos-helper", "mudos-usb-writer"}
HARMLESS = {"/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom", "/dev/tty", "/dev/stdin",
            "/dev/stdout", "/dev/stderr"}
HARMLESS_IN = ("/dev/fd/", "/dev/shm/", "/dev/pts/", "/dev/dri", "/dev/input", "/dev/hidraw")
SHELL_TOOLS = ("bash", "sh", "cat", "tr", "grep", "head", "tail", "mkdir", "mktemp", "rmdir", "flock", "sleep", "id",
               "cut", "sed", "awk", "ln", "touch", "ls", "sort", "wc", "env", "true", "false", "basename", "dirname",
               "readlink", "iconv", "date", "python3")


class RealDisk(BaseException):
    """Not an Exception: code under test that catches everything must not hide it."""


def _inside(path: str) -> bool:
    folder = os.path.realpath(tempfile.gettempdir())
    # The entry itself for the last part (a link to a device leads out of it).
    return os.path.realpath(path).startswith(folder + os.sep)


def _refuse_command(argv, env) -> str:
    argv = [os.fsdecode(a) for a in ([argv] if isinstance(argv, (str, bytes)) else argv)]
    tool = os.path.basename(argv[0])
    if tool not in DISK_TOOLS and not tool.startswith("mkfs"):
        return ""
    found = shutil.which(argv[0], path=(env or os.environ).get("PATH"))
    if found is None or _inside(found):
        return ""                               # a stand-in, or nothing at all
    paths = [a for a in argv[1:] if a.startswith("/")]
    if paths and all(_inside(a) for a in paths):
        return ""
    return " ".join(argv)


def _hook(event: str, args: tuple) -> None:
    if event == "subprocess.Popen":
        env = args[3]
        if env is not None:
            env = {os.fsdecode(k): os.fsdecode(v) for k, v in env.items()}
        if said := _refuse_command(args[1], env):
            raise RealDisk(f"a test ran a real command that can change a disk: {said}")
    elif event == "open" and isinstance(args[0], (str, bytes)):
        path = os.path.normpath(os.fsdecode(args[0]))
        if path.startswith("/dev/") and path not in HARMLESS and not path.startswith(HARMLESS_IN):
            raise RealDisk(f"a test opened {path}")


def safe_path(folder: Path) -> str:
    """A PATH for a shell script under test: `folder` with the test's own
    stand-ins, and only commands that cannot change a disk."""
    tools = folder / "safe-tools"
    tools.mkdir(exist_ok=True)
    for name in SHELL_TOOLS:
        real = shutil.which(name)
        if real and not (tools / name).is_symlink():
            (tools / name).symlink_to(real)
    return f"{folder}:{tools}"


if not getattr(sys, "_mudos_disk_guard", False):
    sys._mudos_disk_guard = True
    sys.addaudithook(_hook)
