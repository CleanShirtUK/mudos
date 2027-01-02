"""Console-level actions: power, and (later) network, Bluetooth, audio, storage, updates."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from . import procutil
from .rpc import RpcError
from .updates import installed

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.system")


MAX_VOLUME = 100
IDLE_DEFAULTS = {"dimMinutes": 5, "offMinutes": 15, "sleepMinutes": 30}
IDLE_CHOICES = {"dimMinutes": [0, 1, 2, 5, 10, 15, 30],
                "offMinutes": [0, 2, 5, 10, 15, 30, 60],
                "sleepMinutes": [0, 5, 10, 15, 30, 60, 120]}
DISPLAY_DEFAULTS = {"refreshHz": 0}
REFRESH_HZ_MIN = 24
REFRESH_HZ_MAX = 360

# Seconds before auto-pairing tries the same controller again, after its first,
# second and later failures. The last is short enough that a controller put
# back into pairing mode is not ignored for long.
BT_RETRY_WAITS = (30, 60, 120)
BT_SCANS_REFUSED = 3        # in a row: the search is over, and says so


class System:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self._bt_autopair_task: asyncio.Task | None = None
        self._bt_autopair_owners: dict[str, int] = {}  # the screens that want it, and their newest request
        self._bt_autopair_asked = 0
        self._bt_scanning: bool = False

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

    async def _bc250_hibernate_now(self) -> None:
        if hasattr(self.ctx, "saves") and hasattr(self.ctx.saves, "flush"):
            await self.ctx.saves.flush()
        os.sync()
        helper = shutil.which("mudos-helper") or ("/usr/lib/mudos/mudos-helper" if Path("/usr/lib/mudos/mudos-helper").is_file() else "")
        if helper:
            try:
                await procutil.run([helper, "bc250-hibernate:prepare"], timeout=15)
            except procutil.CommandError as err:
                log.warning("bc250-hibernate prepare failed: %s", err)
        await self._power("hibernate")

    async def rpc_sleep(self) -> None:
        if _can_suspend():
            await self._power("suspend")
            return
        if _bc250_hibernate_enabled():
            await self._bc250_hibernate_now()
            return
        raise RpcError("Sleep is not supported on this hardware.")

    # ---- time zone (B23) -----------------------------------------------------
    # ---- idle: the display dims, turns off, then the console sleeps -------
    # Minutes for each (0: never). The shell counts from the last input and
    # does the dimming; sleeping is asked of rpc_idle_sleep.
    def rpc_idle_settings(self) -> dict:
        saved = self.ctx.db.setting("idle", {}) or {}
        out = {}
        for key, default in IDLE_DEFAULTS.items():
            value = saved.get(key, default) if isinstance(saved, dict) else default
            out[key] = value if isinstance(value, int) and value in IDLE_CHOICES[key] else default
        if not _can_suspend():
            out["sleepMinutes"] = 0
        return {**out, "canSleep": _can_suspend(), "choices": IDLE_CHOICES}

    def rpc_set_idle_settings(self, dim_minutes: int | None = None, off_minutes: int | None = None,
                              sleep_minutes: int | None = None) -> dict:
        saved = dict(self.ctx.db.setting("idle", {}) or {})
        given = {"dimMinutes": dim_minutes, "offMinutes": off_minutes, "sleepMinutes": sleep_minutes}
        for key, value in given.items():
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or value not in IDLE_CHOICES[key]:
                raise RpcError(f"{key} must be one of {IDLE_CHOICES[key]}")
            saved[key] = value
        self.ctx.db.set_setting("idle", saved)
        out = self.rpc_idle_settings()
        if getattr(self.ctx, "rpc", None):
            self.ctx.rpc.notify("system.idleChanged", out)
        return out

    async def rpc_idle_sleep(self) -> dict:
        """Sleep for being left idle, unless something should keep it awake:
        a download or install (it would stop), or no sleep on this hardware."""
        if not _can_suspend() and not _bc250_hibernate_enabled():
            return {"slept": False, "reason": "unsupported"}
        # Sleeping quits the game (_power): left idle, it is never quit.
        if self.ctx.launcher.current:
            return {"slept": False, "reason": "playing"}
        jobs = getattr(self.ctx, "jobs", None)
        if jobs is not None and any(j.get("state") in ("queued", "running") for j in jobs.active()):
            return {"slept": False, "reason": "downloading"}
        if _can_suspend():
            await self._power("suspend")
        else:
            await self._bc250_hibernate_now()
        return {"slept": True}

    def rpc_display_settings(self) -> dict:
        saved = self.ctx.db.setting("display", {}) or {}
        value = saved.get("refreshHz", DISPLAY_DEFAULTS["refreshHz"]) if isinstance(saved, dict) else DISPLAY_DEFAULTS["refreshHz"]
        if isinstance(value, bool) or not isinstance(value, int) or not (value == 0 or REFRESH_HZ_MIN <= value <= REFRESH_HZ_MAX):
            value = DISPLAY_DEFAULTS["refreshHz"]
        return {"refreshHz": value}

    def rpc_set_display_settings(self, refresh_hz: int | None = None) -> dict:
        saved = dict(self.ctx.db.setting("display", {}) or {})
        if refresh_hz is not None:
            if isinstance(refresh_hz, bool) or not isinstance(refresh_hz, int) or not (refresh_hz == 0 or REFRESH_HZ_MIN <= refresh_hz <= REFRESH_HZ_MAX):
                raise RpcError(f"refreshHz must be 0 or between {REFRESH_HZ_MIN} and {REFRESH_HZ_MAX}")
            saved["refreshHz"] = refresh_hz
        self.ctx.db.set_setting("display", saved)
        out = self.rpc_display_settings()
        if getattr(self.ctx, "rpc", None):
            self.ctx.rpc.notify("system.displayChanged", out)
        return out

    async def rpc_timezone(self) -> dict:
        """The zone set, whether the player chose it, a suggestion, and every
        zone by region with its offset now. The suggestion sends nothing out:
        a seed's zone, else the country the Wi-Fi's regulatory domain names."""
        current = current_zone()
        suggested = str(self.ctx.db.setting("timezone_seed", "") or "")
        zones = await asyncio.to_thread(zone_list, None, *(z for z in (current, suggested) if known_zone(z)))
        if not suggested and (country := await _wifi_country()):
            suggested = zone_for_country(zones, country)
        return {"zone": current, "chosen": bool(self.ctx.db.setting("timezone_chosen", False)),
                "suggested": suggested, "zones": zones}

    async def rpc_set_timezone(self, zone: str) -> dict:
        if not await asyncio.to_thread(known_zone, zone):
            raise RpcError(f"Unknown time zone: {zone}")
        try:
            await procutil.run_helper(f"timezone:{zone}", timeout=30)
        except procutil.CommandError as err:
            raise RpcError(f"The time zone could not be set: {err}") from err
        self.ctx.db.set_setting("timezone_chosen", True)
        self.ctx.rpc.notify("system.timezoneChanged", {"zone": zone})
        return {"zone": current_zone() or zone, "chosen": True}

    # ---- first-run setup ----------------------------------------------------
    def rpc_onboarding(self) -> dict:
        return {"done": bool(self.ctx.db.setting("onboarding_done", False)),
                "libraryBuilt": library_built(self.ctx.db)}

    def rpc_finish_onboarding(self) -> None:
        # Decide before onboarding_done is set: with it set and no flag,
        # library_built() takes this for a console set up before the build
        # existed, and the build never ran (BC-250 UAT, 2026-12-14).
        first = not library_built(self.ctx.db)
        if first:
            self.ctx.db.set_setting("library_built", False)
        self.ctx.db.set_setting("onboarding_done", True)
        if first:
            self.ctx.library.start_build()      # LibrarySetupPage follows it

    def rpc_storage(self) -> dict:
        usage = shutil.disk_usage(self.ctx.paths.games)
        return {"total": usage.total, "used": usage.used, "free": usage.free}

    def rpc_info(self) -> dict:
        """What About shows: the console's name and address, and its parts."""
        return {"hostname": socket.gethostname(), "address": _address(), "os": _os_name(),
                "kernel": platform.release(), "cpu": _cpu(), "gpu": _gpu(),
                "memory": _meminfo("MemTotal"), "uptime": _uptime(),
                "canSuspend": _can_suspend(), "canHibernate": _bc250_hibernate_enabled(),
                "profile": self.ctx.profile, "version": installed()}

    # ---- audio (PipeWire / WirePlumber via wpctl) --------------------------
    async def rpc_audio_status(self) -> dict:
        if not shutil.which("wpctl"):
            return {"available": False, "volume": 100, "muted": False, "sinks": [], "defaultSink": ""}
        volume, muted = 100, False
        try:
            out = await procutil.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=5)
            m = re.search(r"Volume:\s*([0-9.]+)", out)
            if m:
                volume = max(0, min(150, round(float(m.group(1)) * 100)))
            muted = "[MUTED]" in out
        except procutil.CommandError:
            pass
        sinks = []
        default_name = ""
        try:
            status = await procutil.run(["wpctl", "status"], timeout=5)
            in_audio = False
            in_sinks = False
            for line in status.splitlines():
                if line.startswith("Audio"):
                    in_audio = True
                    continue
                if in_audio and re.match(r"^[A-Z]", line):
                    break
                if not in_audio:
                    continue
                if "Sinks:" in line:
                    in_sinks = True
                    continue
                if in_sinks and any(h in line for h in ("Sources:", "Filters:", "Streams:", "Devices:")):
                    in_sinks = False
                    continue
                if in_sinks:
                    m = re.search(r"(\*?)\s*(\d+)\.\s+(.+?)(?:\s+\[vol:.*)?$", line)
                    if m:
                        active = m.group(1) == "*"
                        sid, name = m.group(2), m.group(3).strip()
                        sinks.append({"id": sid, "name": name, "active": active})
                        if active:
                            default_name = name
        except procutil.CommandError:
            pass
        return {"available": True, "volume": volume, "muted": muted, "sinks": sinks, "defaultSink": default_name}

    async def rpc_set_volume(self, volume: int) -> dict:
        if not shutil.which("wpctl"):
            raise RpcError("Audio control is unavailable.")
        # OBS-04: never amplify past 100 %; -l 1.0 also caps wpctl's own math.
        lvl = max(0, min(MAX_VOLUME, int(volume)))
        try:
            await procutil.run(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{lvl}%"], timeout=5)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        return await self.rpc_audio_status()

    async def rpc_set_muted(self, muted: bool) -> dict:
        if not shutil.which("wpctl"):
            raise RpcError("Audio control is unavailable.")
        try:
            await procutil.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"], timeout=5)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        return await self.rpc_audio_status()

    async def rpc_set_audio_sink(self, sink_id: str) -> dict:
        if not shutil.which("wpctl"):
            raise RpcError("Audio control is unavailable.")
        sid = str(sink_id).strip()
        if not sid.isdigit():
            raise RpcError("Invalid audio output id.")
        try:
            await procutil.run(["wpctl", "set-default", sid], timeout=5)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        return await self.rpc_audio_status()

    # ---- Wi-Fi (NetworkManager via nmcli) ----------------------------------
    async def rpc_wifi_status(self) -> dict:
        if not shutil.which("nmcli"):
            return {"available": False, "enabled": False, "connected": "", "signal": 0, "ip": _address(), "networks": []}
        enabled = False
        try:
            radio = (await procutil.run(["nmcli", "radio", "wifi"], timeout=5)).strip().lower()
            enabled = radio == "enabled"
        except procutil.CommandError:
            pass
        saved: set[str] = set()
        try:
            conns = await procutil.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], timeout=5)
            for line in conns.splitlines():
                parts = line.rsplit(":", 1)
                if len(parts) == 2 and "wireless" in parts[1]:
                    saved.add(parts[0])
        except procutil.CommandError:
            pass
        connected, connected_signal = "", 0
        by_ssid: dict[str, dict] = {}
        if enabled:
            try:
                out = await procutil.run(
                    ["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"],
                    timeout=10,
                )
                for line in out.splitlines():
                    parts = line.split(":")
                    if len(parts) < 4:
                        continue
                    active = parts[0] == "yes"
                    sec = parts[-1]
                    sig_str = parts[-2]
                    ssid = ":".join(parts[1:-2]).replace("\\:", ":").strip()
                    if not ssid:
                        continue
                    sig = int(sig_str) if sig_str.isdigit() else 0
                    if active:
                        connected, connected_signal = ssid, sig
                    prev = by_ssid.get(ssid)
                    if not prev or active or (not prev["active"] and sig > prev["signal"]):
                        by_ssid[ssid] = {
                            "ssid": ssid, "signal": sig, "security": sec,
                            "secured": bool(sec and sec != "--"),
                            "active": active, "saved": ssid in saved,
                        }
            except procutil.CommandError:
                pass
        if enabled and not connected:
            # The scan list can come back empty or without its active mark
            # mid-rescan (as a game starts): the active connection still says.
            try:
                active = await procutil.run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active"], timeout=5)
                for line in active.splitlines():
                    parts = line.rsplit(":", 1)
                    if len(parts) == 2 and "wireless" in parts[1]:
                        connected = parts[0].replace("\\:", ":")
                        break
            except procutil.CommandError:
                pass
        networks = sorted(by_ssid.values(), key=lambda n: (not n["active"], not n["saved"], -n["signal"], n["ssid"].lower()))
        return {
            "available": True, "enabled": enabled, "connected": connected,
            "signal": connected_signal, "ip": _address(), "networks": networks[:25],
        }

    async def rpc_wifi_set_enabled(self, enabled: bool) -> dict:
        if not shutil.which("nmcli"):
            raise RpcError("Wi-Fi is unavailable.")
        try:
            await procutil.run(["nmcli", "radio", "wifi", "on" if enabled else "off"], timeout=10)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        await asyncio.sleep(0.6)
        return await self.rpc_wifi_status()

    async def rpc_wifi_scan(self) -> dict:
        if not shutil.which("nmcli"):
            raise RpcError("Wi-Fi is unavailable.")
        try:
            await procutil.run(["nmcli", "device", "wifi", "rescan"], timeout=15)
        except procutil.CommandError:
            pass
        await asyncio.sleep(1.0)
        return await self.rpc_wifi_status()

    async def rpc_wifi_connect(self, ssid: str, password: str = "") -> dict:
        if not shutil.which("nmcli"):
            raise RpcError("Wi-Fi is unavailable.")
        ssid = (ssid or "").strip()
        if not ssid:
            raise RpcError("Choose a Wi-Fi network.")
        # Try bringing up an already-saved profile first when no password is given.
        if not password:
            try:
                await procutil.run(["nmcli", "connection", "up", "id", ssid], timeout=25)
                return await self.rpc_wifi_status()
            except procutil.CommandError:
                pass
        cmd = ["nmcli", "device", "wifi", "connect", ssid]
        if password:
            cmd += ["password", password]
        try:
            await procutil.run(cmd, timeout=30)
        except procutil.CommandError as err:
            raise RpcError(f"Could not connect to {ssid}: {str(err)[-160:]}") from err
        return await self.rpc_wifi_status()

    async def rpc_wifi_disconnect(self) -> dict:
        if not shutil.which("nmcli"):
            raise RpcError("Wi-Fi is unavailable.")
        try:
            out = await procutil.run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status"], timeout=5)
            for line in out.splitlines():
                parts = line.split(":")
                if len(parts) >= 3 and parts[1] == "wifi" and parts[2] == "connected":
                    await procutil.run(["nmcli", "device", "disconnect", parts[0]], timeout=10)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        return await self.rpc_wifi_status()

    # ---- Bluetooth (BlueZ via bluetoothctl) --------------------------------
    async def rpc_bluetooth_status(self) -> dict:
        if not shutil.which("bluetoothctl"):
            return {"available": False, "powered": False, "discovering": False, "devices": []}
        powered, discovering = False, self._bt_scanning
        try:
            info = await procutil.run(["bluetoothctl", "show"], timeout=5)
            powered = bool(re.search(r"Powered:\s*yes", info, re.I))
            discovering = discovering or bool(re.search(r"Discovering:\s*yes", info, re.I))
        except procutil.CommandError:
            pass
        devices = await self._bt_list_devices() if powered else []
        return {"available": True, "powered": powered, "discovering": discovering, "devices": devices}

    async def _bt_list_devices(self) -> list[dict]:
        try:
            out = await procutil.run(["bluetoothctl", "devices"], timeout=5)
        except procutil.CommandError:
            return []
        raw_devs: list[tuple[str, str]] = []
        for line in out.splitlines():
            m = re.match(r"Device\s+([0-9A-Fa-f:]{17})\s+(.+)$", line.strip())
            if m:
                raw_devs.append((m.group(1).upper(), m.group(2).strip()))
        devices: list[dict] = []
        for addr, name in raw_devs:
            try:
                info = await procutil.run(["bluetoothctl", "info", addr], timeout=4)
            except procutil.CommandError:
                info = ""
            paired = bool(re.search(r"Paired:\s*yes", info, re.I))
            trusted = bool(re.search(r"Trusted:\s*yes", info, re.I))
            connected = bool(re.search(r"Connected:\s*yes", info, re.I))
            icon_m = re.search(r"Icon:\s*(\S+)", info, re.I)
            icon = icon_m.group(1).lower() if icon_m else ""
            is_ctrl = _looks_like_controller(name, icon, info)
            devices.append({
                "address": addr, "name": name, "icon": icon,
                "paired": paired, "trusted": trusted, "connected": connected,
                "isController": is_ctrl,
            })
        devices.sort(key=lambda d: (not d["connected"], not d["paired"], not d["isController"], d["name"].lower()))
        return devices

    async def rpc_bluetooth_set_powered(self, powered: bool) -> dict:
        if not shutil.which("bluetoothctl"):
            raise RpcError("Bluetooth is unavailable.")
        try:
            await procutil.run(["bluetoothctl", "power", "on" if powered else "off"], timeout=8)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        return await self.rpc_bluetooth_status()

    async def rpc_bluetooth_scan(self, seconds: int = 6) -> dict:
        if not shutil.which("bluetoothctl"):
            raise RpcError("Bluetooth is unavailable.")
        dur = max(2, min(20, int(seconds)))
        self._bt_scanning = True
        try:
            await procutil.run(["bluetoothctl", "power", "on"], timeout=6)
            await procutil.run(["bluetoothctl", "--timeout", str(dur), "scan", "on"], timeout=dur + 6)
        except procutil.CommandError:
            pass
        finally:
            self._bt_scanning = False
        return await self.rpc_bluetooth_status()

    async def rpc_bluetooth_connect(self, address: str) -> dict:
        addr = _check_bt_addr(address)
        # A pairing agent for this device only, while it pairs (bt_agent.py):
        # without one BlueZ refused the controller's confirmation request.
        agent = await _start_bt_agent(addr)
        try:
            await procutil.run(["bluetoothctl", "power", "on"], timeout=6)
            info = ""
            try:
                info = await procutil.run(["bluetoothctl", "info", addr], timeout=4)
            except procutil.CommandError:
                pass
            if not re.search(r"Paired:\s*yes", info, re.I):
                await procutil.run(["bluetoothctl", "--timeout", "15", "pair", addr], timeout=20)
            await procutil.run(["bluetoothctl", "trust", addr], timeout=8)
            await procutil.run(["bluetoothctl", "--timeout", "15", "connect", addr], timeout=20)
        except procutil.CommandError as err:
            raise RpcError(f"Could not connect to {addr}: {str(err)[-160:]}") from err
        finally:
            await _stop_bt_agent(agent)
        # bluetoothctl's word is not enough: see that it really is connected.
        status = await self.rpc_bluetooth_status()
        if not any(d["address"] == addr and d["connected"] for d in status["devices"]):
            raise RpcError(f"Could not connect to {addr}: it did not answer")
        return status

    async def rpc_bluetooth_disconnect(self, address: str) -> dict:
        addr = _check_bt_addr(address)
        try:
            await procutil.run(["bluetoothctl", "disconnect", addr], timeout=10)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        return await self.rpc_bluetooth_status()

    async def rpc_bluetooth_remove(self, address: str) -> dict:
        addr = _check_bt_addr(address)
        try:
            await procutil.run(["bluetoothctl", "remove", addr], timeout=10)
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err
        return await self.rpc_bluetooth_status()

    # ---- zero-controller auto-pairing --------------------------------------
    async def rpc_bluetooth_auto_pair(self, active: bool, owner: str = "") -> dict:
        """When no controller is connected, scan continuously and automatically
        pair, trust, and connect any newly discovered Bluetooth gamepad.
        Two screens ask for it (`owner`): it ends when neither wants it."""
        if not active:
            self._bt_autopair_owners.pop(owner, None)
            if not self._bt_autopair_owners:
                self._stop_auto_pair()
            return {"active": False}
        self._bt_autopair_asked += 1
        mine = self._bt_autopair_owners[owner] = self._bt_autopair_asked
        powered = await self._bt_power_on()
        if self._bt_autopair_owners.get(owner) != mine:     # turned off, or asked again, meanwhile
            return {"active": False}
        if not powered:
            del self._bt_autopair_owners[owner]
            return {"active": False, "error": "Bluetooth is unavailable."}
        if not self._bt_autopair_task or self._bt_autopair_task.done():
            self._bt_autopair_task = asyncio.create_task(self._auto_pair_loop())
        return {"active": True}

    def forget_auto_pair(self) -> None:
        self._bt_autopair_owners.clear()
        self._stop_auto_pair()

    def _stop_auto_pair(self) -> None:
        if self._bt_autopair_task and not self._bt_autopair_task.done():
            self._bt_autopair_task.cancel()
        self._bt_autopair_task = None

    async def _bt_powered(self) -> bool:
        try:
            return bool(re.search(r"Powered:\s*yes", await procutil.run(["bluetoothctl", "show"], timeout=5), re.I))
        except procutil.CommandError:
            return False

    async def _bt_power_on(self) -> bool:
        """On, as asked of the adapter itself: with none, or one that is
        blocked, "Searching…" was shown while nothing searched."""
        if not shutil.which("bluetoothctl"):
            return False
        try:
            await procutil.run(["bluetoothctl", "power", "on"], timeout=6)
        except procutil.CommandError:
            pass
        return await self._bt_powered()

    async def _auto_pair_loop(self) -> None:
        failures: dict[str, int] = {}
        next_try: dict[str, float] = {}
        refused = 0         # scans in a row that ended at once
        loop = asyncio.get_running_loop()
        try:
            while True:
                # Taken out, turned off, or it won't search.
                if refused >= BT_SCANS_REFUSED or not await self._bt_powered():
                    self._bt_autopair_owners.clear()
                    self.ctx.rpc.notify("bluetooth.searchStopped", {})
                    return
                self._bt_scanning = True
                began = loop.time()
                try:
                    await procutil.run(["bluetoothctl", "--timeout", "5", "scan", "on"], timeout=10)
                    refused = 0
                except procutil.CommandError:
                    # One that did run its five seconds has searched, whatever it says.
                    refused = 0 if 4 <= loop.time() - began < 9 else refused + 1
                finally:
                    self._bt_scanning = False
                devices = await self._bt_list_devices()
                self.ctx.rpc.notify("bluetooth.discovered", {"devices": devices})
                for dev in devices:
                    if not dev["isController"] or dev["connected"]:
                        continue
                    addr = dev["address"]
                    if loop.time() < next_try.get(addr, 0):
                        continue
                    log.info("auto-pairing controller %s (%s)", dev["name"], addr)
                    self.ctx.rpc.notify("bluetooth.pairing", {"address": addr, "name": dev["name"]})
                    try:
                        await self.rpc_bluetooth_connect(addr)
                        self.ctx.rpc.notify("bluetooth.paired", {"address": addr, "name": dev["name"]})
                        # Keep looking until the shell turns this off: it ended
                        # here, and with the no-controller screen still up (a
                        # controller removed, or a second one) the screen said
                        # "Searching…" while nothing searched.
                        failures.pop(addr, None)
                        next_try.pop(addr, None)
                    except RpcError as err:
                        # Longer after each failure: the same controller was
                        # tried every 22 s for ever, and nobody was told.
                        wait = BT_RETRY_WAITS[min(failures.get(addr, 0), len(BT_RETRY_WAITS) - 1)]
                        failures[addr] = failures.get(addr, 0) + 1
                        next_try[addr] = loop.time() + wait
                        log.info("auto-pair %s failed, next try in %d s: %s", addr, wait, err)
                        self.ctx.rpc.notify("bluetooth.pairFailed",
                                            {"address": addr, "name": dev["name"], "message": str(err), "retryIn": wait})
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            return


