"""ASRock BC-250 hardware telemetry, automated CU unlock & OC stress tests, fan curve & VRAM config.

All privileged writes go through narrow, allow-listed `mudos-helper@bc250-*.service`
systemd units (never giving the `mudos` console user blanket root). Every risky
CU unlock or SMU overclock change arms a boot-trial guard first and automatically
rolls back to known-good values if a GPU hang, thermal trip, or hard crash occurs.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import procutil
from ..rpc import RpcError

if TYPE_CHECKING:
    from ..context import Context

log = logging.getLogger("mudosd.bc250")

CU_CONF = Path("/etc/bc250-cu-live-manager.conf")
SMU_CONF = Path("/etc/bc250-smu-oc.conf")
GPU_GOV_CONF = Path("/etc/cyan-skillfish-governor-smu/config.toml")
FAN_CONF = Path("/etc/bc250-fancurve.conf")
PROC_CMDLINE = Path("/proc/cmdline")
# Written by bc250-trial-check when a start found a test interrupted (a hang):
# what it put back.
ROLLBACK_FILE = Path("/var/lib/mudos/bc250-rollback.json")
HIBERNATE_STATE = Path("/var/lib/mudos/bc250-hibernate.json")
HIBERNATE_LOG_DIR = Path("/run")
HIBERNATE_FAILED = Path("/var/lib/mudos/bc250-hibernate-failed.json")
HIBERNATE_BIOS_BACKUP = Path("/var/lib/mudos/bc250-bios-before.bin")
HIBERNATE_USB_RULE = Path("/etc/udev/rules.d/90-mudos-bc250-usb-wake.rules")
BIOS_VERSION_FILE = Path("/sys/class/dmi/id/bios_version")
# The two spare CPU cores: mudos-coreunlock.efi turns them on before the
# bootloader; bc250-cores (root, through mudos-helper) installs it and changes
# its firmware variable, which anyone may read (layout in coreunlock.c).
CORES_TOOL = Path("/usr/lib/mudos/bc250-cores")
CORES_VAR = Path("/sys/firmware/efi/efivars/MudosCoreUnlock-d17920d8-2d4e-4722-8b62-dba098fc304d")
CORES_EFI = Path("/boot/EFI/mudos/coreunlock.efi")
CORES_MODES = {0: "off", 1: "trial", 2: "on"}
CORES_STATES = {0: "ok", 1: "pending", 2: "fellBack", 3: "refused", 4: "failed"}
CORES_TEST_SEC = 300
HWMON_ROOT = Path("/sys/class/hwmon")

FAN_PRESETS: dict[str, dict[str, Any]] = {
    "quiet": {
        "name": "Quiet",
        "summary": "Low noise for light/retro gaming (ramps smoothly above 70°C)",
        "curve": [(45, 65), (58, 85), (68, 120), (76, 165), (83, 225), (88, 255)],
    },
    "balanced": {
        "name": "Balanced",
        "summary": "Default adaptive curve balancing acoustics and thermals",
        "curve": [(45, 75), (55, 100), (65, 135), (75, 185), (82, 235), (88, 255)],
    },
    "performance": {
        "name": "Performance",
        "summary": "Aggressive cooling for sustained 3500 MHz / 40 CU overclock loads",
        "curve": [(40, 105), (50, 140), (60, 180), (70, 220), (78, 245), (85, 255)],
    },
}

# Graphics cores: a 5-bit mask per shader array, a bit per WGP (2 cores). Which
# WGPs the factory turned off differs from board to board, so stock is a word,
# not a mask; bc250-cu-apply reads this board's own from its registers and
# records it here. OLD_STOCK is what Mudos wrote for stock until RC2.
CU_STOCK = "stock"
CU_OLD_STOCK = "0x07,0x07,0x07,0x07"
CU_FACTORY_FILE = Path("/var/lib/mudos/bc250-factory-wgp.json")
WGPS_PER_ARRAY = 5

# The processor's stock speed is 3,500 MHz, and the overclock tool sets
# 3,500-4,500 (below that it refuses). Faster than 3,500 needs a voltage
# scale found for each board (upstream's bc250-detect; a wrong one can
# brick it), so the steps here stay at 3,500 and undervolt it: deeper
# is less heat and power, and the speed test finds where it stops being
# stable. cpuMhz 0 = stock: no overclock config at all.
STOCK_MHZ = 3500
OC_MAX_MHZ = 3800
# The GPU's throttle temperature (edge sensor), apart from the processor's
# maxTemp. 83 °C: community figures put this board's safe range under load at
# 70-85 °C and instability above 90 °C; the governor lowers the clock in steps,
# so the GPU peaks a few degrees over it (GTA VI at 85: 87-88 °C). It recovers
# 5 °C below. 80 held GTA VI's GPU at 1220 of 1850 MHz with the fans at full.
GPU_THROTTLE_C = 83
# Before each speed step the board cools (fans at Performance): a step that
# starts hot from the one before trips the 85 °C limit in seconds on heat
# that is not its own. Cooling differs from board to board, so there is no
# fixed target: the processor's temperature as the tuning began (the
# baseline) plus a margin, or, if the cooling cannot get it there, until it
# stops falling (under 1 °C over 30 s); at most 5 minutes either way.
SETTLE_MARGIN_C = 5.0
SETTLE_SAMPLE_SEC = 2.0
SETTLE_FLAT_SAMPLES = 15          # 30 s
SETTLE_FLAT_C = 1.0
SETTLE_MAX_SAMPLES = 150          # 5 min
BASELINE_KEEP_SEC = 1800          # a baseline this recent covers the guide's next part

OC_LADDER: list[dict[str, Any]] = [
    {"name": "Stock", "cpuMhz": 0, "scale": 0, "gpuMaxMhz": 1500, "maxTemp": 80},
    {"name": "Efficient", "cpuMhz": 3500, "scale": -16, "gpuMaxMhz": 1550, "maxTemp": 80},
    {"name": "Performance", "cpuMhz": 3500, "scale": -22, "gpuMaxMhz": 1600, "maxTemp": 80},
    # The GPU ceiling the console ran at before guided tuning (the user's
    # choice, 2026-12-15): tested, not just kept; the processor as Performance.
    {"name": "Maximum", "cpuMhz": 3500, "scale": -22, "gpuMaxMhz": 1850, "maxTemp": 80},
]

MEM_SPLITS_GB = [4, 8, 12, 14]
def _cpu_label(prof: dict[str, Any]) -> str:
    """A speed-test step's processor setting, in words."""
    if not prof.get("cpuMhz"):
        return f"stock {STOCK_MHZ} MHz CPU"
    return f"{prof['cpuMhz']} MHz CPU, undervolt {prof['scale']}"


def parse_wgp_masks(text: Any) -> list[int] | None:
    """Four masks of 0x01-0x1f, or None (no array may be left without a WGP)."""
    parts = [p.strip() for p in text.split(",")] if isinstance(text, str) else []
    if len(parts) != 4 or not all(re.fullmatch(r"0x[0-9a-fA-F]{1,2}", p) for p in parts):
        return None
    masks = [int(p, 16) for p in parts]
    return masks if all(0 < m <= 0x1F for m in masks) else None


def format_wgp_masks(masks: list[int]) -> str:
    return ",".join(f"0x{m:02x}" for m in masks)


