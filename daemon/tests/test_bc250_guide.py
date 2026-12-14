"""BC-250 guided tuning: honest status without the tools, refusals, GPU errors from the journal."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.hardware import bc250  # noqa: E402
from mudosd.rpc import RpcError  # noqa: E402

NONE = {"cuUnlock": False, "cpuOc": False, "gpuGovernor": False, "gpuStress": True, "cpuStress": True}
ALL = {k: True for k in NONE}


class FakeDb:
    def __init__(self):
        self.values = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


def hardware():
    home = Path(tempfile.mkdtemp())
    ctx = SimpleNamespace(db=FakeDb(), paths=SimpleNamespace(home=home), profile="bc250",
                          rpc=SimpleNamespace(notify=lambda *a: None))
    return bc250.Bc250Hardware(ctx)


class Guide(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_install_reports_stock_cores(self):
        hw = hardware()
        conf = Path(tempfile.mkdtemp()) / "cu.conf"
        conf.write_text("BC250_WGP_MASKS=0x0f,0x0f,0x0f,0x0f\n")   # what setup-bc250.sh writes
        with mock.patch.object(bc250, "CU_CONF", conf), \
             mock.patch.object(bc250.Bc250Hardware, "tools", staticmethod(lambda: NONE)):
            status = hw.rpc_status()
        self.assertEqual(status["cu"]["activeCus"], 24)       # the file alone unlocks nothing
        self.assertFalse(status["cu"]["available"])
        with mock.patch.object(bc250, "CU_CONF", conf), \
             mock.patch.object(bc250.Bc250Hardware, "tools", staticmethod(lambda: ALL)):
            self.assertEqual(hw.rpc_status()["cu"]["activeCus"], 32)

    async def test_tests_refuse_without_tools(self):
        hw = hardware()
        with mock.patch.object(bc250.Bc250Hardware, "tools", staticmethod(lambda: NONE)):
            with self.assertRaises(RpcError):
                await hw.rpc_cu_unlock_test(60)
            with self.assertRaises(RpcError):
                await hw.rpc_auto_oc_test(90)

    async def test_oc_touches_only_what_exists(self):
        hw = hardware()
        actions = []

        async def helper(action):
            actions.append(action.split(":")[0])
        with mock.patch.object(bc250.Bc250Hardware, "tools",
                               staticmethod(lambda: {**NONE, "gpuGovernor": True})), \
             mock.patch.object(hw, "_run_helper", helper):
            await hw._apply_oc(bc250.OC_LADDER[1])
        self.assertEqual(actions, ["bc250-gpu-apply"])

    async def test_gpu_errors_from_the_journal(self):
        hw = hardware()
        log = "amdgpu 0000:01:00.0: amdgpu: ring gfx_0.0.0 timeout, signaled seq=1\nsomething else\n"
        with mock.patch.object(bc250.shutil, "which", lambda name: "/usr/bin/" + name), \
             mock.patch.object(bc250.procutil, "run", mock.AsyncMock(return_value=log)) as run:
            self.assertEqual(await hw._dmesg_gpu_errors(), 1)
        self.assertEqual(run.call_args[0][0][:2], ["journalctl", "-k"])

    async def test_guide_done(self):
        hw = hardware()
        with mock.patch.object(bc250.Bc250Hardware, "tools", staticmethod(lambda: NONE)):
            self.assertTrue(hw.rpc_guide_done(True)["guideDone"])


if __name__ == "__main__":
    unittest.main()