async def _start_bt_agent(addr: str) -> "asyncio.subprocess.Process | None":
    """bt_agent.py for one device, ready before pairing starts (it prints
    "agent ready"); None if it can't run (no PyGObject): pairing then goes on
    without it, as before."""
    helper = Path(__file__).resolve().parent / "bt_agent.py"
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(helper), addr, "90",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT)
    except OSError:
        return None
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=5)
    except asyncio.TimeoutError:
        line = b""
    if b"agent ready" not in line:
        log.warning("Bluetooth pairing agent did not start: %s", line.decode(errors="replace").strip())
        await _stop_bt_agent(proc)
        return None
    asyncio.create_task(_log_bt_agent(proc))
    return proc


async def _log_bt_agent(proc: "asyncio.subprocess.Process") -> None:
    while line := await proc.stdout.readline():
        log.info("bluetooth agent: %s", line.decode(errors="replace").strip())


async def _stop_bt_agent(proc: "asyncio.subprocess.Process | None") -> None:
    if proc is None or proc.returncode is not None:
        return
    try:
        proc.stdin.close()          # it unregisters and exits
        await asyncio.wait_for(proc.wait(), timeout=5)
    except (asyncio.TimeoutError, OSError):
        proc.kill()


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
    return f"{name}, {os.cpu_count()} threads"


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


