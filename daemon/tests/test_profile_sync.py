import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from mudosd import emulator_settings as profiles, profile_sync
from mudosd.saves import CloudSaves


class ProfileSyncFeedback(unittest.IsolatedAsyncioTestCase):
    async def test_unreachable_home_only_reports_existing_choices(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = SimpleNamespace(games=Path(folder), config=Path(folder))
            ctx = SimpleNamespace(paths=paths, rpc=Mock())
            cloud = SimpleNamespace(ctx=ctx, home=SimpleNamespace(on=True), _home_lock=asyncio.Lock())
            game = {"id": "romm:1", "title": "Test Game", "provider": "romm", "extra": {"system": "ps2"}}
            with patch.object(profile_sync, "sync", AsyncMock(side_effect=OSError("offline"))):
                await CloudSaves.sync_profile(cloud, game, False)
                ctx.rpc.notify.assert_not_called()
                profiles.settings(paths, "ps2", game["id"], "scale", value="2×")
                await CloudSaves.sync_profile(cloud, game, True)
                ctx.rpc.notify.assert_called_once_with("gameSettings.syncFailed", {
                    "gameId": "romm:1", "title": "Test Game",
                })
                self.assertEqual(profiles.settings(paths, "ps2", game["id"])[0]["value"], "2×")


@unittest.skipUnless(shutil.which("rclone"), "needs rclone")
class ProfileSync(unittest.IsolatedAsyncioTestCase):
    async def test_two_consoles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            remote = root / "remote"
            remote.mkdir()

            def console(name):
                base = root / name
                base.mkdir()
                conf = base / "rclone.conf"
                conf.write_text("[home]\ntype = local\n")
                paths = SimpleNamespace(games=base, config=base)
                home = SimpleNamespace(config=base / "ludusavi", rclone_conf=conf,
                                       _rclone_bin=lambda: "rclone", settings=lambda: {"folder": str(remote)})
                return SimpleNamespace(ctx=SimpleNamespace(paths=paths), home=home, snapshot=Mock())

            a, b = console("a"), console("b")
            game = {"id": "romm:1", "provider": "romm", "extra": {"system": "ps2"}}

            def change(c, action=""):
                return profiles.settings(c.ctx.paths, "ps2", game["id"], action)[0]["value"]

            self.assertEqual(change(a, "scale"), "2×")
            await profile_sync.sync(a, game, True)
            await profile_sync.sync(b, game, False)
            self.assertEqual(change(b), "2×")
            change(a, "reset")
            await profile_sync.sync(a, game, True)
            await profile_sync.sync(b, game, False)
            self.assertEqual(change(b), "1×")
            b.snapshot.assert_called_once()
            change(a, "scale")
            change(b, "aspect")
            await profile_sync.sync(a, game, True)
            with self.assertRaises(ValueError):
                await profile_sync.sync(b, game, True)
            self.assertEqual(change(b), "1×")
