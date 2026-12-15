"""The speed test cools the board before each step, never tests Stock, and
says plainly when nothing passed."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mudosd.hardware import bc250  # noqa: E402
from test_bc250_guide import hardware  # noqa: E402

CURRENT = {"cpu": {"stock": True, "freqMhz": 3500, "scale": 0, "maxTemp": 80}, "gpu": {"maxMhz": 1850}}


class SpeedSettle(unittest.IsolatedAsyncioTestCase):
    async def run_wizard(self, temps, results, baseline=55.0):
        hw = hardware()
        hw._baseline = (baseline, 0.0) if baseline is not None else None
        sampled = []
        helpers, tested = [], []
        temps = iter(temps)

        async def helper(action):
            helpers.append(action)

        async def stress(duration, max_temp_c):
            tested.append(helpers[-1])
            return results.pop(0)

        async def no_sleep(_):
            return None
        with mock.patch.object(hw, "_run_helper", helper), \
             mock.patch.object(hw, "rpc_status", lambda: CURRENT), \
             mock.patch.object(hw, "current_fan_preset", lambda: "balanced"), \
             mock.patch.object(hw, "_stress_cpu_gpu_and_check", stress), \
             mock.patch.object(hw, "_apply_oc", lambda prof: helper(f"oc:{prof['name']}")), \
             mock.patch.object(bc250, "read_sensors", lambda: sampled.append(1) or {"cpuTempC": next(temps, 30.0)}), \
             mock.patch.object(bc250.asyncio, "sleep", no_sleep):
            await hw._run_auto_oc_wizard(90)
        self.sampled = len(sampled)
        return hw._test_state, helpers, tested

    async def test_cools_first_and_skips_stock(self):
        state, helpers, tested = await self.run_wizard([80.0, 70.0, 59.0], [(True, ""), (True, "")])
        self.assertEqual(tested, ["oc:Efficient", "oc:Performance"])
        self.assertNotIn("oc:Stock", helpers)
        self.assertEqual(helpers[0], "bc250-fan-apply:performance")
        self.assertEqual(helpers[-1], "bc250-fan-apply:balanced")
        self.assertTrue(state["passed"])

    async def test_cools_to_baseline_not_a_fixed_number(self):
        # Baseline 40: 58 °C is not cool enough yet; 45 is.
        await self.run_wizard([70.0, 58.0, 45.0], [(True, ""), (True, "")], baseline=40.0)
        self.assertEqual(self.sampled, 3 + 1)      # 3 to settle before Efficient, 1 before Performance

    async def test_weak_cooling_stops_waiting_once_flat(self):
        # Never reaches 60 (baseline 55 + 5): it holds at 72, so the wait ends
        # once 30 s pass without a 1 °C drop, not after 5 minutes.
        await self.run_wizard([72.0] * 400, [(True, ""), (True, "")])
        self.assertLess(self.sampled, 2 * (bc250.SETTLE_FLAT_SAMPLES + 2) + 1)

    async def test_first_step_failing_is_not_a_pass(self):
        state, helpers, _ = await self.run_wizard([], [(False, "thermal limit reached (86.9°C >= 85.0°C)")])
        self.assertFalse(state["passed"])
        self.assertEqual(state["stage"], "Speed test stopped at Efficient")
        self.assertIn("unchanged", state["summary"])
        self.assertEqual(helpers[-2], "oc:Previous")
        self.assertEqual(helpers[-1], "bc250-fan-apply:balanced")


if __name__ == "__main__":
    unittest.main()