def _is_bc250() -> bool:
    """AMD BC-250 (Cyan Skillfish / Ariel APU): native sleep/s2idle hangs on resume."""
    if re.search(r"\bbc-?250\b", _read("/proc/cpuinfo"), re.I):
        return True


def _check_bt_addr(address: str) -> str:
    addr = (address or "").strip().upper()
    if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", addr):
        raise RpcError("Invalid Bluetooth address.")
    return addr


def _looks_like_controller(name: str, icon: str, info: str) -> bool:
    if "gaming" in icon or "joystick" in icon or "gamepad" in icon:
        return True
    low = (name or "").lower()
    if any(k in low for k in (
        "controller", "gamepad", "xbox", "dualsense", "dualshock", "wireless controller",
        "pro controller", "joy-con", "8bitdo", "stadia", "steam controller", "gulikit",
        "flydigi", "gamesir", "horipad", "nintendo", "switch", "ds4", "ds5",
    )):
        return True
    # HID / HOGP UUIDs combined with a gamepad-ish device class (0x002508 / 0x002504)
    if re.search(r"Class:\s*0x[0-9a-f]*05(04|08)\b", info, re.I):
        return True
    return False
    pci_root = Path("/sys/bus/pci/devices")
    if pci_root.is_dir():
        for dev in pci_root.iterdir():
            if (_read(str(dev / "vendor")).strip().lower() == "0x1002"
                    and _read(str(dev / "device")).strip().lower() == "0x13fe"):
                return True


