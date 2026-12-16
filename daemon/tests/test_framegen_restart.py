"""B21: turning frame generation on from the guide restarts the game with it."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.rpc import RpcError  # noqa: E402
from test_framegen import make  # noqa: E402


class Launcher:
    def __init__(self, game_id):
        self.current = {"gameId": game_id}


class RestartTest(unittest.TestCase):
    def run_it(self, fg):
        return asyncio.run(fg.rpc_turn_on_and_restart())

    def test_turns_on_before_restarting(self):
        fg = make(Path(tempfile.mkdtemp()))
        fg.ctx.launcher = Launcher("epic:soulstorm")
        async def restart(game_id):
            self.assertEqual(fg.game_setting(game_id), "on")
            return {"ok": True}
        restart_game = mock.AsyncMock(side_effect=restart)
        fg.ctx.library = SimpleNamespace(rpc_restart=restart_game)
        self.assertEqual(self.run_it(fg), {"ok": True})
        restart_game.assert_awaited_once_with("epic:soulstorm")
        self.assertEqual(fg.game_setting("epic:soulstorm"), "on")

    def test_not_ready_changes_nothing(self):
        fg = make(Path(tempfile.mkdtemp()), with_dll=False)
        fg.ctx.launcher = Launcher("epic:soulstorm")
        with self.assertRaises(RpcError):
            self.run_it(fg)
        self.assertEqual(fg.game_setting("epic:soulstorm"), "default")

    def test_no_game(self):
        fg = make(Path(tempfile.mkdtemp()))
        with self.assertRaises(RpcError):
            self.run_it(fg)


if __name__ == "__main__":
    unittest.main()
