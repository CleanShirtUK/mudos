"""BC-250 processor speed (B1): stock is no overclock config; only
3,500-3,800 MHz is set (the overclock tool refuses anything below 3,500,
so those never applied); an old below-stock config reads as stock."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mudosd.hardware import bc250
from mudosd.rpc import RpcError


class CpuSpeedTest(unittest.TestCase):
    def hw(self):
        h = bc250.Bc250Hardware.__new__(bc250.Bc250Hardware)
        h._push = lambda: None
        h.rpc_status = lambda: {}
        return h

    def test_ladder_is_stock_or_3500(self):
        self.assertEqual(bc250.OC_LADDER[0]["cpuMhz"], 0)
        self.assertTrue(all(p["cpuMhz"] in (0, 3500) for p in bc250.OC_LADDER))

    def test_config_reading(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp, "oc.conf")
            self.assertEqual(bc250.parse_smu_conf(conf)["stock"], True)          # none: stock
            conf.write_text("[overclock]\nfrequency = 3000\nscale = -10\nmax_temperature = 80\n")
            old = bc250.parse_smu_conf(conf)
            self.assertEqual((old["stock"], old["stale"], old["freqMhz"]), (True, True, 3500))
            conf.write_text("[overclock]\nfrequency = 3500\nscale = -22\nmax_temperature = 80\n")
            oc = bc250.parse_smu_conf(conf)
            self.assertEqual((oc["stock"], oc["freqMhz"], oc["scale"]), (False, 3500, -22))

    def test_set(self):
        h, actions = self.hw(), []

        async def helper(action):
            actions.append(action)
        with mock.patch.object(h, "_run_helper", helper):
            asyncio.run(h.rpc_set_cpu_oc(0))
            asyncio.run(h.rpc_set_cpu_oc(3500, -16))
            with self.assertRaises(RpcError):
                asyncio.run(h.rpc_set_cpu_oc(3300, -16))
        self.assertEqual(actions, ["bc250-smu-stock", "bc250-smu-apply:3500:-16:80"])


if __name__ == "__main__":
    unittest.main()