def _check_bt_addr(address: str) -> str:
    addr = (address or "").strip().upper()
    if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", addr):
        raise RpcError("Invalid Bluetooth address.")
    return addr


def _looks_like_controller(name: str, icon: str, info: str) -> bool:
    if "gaming" in icon or "joystick" in icon or "gamepad" in icon:
        return True
    low = (name or "").lower()
    if any(k in low for k in (
        "controller", "gamepad", "xbox", "dualsense", "dualshock", "wireless controller",
        "pro controller", "joy-con", "8bitdo", "stadia", "steam controller", "gulikit",
        "flydigi", "gamesir", "horipad", "nintendo", "switch", "ds4", "ds5",
    )):
        return True
    # HID / HOGP UUIDs combined with a gamepad-ish device class (0x002508 / 0x002504)
    if re.search(r"Class:\s*0x[0-9a-f]*05(04|08)\b", info, re.I):
        return True
    return False
    return False


def _bc250_hibernate_enabled(state_file: Path = Path("/var/lib/mudos/bc250-hibernate.json")) -> bool:
    if not _is_bc250():
        return False
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return bool(isinstance(data, dict) and data.get("enabled"))
    except (OSError, ValueError):
        return False


def _can_suspend() -> bool:
    """True only when the hardware can reliably suspend and wake."""
    if _is_bc250():
        return False
    states = _read("/sys/power/state").split()
    if "mem" not in states:
        return False
    try:
        res = subprocess.run(["systemctl", "is-enabled", "suspend.target"],
                             capture_output=True, text=True, timeout=3)
        if "masked" in (res.stdout + res.stderr).lower():
            return False
    except (OSError, subprocess.SubprocessError):
        pass
    return True


