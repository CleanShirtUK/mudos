import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from mudosd import emulator_settings as profiles, profile_sync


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
