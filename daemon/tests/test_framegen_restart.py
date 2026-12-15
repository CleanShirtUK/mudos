"""B21: turning frame generation on from the guide restarts the game with it."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import framegen  # noqa: E402
from mudosd.rpc import RpcError  # noqa: E402
from test_framegen import make  # noqa: E402


class Launcher:
    def __init__(self, game_id):
        self.current = {"gameId": game_id}
        self.quits = 0

    async def quit(self):
        self.quits += 1
        asyncio.get_running_loop().call_later(0.05, setattr, self, "current", None)


class RestartTest(unittest.TestCase):
    def run_it(self, fg):
        with mock.patch.object(framegen.asyncio, "sleep", new=fast_sleep):
            return asyncio.run(fg.rpc_turn_on_and_restart())

    def test_turns_on_quits_and_launches(self):
        fg = make(Path(tempfile.mkdtemp()))
        fg.ctx.launcher = Launcher("epic:soulstorm")
        launched = []

        async def launch(game_id):
            assert fg.ctx.launcher.current is None     # only after it closed
            launched.append(game_id)
            return {"ok": True}
        fg.ctx.library = SimpleNamespace(rpc_launch=launch)
        self.assertEqual(self.run_it(fg), {"ok": True})
        self.assertEqual(fg.ctx.launcher.quits, 1)
        self.assertEqual(launched, ["epic:soulstorm"])
        self.assertEqual(fg.game_setting("epic:soulstorm"), "on")

    def test_not_ready_changes_nothing(self):
        fg = make(Path(tempfile.mkdtemp()), with_dll=False)
        fg.ctx.launcher = Launcher("epic:soulstorm")
        with self.assertRaises(RpcError):
            self.run_it(fg)
        self.assertEqual(fg.ctx.launcher.quits, 0)
        self.assertEqual(fg.game_setting("epic:soulstorm"), "default")

    def test_no_game(self):
        fg = make(Path(tempfile.mkdtemp()))
        with self.assertRaises(RpcError):
            self.run_it(fg)


_real_sleep = asyncio.sleep


async def fast_sleep(t):
    await _real_sleep(min(t, 0.01))


if __name__ == "__main__":
    unittest.main()
