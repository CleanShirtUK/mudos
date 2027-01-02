"""Desktop Steam handoff and game lifetime."""

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.launcher import Launcher
from mudosd.providers.steam_desktop import DesktopSteamProvider


class DesktopLaunchTests(unittest.IsolatedAsyncioTestCase):
    async def test_steam_game_uses_silent_handoff_and_tracks_game_exit(self):
        ctx = SimpleNamespace(mode="desktop", rpc=Mock(), db=Mock(), library=Mock(),
                              saves=SimpleNamespace(after=AsyncMock()))
        launcher = Launcher(ctx)
        game = {"id": "steam:620", "key": "620", "title": "Test", "extra": {"appId": "620"}}
        provider = DesktopSteamProvider(ctx)
        cmd = ["flatpak", "run", "com.valvesoftware.Steam"]
        with patch.object(provider, "_steam_cmd", return_value=cmd):
            spec = await provider.launch(game)
        launcher.begin_starting(game)
        sleep = asyncio.sleep
        with (patch("mudosd.launcher.asyncio.create_subprocess_exec", new_callable=AsyncMock) as spawn,
              patch("mudosd.launcher.asyncio.sleep", new_callable=AsyncMock),
              patch("mudosd.launcher._proc_has_needle", side_effect=[False, True, True, False])):
            await launcher.launch(game, spec)
            self.assertEqual(spawn.await_args.args, (*cmd, "-silent", "-nofriendsui", "-nochatui", "-applaunch", "620"))
            self.assertTrue(spawn.await_args.kwargs["start_new_session"])
            self.assertEqual(launcher.state()["state"], "running")
            for _ in range(100):
                if launcher.current is None:
                    break
                await sleep(0.01)
            self.assertIsNone(launcher.current)
            ctx.saves.after.assert_awaited_once_with(game["id"])

    async def test_cancel_detached_handoff_does_not_stop_host_client(self):
        launcher = Launcher(SimpleNamespace(rpc=Mock()))
        launcher.current = {"gameId": "steam:620", "state": "running", "detached": True}
        await launcher.quit()
        self.assertIsNone(launcher.state())
        launcher.ctx.rpc.notify.assert_called_once_with("game.state", None)
