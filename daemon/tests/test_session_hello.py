"""P2-26: a shell's first hello after a crash thaws a game it left frozen."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from mudosd.__main__ import Session


def _ctx(frozen: bool):
    launcher = SimpleNamespace(current={"gameId": "steam:1", "frozen": frozen}, state=lambda: {"gameId": "steam:1"},
                               set_session_env=lambda env: None, set_frozen=AsyncMock())
    return SimpleNamespace(launcher=launcher, jobs=SimpleNamespace(active=list), mode="desktop", profile="pc")


class FreshHello(unittest.TestCase):
    def test_fresh_shell_thaws_a_frozen_game(self):
        ctx = _ctx(frozen=True)
        asyncio.run(Session(ctx).rpc_hello(env={"DISPLAY": ":0"}, fresh=True))
        ctx.launcher.set_frozen.assert_awaited_once_with(False)

    def test_reconnect_or_preview_leaves_it(self):
        for kw in ({"fresh": False}, {"fresh": True, "readonly": True}):
            ctx = _ctx(frozen=True)
            asyncio.run(Session(ctx).rpc_hello(**kw))
            ctx.launcher.set_frozen.assert_not_awaited()
        ctx = _ctx(frozen=False)
        asyncio.run(Session(ctx).rpc_hello(fresh=True))
        ctx.launcher.set_frozen.assert_not_awaited()

    def test_console_session_gets_its_steam_client_back(self):
        async def hello(**kw):
            ctx = _ctx(frozen=False)
            ctx.mode = "console"
            steam = SimpleNamespace(restore_client=AsyncMock())
            ctx.library = SimpleNamespace(providers={"steam": steam})
            await Session(ctx).rpc_hello(**kw)
            await asyncio.sleep(0)
            return steam.restore_client.await_count
        self.assertEqual(asyncio.run(hello(fresh=True)), 1)
        self.assertEqual(asyncio.run(hello(fresh=False)), 0)
        self.assertEqual(asyncio.run(hello(fresh=True, readonly=True)), 0)


if __name__ == "__main__":
    unittest.main()
