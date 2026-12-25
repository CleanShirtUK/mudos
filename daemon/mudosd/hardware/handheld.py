"""Handheld / Steam Deck hardware module: battery, brightness, TDP power limit, and refresh rate.

Targets Steam Deck LCD (Jupiter, 40–60 Hz) and OLED (Galileo, 40–90 Hz) as the
primary test platform, while working gracefully on any Linux handheld exposing
standard `/sys/class/power_supply`, `/sys/class/backlight`, and AMD `power1_cap`
hwmon / `ryzenadj` interfaces.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import procutil
from ..rpc import RpcError

if TYPE_CHECKING:
    from ..context import Context

log = logging.getLogger("mudosd.handheld")

POWER_SUPPLY_ROOT = Path("/sys/class/power_supply")
BACKLIGHT_ROOT = Path("/sys/class/backlight")
HWMON_ROOT = Path("/sys/class/hwmon")
DMI_ROOT = Path("/sys/class/dmi/id")

DECK_TDP_MIN_W = 3
DECK_TDP_MAX_W = 15


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_int(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def detect_handheld_model(dmi_root: Path = DMI_ROOT) -> dict[str, Any]:
    board = _read_text(dmi_root / "board_name")
    prod = _read_text(dmi_root / "product_name")
    combined = f"{board} {prod}".lower()
    if "galileo" in combined:
        return {
            "id": "steam-deck-oled",
            "name": "Steam Deck OLED",
            "minTdpW": 3,
            "maxTdpW": 15,
            "refreshRates": [40, 45, 60, 72, 90],
            "defaultRefresh": 90,
            "touchscreen": True,
        }
    if "jupiter" in combined:
        return {
            "id": "steam-deck-lcd",
            "name": "Steam Deck LCD",
            "minTdpW": 3,
            "maxTdpW": 15,
            "refreshRates": [40, 45, 50, 60],
            "defaultRefresh": 60,
            "touchscreen": True,
        }
    return {
        "id": "handheld-generic",
        "name": prod or "Handheld PC",
        "minTdpW": 3,
        "maxTdpW": 30,
        "refreshRates": [40, 45, 60],
        "defaultRefresh": 60,
        "touchscreen": True,
    }


def _on_mains(ps_root: Path, status: str) -> bool:
    """Whether the charger is connected. The battery's status alone does not say:
    the Deck stops near full and holds there ("Not charging"), and a weak charger
    leaves it discharging. Without a Mains or USB supply listed, the status is all
    there is."""
    if status.lower() == "charging":
        return True
    online = []
    for supply in sorted(ps_root.iterdir()):
        # scope Device: a controller's or a mouse's own supply, not the console's
        if _read_text(supply / "type").lower() in ("mains", "usb") and _read_text(supply / "scope").lower() != "device":
            online.append(_read_int(supply / "online"))
    known = [o for o in online if o is not None]
    if known:
        return any(o > 0 for o in known)
    return status.lower() in ("full", "not charging")


def read_battery(ps_root: Path = POWER_SUPPLY_ROOT) -> dict[str, Any]:
    """Read battery percentage, charging status, live wattage, and estimated remaining time."""
    empty = {
        "present": False,
        "percent": -1,
        "status": "Unknown",
        "charging": False,
        "plugged": False,
        "watts": 0.0,
        "minutesRemaining": -1,
    }
    if not ps_root.is_dir():
        return empty
    bat = next((p for p in sorted(ps_root.glob("BAT*")) if p.is_dir()), None)
    if bat is None:
        return empty
    cap = _read_int(bat / "capacity")
    status = _read_text(bat / "status") or "Unknown"
    power_uw = _read_int(bat / "power_now")
    if power_uw is None:
        cur = _read_int(bat / "current_now")
        volt = _read_int(bat / "voltage_now")
        if cur is not None and volt is not None:
            power_uw = abs(cur * volt) // 1_000_000
    watts = round(abs(power_uw) / 1_000_000.0, 1) if power_uw is not None else 0.0

    mins = -1
    energy_uwh = _read_int(bat / "energy_now")
    energy_full = _read_int(bat / "energy_full")
    if energy_uwh is None:
        charge_uah = _read_int(bat / "charge_now")
        charge_full = _read_int(bat / "charge_full")
        volt = _read_int(bat / "voltage_now")
        if charge_uah is not None and volt is not None:
            energy_uwh = (charge_uah * volt) // 1_000_000
        if charge_full is not None and volt is not None:
            energy_full = (charge_full * volt) // 1_000_000

    if power_uw and power_uw > 100_000 and energy_uwh is not None:
        if status.lower() == "discharging":
            mins = max(1, int(round((energy_uwh / power_uw) * 60)))
        elif status.lower() == "charging" and energy_full is not None and energy_full > energy_uwh:
            mins = max(1, int(round(((energy_full - energy_uwh) / power_uw) * 60)))

    return {
        "present": True,
        "percent": max(0, min(100, cap)) if cap is not None else -1,
        "status": status,
        "charging": status.lower() == "charging",
        "plugged": _on_mains(ps_root, status),
        "watts": watts,
        "minutesRemaining": mins,
    }


def read_brightness(bl_root: Path = BACKLIGHT_ROOT) -> dict[str, Any]:
    if not bl_root.is_dir():
        return {"available": False, "percent": 100, "device": ""}
    devs = sorted(p for p in bl_root.iterdir() if p.is_dir())
    if not devs:
        return {"available": False, "percent": 100, "device": ""}
    dev = devs[0]
    cur = _read_int(dev / "brightness")
    mx = _read_int(dev / "max_brightness")
    if cur is None or not mx:
        return {"available": False, "percent": 100, "device": dev.name}
    pct = max(1, min(100, round(cur * 100 / mx)))
    return {"available": True, "percent": pct, "device": dev.name}


def read_tdp_watts(hwmon_root: Path = HWMON_ROOT) -> int | None:
    """Read current AMD APU package power cap (`power1_cap` in µW) from sysfs hwmon."""
    if not hwmon_root.is_dir():
        return None
    for hw in sorted(hwmon_root.glob("hwmon*")):
        if _read_text(hw / "name").lower() == "amdgpu":
            cap_uw = _read_int(hw / "power1_cap")
            if cap_uw and cap_uw > 0:
                return max(1, round(cap_uw / 1_000_000))
    return None


class HandheldHardware:
    """RPC handler (`handheld.*`) for Steam Deck & handheld power, display, and battery controls."""

    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx

    async def _run_helper(self, action: str) -> None:
        try:
            await procutil.run_helper(action, timeout=20)
        except procutil.CommandError as err:
            raise RpcError(f"Handheld hardware action '{action}' failed: {err}") from err

    def _push(self) -> None:
        self.ctx.rpc.notify("handheld.changed", self.rpc_status())

    def rpc_status(self) -> dict[str, Any]:
        model = detect_handheld_model()
        bat = read_battery()
        bl = read_brightness()
        tdp_sys = read_tdp_watts()
        saved_tdp = self.ctx.db.setting("handheld.tdpW", None)
        tdp_w = int(tdp_sys if tdp_sys is not None else (saved_tdp or model["maxTdpW"]))
        saved_hz = int(self.ctx.db.setting("handheld.refreshHz", model["defaultRefresh"]) or model["defaultRefresh"])
        supported = self.ctx.profile == "handheld" or model["id"].startswith("steam-deck") or bat["present"]
        return {
            "supported": supported,
            "model": model,
            "battery": bat,
            "brightness": bl,
            "tdp": {
                "watts": tdp_w,
                "minW": model["minTdpW"],
                "maxW": model["maxTdpW"],
                "available": tdp_sys is not None or bool(shutil.which("ryzenadj")),
            },
            "display": {
                "refreshHz": saved_hz,
                "optionsHz": model["refreshRates"],
            },
        }

    async def rpc_set_brightness(self, percent: int) -> dict[str, Any]:
        pct = max(5, min(100, int(percent)))
        # Try direct sysfs write first (succeeds when udev grants video/seat backlight write), else mudos-helper
        wrote = False
        if BACKLIGHT_ROOT.is_dir():
            for dev in sorted(p for p in BACKLIGHT_ROOT.iterdir() if p.is_dir()):
                mx = _read_int(dev / "max_brightness")
                if mx:
                    val = max(1, round(mx * pct / 100))
                    try:
                        (dev / "brightness").write_text(f"{val}\n", encoding="utf-8")
                        wrote = True
                        break
                    except OSError:
                        pass
        if not wrote:
            await self._run_helper(f"handheld-brightness:{pct}")
        self._push()
        return self.rpc_status()

    async def rpc_set_tdp(self, watts: int) -> dict[str, Any]:
        model = detect_handheld_model()
        w = max(model["minTdpW"], min(model["maxTdpW"], int(watts)))
        await self._run_helper(f"handheld-tdp:{w}")
        self.ctx.db.set_setting("handheld.tdpW", w)
        self._push()
        return self.rpc_status()

    def rpc_set_refresh_rate(self, hz: int) -> dict[str, Any]:
        model = detect_handheld_model()
        val = int(hz)
        if val not in model["refreshRates"]:
            raise RpcError(f"Unsupported refresh rate {val} Hz (allowed: {model['refreshRates']}).")
        self.ctx.db.set_setting("handheld.refreshHz", val)
        self._push()
        return self.rpc_status()
