"""The daemon's side of the spare CPU cores: status from the firmware
variable, the processor test keeping or dropping them."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mudosd.hardware import bc250  # noqa: E402
from mudosd.rpc import RpcError  # noqa: E402
from test_bc250_guide import hardware  # noqa: E402


class CoresStatus(unittest.TestCase):
    def test_reads_the_variable(self):
        var = Path(tempfile.mkdtemp()) / "MudosCoreUnlock-x"
        var.write_bytes(b"\x07\0\0\0\x01\x02\x77")
        with mock.patch.object(bc250, "CORES_VAR", var), mock.patch("os.cpu_count", lambda: 12):
            s = bc250.cores_status()
        self.assertEqual((s["mode"], s["state"], s["mask"], s["cpus"]), ("trial", "fellBack", "0x77", 12))

    def test_never_set_up(self):
        with mock.patch.object(bc250, "CORES_VAR", Path("/nonexistent/x")):
            self.assertEqual(bc250.cores_status()["mode"], "off")


class CoresTest(unittest.IsolatedAsyncioTestCase):
    async def run_test(self, outcome):
        hw = hardware()
        actions = []

        async def helper(action):
            actions.append(action)

        async def stress(duration):
            return outcome
        with mock.patch.object(hw, "_run_helper", helper), \
             mock.patch.object(hw, "current_fan_preset", lambda: "quiet"), \
             mock.patch.object(hw, "_settle", mock.AsyncMock()), \
             mock.patch.object(hw, "_stress_all_cores", stress):
            await hw._run_cores_test(300)
        return hw._test_state, actions

    async def test_pass_keeps_them(self):
        state, actions = await self.run_test((True, ""))
        self.assertTrue(state["passed"])
        self.assertIn("bc250-cores:keep", actions)
        self.assertEqual(actions[-1], "bc250-fan-apply:quiet")

    async def test_failure_turns_them_off(self):
        state, actions = await self.run_test((False, "A core gave wrong results"))
        self.assertFalse(state["passed"])
        self.assertIn("bc250-cores:stock", actions)
        self.assertNotIn("bc250-cores:keep", actions)
        self.assertIn("fully off", state["summary"])

    async def test_refused_without_eight_cores(self):
        hw = hardware()
        with mock.patch.object(bc250, "cores_status", lambda: {"mode": "trial", "cpus": 12}):
            with self.assertRaises(RpcError):
                await hw.rpc_cores_test()

    async def test_wrong_results_fail(self):
        hw = hardware()
        proc = mock.Mock(returncode=None)

        async def wait():
            proc.returncode = 2                 # stress-ng --verify: a wrong answer
        proc.wait = wait
        with mock.patch.object(bc250, "_spawn_group", mock.AsyncMock(return_value=proc)), \
             mock.patch.object(bc250, "_stop_group", mock.AsyncMock()), \
             mock.patch.object(bc250, "read_sensors", lambda: {"cpuTempC": 60.0}), \
             mock.patch.object(hw, "_machine_checks", mock.AsyncMock(return_value=0)):
            ok, reason = await hw._stress_all_cores(30)
        self.assertFalse(ok)
        self.assertIn("wrong results", reason)


if __name__ == "__main__":
    unittest.main()


class CoresTestCapped(unittest.IsolatedAsyncioTestCase):
    async def test_stock_processor_is_capped_during_the_test(self):
        hw = hardware()
        actions = []

        async def helper(action):
            actions.append(action)
        tools = {"cuUnlock": True, "cpuOc": True, "gpuGovernor": True, "gpuStress": True, "cpuStress": True,
                 "coreUnlock": True}
        with mock.patch.object(hw, "_run_helper", helper), \
             mock.patch.object(bc250.Bc250Hardware, "tools", staticmethod(lambda: tools)), \
             mock.patch.object(hw, "rpc_status", lambda: {"cpu": {"stock": True}}), \
             mock.patch.object(hw, "current_fan_preset", lambda: "performance"), \
             mock.patch.object(hw, "_settle", mock.AsyncMock()), \
             mock.patch.object(hw, "_stress_all_cores", mock.AsyncMock(return_value=(True, ""))):
            await hw._run_cores_test(300)
        self.assertEqual(actions, ["bc250-smu-apply:3500:0:80", "bc250-smu-stock", "bc250-cores:keep"])


class GraphicsStockCheck(unittest.IsolatedAsyncioTestCase):
    async def test_stock_check_failing_is_not_a_pass(self):
        hw = hardware()

        async def helper(action):
            pass
        with mock.patch.object(hw, "_run_helper", helper), \
             mock.patch.object(hw, "rpc_status", lambda: {"cu": {"mask": "0x07,0x07,0x07,0x07"}}), \
             mock.patch.object(hw, "_settle", mock.AsyncMock()) as settle, \
             mock.patch.object(hw, "_arm_trial", lambda *a: None), \
             mock.patch.object(hw, "_clear_trial", lambda: None), \
             mock.patch.object(hw, "_stress_gpu_and_check",
                               mock.AsyncMock(return_value=(False, "thermal limit reached (91.1°C >= 88.0°C)"))):
            await hw._run_cu_unlock_wizard(60, "")
        settle.assert_awaited()
        self.assertFalse(hw._test_state["passed"])
        self.assertIn("unchanged", hw._test_state["summary"])
