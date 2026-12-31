"""Finding a BC-250's spare graphics cores: the board as it is first, then each
spare WGP on top of the ones its own factory left on, faulty ones left out."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mudosd.hardware import bc250  # noqa: E402
from mudosd.rpc import RpcError  # noqa: E402
from test_bc250_guide import ALL, hardware  # noqa: E402

FACTORY = [0x1D, 0x1F, 0x0F, 0x1F]
HOT = "thermal limit reached (at or above 88 °C for 10 s, peak 90 °C)"
HANG = "GPU hang/reset detected in kernel log"


class Board(unittest.IsolatedAsyncioTestCase):
    """A board whose factory masks and faulty WGPs a test chooses."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        self.conf, self.factory_file, self.rollback = d / "cu.conf", d / "factory.json", d / "rollback.json"
        self.conf.write_text("BC250_WGP_MASKS=stock\n")
        self.factory = FACTORY
        self.faulty = [0, 0, 0, 0]
        self.reason = HANG
        self.events = []                 # helper actions and "stress", in order
        self.trials = []                 # the trial armed at each stress test
        self.refuse = None               # an action the helper fails
        self.hw = hardware()

        async def helper(action):
            self.events.append(action)
            if self.refuse and self.refuse(action):
                raise RpcError("the GPU did not answer")
            if action == "bc250-cu-factory":
                if self.factory is None:
                    raise RpcError("unknown")
                self.factory_file.write_text(json.dumps({"masks": self.factory}))
            elif action.startswith("bc250-cu-apply:"):
                self.conf.write_text(f"BC250_WGP_MASKS={action.split(':')[1]}\n")

        async def stress(duration, *, max_temp_c):
            self.events.append("stress")
            self.trials.append(json.loads(self.hw._trial_file.read_text()))
            on = bc250.parse_wgp_masks(self.hw._cu_setting()) or self.factory or [7] * 4
            bad = any(m & f for m, f in zip(on, self.faulty, strict=True))
            return (False, self.reason) if bad else (True, "")

        async def settle(*args):
            pass
        for p in (mock.patch.object(bc250, "CU_CONF", self.conf),
                  mock.patch.object(bc250, "CU_FACTORY_FILE", self.factory_file),
                  mock.patch.object(bc250, "ROLLBACK_FILE", self.rollback),
                  mock.patch.object(bc250.Bc250Hardware, "tools", staticmethod(lambda: ALL | {"coreUnlock": False})),
                  mock.patch.object(self.hw, "_run_helper", helper),
                  mock.patch.object(self.hw, "_stress_gpu_and_check", stress),
                  mock.patch.object(self.hw, "_settle", settle)):
            p.start()
            self.addCleanup(p.stop)

    async def unlock(self, target=""):
        await self.hw.rpc_cu_unlock_test(5, target)
        await self.hw._test_task
        return self.hw._test_state

    def applied(self):
        return [e.split(":")[1] for e in self.events if e.startswith("bc250-cu-apply:")]

    def now(self):
        return self.hw._cu_setting()

    async def test_the_board_is_checked_before_anything_is_applied(self):
        await self.unlock()
        first = self.events.index("stress")
        self.assertEqual(self.events[:first], [])
        self.assertEqual(self.events[first + 1], "bc250-cu-factory")
        self.assertEqual(self.trials[0]["rollback"], {"mask": "stock"})

    async def test_a_board_that_fails_as_it_is_is_left_alone(self):
        self.faulty = [1, 0, 0, 0]
        state = await self.unlock()
        self.assertFalse(state["passed"])
        self.assertEqual(self.events, ["stress"])
        self.assertIn("unchanged", state["summary"])
        self.assertFalse(self.hw._trial_file.exists())

    async def test_spares_go_on_top_of_the_factorys_own(self):
        state = await self.unlock()
        self.assertTrue(state["passed"])
        self.assertEqual(self.applied(), ["0x1f,0x1f,0x0f,0x1f", "0x1f,0x1f,0x1f,0x1f"])
        self.assertEqual(self.hw.rpc_status()["cu"]["activeCus"], 40)

    async def test_a_faulty_one_is_left_out_and_the_rest_used(self):
        self.faulty = [0x02, 0, 0, 0]
        state = await self.unlock()
        self.assertTrue(state["passed"])
        self.assertEqual(self.now(), "0x1d,0x1f,0x1f,0x1f")
        self.assertIn("38 of 40", state["summary"])
        self.assertIn("2 are faulty", state["summary"])
        # Back to what passed, before the next is tried without it.
        self.assertEqual(self.applied(), ["0x1f,0x1f,0x0f,0x1f", "stock", "0x1d,0x1f,0x1f,0x1f"])
        cu = self.hw.rpc_status()["cu"]
        self.assertEqual((cu["failed"], cu["factory"]), ("0x02,0x00,0x00,0x00", "0x1d,0x1f,0x0f,0x1f"))
        # The next run does not try it again.
        self.events.clear()
        self.assertTrue((await self.unlock())["passed"])
        self.assertEqual(self.applied(), [])

    async def test_no_step_turns_a_factory_core_off(self):
        self.factory = [0x1C, 0x0B, 0x15, 0x07]
        self.faulty = [0x01, 0x04, 0, 0x18]
        await self.unlock()
        for masks in map(bc250.parse_wgp_masks, self.applied()):
            for m, f in zip(masks or self.factory, self.factory, strict=True):
                self.assertEqual(m & f, f)
        self.assertEqual(self.now(), "0x1e,0x1b,0x1f,0x07")

    async def test_heat_stops_it_and_blames_no_core(self):
        self.faulty, self.reason = [0x02, 0, 0, 0], HOT
        state = await self.unlock()
        self.assertTrue(state["passed"])
        self.assertEqual(self.now(), "stock")
        self.assertEqual(self.hw._bad_wgps(), [0, 0, 0, 0])

    async def test_unknown_factory_masks_try_nothing(self):
        self.factory = None
        state = await self.unlock()
        self.assertFalse(state["passed"])
        self.assertEqual(self.applied(), [])
        self.assertIn("off and on", state["summary"])

    async def test_an_unlock_that_no_longer_passes_goes_back_to_stock(self):
        self.conf.write_text("BC250_WGP_MASKS=0x1f,0x1f,0x0f,0x1f\n")
        self.faulty = [0x02, 0, 0, 0]
        self.reason = HOT                     # the room, not the cores
        await self.unlock()
        self.assertEqual(self.applied(), [])
        self.reason = HANG
        self.assertFalse((await self.unlock())["passed"])
        self.assertEqual(self.applied(), ["stock"])

    async def test_a_core_the_console_hung_on_is_not_tried_again(self):
        self.factory_file.write_text(json.dumps({"masks": FACTORY}))
        self.rollback.write_text(json.dumps({"restored": {"mask": "stock"}, "trying": "0x1f,0x1f,0x0f,0x1f", "rolledBackAt": 5}))
        self.assertEqual(self.hw.rpc_status()["cu"]["failed"], "0x02,0x00,0x00,0x00")
        await self.unlock()
        self.assertEqual(self.applied(), ["0x1d,0x1f,0x1f,0x1f"])
        # Chosen by hand it passes: no longer faulty, and the old report does not bring it back.
        self.assertTrue((await self.unlock("0x1f,0x1f,0x1f,0x1f"))["passed"])
        self.assertEqual(self.hw._bad_wgps(), [0, 0, 0, 0])

    async def test_a_choice_is_kept_only_if_it_passes(self):
        await self.hw.rpc_cu_factory()        # as the page does before it offers any
        self.faulty = [0x02, 0, 0, 0]
        self.assertFalse((await self.unlock("0x1f,0x1f,0x0f,0x1f"))["passed"])
        self.assertEqual(self.now(), "stock")
        self.assertTrue((await self.unlock("0x15,0x1f,0x0f,0x01"))["passed"])
        self.assertEqual(self.now(), "0x15,0x1f,0x0f,0x01")
        self.assertEqual(self.trials[-1]["trying"], "0x15,0x1f,0x0f,0x01")
        self.assertTrue((await self.unlock("0x1d,0x1f,0x0f,0x1f"))["passed"])     # the factory's own: stock
        self.assertEqual(self.now(), "stock")

    async def test_choices_that_are_refused(self):
        self.factory_file.write_text(json.dumps({"masks": FACTORY}))
        for bad in ("0x00,0x1f,0x1f,0x1f", "0x3f,0x1f,0x1f,0x1f", "0x1f", "$(reboot)", "0x07,0x07,0x07,0x07"):
            with self.assertRaises(RpcError):
                await self.hw.rpc_cu_unlock_test(5, bad)
        self.assertEqual(self.events, [])

    async def test_the_old_stock_masks_are_stock(self):
        self.conf.write_text("BC250_WGP_MASKS=0x07,0x07,0x07,0x07\n")
        await self.hw.rpc_cu_factory()
        cu = self.hw.rpc_status()["cu"]
        self.assertEqual((cu["mask"], cu["stock"], cu["activeCus"]), ("0x1d,0x1f,0x0f,0x1f", True, 36))
        self.assertEqual(self.events, ["bc250-cu-factory"])

    async def test_the_way_back_failing_leaves_it_to_the_next_start(self):
        self.refuse = lambda action: action.startswith("bc250-cu-apply:")
        self.assertFalse((await self.unlock())["passed"])
        self.assertTrue(self.hw._trial_file.exists())
        self.assertEqual(json.loads(self.hw._trial_file.read_text())["rollback"], {"mask": "stock"})

    async def test_stopped(self):
        async def hang(*args, **kw):
            self.events.append("stress")
            await asyncio.sleep(3600 if len(self.applied()) else 0)
            return True, ""
        with mock.patch.object(self.hw, "_stress_gpu_and_check", hang):
            await self.hw.rpc_cu_unlock_test(5)
            while not self.applied() or self.events[-1] != "stress":
                await asyncio.sleep(0)
            self.hw._test_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await self.hw._test_task
        self.assertEqual(self.now(), "stock")
        self.assertFalse(self.hw._trial_file.exists())


if __name__ == "__main__":
    unittest.main()
