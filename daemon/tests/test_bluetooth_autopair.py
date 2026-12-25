"""Auto-pairing on the no-controller screen (system.py, _auto_pair_loop)."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from mudosd import system
from mudosd.rpc import RpcError

ADDR = "AA:BB:CC:DD:EE:FF"
PAD = {"address": ADDR, "name": "Xbox Wireless Controller", "isController": True, "connected": False}


def fake_system():
    sent = []
    ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda method, params: sent.append((method, params))))
    return system.System(ctx), sent


class Loop(unittest.TestCase):
    """The real loop on a made-up clock: every sleep and command only moves it."""

    def run_for(self, seconds, connect, unplugged=10**6, scan=None):
        sysm, sent = fake_system()
        clock = [1000.0]
        scans = []
        tries = []

        async def command(cmd, **_kw):
            if "scan" in cmd:
                scans.append(clock[0])
                took, code = scan(len(scans)) if scan else (5, 0)
                clock[0] += took
                if code:
                    raise system.procutil.CommandError(cmd, code, "Failed to start discovery")
            return "Powered: yes" if cmd[-1] == "show" and clock[0] < 1000 + unplugged else ""

        async def sleep(s):
            clock[0] += s
            if clock[0] > 1000 + seconds:
                raise asyncio.CancelledError

        async def devices():
            return [PAD]

        async def attempt(addr):
            tries.append(clock[0])
            clock[0] += 15
            await connect(len(tries))

        async def main():
            loop = SimpleNamespace(time=lambda: clock[0])
            with mock.patch.object(system.procutil, "run", command), \
                    mock.patch.object(system.asyncio, "sleep", sleep), \
                    mock.patch.object(system.asyncio, "get_running_loop", lambda: loop), \
                    mock.patch.object(sysm, "_bt_list_devices", devices), \
                    mock.patch.object(sysm, "rpc_bluetooth_connect", attempt):
                await sysm._auto_pair_loop()
        asyncio.run(main())
        return tries, sent

    def test_waits_longer_after_each_failure_and_says_so(self):
        async def fails(_n):
            raise RpcError("no answer")
        tries, sent = self.run_for(900, fails)
        gaps = [b - a for a, b in zip(tries, tries[1:])]
        self.assertGreaterEqual(gaps[0], 30)
        self.assertGreater(gaps[1], gaps[0])
        self.assertGreater(gaps[2], gaps[1])
        self.assertLess(max(gaps), 180)     # never given up on
        failed = [p for m, p in sent if m == "bluetooth.pairFailed"]
        self.assertEqual(len(failed), len(tries))
        self.assertEqual([p["retryIn"] for p in failed[:4]], [30, 60, 120, 120])
        self.assertEqual(failed[0]["name"], PAD["name"])
        self.assertNotIn("bluetooth.paired", [m for m, _p in sent])

    def test_a_success_starts_the_waits_again(self):
        async def second_works(n):
            if n != 2:
                raise RpcError("no answer")
        _tries, sent = self.run_for(300, second_works)
        waits = [p["retryIn"] for m, p in sent if m == "bluetooth.pairFailed"]
        self.assertEqual(waits[:3], [30, 30, 60])


    def test_an_adapter_that_goes_ends_the_search(self):
        async def fails(_n):
            raise RpcError("no answer")
        _tries, sent = self.run_for(300, fails, unplugged=60)
        self.assertEqual(sent[-1][0], "bluetooth.searchStopped")

    async def never(self, _n):
        raise RpcError("no answer")

    def test_a_scan_refused_again_and_again_ends_the_search(self):
        # The adapter says it is on, but every scan fails at once: both screens
        # said "Searching…" for ever.
        _tries, sent = self.run_for(300, self.never, scan=lambda _n: (0, 1))
        self.assertEqual([m for m, _p in sent].count("bluetooth.searchStopped"), 1)
        self.assertEqual(sent[-1][0], "bluetooth.searchStopped")

    def test_one_refused_scan_or_a_bad_exit_after_searching_does_not(self):
        for scan in (lambda n: (0, 1) if n % 3 else (5, 0), lambda _n: (5, 1)):
            _tries, sent = self.run_for(300, self.never, scan=scan)
            self.assertNotIn("bluetooth.searchStopped", [m for m, _p in sent])


class Search(unittest.IsolatedAsyncioTestCase):
    """Who asked for the search, and whether there is anything to search with."""

    def setUp(self):
        self.sysm, self.sent = fake_system()
        self.powered = "yes"
        self.gate = None

        async def command(cmd, **_kw):
            if self.gate and cmd[-1] == "on":
                await self.gate.wait()
            return f"Powered: {self.powered}" if cmd[-1] == "show" else ""

        async def loop():
            await asyncio.Event().wait()

        for patch in (mock.patch.object(system.procutil, "run", command),
                      mock.patch.object(system.shutil, "which", lambda _n: "/usr/bin/bluetoothctl"),
                      mock.patch.object(self.sysm, "_auto_pair_loop", loop)):
            patch.start()
            self.addCleanup(patch.stop)

    def searching(self):
        task = self.sysm._bt_autopair_task
        return bool(task and not task.done())

    async def test_no_power_is_not_a_search(self):
        self.powered = "no"
        self.assertFalse((await self.sysm.rpc_bluetooth_auto_pair(True, "screen"))["active"])
        self.assertFalse(self.searching())

    async def test_ends_when_neither_screen_wants_it(self):
        await self.sysm.rpc_bluetooth_auto_pair(True, "page")
        await self.sysm.rpc_bluetooth_auto_pair(True, "screen")
        await self.sysm.rpc_bluetooth_auto_pair(False, "screen")
        self.assertTrue(self.searching())
        await self.sysm.rpc_bluetooth_auto_pair(False, "page")
        self.assertFalse(self.searching())

    async def test_turned_off_while_the_adapter_wakes(self):
        self.gate = asyncio.Event()
        start = asyncio.create_task(self.sysm.rpc_bluetooth_auto_pair(True, "page"))
        await asyncio.sleep(0)
        await self.sysm.rpc_bluetooth_auto_pair(False, "page")
        self.gate.set()
        self.assertFalse((await start)["active"])
        self.assertFalse(self.searching())

    async def test_an_older_request_that_fails_leaves_the_newer_one(self):
        # Search, Stop, Search with an adapter slow to wake: the first one's
        # failure took the second one's place away.
        first = self.gate = asyncio.Event()
        older = asyncio.create_task(self.sysm.rpc_bluetooth_auto_pair(True, "page"))
        await asyncio.sleep(0)
        await self.sysm.rpc_bluetooth_auto_pair(False, "page")
        second = self.gate = asyncio.Event()
        newer = asyncio.create_task(self.sysm.rpc_bluetooth_auto_pair(True, "page"))
        await asyncio.sleep(0)
        self.powered = "no"
        first.set()
        self.assertFalse((await older)["active"])
        self.powered = "yes"
        second.set()
        self.assertTrue((await newer)["active"])
        self.assertTrue(self.searching())

    async def test_a_new_shell_starts_with_nobody_asking(self):
        await self.sysm.rpc_bluetooth_auto_pair(True, "page")
        self.sysm.forget_auto_pair()
        self.assertFalse(self.searching())


class Connect(unittest.TestCase):
    def connect(self, connected):
        sysm, _sent = fake_system()

        async def command(cmd, **_kw):
            return "Powered: yes" if cmd[-1] == "show" else ""

        async def devices():
            return [{**PAD, "connected": connected}]

        async def no_agent(*_a):
            return None

        with mock.patch.object(system.procutil, "run", command), \
                mock.patch.object(system.shutil, "which", lambda _n: "/usr/bin/bluetoothctl"), \
                mock.patch.object(system, "_start_bt_agent", no_agent), \
                mock.patch.object(sysm, "_bt_list_devices", devices):
            return asyncio.run(sysm.rpc_bluetooth_connect(ADDR))

    def test_not_connected_afterwards_is_a_failure(self):
        # Reported as paired, the controller was tried again at once, for ever.
        with self.assertRaises(RpcError):
            self.connect(False)
        self.assertTrue(self.connect(True)["devices"][0]["connected"])


if __name__ == "__main__":
    unittest.main()