def factory_wgp_masks() -> list[int] | None:
    """The WGPs this board's factory left on; None until they were read."""
    masks = (_read_json(CU_FACTORY_FILE) or {}).get("masks")
    try:
        return parse_wgp_masks(format_wgp_masks(masks)) if masks else None
    except (TypeError, ValueError):
        return None


def count_cus_from_wgp_mask(mask_str: str) -> int:
    """Each bit in the 4 shader-engine WGP masks enables 1 WGP (= 2 CUs)."""
    parts = [p.strip() for p in mask_str.split(",") if p.strip()]
    if len(parts) != 4:
        return 24
    try:
        wgps = sum(bin(int(p, 16) & 0x1F).count("1") for p in parts)
        return wgps * 2
    except ValueError:
        return 24


def read_sensors(hwmon_root: Path = HWMON_ROOT) -> dict[str, Any]:
    """Read BC-250 live thermal, VRM power, GPU, and nct6686 fan sensors from sysfs."""
    out: dict[str, Any] = {
        "cpuTempC": None,
        "gpuTempC": None,
        "gpuFreqMhz": None,
        "vrmTempC": None,
        "cpuPowerW": None,
        "gpuPowerW": None,
        "fanRpm": None,
        "fanPwmPct": None,
        "vramUsedMb": None,
        "gttUsedMb": None,
    }
    if not hwmon_root.is_dir():
        return out
    for hw in sorted(hwmon_root.glob("hwmon*")):
        try:
            name = (hw / "name").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if name == "k10temp":
            val = _read_int(hw / "temp1_input")
            if val is not None:
                out["cpuTempC"] = round(val / 1000.0, 1)
        elif name == "amdgpu":
            gt = _read_int(hw / "temp1_input")
            if gt is not None and gt > 0:
                out["gpuTempC"] = round(gt / 1000.0, 1)
            gf = _read_int(hw / "freq1_input")
            if gf is not None and gf > 0:
                out["gpuFreqMhz"] = round(gf / 1_000_000)
        elif name == "bc250_vrm":
            vrm_t = _read_int(hw / "temp1_input")
            if vrm_t is not None:
                out["vrmTempC"] = round(vrm_t / 1000.0, 1)
            cpu_p = _read_int(hw / "power1_input")
            gpu_p = _read_int(hw / "power2_input")
            if cpu_p is not None:
                out["cpuPowerW"] = round(cpu_p / 1_000_000.0, 2)
            if gpu_p is not None:
                out["gpuPowerW"] = round(gpu_p / 1_000_000.0, 2)
        elif name.startswith("nct668"):
            for f in (hw / "fan2_input", hw / "fan1_input"):
                rpm = _read_int(f)
                if rpm is not None and rpm > 0:
                    out["fanRpm"] = rpm
                    break
            pwm = _read_int(hw / "pwm2")
            if pwm is None:
                pwm = _read_int(hw / "pwm1")
            if pwm is not None:
                out["fanPwmPct"] = round(max(0, min(255, pwm)) * 100 / 255)
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]/device")):
        vram = _read_int(card / "mem_info_vram_used")
        gtt = _read_int(card / "mem_info_gtt_used")
        if vram is not None or gtt is not None:
            if vram is not None:
                out["vramUsedMb"] = round(vram / (1024 * 1024))
            if gtt is not None:
                out["gttUsedMb"] = round(gtt / (1024 * 1024))
            break
    return out