def _check_bt_addr(address: str) -> str:
    addr = (address or "").strip().upper()
    if not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", addr):
        raise RpcError("Invalid Bluetooth address.")
    return addr


def _looks_like_controller(name: str, icon: str, info: str) -> bool:
    if "gaming" in icon or "joystick" in icon or "gamepad" in icon:
        return True
    low = (name or "").lower()
    if any(k in low for k in (
        "controller", "gamepad", "xbox", "dualsense", "dualshock", "wireless controller",
        "pro controller", "joy-con", "8bitdo", "stadia", "steam controller", "gulikit",
        "flydigi", "gamesir", "horipad", "nintendo", "switch", "ds4", "ds5",
    )):
        return True
    # HID / HOGP UUIDs combined with a gamepad-ish device class (0x002508 / 0x002504)
    if re.search(r"Class:\s*0x[0-9a-f]*05(04|08)\b", info, re.I):
        return True
    return False


def library_built(db) -> bool:
    """The first library build has run. Consoles set up before it existed
    (onboarding done, no flag) count as built."""
    return bool(db.setting("library_built", db.setting("onboarding_done", False)))


# ---- time zones ---------------------------------------------------------------
ZONEINFO = Path("/usr/share/zoneinfo")


def current_zone() -> str:
    """The zone /etc/localtime points at, or "" when it is missing."""
    try:
        target = os.readlink("/etc/localtime")
    except OSError:
        return ""
    return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else ""


