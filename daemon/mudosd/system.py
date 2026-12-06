"""Console-level actions: power, and (later) network, Bluetooth, audio, storage, updates."""

from __future__ import annotations

import logging
import os
import platform
import re
import shutil
import socket
import subprocess
from typing import TYPE_CHECKING

from . import procutil
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.system")


class System:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx

    async def _power(self, verb: str) -> None:
        if self.ctx.launcher.current:
            await self.ctx.launcher.quit()
        try:
            await procutil.run(["systemctl", verb])
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err

    async def rpc_power_off(self) -> None:
        await self._power("poweroff")

    async def rpc_restart(self) -> None:
        await self._power("reboot")

    async def rpc_sleep(self) -> None:
        await self._power("suspend")

    # ---- first-run setup ----------------------------------------------------
    def rpc_onboarding(self) -> dict:
        return {"done": bool(self.ctx.db.setting("onboarding_done", False))}

    def rpc_finish_onboarding(self) -> None:
        self.ctx.db.set_setting("onboarding_done", True)

    def rpc_storage(self) -> dict:
        usage = shutil.disk_usage(self.ctx.paths.games)
        return {"total": usage.total, "used": usage.used, "free": usage.free}

    def rpc_info(self) -> dict:
        """What About shows: the console's name and address, and its parts."""
        return {"hostname": socket.gethostname(), "address": _address(), "os": _os_name(),
                "kernel": platform.release(), "cpu": _cpu(), "gpu": _gpu(),
                "memory": _meminfo("MemTotal"), "uptime": _uptime()}


def _address() -> str:
    """The LAN address other devices reach the console on (a UDP connect
    only picks the route; nothing is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return ""


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _os_name() -> str:
    match = re.search(r'^PRETTY_NAME="?([^"\n]*)', _read("/etc/os-release"), re.M)
    return match.group(1) if match else platform.system()


def _cpu() -> str:
    match = re.search(r"^model name\s*:\s*(.+)$", _read("/proc/cpuinfo"), re.M)
    name = re.sub(r"\s+", " ", match.group(1)).strip() if match else platform.machine()
    return f"{name} · {os.cpu_count()} threads"


def _gpu() -> str:
    try:
        out = subprocess.run(["lspci", "-mm"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.splitlines():
        fields = re.findall(r'"([^"]*)"', line)
        if len(fields) >= 3 and re.search(r"VGA|Display|3D", fields[0]):
            vendor = re.sub(r"\s*\[.*?\]|,? Inc\.?|Advanced Micro Devices", "", fields[1]).strip() or "AMD"
            return f"{vendor} {fields[2]}".strip()
    return ""


def _meminfo(key: str) -> int:
    match = re.search(rf"^{key}:\s*(\d+) kB", _read("/proc/meminfo"), re.M)
    return int(match.group(1)) * 1024 if match else 0


def _uptime() -> int:
    try:
        return int(float(_read("/proc/uptime").split()[0]))
    except (IndexError, ValueError):
        return 0
