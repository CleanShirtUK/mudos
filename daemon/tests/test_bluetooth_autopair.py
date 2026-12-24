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

    def run_for(self, seconds, connect):
        sysm, sent = fake_system()
        clock = [1000.0]
        tries = []

        async def command(cmd, **_kw):
            clock[0] += 5 if "scan" in cmd else 0
            return ""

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
