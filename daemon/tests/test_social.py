"""Desktop social polling with the host Steam client."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.social import Social


class DesktopSocialTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.steam = Mock(spec=["_config"])
        self.steam._config.return_value = {"apiKey": "", "steamId": "1"}
        ctx = SimpleNamespace(mode="desktop", paths=SimpleNamespace(home=root, data=root),
                              library=SimpleNamespace(providers={"steam": self.steam}),
                              db=Mock(), rpc=Mock())
        ctx.db.games.return_value = []
        self.social = Social(ctx)
        self.social.networks = {"steam": self.social.networks["steam"]}
        self.addAsyncCleanup(self.social.close)

    async def test_watch_refreshes_after_initial_setup_and_matches_the_game(self):
        updated = asyncio.Event()
        self.social.ctx.rpc.notify.side_effect = lambda *_: updated.set()
        await self.social.rpc_overview()
        await asyncio.wait_for(updated.wait(), 2)
        self.assertEqual(self.social.overview()["networks"][0]["state"], "setup")
        self.steam._config.return_value = {"apiKey": "test", "steamId": "1"}
        self.social.ctx.db.games.return_value = [
            {"id": "steam:620", "provider": "steam", "installed": True, "extra": {"appId": "620"}}
        ]
        updated.clear()
        with patch("mudosd.social._get_public", side_effect=[
            {"friendslist": {"friends": [{"steamid": "2"}]}},
            {"response": {"players": [{"steamid": "2", "personaname": "Jules", "gameid": "620"}]}},
        ]):
            await self.social.rpc_watch()
            await asyncio.wait_for(updated.wait(), 2)
        view = self.social.overview()
        self.assertTrue(view["ready"])
        self.assertEqual(view["networks"][0]["state"], "ready")
        self.assertFalse(view["networks"][0]["chat"])
        player, = view["friends"]
        self.assertEqual((player["name"], player["state"], player["gameId"]), ("Jules", "ingame", "steam:620"))
        self.assertFalse(player["canChat"])