def known_zone(zone: str) -> bool:
    """Any zone tzdata has, as mudos-helper takes it: a PC's own can be an
    old name the list leaves out."""
    from zoneinfo import available_timezones
    return zone in available_timezones()


def zone_list(tab: Path | None = None, *also: str) -> list[dict]:
    """The places people look for (zone.tab: each country's own, no old
    names), plus UTC and those in ``also``:
    {id, region, city, countries, offset ("UTC+01:00")}, by region then city."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    tab = tab or ZONEINFO / "zone.tab"
    zones: dict[str, list[str]] = {}
    try:
        for line in tab.read_text().splitlines():
            parts = line.split("\t")
            if line.startswith("#") or len(parts) < 3:
                continue
            zones[parts[2]] = parts[0].split(",")
    except OSError:
        pass
    for zone in ("UTC", *also):
        zones.setdefault(zone, [])
    now = dt.datetime.now(dt.timezone.utc)
    rows = []
    for n, (zone, countries) in enumerate(zones.items()):
        try:
            offset = now.astimezone(ZoneInfo(zone)).utcoffset() or dt.timedelta()
        except Exception:  # noqa: BLE001 (a zone this tzdata lacks)
            continue
        minutes = int(offset.total_seconds() // 60)
        sign = "+" if minutes >= 0 else "-"
        region, _, city = zone.partition("/")
        rows.append({"id": zone, "region": region if city else "Other",
                     "city": (city or zone).replace("_", " ").replace("/", ", "),
                     "countries": countries, "n": n,   # its place in the table (see zone_for_country)
                     "offset": f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"})
    rows.sort(key=lambda r: (r["region"], r["city"]))
    return rows


# Countries zone.tab starts with somewhere else.
BEST_KNOWN = {"AU": "Australia/Sydney", "BR": "America/Sao_Paulo", "CA": "America/Toronto", "RU": "Europe/Moscow",
              "UA": "Europe/Kyiv"}


def zone_for_country(zones: list[dict], country: str) -> str:
    """The zone a country is best known by: the first listing it first
    (US: America/New_York)."""
    country = country.upper()
    if (best := BEST_KNOWN.get(country)) and any(z["id"] == best for z in zones):
        return best
    listed = sorted((z for z in zones if country in z["countries"]),
                    key=lambda z: (z["countries"][0] != country, z.get("n", 0)))
    return listed[0]["id"] if listed else ""


async def _wifi_country() -> str:
    """The country of the Wi-Fi's regulatory domain (learned from the access
    point's beacons, nothing sent out), or "" ("00" is the world default)."""
    if not shutil.which("iw"):
        return ""
    try:
        out = await procutil.run(["iw", "reg", "get"], timeout=5)
    except procutil.CommandError:
        return ""
    for code in re.findall(r"^country ([A-Z]{2}):", out, re.M):
        if code != "00":
            return code
    return ""
