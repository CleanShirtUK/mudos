"""Wi-Fi & Network management for Mudos OS console builds (via NetworkManager / nmcli).

Exposes RPCs:
  - ``network.status``          -> the state in one word (``link_state``), online flag, active connection, IP, signal
  - ``network.scan``            -> list of visible Wi-Fi networks sorted by active/signal
  - ``network.connect``         -> connect to an SSID (with optional password)
  - ``network.forget``          -> delete a saved Wi-Fi connection profile
  - ``network.setWifiEnabled``  -> toggle Wi-Fi radio on/off

``network.changed`` carries the same status whenever it changes, whoever changed
it: ``nmcli monitor`` says when to look again. Only the signal strength, which
NetworkManager announces nowhere, is read on a slow timer.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
from typing import TYPE_CHECKING, Any

from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.network")

SETTLE = 0.3          # a change comes as a burst of lines: read once, after it
SIGNAL_EVERY = 30.0   # seconds between signal readings while on Wi-Fi
RETRY = (5.0, 60.0)   # the monitor ended (NetworkManager restarted): first and longest wait


def _env() -> dict[str, str]:
    # nmcli translates device states even in terse output.
    return {**os.environ, "LC_ALL": "C.UTF-8"}


def link_state(*, kind: str, connecting: bool, connectivity: str, has_wifi: bool, wifi_enabled: bool) -> str:
    """The connection in one word, for the clock bar's icon.

    ``wired`` | ``wifi`` | ``limited`` (connected, no internet) | ``connecting``
    | ``off`` (Wi-Fi turned off, nothing else connected) | ``offline``.
    ``connectivity`` is NetworkManager's own check; "unknown" (the check is
    off, or has not run yet) is not evidence of a problem.
    """
    if kind:
        if connectivity in ("none", "limited", "portal"):
            return "limited"
        return "wired" if kind == "ethernet" else "wifi"
    if connecting:
        return "connecting"
    return "off" if has_wifi and not wifi_enabled else "offline"


async def _nmcli(*args: str, timeout: float = 20.0) -> tuple[int, str, str]:
    if not shutil.which("nmcli"):
        return 127, "", "NetworkManager (nmcli) is not installed."
    proc = await asyncio.create_subprocess_exec(
        "nmcli", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_env(),
    )
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "", "NetworkManager command timed out."
    return proc.returncode or 0, out_b.decode(errors="replace"), err_b.decode(errors="replace")


def _valid_ssid(ssid: str) -> bool:
    """Reject empty, whitespace-only, or control-newline SSIDs without trimming spaces."""
    return bool(ssid and ssid.strip()) and not any(ch in ssid for ch in ("\x00", "\n", "\r"))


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
        self._last: dict[str, Any] | None = None
        self._tasks: list[asyncio.Task] = []
        self._pending: asyncio.Task | None = None
        self._reading = asyncio.Lock()   # one reading at a time: an older one never lands last

    # ---- watching ------------------------------------------------------------
    def start(self) -> None:
        if shutil.which("nmcli"):
            loop = asyncio.get_running_loop()
            self._tasks = [loop.create_task(self._watch()), loop.create_task(self._watch_signal())]

    async def _watch(self) -> None:
        wait = RETRY[0]
        while True:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "nmcli", "monitor",
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=_env(),
                )
            except OSError as err:
                log.warning("cannot watch the network: %s", err)
                return
            try:
                self._look()   # what changed while nobody was watching
                while await proc.stdout.readline():
                    wait = RETRY[0]
                    self._look()
            finally:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
            await asyncio.sleep(wait)
            wait = min(RETRY[1], wait * 2)

    async def _watch_signal(self) -> None:
        while True:
            await asyncio.sleep(SIGNAL_EVERY)
            # Without internet it is asked again too, so that its return shows
            # soon: NetworkManager's own check can be minutes apart.
            if self._last and (self._last["kind"] == "wifi" or self._last["state"] == "limited"):
                self._look()

    def _look(self) -> None:
        if self._pending is None or self._pending.done():
            self._pending = asyncio.get_running_loop().create_task(self._look_soon())

    async def _look_soon(self) -> None:
        await asyncio.sleep(SETTLE)
        # From here a new line asks for another look: it may be about
        # something this one has already read.
        self._pending = None
        try:
            async with self._reading:
                status = await self.rpc_status()
                if status["state"] == "limited":
                    # Just connected, NetworkManager answers "limited" until its
                    # first check is back: have it check now, and wait for it.
                    await _nmcli("networking", "connectivity", "check", timeout=10)
                    status = await self.rpc_status()
                self._announce(status)
        except Exception:
            log.exception("could not read the network state")

    def _announce(self, status: dict[str, Any]) -> None:
        if status != self._last:
            was_online = bool(self._last and self._last.get("online"))
            self._last = status
            self.ctx.rpc.notify("network.changed", status)
            if status.get("online") and not was_online and (store := getattr(self.ctx, "store", None)) is not None:
                store.on_network_online()

    async def rpc_status(self) -> dict[str, Any]:
        unread = {
            "available": False, "state": "unknown", "online": False, "wifiEnabled": False,
            "hasWifi": False, "connection": "", "kind": "", "address": "", "signal": 0,
        }
        if not shutil.which("nmcli"):
            return unread
        rc_r, out_r, _ = await _nmcli("radio", "wifi", timeout=5)
        wifi_enabled = rc_r == 0 and out_r.strip().lower() == "enabled"

        rc_d, out_d, _ = await _nmcli("-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", timeout=5)
        if rc_d != 0:       # NetworkManager stopped or stuck: that is not "no Wi-Fi"
            return unread
        has_wifi = False
        online = False
        connecting = False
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
            if dtype in ("ethernet", "wifi") and state.startswith("connecting"):
                connecting = True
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

        connectivity = "unknown"
        if online:
            rc_c, out_c, _ = await _nmcli("-t", "-f", "CONNECTIVITY", "general", "status", timeout=5)
            if rc_c == 0:
                connectivity = out_c.strip().lower() or "unknown"

        return {
            "available": True,
            "state": link_state(kind=active_kind, connecting=connecting, connectivity=connectivity,
                                has_wifi=has_wifi, wifi_enabled=wifi_enabled),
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
            raise RpcError("NetworkManager (nmcli) is not installed.")
        args = ["-t", "-f", "SSID,SIGNAL,SECURITY,ACTIVE", "dev", "wifi", "list"]
        if rescan:
            args += ["--rescan", "yes"]
        else:
            args += ["--rescan", "no"]
        rc, out, err = await _nmcli(*args, timeout=18)
        rescan_err = ""
        if rc != 0 and rescan:
            rescan_err = (err or out).strip() or "Could not search for Wi-Fi networks."
            rc, out, err = await _nmcli("-t", "-f", "SSID,SIGNAL,SECURITY,ACTIVE", "dev", "wifi", "list", "--rescan", "no", timeout=8)
        if rc != 0:
            raise RpcError((err or out).strip() or rescan_err or "Could not search for Wi-Fi networks.")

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
            ssid = cols[0]          # exactly: "Home " is another network than "Home"
            if not _valid_ssid(ssid):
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
        if not seen and rescan_err:
            raise RpcError(rescan_err)
        return sorted(seen.values(), key=lambda x: (not x["active"], not x["saved"], -x["signal"], x["ssid"].casefold()))

    async def rpc_connect(self, ssid: str, password: str = "") -> dict[str, Any]:
        if not _valid_ssid(ssid):
            raise RpcError("Wi-Fi network name is required.")
        # If no password supplied and a saved profile exists, bring that saved profile up first
        if not password:
            rc_up, _, _ = await _nmcli("con", "up", ssid, timeout=25)
            if rc_up == 0:
                st = await self.rpc_status()
                self._announce(st)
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
        self._announce(st)
        return st

    async def rpc_forget(self, ssid: str) -> dict[str, Any]:
        if not _valid_ssid(ssid):
            raise RpcError("Wi-Fi network name is required.")
        rc, out, err = await _nmcli("con", "delete", ssid, timeout=15)
        if rc != 0:
            raise RpcError((err or out or f"Could not forget {ssid}.").strip())
        st = await self.rpc_status()
        self._announce(st)
        return st

    async def rpc_set_wifi_enabled(self, enabled: bool) -> dict[str, Any]:
        rc, out, err = await _nmcli("radio", "wifi", "on" if enabled else "off", timeout=10)
        if rc != 0:
            raise RpcError((err or out or "Could not toggle Wi-Fi radio.").strip())
        st = await self.rpc_status()
        self._announce(st)
        return st
