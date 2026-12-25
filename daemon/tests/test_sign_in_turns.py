"""Sign-ins started, cancelled and started again while the first is still starting."""

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.library import Library
from mudosd.rpc import RpcError


class Provider:
    id = "steam"
    name = "Steam"

    def __init__(self):
        self.started = self.pending = 0      # sign-ins begun, and still waiting for a phone
        self.go = asyncio.Event()

    async def sign_in_start(self):
        self.started += 1
        n = self.started
        await self.go.wait()
        self.pending += 1
        return SimpleNamespace(as_dict=lambda: {"url": f"code {n}"})

    async def sign_in_cancel(self):
        self.pending = 0

    client_qr_start = sign_in_start
    client_qr_cancel = sign_in_cancel


class SignInTurns(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.p = Provider()
        self.lib = Library.__new__(Library)
        self.lib._sign_in_turn, self.lib._sign_in_locks = {}, {}
        self.lib.provider = lambda _id: self.p

    async def both(self, check):
        for start, cancel in ((self.lib.rpc_sign_in, self.lib.rpc_cancel_sign_in),
                              (self.lib.rpc_client_sign_in_qr, self.lib.rpc_cancel_client_sign_in)):
            with self.subTest(start.__name__):
                self.p.__init__()
                await check(start, cancel)

    async def test_left_while_it_was_starting(self):
        async def check(start, cancel):
            first = asyncio.create_task(start("steam"))
            await asyncio.sleep(0)
            await cancel("steam")
            self.p.go.set()
            with self.assertRaises(RpcError):
                await first
            self.assertEqual(self.p.pending, 0)
        await self.both(check)

    async def test_started_again_only_the_last_one_stays(self):
        async def check(start, cancel):
            first = asyncio.create_task(start("steam"))
            await asyncio.sleep(0)
            again = [asyncio.create_task(start("steam")) for _ in range(3)]
            await asyncio.sleep(0)
            self.p.go.set()
            results = await asyncio.gather(first, *again, return_exceptions=True)
            self.assertEqual([isinstance(r, RpcError) for r in results], [True, True, True, False])
            self.assertEqual((self.p.started, self.p.pending), (2, 1))
        await self.both(check)


if __name__ == "__main__":
    unittest.main()
