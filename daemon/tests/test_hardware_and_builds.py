"""Unit tests for Phases 4–6: BC-250 hardware module, Handheld module, and ISO builder staging."""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.hardware.bc250 import (
    Bc250Hardware,
    count_cus_from_wgp_mask,
    parse_gpu_governor,
    parse_ttm_gtt_gb,
    read_sensors,
)
from mudosd.hardware.handheld import (
    HandheldHardware,
    detect_handheld_model,
    read_battery,
    read_brightness,
    read_tdp_watts,
)
from mudosd.paths import Paths
from mudosd.rpc import RpcError, RpcServer

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_ctx(td: str, profile: str = "pc") -> Context:
    p = Paths(home=Path(td), runtime=Path(td))
    p.ensure()
    return Context(paths=p, db=Database(p.database), rpc=RpcServer(Path(td) / "s.sock"), mode="console", profile=profile)


class TestBc250Hardware(unittest.TestCase):
    def test_count_cus_from_wgp_mask(self) -> None:
        self.assertEqual(count_cus_from_wgp_mask("0x1f,0x1f,0x1f,0x1f"), 40)
        self.assertEqual(count_cus_from_wgp_mask("0x0f,0x0f,0x0f,0x0f"), 32)
        self.assertEqual(count_cus_from_wgp_mask("0x07,0x07,0x07,0x07"), 24)
        self.assertEqual(count_cus_from_wgp_mask("bad"), 24)

    def test_read_sensors_and_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hw = Path(td)
            (hw / "hwmon0").mkdir()
            (hw / "hwmon0/name").write_text("k10temp\n")
            (hw / "hwmon0/temp1_input").write_text("54300\n")

            (hw / "hwmon1").mkdir()
            (hw / "hwmon1/name").write_text("bc250_vrm\n")
            (hw / "hwmon1/temp1_input").write_text("36000\n")
            (hw / "hwmon1/power1_input").write_text("12500000\n")
            (hw / "hwmon1/power2_input").write_text("45000000\n")

            (hw / "hwmon2").mkdir()
            (hw / "hwmon2/name").write_text("nct6686\n")
            (hw / "hwmon2/fan2_input").write_text("1420\n")
            (hw / "hwmon2/pwm2").write_text("128\n")

            s = read_sensors(hw)
            self.assertEqual(s["cpuTempC"], 54.3)
            self.assertEqual(s["vrmTempC"], 36.0)
            self.assertEqual(s["cpuPowerW"], 12.5)
            self.assertEqual(s["gpuPowerW"], 45.0)
            self.assertEqual(s["fanRpm"], 1420)
            self.assertEqual(s["fanPwmPct"], 50)

            cmdline = Path(td) / "cmdline"
            cmdline.write_text("quiet ttm.pages_limit=3670016 splash\n")
            self.assertEqual(parse_ttm_gtt_gb(cmdline), 14)

            gov = Path(td) / "gov.toml"
            gov.write_text("min_frequency = 500\nmax_frequency = 1650\nthrottle_temp = 82\n")
            self.assertEqual(parse_gpu_governor(gov), {"minMhz": 500, "maxMhz": 1650, "throttleC": 82})

    def test_bc250_rpc_validation_and_helper_calls(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = _make_ctx(td, profile="bc250")
            bc = Bc250Hardware(ctx)
            st = bc.rpc_status()
            self.assertTrue(st["supported"])

            with patch.object(bc, "_run_helper", new_callable=AsyncMock) as mock_h:
                asyncio.run(bc.rpc_set_fan_preset("performance"))
                mock_h.assert_awaited_with("bc250-fan-apply:performance")

                asyncio.run(bc.rpc_set_cpu_oc(3500, -22, 80))
                mock_h.assert_awaited_with("bc250-smu-apply:3500:-22:80")

                asyncio.run(bc.rpc_set_gpu_ceiling(1600, 500, 80))
                mock_h.assert_awaited_with("bc250-gpu-apply:500:1600:80")

                res = asyncio.run(bc.rpc_set_memory_split(12))
                mock_h.assert_awaited_with("bc250-mem-apply:12")
                self.assertTrue(res["memory"]["rebootRequired"])

            with self.assertRaises(RpcError):
                asyncio.run(bc.rpc_set_fan_preset("turbo-invalid"))
            with self.assertRaises(RpcError):
                asyncio.run(bc.rpc_set_cpu_oc(9999))
            with self.assertRaises(RpcError):
                asyncio.run(bc.rpc_set_memory_split(64))
            ctx.db.conn.close()


class TestHandheldHardware(unittest.TestCase):
    def test_detect_steam_deck_models_and_sensors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dmi = Path(td) / "dmi"
            dmi.mkdir()
            (dmi / "board_name").write_text("Galileo\n")
            (dmi / "product_name").write_text("Steam Deck\n")
            m = detect_handheld_model(dmi)
            self.assertEqual(m["id"], "steam-deck-oled")
            self.assertEqual(m["defaultRefresh"], 90)

            (dmi / "board_name").write_text("Jupiter\n")
            m2 = detect_handheld_model(dmi)
            self.assertEqual(m2["id"], "steam-deck-lcd")
            self.assertEqual(m2["defaultRefresh"], 60)

            ps = Path(td) / "ps"
            (ps / "BAT1").mkdir(parents=True)
            (ps / "BAT1/capacity").write_text("78\n")
            (ps / "BAT1/status").write_text("Discharging\n")
            (ps / "BAT1/power_now").write_text("12000000\n")
            (ps / "BAT1/energy_now").write_text("24000000\n")
            bat = read_battery(ps)
            self.assertTrue(bat["present"])
            self.assertEqual(bat["percent"], 78)
            self.assertEqual(bat["watts"], 12.0)
            self.assertEqual(bat["minutesRemaining"], 120)

            bl = Path(td) / "bl"
            (bl / "amdgpu_bl0").mkdir(parents=True)
            (bl / "amdgpu_bl0/brightness").write_text("128\n")
            (bl / "amdgpu_bl0/max_brightness").write_text("255\n")
            b = read_brightness(bl)
            self.assertTrue(b["available"])
            self.assertEqual(b["percent"], 50)

            hw = Path(td) / "hw"
            (hw / "hwmon0").mkdir(parents=True)
            (hw / "hwmon0/name").write_text("amdgpu\n")
            (hw / "hwmon0/power1_cap").write_text("11000000\n")
            self.assertEqual(read_tdp_watts(hw), 11)

    def test_battery_on_the_charger(self) -> None:
        def read(status: str, supplies: dict, capacity: int = 96) -> dict:
            with tempfile.TemporaryDirectory() as td:
                for name, files in {"BAT1": {"type": "Battery", "status": status, "capacity": capacity, "power_now": 9000000,
                                             "energy_now": 20000000, "energy_full": 40000000}, **supplies}.items():
                    (Path(td) / name).mkdir()
                    for key, value in files.items():
                        (Path(td) / name / key).write_text(f"{value}\n")
                return read_battery(Path(td))

        ac = {"ACAD": {"type": "Mains", "online": 1}}
        off = {"ACAD": {"type": "Mains", "online": 0}}
        bat = read("Charging", ac, 50)
        self.assertTrue(bat["plugged"] and bat["charging"])
        self.assertGreater(bat["minutesRemaining"], 0)
        for status in ("Not charging", "Full"):     # held short of full, or full
            bat = read(status, ac)
            self.assertTrue(bat["plugged"], status)
            self.assertFalse(bat["charging"], status)
            self.assertEqual(bat["minutesRemaining"], -1, status)
        self.assertFalse(read("Discharging", off)["plugged"])
        weak = read("Discharging", ac)              # a charger that can't keep up
        self.assertTrue(weak["plugged"])
        self.assertFalse(weak["charging"])
        self.assertTrue(read("Not charging", {"usb": {"type": "USB", "online": 1}, **off})["plugged"])
        self.assertFalse(read("Not charging", off)["plugged"])     # unplugged a moment ago
        # A controller charging from the console is not the console's charger.
        self.assertFalse(read("Discharging", {"pad": {"type": "USB", "scope": "Device", "online": 1}})["plugged"])
        for status, plugged in (("Charging", True), ("Not charging", True), ("Full", True), ("Discharging", False), ("Unknown", False)):
            self.assertEqual(read(status, {})["plugged"], plugged, status)   # no Mains entry

    def test_handheld_rpcs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = _make_ctx(td, profile="handheld")
            hh = HandheldHardware(ctx)
            st = hh.rpc_status()
            self.assertTrue(st["supported"])

            with patch.object(hh, "_run_helper", new_callable=AsyncMock) as mock_h:
                asyncio.run(hh.rpc_set_tdp(10))
                mock_h.assert_awaited_with("handheld-tdp:10")
            self.assertEqual(ctx.db.setting("handheld.tdpW"), 10)

            hh.rpc_set_refresh_rate(45)
            self.assertEqual(ctx.db.setting("handheld.refreshHz"), 45)
            with self.assertRaises(RpcError):
                hh.rpc_set_refresh_rate(240)
            ctx.db.conn.close()


class TestIsoBuilderStaging(unittest.TestCase):
    def test_prepare_only_all_three_profiles(self) -> None:
        script = REPO_ROOT / "builds" / "build-iso.sh"
        for prof in ("pc", "bc250", "handheld"):
            with tempfile.TemporaryDirectory() as td:
                r = subprocess.run(
                    ["bash", str(script), prof, "--version", "v0.1.0-test", "--work", td, "--prepare-only"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(r.returncode, 0, msg=f"{prof} failed: {r.stderr}")
                staged = Path(td) / "profile"
                self.assertTrue((staged / "profiledef.sh").is_file())
                self.assertTrue((staged / "packages.x86_64").is_file())
                self.assertTrue((staged / "pacman.conf").is_file())
                self.assertTrue((staged / "efiboot/loader/entries/01-mudos.conf").is_file())
                self.assertTrue((staged / "airootfs/usr/local/bin/mudos-live-installer").is_file())
                self.assertTrue((staged / "airootfs/usr/lib/mudos/mudos-seed-apply").is_file())
                self.assertEqual((staged / "airootfs/etc/mudos-iso-profile").read_text().strip(), prof)

    def test_live_iso_slims_target_only_packages(self) -> None:
        script = REPO_ROOT / "builds" / "build-iso.sh"
        excluded_exact = {
            "linux-cachyos-lts",
            "kytyps5-native-git",
            "scx-scheds",
            "scx-tools",
            "stress-ng",
            "memtest_vulkan",
            "ananicy-cpp",
            "cachyos-ananicy-rules",
            "umr",
        }
        live_kernels = {
            "pc": "linux-cachyos",
            "bc250": "linux-cachyos-bc250",
            "handheld": "linux-cachyos-deckify",
        }
        for prof, kernel in live_kernels.items():
            with tempfile.TemporaryDirectory() as td:
                r = subprocess.run(
                    ["bash", str(script), prof, "--version", "v0.1.0-test", "--work", td, "--prepare-only"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(r.returncode, 0, msg=f"{prof} failed: {r.stderr}")
                staged = Path(td) / "profile"
                live_pkgs = {
                    line.strip()
                    for line in (staged / "packages.x86_64").read_text().splitlines()
                    if line.strip() and not line.strip().startswith("#")
                }
                for pkg in excluded_exact:
                    self.assertNotIn(pkg, live_pkgs, msg=f"{prof} live ISO should omit {pkg}")
                self.assertFalse(
                    any(p.endswith("-headers") or p.startswith("lib32-") for p in live_pkgs),
                    msg=f"{prof} live ISO should omit *-headers and lib32-*",
                )
                for keep in (kernel, "mesa", "vulkan-radeon", "gtk4", "ntfsprogs"):
                    self.assertIn(keep, live_pkgs, msg=f"{prof} live ISO should keep {keep}")

                bundled = staged / "airootfs/opt/mudos-src/builds" / prof / "packages.x86_64"
                target_pkgs = {
                    line.strip()
                    for line in bundled.read_text().splitlines()
                    if line.strip() and not line.strip().startswith("#")
                }
                if prof == "bc250":
                    for keep_target in (
                        "kytyps5-native-git",
                        "linux-cachyos-bc250-headers",
                        "lib32-mesa",
                        "scx-scheds",
                        "umr",
                    ):
                        self.assertIn(keep_target, target_pkgs, msg=f"bundled bc250 target list lost {keep_target}")


class CuLadderTest(unittest.TestCase):
    """Every guided-tuning step enables the number of CUs it is labelled with
    (the "36" step was 0x17 x4: 32 CUs, the step before, tested twice)."""

    def test_labels_match_masks(self):
        from mudosd.hardware.bc250 import CU_LADDER, count_cus_from_wgp_mask
        for cus, mask in CU_LADDER:
            self.assertEqual(count_cus_from_wgp_mask(mask), cus, mask)

    def test_steps_rise(self):
        from mudosd.hardware.bc250 import CU_LADDER
        counts = [c for c, _ in CU_LADDER]
        self.assertEqual(counts, sorted(set(counts)))

    def test_every_array_keeps_its_stock_units(self):
        from mudosd.hardware.bc250 import CU_LADDER
        for _, mask in CU_LADDER:
            for part in mask.split(","):
                m = int(part, 16)
                self.assertLessEqual(m, 0x1F)
                self.assertEqual(m & 0x07, 0x07, mask)


if __name__ == "__main__":
    unittest.main()
