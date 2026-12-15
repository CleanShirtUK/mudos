"""Guided tuning run by the daemon: the spare cores first (a restart, then
it carries on by itself), then graphics cores and speeds; results kept until
acknowledged."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mudosd.hardware import bc250  # noqa: E402
from test_bc250_guide import hardware  # noqa: E402

TOOLS = {"cuUnlock": True, "cpuOc": True, "gpuGovernor": True, "gpuStress": True, "cpuStress": True, "coreUnlock": True}


def cores(mode="off", cpus=12, state="ok"):
    return lambda: {"mode": mode, "state": state, "cpus": cpus, "mask": "0x77", "installed": mode != "off"}


class GuideRun(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hw = hardware()
        self.actions = []

        async def helper(action):
            self.actions.append(action)
        self.ran = []

        def wizard(name, passed=True):
            async def run(*args):
                self.ran.append(name)
                self.hw._set_test(running=False, passed=passed, summary=f"{name} ok")
            return run
        for p in (mock.patch.object(self.hw, "_run_helper", helper),
                  mock.patch.object(bc250.Bc250Hardware, "tools", staticmethod(lambda: TOOLS)),
                  mock.patch.object(self.hw, "_run_cores_test", wizard("cores")),
                  mock.patch.object(self.hw, "_run_cu_unlock_wizard", wizard("graphics")),
                  mock.patch.object(self.hw, "_run_auto_oc_wizard", wizard("speeds", passed=False)),
                  mock.patch.object(self.hw, "rpc_status", lambda: {"test": dict(self.hw._test_state)}),
                  mock.patch.object(bc250, "_boot_id", lambda: "boot-1")):
            p.start()
            self.addCleanup(p.stop)

    async def test_spare_cores_first_restart_then_everything(self):
        with mock.patch.object(bc250, "cores_status", cores()):
            r = await self.hw.rpc_guide_start()
        self.assertTrue(r["restart"])
        self.assertEqual(self.actions, ["bc250-cores:trial"])
        self.assertEqual(self.ran, [])                          # nothing until the restart
        self.hw._resume_guide()                                 # same boot: not yet
        self.assertIsNone(self.hw._test_task)
        with mock.patch.object(bc250, "_boot_id", lambda: "boot-2"), \
             mock.patch.object(bc250, "cores_status", cores("trial", 16)):
            self.hw._resume_guide()
            await self.hw._test_task
        self.assertEqual(self.ran, ["cores", "graphics", "speeds"])
        guide = self.hw._test_state["guide"]
        self.assertTrue(guide["done"])
        self.assertEqual([r["passed"] for r in guide["results"]], [True, True, False])
        self.assertIsNone(self.hw.ctx.db.setting(self.hw.GUIDE_KEY))
        self.hw.rpc_guide_ack()
        self.assertNotIn("guide", self.hw._test_state)

    async def test_cores_did_not_turn_on_the_rest_still_runs(self):
        self.hw.ctx.db.set_setting(self.hw.GUIDE_KEY, {"boot": "boot-1", "at": bc250.time.time()})
        with mock.patch.object(bc250, "_boot_id", lambda: "boot-2"), \
             mock.patch.object(bc250, "cores_status", cores("trial", 12, "refused")):
            self.hw._resume_guide()
            await self.hw._test_task
        self.assertEqual(self.ran, ["graphics", "speeds"])
        first = self.hw._test_state["guide"]["results"][0]
        self.assertFalse(first["passed"])
        self.assertIn("faulty", first["summary"])

    async def test_cores_already_on_no_restart(self):
        with mock.patch.object(bc250, "cores_status", cores("on", 16)):
            r = await self.hw.rpc_guide_start()
            await self.hw._test_task
        self.assertNotIn("restart", r)
        self.assertEqual(self.ran, ["graphics", "speeds"])

    async def test_stopped(self):
        async def hang(*args):
            await asyncio.sleep(3600)
        with mock.patch.object(bc250, "cores_status", cores("on", 16)), \
             mock.patch.object(self.hw, "_run_cu_unlock_wizard", hang):
            await self.hw.rpc_guide_start()
            await asyncio.sleep(0)
            self.hw.rpc_cancel_test()
            with self.assertRaises(asyncio.CancelledError):
                await self.hw._test_task
        self.assertTrue(self.hw._test_state["guide"]["stopped"])


if __name__ == "__main__":
    unittest.main()