def _read_int(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def parse_kv_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def parse_smu_conf(path: Path = SMU_CONF) -> dict[str, Any]:
    """The processor setting: stock (no config, or one below 3,500 MHz that
    the overclock tool refuses: it never applied; ``stale`` marks it for
    removal) or the overclock in the config."""
    out = _read_smu_conf(path)
    if not out.get("stock") and out["freqMhz"] < STOCK_MHZ:
        return {"freqMhz": STOCK_MHZ, "scale": 0, "maxTemp": out["maxTemp"], "stock": True, "stale": True}
    return out


def _read_smu_conf(path: Path) -> dict[str, Any]:
    """Read BC-250 SMU overclock config (INI ``[overclock]`` or legacy KV)."""
    out = {"freqMhz": STOCK_MHZ, "scale": 0, "maxTemp": 80, "stock": True}
    if not path.is_file():
        return out
    out = {**out, "stock": False}
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    if "[overclock]" in txt:
        import configparser
        cp = configparser.ConfigParser()
        try:
            cp.read_string(txt)
            if cp.has_section("overclock"):
                out["freqMhz"] = cp.getint("overclock", "frequency", fallback=out["freqMhz"])
                out["scale"] = cp.getint("overclock", "scale", fallback=out["scale"])
                out["maxTemp"] = cp.getint("overclock", "max_temperature", fallback=out["maxTemp"])
                return out
        except (configparser.Error, ValueError):
            pass
    kv = parse_kv_file(path)
    if kv.get("FREQ_MHZ"):
        out["freqMhz"] = int(kv["FREQ_MHZ"])
    if kv.get("SCALE"):
        out["scale"] = int(kv["SCALE"])
    if kv.get("MAX_TEMP"):
        out["maxTemp"] = int(kv["MAX_TEMP"])
    return out


def hibernate_status(
    state_file: Path = HIBERNATE_STATE,
    failed_file: Path = HIBERNATE_FAILED,
    bios_backup: Path = HIBERNATE_BIOS_BACKUP,
    usb_rule: Path = HIBERNATE_USB_RULE,
    bios_version_file: Path = BIOS_VERSION_FILE,
) -> dict[str, Any]:
    state = _read_json(state_file) or {}
    failed = _read_json(failed_file)
    try:
        bios_ver = bios_version_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        bios_ver = ""
    return {
        "enabled": bool(state.get("enabled")) if isinstance(state, dict) else False,
        "biosVersion": bios_ver,
        "biosCompatible": bios_ver.startswith("P3."),
        "biosBackedUp": bios_backup.is_file(),
        "usbWake": usb_rule.is_file(),
        "failedLast": failed if isinstance(failed, dict) else None,
    }


def parse_gpu_governor(path: Path = GPU_GOV_CONF) -> dict[str, Any]:
    out = {"minMhz": 500, "maxMhz": 1600, "throttleC": GPU_THROTTLE_C}
    if not path.is_file():
        return out
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    try:
        import tomllib
        data = tomllib.loads(txt)
        fr = data.get("frequency-range") or {}
        if "min" in fr:
            out["minMhz"] = int(fr["min"])
        if "max" in fr:
            out["maxMhz"] = int(fr["max"])
        tp = data.get("temperature") or {}
        if "throttling" in tp:
            out["throttleC"] = int(tp["throttling"])
        if fr or tp:
            return out
    except Exception:  # noqa: BLE001
        pass
    if m := re.search(r"min_frequency\s*=\s*(\d+)", txt):
        out["minMhz"] = int(m.group(1))
    if m := re.search(r"max_frequency\s*=\s*(\d+)", txt):
        out["maxMhz"] = int(m.group(1))
    if m := re.search(r"throttle_temp\s*=\s*(\d+)", txt):
        out["throttleC"] = int(m.group(1))
    return out


def parse_ttm_gtt_gb(cmdline_path: Path = PROC_CMDLINE) -> int:
    """Compute configured GTT/VRAM pool in GiB from `ttm.pages_limit` (4 KiB pages)."""
    try:
        txt = cmdline_path.read_text(encoding="utf-8", errors="replace")
        if m := re.search(r"\bttm\.pages_limit=(\d+)", txt):
            pages = int(m.group(1))
            return max(1, round(pages * 4096 / (1024**3)))
    except OSError:
        pass
    return 14


def is_bc250_hardware() -> bool:
    for p in (Path("/sys/class/dmi/id/board_name"), Path("/sys/class/dmi/id/product_name")):
        try:
            if "BC-250" in p.read_text(encoding="utf-8", errors="replace").upper():
                return True
        except OSError:
            pass
    return CU_CONF.is_file() or SMU_CONF.is_file()


class Bc250Hardware:
    """RPC handler (`bc250.*`) for ASRock BC-250 telemetry, tuning, and automated stress testing."""

    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self._test_task: asyncio.Task | None = None
        self._test_state: dict[str, Any] = {
            "running": False,
            "kind": "",
            "stage": "",
            "progress": 0.0,
            "passed": None,
            "summary": "",
        }
        self._reboot_required = False
        self._factory_asked = False
        self._factory_error = ""
        self._baseline: tuple[float, float] | None = None    # (°C, monotonic time taken)
        # Guided tuning interrupted by its own restart (the spare cores turn
        # on at a start) carries on as the console comes back.
        try:
            asyncio.get_running_loop().call_later(3, self._resume_guide)
        except RuntimeError:
            pass
        self._stale_cleared = False
        self._state_dir = ctx.paths.home / ".local/state/mudos"
        self._trial_file = self._state_dir / "bc250-trial.json"

    @staticmethod
    def tools() -> dict[str, bool]:
        """Which tuning tools this console has (setup-bc250.sh and the
        [mudos-bc250] repository bring them; an older install may lack them,
        and their config files alone change nothing)."""
        return {
            "cuUnlock": Path("/usr/lib/mudos/bc250-cu-apply").is_file() and bool(shutil.which("umr")),
            "cpuOc": Path("/usr/lib/bc250-smu-oc/bc250_apply.py").is_file(),
            "gpuGovernor": bool(shutil.which("cyan-skillfish-governor-smu")),
            "gpuStress": _gpu_stress_argv() is not None,
            "cpuStress": bool(shutil.which("stress-ng")),
            "coreUnlock": CORES_TOOL.is_file(),
        }

    def _helper_available(self) -> bool:
        return bool(shutil.which("systemctl"))

    async def _run_helper(self, action: str) -> None:
        timeout = 180 if action == "bc250-hibernate:enable" else 45
        started = time.time_ns()
        try:
            await procutil.run_helper(action, timeout=timeout)
        except procutil.CommandError as err:
            if action.startswith("bc250-hibernate:"):
                command = action.partition(":")[2]
                report = HIBERNATE_LOG_DIR / f"mudos-bc250-hibernate-{command}.log"
                detail = err.output.strip() or str(err)
                try:
                    if report.stat().st_mtime_ns >= started:
                        detail = report.read_text(errors="replace").strip() or detail
                except OSError:
                    pass
                log.error("%s failed (exit %d)\n%s", action, err.code, detail)
                if err.code == -1:
                    detail = f"Timed out after {timeout} seconds. {detail}"
                raise RpcError(f"BC-250 hibernate ({command}) failed. {detail}") from err
            raise RpcError(f"BC-250 hardware action '{action}' failed: {err}") from err

    async def _clear_stale_smu(self) -> None:
        try:
            await self._run_helper("bc250-smu-stock")
            log.info("removed a processor speed below %d MHz (it never applied): stock", STOCK_MHZ)
        except RpcError as err:
            log.warning("could not remove the stale processor speed: %s", err)

    def current_fan_preset(self) -> str:
        return (parse_kv_file(FAN_CONF).get("PRESET") or "balanced").lower()

    def _arm_trial(self, kind: str, rollback: dict[str, Any], **more: Any) -> None:
        self._state_dir.mkdir(parents=True, exist_ok=True)
        with open(self._trial_file, "w", encoding="utf-8") as fh:
            json.dump({"kind": kind, "rollback": rollback, "startedAt": time.time(), **more}, fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())      # the hang it is for would lose it from memory

    def _clear_trial(self) -> None:
        self._trial_file.unlink(missing_ok=True)

    def _push(self) -> None:
        self.ctx.rpc.notify("bc250.changed", self.rpc_status())

    def _set_test(self, **fields: Any) -> None:
        self._test_state.update(fields)
        self.ctx.rpc.notify("bc250.testProgress", dict(self._test_state))

    # ---- RPCs --------------------------------------------------------------
    def rpc_status(self) -> dict[str, Any]:
        smu = parse_smu_conf(SMU_CONF)
        if smu.get("stale") and not self._stale_cleared:
            # A below-stock speed from before (it never applied and failed
            # at every start): stock means no config, so it goes.
            self._stale_cleared = True
            try:
                asyncio.get_running_loop().create_task(self._clear_stale_smu())
            except RuntimeError:
                pass
        fan_kv = parse_kv_file(FAN_CONF)
        gpu = parse_gpu_governor()
        sensors = read_sensors()
        known_good = self.ctx.db.setting("bc250.knownGood", {}) or {}
        tools = self.tools()
        return {
            "supported": self.ctx.profile == "bc250" or is_bc250_hardware(),
            "sensors": sensors,
            "tools": tools,
            "guideDone": bool(self.ctx.db.setting("bc250.guideDone", False)),
            "rollback": _read_json(ROLLBACK_FILE),
            "cores": cores_status(),
            "cu": self._cu_status(tools["cuUnlock"]),
            "cpu": smu,
            "gpu": gpu,
            "fan": {
                "preset": (fan_kv.get("PRESET") or "balanced").lower(),
                "curve": fan_kv.get("CURVE") or "",
                "presets": [
                    {"id": k, "name": v["name"], "summary": v["summary"]}
                    for k, v in FAN_PRESETS.items()
                ],
            },
            "memory": {
                "gttGb": parse_ttm_gtt_gb(),
                "optionsGb": list(MEM_SPLITS_GB),
                "rebootRequired": self._reboot_required,
            },
            "hibernate": hibernate_status(),
            "trialActive": self._trial_file.is_file(),
            "knownGood": known_good,
            "test": dict(self._test_state),
        }

    async def rpc_set_fan_preset(self, preset: str) -> dict[str, Any]:
        p = preset.strip().lower()
        if p not in FAN_PRESETS:
            raise RpcError(f"Unknown fan preset: {preset}")
        await self._run_helper(f"bc250-fan-apply:{p}")
        self._push()
        return self.rpc_status()

    async def rpc_set_cpu_oc(self, freq_mhz: int, scale: int = -16, max_temp: int = 80) -> dict[str, Any]:
        freq = int(freq_mhz)
        sc = int(scale)
        mt = int(max_temp)
        if freq == 0:        # stock: no overclock config
            await self._run_helper("bc250-smu-stock")
            self._push()
            return self.rpc_status()
        if not (STOCK_MHZ <= freq <= OC_MAX_MHZ) or not (-35 <= sc <= 0) or not (65 <= mt <= 90):
            raise RpcError(f"Processor settings out of the safe range ({STOCK_MHZ}–{OC_MAX_MHZ} MHz, "
                           "scale -35..0, max temperature 65–90°C).")
        await self._run_helper(f"bc250-smu-apply:{freq}:{sc}:{mt}")
        self._push()
        return self.rpc_status()

    async def rpc_set_gpu_ceiling(self, max_mhz: int, min_mhz: int = 500, throttle_c: int = GPU_THROTTLE_C) -> dict[str, Any]:
        lo, hi, tc = int(min_mhz), int(max_mhz), int(throttle_c)
        if not (300 <= lo <= 1200) or not (1000 <= hi <= 2200) or lo >= hi or not (70 <= tc <= 90):
            raise RpcError("GPU governor parameters out of safe range.")
        await self._run_helper(f"bc250-gpu-apply:{lo}:{hi}:{tc}")
        self._push()
        return self.rpc_status()

    async def rpc_set_memory_split(self, gtt_gb: int) -> dict[str, Any]:
        gb = int(gtt_gb)
        if gb not in MEM_SPLITS_GB:
            raise RpcError(f"Unsupported GTT/VRAM split: {gb} GiB (choose from {MEM_SPLITS_GB}).")
        await self._run_helper(f"bc250-mem-apply:{gb}")
        self._reboot_required = True
        self._push()
        return self.rpc_status()

    async def rpc_safe_defaults(self) -> dict[str, Any]:
        if self._test_task and not self._test_task.done():
            self._test_task.cancel()
        await self._run_helper("bc250-safe-defaults")
        self._clear_trial()
        self._push()
        return self.rpc_status()

    async def rpc_set_hibernate(self, enabled: bool) -> dict[str, Any]:
        await self._run_helper("bc250-hibernate:enable" if enabled else "bc250-hibernate:disable")
        self._push()
        return self.rpc_status()

    async def rpc_set_hibernate_usb_wake(self, enabled: bool) -> dict[str, Any]:
        await self._run_helper("bc250-hibernate:usb-wake-on" if enabled else "bc250-hibernate:usb-wake-off")
        self._push()
        return self.rpc_status()

    async def rpc_restore_hibernate_bios(self) -> dict[str, Any]:
        await self._run_helper("bc250-hibernate:restore-bios")
        self._push()
        return self.rpc_status()

    # ---- The two spare CPU cores ---------------------------------------------
    async def rpc_cores_trial(self) -> dict[str, Any]:
        """Install the unlock and turn it on: the next start has 8 cores
        (the shell asks to restart)."""
        if not self.tools()["coreUnlock"]:
            raise RpcError("Turning on the spare cores needs an update of the console.")
        await self._run_helper("bc250-cores:trial")
        self._push()
        return self.rpc_status()

    async def rpc_cores_retry(self) -> dict[str, Any]:
        await self._run_helper("bc250-cores:retry")
        self._push()
        return self.rpc_status()

    async def rpc_cores_stock(self, everything: bool = False) -> dict[str, Any]:
        """Six cores from the next full power-off; with everything, stock
        graphics cores and speeds too (the recovery screen's reset)."""
        if self.tools()["coreUnlock"]:
            await self._run_helper("bc250-cores:stock")
        if everything:
            return await self.rpc_safe_defaults()
        self._push()
        return self.rpc_status()

    async def rpc_cores_test(self, duration_sec: int = CORES_TEST_SEC) -> dict[str, Any]:
        if self._test_task and not self._test_task.done():
            raise RpcError("A BC-250 tuning or stress test is already running.")
        cores = cores_status()
        if cores["mode"] == "off" or cores["cpus"] < 16:
            raise RpcError("The spare cores are not on: turn them on and restart first.")
        if not self.tools()["cpuStress"]:
            raise RpcError("Testing the processor needs stress-ng, which is missing: update the console.")
        self._note_baseline()
        self._test_state.pop("guide", None)       # a test on its own: no guide result on screen
        self._test_task = asyncio.create_task(self._run_cores_test(max(30, min(3600, int(duration_sec)))))
        return self.rpc_status()

    async def _run_cores_test(self, duration_sec: int) -> None:
        self._set_test(running=True, kind="cores", stage="Preparing the processor test…",
                       progress=0.02, passed=None, summary="")
        fans = self.current_fan_preset()
        try:
            if fans != "performance":
                try:
                    await self._run_helper("bc250-fan-apply:performance")
                except RpcError as err:
                    log.warning("could not turn the fans up for the core test: %s", err)
            await self._settle({"name": "the test"}, 0.0)
            # At stock the processor has no temperature cap of its own below
            # its firmware's, and 16 threads pass 85 °C in seconds (UAT: 91 °C
            # in 4 s). The test runs with the cap the speed settings have
            # (stock speed, no undervolt, held at 80 °C), and stock after.
            cpu = self.rpc_status().get("cpu") or {}
            capped = bool(self.tools()["cpuOc"] and cpu.get("stock"))
            if capped:
                await self._run_helper("bc250-smu-apply:3500:0:80")
            self._set_test(stage=f"Testing all 16 threads for {duration_sec // 60} minutes…", progress=0.1)
            try:
                ok, reason = await self._stress_all_cores(duration_sec)
            finally:
                if capped:
                    await self._run_helper("bc250-smu-stock")
            if ok:
                await self._run_helper("bc250-cores:keep")
                self._set_test(running=False, stage="Passed: 8 cores", progress=1.0, passed=True,
                               summary="All 8 cores passed. They turn on at every start from now on.")
            else:
                await self._run_helper("bc250-cores:stock")
                self._set_test(running=False, stage="The spare cores failed", progress=1.0, passed=False,
                               summary=f"{reason}. They stay off from the next start: turn the console "
                                       "fully off and on again to go back to 6 cores now.")
            self._push()
        except asyncio.CancelledError:
            self._set_test(running=False, stage="Cancelled", passed=False,
                           summary="The core test was stopped. The spare cores stay on trial.")
            raise
        except Exception as err:  # noqa: BLE001
            log.exception("bc250 core test failed")
            self._set_test(running=False, stage="Failed", progress=1.0, passed=False, summary=str(err))
            self._push()
        finally:
            if fans != "performance":
                try:
                    await self._run_helper(f"bc250-fan-apply:{fans}")
                except RpcError as err:
                    log.warning("could not put the fans back to %s: %s", fans, err)

    async def _stress_all_cores(self, duration_sec: int) -> tuple[bool, str]:
        """stress-ng on every thread with its results checked (--verify: a
        wrong answer fails it), the processor under 85 °C and no machine-check
        errors in the kernel log."""
        before = await self._machine_checks()
        argv = [shutil.which("stress-ng") or "stress-ng", "--cpu", "0", "--cpu-method", "all", "--verify",
                "--timeout", f"{duration_sec}s", "--quiet"]
        proc = await _spawn_group(argv, duration_sec)
        heat = ThermalWatch(85.0)
        try:
            start = time.monotonic()
            while proc.returncode is None and time.monotonic() - start < duration_sec + 30:
                if why := heat.check(read_sensors().get("cpuTempC")):
                    return False, why[0].upper() + why[1:]
                if await self._machine_checks() > before:
                    return False, "The processor reported a hardware error"
                self._set_test(progress=0.1 + 0.85 * min(1.0, (time.monotonic() - start) / duration_sec))
                try:
                    await asyncio.wait_for(proc.wait(), 2.0)
                except asyncio.TimeoutError:
                    pass
            if proc.returncode is None:
                return False, "The test did not finish"
            if proc.returncode != 0:
                return False, "A core gave wrong results"
            if await self._machine_checks() > before:
                return False, "The processor reported a hardware error"
            return True, ""
        finally:
            await _stop_group(proc)

    async def _machine_checks(self) -> int:
        if not shutil.which("journalctl"):
            return 0
        try:
            out = await procutil.run(["journalctl", "-k", "-b", "0", "--no-pager", "-o", "cat"], timeout=10)
        except procutil.CommandError:
            return 0
        # Errors only: "MCE: In-kernel MCE decoding enabled." starts every boot.
        return sum(1 for line in out.splitlines()
                   if re.search(r"hardware error|machine check events? logged|\bmce:.*\b(cpu|bank)\b", line, re.I))

    def rpc_cancel_test(self) -> dict[str, Any]:
        if self._test_task and not self._test_task.done():
            self._test_task.cancel()
        self._set_test(running=False, stage="Cancelled", passed=False, summary="Stress test cancelled by user.")
        return self.rpc_status()

    # ---- Graphics cores (WGPs of 2) and their stress test ---------------------
    CU_BAD_KEY = "bc250.badWgps"

    def _cu_setting(self) -> str:
        """The masks in the config, or CU_STOCK."""
        masks = parse_wgp_masks(parse_kv_file(CU_CONF).get("BC250_WGP_MASKS", CU_STOCK))
        text = format_wgp_masks(masks) if masks else CU_STOCK
        return CU_STOCK if text == CU_OLD_STOCK else text

    def _cu_status(self, available: bool) -> dict[str, Any]:
        factory = factory_wgp_masks()
        # Without the unlock tool the masks in the file are not applied.
        setting = self._cu_setting() if available else CU_STOCK
        masks = factory if setting == CU_STOCK else parse_wgp_masks(setting)
        return {
            "mask": format_wgp_masks(masks) if masks else "",       # "": not read yet
            "stock": setting == CU_STOCK or masks == factory,
            "factory": format_wgp_masks(factory) if factory else "",
            "failed": format_wgp_masks(self._bad_wgps()),           # did not pass a test here
            "activeCus": count_cus_from_wgp_mask(format_wgp_masks(masks)) if masks else 24,
            "maxCus": 40,
            "available": available,
        }

    def _bad_wgps(self) -> list[int]:
        """The WGPs that failed a test on this board, a mask per array. With
        those a test hung on, which the start after it reports."""
        known = self.ctx.db.setting(self.CU_BAD_KEY, {}) or {}
        masks = [int(m) & 0x1F for m in known.get("masks") or [0] * 4]
        hung = _read_json(ROLLBACK_FILE) or {}
        if hung.get("trying") and hung.get("rolledBackAt") != known.get("rollback"):
            tried = parse_wgp_masks(hung["trying"])
            kept = (hung.get("restored") or {}).get("mask")
            was = factory_wgp_masks() if kept == CU_STOCK else parse_wgp_masks(kept)
            if tried and was:
                new = [t & ~w for t, w in zip(tried, was, strict=True)]
                # Only one says which it was; a choice of several does not.
                if sum(m.bit_count() for m in new) == 1:
                    masks = [m | n for m, n in zip(masks, new, strict=True)]
                self.ctx.db.set_setting(self.CU_BAD_KEY, {"masks": masks, "rollback": hung.get("rolledBackAt")})
        return masks

    def _set_bad_wgps(self, masks: list[int]) -> None:
        known = self.ctx.db.setting(self.CU_BAD_KEY, {}) or {}
        self.ctx.db.set_setting(self.CU_BAD_KEY, {**known, "masks": masks})

    async def _read_factory(self) -> list[int] | None:
        """This board's own stock masks, or None. Asked anew each time: the
        tool reads the registers (changing none) while they still say it, so a
        drive moved to another board does not bring the old one's along."""
        try:
            await self._run_helper("bc250-cu-factory")
        except RpcError as err:
            log.warning("the graphics cores the factory left on could not be read: %s", err)
            self._factory_error = str(err).split(" failed: ", 1)[-1]
            return None
        self._factory_error = ""
        return factory_wgp_masks()

    async def rpc_cu_factory(self) -> dict[str, Any]:
        """For the page that shows every core: status, once this board's own
        stock masks have been read."""
        if self.tools()["cuUnlock"] and not self._factory_asked and not (self._test_task and not self._test_task.done()):
            self._factory_asked = await self._read_factory() is not None
        status = self.rpc_status()
        if self._factory_error and not status["cu"].get("factory"):
            status["cu"]["factoryError"] = self._factory_error       # the page says what went wrong
        return status

    async def rpc_cu_unlock_test(self, duration_sec: int = 15, target_mask: str = "") -> dict[str, Any]:
        if self._test_task and not self._test_task.done():
            raise RpcError("A BC-250 tuning or stress test is already running.")
        dur = max(5, min(300, int(duration_sec)))
        tools = self.tools()
        if not tools["cuUnlock"]:
            raise RpcError("Unlocking graphics cores needs the BC-250 unlock tool, which this console does not have yet.")
        if not tools["gpuStress"]:
            raise RpcError("Testing graphics cores needs memtest_vulkan, which is missing: update the console.")
        target = target_mask.strip()
        if target and target != CU_STOCK:
            masks = parse_wgp_masks(target)
            if masks is None:
                raise RpcError("Every group needs at least one pair of graphics cores (masks from 0x01 to 0x1f).")
            target = format_wgp_masks(masks)
            factory = factory_wgp_masks()
            if masks == factory:
                target = CU_STOCK
            elif target == CU_OLD_STOCK:
                # In the config this one means stock (see CU_OLD_STOCK).
                raise RpcError("This exact choice can't be used on this console. Turn one more pair on or off.")
        self._note_baseline()
        self._test_state.pop("guide", None)       # a test on its own: no guide result on screen
        self._test_task = asyncio.create_task(self._run_cu_unlock_wizard(dur, target))
        return self.rpc_status()

    async def _run_cu_unlock_wizard(self, duration_sec: int, target: str) -> None:
        """With a target, that choice alone: kept if it passes. Without: the
        board as it is, untouched, and then each spare WGP by itself on top of
        what passed, so that a faulty one is left out and the rest still used."""
        best = self._cu_setting()                 # what to go back to
        applied = best                            # what the registers were last told
        self._set_test(
            running=True, kind="cu-unlock", stage="Preparing the graphics core test…",
            progress=0.05, passed=None, summary="",
        )

        async def apply(setting: str) -> None:
            nonlocal applied
            applied = "?"                         # until it worked
            await self._run_helper(f"bc250-cu-apply:{setting}")
            applied = setting

        def finish(passed: bool, stage: str, summary: str) -> None:
            self._clear_trial()
            self._set_test(running=False, stage=stage, progress=1.0, passed=passed, summary=summary)
            self._push()

        try:
            # Cool first: started hot (after another test), the 88 °C limit
            # trips on heat that is not this test's.
            await self._settle({"name": "the graphics test"}, 0.0)
            if target:
                cus = self._cus(target)
                self._set_test(stage=f"Testing {cus} graphics cores…", progress=0.1, summary="")
                self._arm_trial("cu-unlock", {"mask": best}, trying=target)
                await apply(target)
                ok, reason = await self._stress_gpu_and_check(duration_sec, max_temp_c=88.0)
                if not ok:
                    await apply(best)
                    finish(False, "The test did not pass",
                           f"{cus} graphics cores did not pass ({reason}). Back to {self._cus(best)}.")
                    return
                best = target
                self._keep_cus(best)
                finish(True, f"Passed: {cus} graphics cores", f"{cus} graphics cores passed the test and are in use.")
                return

            # The board itself first, exactly as it runs now: nothing is
            # written, so a failure here is the board's and not the unlock's.
            self._set_test(stage=f"Checking the {self._cus(best)} graphics cores in use now…", progress=0.06)
            self._arm_trial("cu-unlock", {"mask": CU_STOCK})
            ok, reason = await self._stress_gpu_and_check(duration_sec, max_temp_c=88.0)
            if not ok:
                after = "The graphics cores are unchanged."
                if best != CU_STOCK and not _too_hot(reason):
                    await apply(CU_STOCK)
                    best = CU_STOCK
                    after = "The spare ones are off again."
                finish(False, "Stability check failed",
                       f"The graphics cores in use did not pass ({reason}), so no more were tried. {after}")
                return
            factory = await self._read_factory()
            self._keep_cus(best)
            if factory is None:
                finish(False, "The spare cores could not be found",
                       f"The {self._cus(best)} graphics cores in use passed. Which others this board has could not be "
                       "read: turn the console fully off and on, then try again.")
                return

            masks = list(factory if best == CU_STOCK else parse_wgp_masks(best) or factory)
            bad = self._bad_wgps()
            spares = [(a, 1 << w) for w in range(WGPS_PER_ARRAY) for a in range(4)
                      if not (masks[a] | bad[a]) & (1 << w)]
            for idx, (array, bit) in enumerate(spares):
                tried = list(masks)
                tried[array] |= bit
                mask = format_wgp_masks(tried)
                cus = count_cus_from_wgp_mask(mask)
                self._set_test(stage=f"Testing {cus} graphics cores ({idx + 1} of {len(spares)})…",
                               progress=(idx + 1) / (len(spares) + 1),
                               summary=f"{self._cus(best)} graphics cores have passed so far")
                self._arm_trial("cu-unlock", {"mask": best}, trying=mask)
                await apply(mask)
                ok, reason = await self._stress_gpu_and_check(duration_sec, max_temp_c=88.0)
                if ok:
                    masks, best = tried, mask
                    self._keep_cus(best)
                    continue
                log.warning("bc250: WGP %d of shader array %d failed (%s); back to %s",
                            bit.bit_length() - 1, array, reason, best)
                await apply(best)
                if _too_hot(reason):               # the cooling's limit, no fault of this one
                    finish(True, f"Passed: {self._cus(best)} graphics cores",
                           f"Stopped at {cus} graphics cores ({reason}). {self._cus(best)} passed and are in use.")
                    return
                bad[array] |= bit
                self._set_bad_wgps(bad)
            total = self._cus(best)
            faulty = 2 * sum((b & ~m).bit_count() for b, m in zip(bad, masks, strict=True))
            finish(True, f"Passed: {total} graphics cores",
                   f"{total} of 40 graphics cores passed the test and are in use."
                   + (f" {faulty} are faulty and stay off." if faulty else ""))
        except asyncio.CancelledError:
            await self._cus_back(best, applied)
            raise
        except Exception as err:  # noqa: BLE001
            log.exception("bc250 CU unlock wizard failed")
            await self._cus_back(best, applied)
            self._set_test(running=False, stage="Failed", progress=1.0, passed=False, summary=str(err))
            self._push()

    async def _cus_back(self, best: str, applied: str) -> None:
        """A test that ended early: what last passed, if anything else is on.
        If that fails the trial stays armed, and the next start does it."""
        if applied != best:
            try:
                await self._run_helper(f"bc250-cu-apply:{best}")
            except RpcError as err:
                log.warning("could not put the graphics cores back to %s: %s", best, err)
                return
        self._clear_trial()

    def _cus(self, setting: str) -> int:
        masks = factory_wgp_masks() if setting == CU_STOCK else parse_wgp_masks(setting)
        return count_cus_from_wgp_mask(format_wgp_masks(masks)) if masks else 24

    def _keep_cus(self, setting: str) -> None:
        """This setting passed: on record as good, and none of it as faulty."""
        known = dict(self.ctx.db.setting("bc250.knownGood", {}) or {})
        known.update(cuMask=setting, activeCus=self._cus(setting))
        self.ctx.db.set_setting("bc250.knownGood", known)
        bad = self._bad_wgps()
        masks = parse_wgp_masks(setting) or factory_wgp_masks()
        if masks and any(b & m for b, m in zip(bad, masks, strict=True)):
            self._set_bad_wgps([b & ~m for b, m in zip(bad, masks, strict=True)])

    # ---- Automated CPU/GPU Overclock & Stress Test -------------------------
    async def rpc_auto_oc_test(self, duration_sec: int = 20) -> dict[str, Any]:
        if self._test_task and not self._test_task.done():
            raise RpcError("A BC-250 tuning or stress test is already running.")
        dur = max(5, min(300, int(duration_sec)))
        tools = self.tools()
        if not (tools["cpuOc"] or tools["gpuGovernor"]):
            raise RpcError("Overclocking needs the BC-250 speed tools, which this console does not have yet.")
        if not (tools["gpuStress"] or tools["cpuStress"]):
            raise RpcError("Testing speeds needs stress-ng and memtest_vulkan, which are missing: update the console.")
        self._note_baseline()
        self._test_state.pop("guide", None)       # a test on its own: no guide result on screen
        self._test_task = asyncio.create_task(self._run_auto_oc_wizard(dur))
        return self.rpc_status()

    async def _run_auto_oc_wizard(self, duration_sec: int) -> None:
        cur = self.rpc_status()
        best = {
            "name": "Previous",
            "cpuMhz": 0 if cur["cpu"].get("stock") else cur["cpu"]["freqMhz"],
            "scale": cur["cpu"]["scale"],
            "gpuMaxMhz": cur["gpu"]["maxMhz"],
            "maxTemp": cur["cpu"]["maxTemp"],
        }
        self._set_test(
            running=True, kind="auto-oc", stage="Starting automated CPU/GPU OC validation…",
            progress=0.05, passed=None, summary="",
        )
        # Stock is what a failed step falls back to, not a candidate: the
        # steps are the faster settings only.
        ladder = [p for p in OC_LADDER if p["cpuMhz"]]
        fans = self.current_fan_preset()
        try:
            if fans != "performance":
                try:
                    await self._run_helper("bc250-fan-apply:performance")
                except RpcError as err:
                    log.warning("could not turn the fans up for the speed test: %s", err)
            for idx, prof in enumerate(ladder):
                base = idx / max(1, len(ladder))
                await self._settle(prof, base)
                self._set_test(
                    stage=f"Testing {prof['name']} ({_cpu_label(prof)} / {prof['gpuMaxMhz']} MHz GPU)…",
                    progress=base + 0.08,
                )
                self._arm_trial("auto-oc", best)
                await self._apply_oc(prof)
                ok, reason = await self._stress_cpu_gpu_and_check(duration_sec, max_temp_c=85.0)
                if not ok:
                    await self._apply_oc(best)
                    self._clear_trial()
                    kept = f"{_cpu_label(best)} / {best['gpuMaxMhz']} MHz GPU"
                    self._set_test(
                        running=False, progress=1.0, passed=idx > 0,
                        stage=(f"Speed test stopped at {prof['name']}" if idx == 0
                               else f"Passed: {best['name']} verified"),
                        summary=(f"{prof['name']} failed: {reason}. "
                                 + ("Your speeds are unchanged" if idx == 0 else f"Kept {best['name']}")
                                 + f" ({kept})."),
                    )
                    self._push()
                    return
                best = prof
                known = dict(self.ctx.db.setting("bc250.knownGood", {}) or {})
                known["oc"] = best
                self.ctx.db.set_setting("bc250.knownGood", known)
            self._clear_trial()
            self._set_test(
                running=False, stage=f"Passed: {best['name']} verified",
                progress=1.0, passed=True,
                summary=f"Verified stable at {_cpu_label(best)} and {best['gpuMaxMhz']} MHz GPU.",
            )
            self._push()
        except asyncio.CancelledError:
            try:
                await self._apply_oc(best)
            except RpcError:
                pass
            self._clear_trial()
            raise
        except Exception as err:  # noqa: BLE001
            log.exception("bc250 auto OC wizard failed")
            self._set_test(running=False, stage="Failed", progress=1.0, passed=False, summary=str(err))
            self._push()
        finally:
            self._clear_trial()
            if fans != "performance":
                try:
                    await self._run_helper(f"bc250-fan-apply:{fans}")
                except RpcError as err:
                    log.warning("could not put the fans back to %s: %s", fans, err)

    def _note_baseline(self) -> None:
        """The processor's temperature as a test starts: the guide's speed
        part, started hot after its core part, keeps the cooler reading taken
        before the cores (a recent lower one wins)."""
        t = read_sensors().get("cpuTempC")
        if t is None:
            return
        now = time.monotonic()
        if self._baseline is None or now - self._baseline[1] > BASELINE_KEEP_SEC or t < self._baseline[0]:
            self._baseline = (t, now)

    async def _settle(self, prof: dict[str, Any], progress: float) -> None:
        """Wait for the processor to cool back near its baseline, or until
        it stops falling (see SETTLE_MARGIN_C)."""
        target = self._baseline[0] + SETTLE_MARGIN_C if self._baseline else None
        seen: list[float] = []
        for _ in range(SETTLE_MAX_SAMPLES):
            t = read_sensors().get("cpuTempC")
            if t is None or target is not None and t <= target:
                return
            seen.append(t)
            if len(seen) > SETTLE_FLAT_SAMPLES and seen[-SETTLE_FLAT_SAMPLES - 1] - t < SETTLE_FLAT_C:
                log.info("bc250 speed test: settled at %.0f °C (baseline %s)", t,
                         f"{self._baseline[0]:.0f} °C" if self._baseline else "unknown")
                return
            self._set_test(stage=f"Letting the console cool before {prof['name']} ({t:.0f} °C"
                                 + (f", started at {self._baseline[0]:.0f} °C" if self._baseline else "") + ")…",
                           progress=progress + 0.02)
            await asyncio.sleep(SETTLE_SAMPLE_SEC)
        log.info("bc250 speed test: still cooling after 5 min; testing anyway")

    async def _apply_oc(self, prof: dict[str, Any]) -> None:
        tools = self.tools()
        if tools["cpuOc"]:
            await self._run_helper(f"bc250-smu-apply:{prof['cpuMhz']}:{prof['scale']}:{prof['maxTemp']}"
                                   if prof["cpuMhz"] else "bc250-smu-stock")
        if tools["gpuGovernor"]:
            await self._run_helper(f"bc250-gpu-apply:500:{prof['gpuMaxMhz']}:{GPU_THROTTLE_C}")

    # ---- Guided tuning, run here from start to end ---------------------------
    # Its parts, in order: the spare processor cores (they need a restart to
    # turn on, so the guide asks for one and carries on after it), the
    # graphics cores, the speeds. The shell shows it all on the test screen;
    # the result stays there until the player acknowledges it.
    GUIDE_KEY = "bc250.guideRun"

    def _guide_parts(self) -> list[str]:
        tools = self.tools()
        parts = []
        cores = cores_status()
        if tools["coreUnlock"] and tools["cpuStress"] and cores["mode"] == "trial" and cores["cpus"] >= 16:
            parts.append("cores")
        if tools["cuUnlock"] and tools["gpuStress"]:
            parts.append("graphics")
        if (tools["cpuOc"] or tools["gpuGovernor"]) and (tools["gpuStress"] or tools["cpuStress"]):
            parts.append("speeds")
        return parts

    async def rpc_guide_start(self) -> dict[str, Any]:
        """Start guided tuning. With spare cores to turn on, it turns them on
        and answers restart: true (the shell restarts the console); the guide
        then runs as the console comes back."""
        if self._test_task and not self._test_task.done():
            raise RpcError("A BC-250 tuning or stress test is already running.")
        cores = cores_status()
        self._note_baseline()
        if self.tools()["coreUnlock"] and cores["mode"] == "off" and cores["cpus"] < 16 \
                and cores["state"] not in ("refused", "failed"):
            await self._run_helper("bc250-cores:trial")
            self.ctx.db.set_setting(self.GUIDE_KEY, {"boot": _boot_id(), "at": time.time()})
            return {**self.rpc_status(), "restart": True}
        parts = self._guide_parts()
        if not parts:
            raise RpcError("This console doesn't have the BC-250 tuning tools yet; an update will bring them.")
        self._test_task = asyncio.create_task(self._run_guide(parts, []))
        return self.rpc_status()

    def _resume_guide(self) -> None:
        run = self.ctx.db.setting(self.GUIDE_KEY, None)
        if not run or run.get("boot") == _boot_id():
            return                                   # nothing waiting, or the restart has not happened
        self.ctx.db.set_setting(self.GUIDE_KEY, None)
        if time.time() - float(run.get("at", 0)) > 86400:
            return                                   # asked for a day ago or more: not now
        results = []
        cores = cores_status()
        if cores["cpus"] < 16:
            why = {"refused": "this board's cores look faulty, so they were not turned on",
                   "fellBack": "the start with them did not finish",
                   "failed": "they could not be turned on"}.get(cores["state"], "they did not turn on")
            results.append({"part": "cores", "passed": False, "summary": f"Extra processor cores: {why}."})
        parts = self._guide_parts()
        if parts or results:
            self._note_baseline()
            self._test_task = asyncio.create_task(self._run_guide(parts, results))

    def rpc_guide_ack(self) -> dict[str, Any]:
        """The player has seen the result: the test screen closes."""
        if not self._test_state.get("running"):
            self._test_state.pop("guide", None)
            self._set_test()
        return self.rpc_status()

    async def _run_guide(self, parts: list[str], results: list[dict[str, Any]]) -> None:
        names = {"cores": "Extra processor cores", "graphics": "Graphics cores", "speeds": "Speeds"}
        total = len(parts) + len(results)

        def guide(**more: Any) -> dict[str, Any]:
            return {"active": True, "done": False, "step": len(results) + 1, "of": total,
                    "results": list(results), **more}
        try:
            for part in parts:
                self._set_test(guide=guide(part=part, name=names[part]))
                if part == "cores":
                    await self._run_cores_test(CORES_TEST_SEC)
                elif part == "graphics":
                    await self._run_cu_unlock_wizard(60, "")
                else:
                    await self._run_auto_oc_wizard(90)
                t = self._test_state
                results.append({"part": part, "passed": bool(t.get("passed")),
                                "summary": f"{names[part]}: {t.get('summary') or t.get('stage') or ''}"})
            self.ctx.db.set_setting("bc250.guideDone", True)
            self._set_test(running=False, kind="guide", stage="Guided tuning finished", progress=1.0,
                           passed=all(r["passed"] for r in results), summary="",
                           guide={"active": False, "done": True, "step": total, "of": total, "results": results})
            self._push()
        except asyncio.CancelledError:
            self._set_test(running=False, kind="guide", stage="Guided tuning stopped", passed=False,
                           summary="Stopped. What passed before is kept; the rest is as it was.",
                           guide={"active": False, "done": True, "step": len(results) + 1, "of": total,
                                  "results": results, "stopped": True})
            raise

    def rpc_guide_done(self, done: bool = True) -> dict[str, Any]:
        self.ctx.db.set_setting("bc250.guideDone", bool(done))
        return self.rpc_status()

    async def _dmesg_gpu_errors(self) -> int:
        """GPU errors in this boot's kernel log. Through the journal: dmesg
        itself is root-only on Arch (kernel.dmesg_restrict), and the console
        user reads the journal (systemd-journal group)."""
        if not shutil.which("journalctl"):
            return 0
        try:
            out = await procutil.run(["journalctl", "-k", "-b", "0", "-p", "err", "--no-pager", "-o", "cat"], timeout=10)
            return sum(
                1 for line in out.splitlines()
                if any(tok in line.lower() for tok in ("gpu reset", "ring gfx", "amdgpu: ring", "ecc error", "vcn_dec"))
            )
        except procutil.CommandError:
            return 0

    async def _stress_gpu_and_check(self, duration_sec: int, *, max_temp_c: float) -> tuple[bool, str]:
        before_errs = await self._dmesg_gpu_errors()
        proc = await _spawn_group(_gpu_stress_argv(), duration_sec)
        heat = ThermalWatch(max_temp_c)
        try:
            deadline = time.monotonic() + duration_sec
            while time.monotonic() < deadline:
                if why := heat.check(read_sensors().get("cpuTempC")):
                    return False, why
                if await self._dmesg_gpu_errors() > before_errs:
                    return False, "GPU hang/reset detected in kernel log"
                await asyncio.sleep(1.0)
            return True, ""
        finally:
            await _stop_group(proc)

    async def _stress_cpu_gpu_and_check(self, duration_sec: int, *, max_temp_c: float) -> tuple[bool, str]:
        before_errs = await self._dmesg_gpu_errors()
        procs = []
        if stress := shutil.which("stress-ng"):
            procs.append(await _spawn_group([stress, "--cpu", "0", "--timeout", f"{duration_sec}s", "--quiet"],
                                            duration_sec))
        procs.append(await _spawn_group(_gpu_stress_argv(), duration_sec))
        heat = ThermalWatch(max_temp_c)
        try:
            deadline = time.monotonic() + duration_sec
            while time.monotonic() < deadline:
                if why := heat.check(read_sensors().get("cpuTempC")):
                    return False, why
                if await self._dmesg_gpu_errors() > before_errs:
                    return False, "GPU/SMU error detected in kernel log"
                await asyncio.sleep(1.0)
            return True, ""
        finally:
            for p in procs:
                await _stop_group(p)


# A test fails on heat only when it lasts: the limit held for THERMAL_SUSTAIN_SEC
# (the speed settings' own 80 °C cap lets readings overshoot for a moment; UAT
# 2026-12-15, the user's decision), or one reading at THERMAL_CEILING_C.
THERMAL_SUSTAIN_SEC = 10.0
THERMAL_CEILING_C = 95.0


def _too_hot(reason: str) -> bool:
    return reason.startswith("thermal limit")


class ThermalWatch:
    def __init__(self, limit_c: float) -> None:
        self.limit = limit_c
        self.since: float | None = None
        self.peak = 0.0

    def check(self, t: float | None, now: float | None = None) -> str:
        """Why the test fails on this reading, or "" (also "" with no reading)."""
        if t is None:
            return ""
        now = time.monotonic() if now is None else now
        self.peak = max(self.peak, t)
        if t >= THERMAL_CEILING_C:
            return f"thermal limit reached ({t:.0f} °C, the {THERMAL_CEILING_C:.0f} °C ceiling)"
        if t < self.limit:
            self.since = None
            return ""
        if self.since is None:
            self.since = now
        if now - self.since >= THERMAL_SUSTAIN_SEC:
            return (f"thermal limit reached (at or above {self.limit:.0f} °C for "
                    f"{THERMAL_SUSTAIN_SEC:.0f} s, peak {self.peak:.0f} °C)")
        return ""


def _boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def cores_status() -> dict[str, Any]:
    """The spare cores: mode (off, trial, on), state (ok; pending: a start
    with 8 cores not yet confirmed; fellBack: the last one never was, so this
    start has 6; refused: the board's mask suggests faulty cores; failed: the
    unlock did not take), and the threads running now (12, or 16 unlocked)."""
    try:
        data = CORES_VAR.read_bytes()[4:] + b"\0\0\0"
        mode, state, mask, known = data[0], data[1], data[2], True
    except OSError:
        mode = state = mask = 0
        known = False
    return {
        "mode": CORES_MODES.get(mode, "off"),
        "state": CORES_STATES.get(state, "ok"),
        "mask": f"0x{mask:02x}" if known else "",
        "installed": CORES_EFI.is_file(),
        "cpus": os.cpu_count() or 0,
    }


def _gpu_stress_argv() -> list[str] | None:
    """A headless GPU load: memtest_vulkan (Vulkan compute, needs no display),
    else vkmark on KMS, else vkcube (which fails without a display)."""
    if exe := shutil.which("memtest_vulkan"):
        return [exe]
    if exe := shutil.which("vkmark"):
        return [exe, "--winsys", "kms"]
    if exe := shutil.which("vkcube"):
        return [exe, "--c", "5000"]
    return None


async def _spawn_group(argv: list[str] | None, duration_sec: int) -> asyncio.subprocess.Process | None:
    """Start a stress tool in its own process group: memtest_vulkan re-runs
    itself as a worker ("memtest_vulkan 0 <bytes>"), which outlives a
    terminate() aimed at the parent alone and keeps the GPU at full load."""
    if not argv:
        return None
    log.info("bc250 stress: %s for %d s", " ".join(argv), duration_sec)
    return await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL, start_new_session=True,
    )


async def _stop_group(proc: asyncio.subprocess.Process | None) -> None:
    """End a stress tool and everything it started (see _spawn_group)."""
    if proc is None:
        return
    import signal

    def alive() -> bool:
        try:
            os.killpg(proc.pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 3
    while alive() and time.monotonic() < deadline:
        await asyncio.sleep(0.1)
    if alive():
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.wait(), 3)
    except asyncio.TimeoutError:
        log.warning("bc250 stress: process %d did not exit", proc.pid)


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None
