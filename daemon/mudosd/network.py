"""Wi-Fi & Network management for Mudos OS console builds (via NetworkManager / nmcli).

Exposes RPCs:
  - ``network.status``          -> online flag, active connection, IP, wifi enabled, ethernet/wifi devices
  - ``network.scan``            -> list of visible Wi-Fi networks sorted by active/signal
  - ``network.connect``         -> connect to an SSID (with optional password)
  - ``network.forget``          -> delete a saved Wi-Fi connection profile
  - ``network.setWifiEnabled``  -> toggle Wi-Fi radio on/off
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from typing import TYPE_CHECKING, Any

from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.network")


async def _nmcli(*args: str, timeout: float = 20.0) -> tuple[int, str, str]:
    if not shutil.which("nmcli"):
        return 127, "", "NetworkManager (nmcli) is not installed."
    proc = await asyncio.create_subprocess_exec(
        "nmcli", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "", "NetworkManager command timed out."
    return proc.returncode or 0, out_b.decode(errors="replace"), err_b.decode(errors="replace")


def _split_terse(line: str) -> list[str]:
    """Split an ``nmcli -t`` colon-escaped line safely (handles ``\\:`` inside SSIDs)."""
    parts: list[str] = []
    buf: list[str] = []
    esc = False
    for ch in line:
        if esc:
            buf.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


class NetworkService:
    """Controller & touch-friendly Wi-Fi / Ethernet manager for Mudos OS."""

    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx

    async def rpc_status(self) -> dict[str, Any]:
        if not shutil.which("nmcli"):
            return {
                "available": False, "online": False, "wifiEnabled": False,
                "hasWifi": False, "connection": "", "kind": "", "address": "", "signal": 0,
            }
        rc_r, out_r, _ = await _nmcli("radio", "wifi", timeout=5)
        wifi_enabled = rc_r == 0 and out_r.strip().lower() == "enabled"

        rc_d, out_d, _ = await _nmcli("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", timeout=5)
        has_wifi = False
        online = False
        active_conn = ""
        active_kind = ""
        active_dev = ""
        for raw in out_d.splitlines():
            cols = _split_terse(raw)
            if len(cols) < 4:
                continue
            dev, dtype, state, conn = cols[0], cols[1], cols[2], cols[3]
            if dtype == "wifi":
                has_wifi = True
            if dtype in ("ethernet", "wifi") and state.startswith("connected"):
                online = True
                if dtype == "ethernet" or not active_dev:
                    active_dev = dev
                    active_kind = dtype
                    active_conn = conn

        address = ""
        if active_dev:
            rc_ip, out_ip, _ = await _nmcli("-g", "IP4.ADDRESS", "dev", "show", active_dev, timeout=5)
            if rc_ip == 0 and out_ip.strip():
                address = out_ip.strip().splitlines()[0].split("/", 1)[0]

        signal = 0
        if active_kind == "wifi":
            rc_s, out_s, _ = await _nmcli("-t", "-f", "ACTIVE,SIGNAL", "dev", "wifi", "list", "--rescan", "no", timeout=5)
            for raw in out_s.splitlines():
                cols = _split_terse(raw)
                if len(cols) >= 2 and cols[0].lower() == "yes":
                    try:
                        signal = int(cols[1])
                    except ValueError:
                        signal = 0
                    break

        return {
            "available": True,
            "online": online,
            "wifiEnabled": wifi_enabled,
            "hasWifi": has_wifi,
            "connection": active_conn,
            "kind": active_kind,
            "address": address,
            "signal": signal,
        }

    async def rpc_scan(self, rescan: bool = True) -> list[dict[str, Any]]:
        if not shutil.which("nmcli"):
            return []
        args = ["-t", "-f", "SSID,SIGNAL,SECURITY,ACTIVE", "dev", "wifi", "list"]
        if rescan:
            args += ["--rescan", "yes"]
        else:
            args += ["--rescan", "no"]
        rc, out, _ = await _nmcli(*args, timeout=18)
        if rc != 0 and rescan:
            rc, out, _ = await _nmcli("-t", "-f", "SSID,SIGNAL,SECURITY,ACTIVE", "dev", "wifi", "list", "--rescan", "no", timeout=8)
        if rc != 0:
            return []

        # Track saved connection names so UI can offer Forget / direct Connect
        _, out_c, _ = await _nmcli("-t", "-f", "NAME,TYPE", "con", "show", timeout=5)
        saved_ssids = {
            _split_terse(ln)[0]
            for ln in out_c.splitlines()
            if len(_split_terse(ln)) >= 2 and "wireless" in _split_terse(ln)[1]
        }

        seen: dict[str, dict[str, Any]] = {}
        for raw in out.splitlines():
            cols = _split_terse(raw)
            if len(cols) < 4:
                continue
            ssid = cols[0].strip()
            if not ssid:
                continue
            try:
                sig = int(cols[1])
            except ValueError:
                sig = 0
            sec = cols[2].strip()
            active = cols[3].strip().lower() == "yes"
            secured = bool(sec and sec != "--")
            if ssid not in seen or active or sig > seen[ssid]["signal"]:
                seen[ssid] = {
                    "ssid": ssid,
                    "signal": sig,
                    "security": sec if secured else "Open",
                    "secured": secured,
                    "active": active,
                    "saved": ssid in saved_ssids,
                }
        return sorted(seen.values(), key=lambda x: (not x["active"], not x["saved"], -x["signal"], x["ssid"].casefold()))

    async def rpc_connect(self, ssid: str, password: str = "") -> dict[str, Any]:
        ssid = ssid.strip()
        if not ssid:
            raise RpcError("Wi-Fi network name is required.")
        # If no password supplied and a saved profile exists, bring that saved profile up first
        if not password:
            rc_up, _, _ = await _nmcli("con", "up", ssid, timeout=25)
            if rc_up == 0:
                st = await self.rpc_status()
                self.ctx.rpc.notify("network.changed", st)
                return st
        cmd = ["dev", "wifi", "connect", ssid]
        if password:
            cmd += ["password", password]
        rc, out, err = await _nmcli(*cmd, timeout=30)
        if rc != 0:
            msg = (err or out or "Could not connect to Wi-Fi.").strip()
            raise RpcError(msg)
        # Ensure carried-over/new profiles aren't pinned to a single interface name
        st = await self.rpc_status()
        self.ctx.rpc.notify("network.changed", st)
        return st

    async def rpc_forget(self, ssid: str) -> dict[str, Any]:
        ssid = ssid.strip()
        if not ssid:
            raise RpcError("Wi-Fi network name is required.")
        rc, out, err = await _nmcli("con", "delete", ssid, timeout=15)
        if rc != 0:
            raise RpcError((err or out or f"Could not forget {ssid}.").strip())
        st = await self.rpc_status()
        self.ctx.rpc.notify("network.changed", st)
        return st

    async def rpc_set_wifi_enabled(self, enabled: bool) -> dict[str, Any]:
        rc, out, err = await _nmcli("radio", "wifi", "on" if enabled else "off", timeout=10)
        if rc != 0:
            raise RpcError((err or out or "Could not toggle Wi-Fi radio.").strip())
        st = await self.rpc_status()
        self.ctx.rpc.notify("network.changed", st)
        return st
