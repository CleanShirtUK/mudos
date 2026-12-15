"""Uninstalling a Windows game clears its prefix and local save copy only
when its saves are safe elsewhere."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.saves import CloudSaves

GAME = {"id": "epic:abc", "provider": "epic", "extra": {"appName": "abc"}}
NAME = "Oddworld: Soulstorm Enhanced Edition"


class AfterUninstallTest(unittest.TestCase):
    def _cloud(self, tmp: Path, state: dict, home_on: bool = True) -> CloudSaves:
        cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=tmp / "Games", config=tmp / "config")))
        cloud._state = lambda game_id: state
        cloud.home = SimpleNamespace(on=home_on, local=tmp / "Games/saves/home")
        return cloud

    def _layout(self, tmp: Path):
        prefix = tmp / "Games/prefixes/epic-abc/drive_c"
        prefix.mkdir(parents=True)
        (prefix / "save.odd").write_text("x")
        backup = tmp / "Games/saves/home/Oddworld_ Soulstorm Enhanced Edition"
        backup.mkdir(parents=True)
        (backup / "mapping.yaml").write_text(f'---\nname: "{NAME}"\ndrives: {{}}\n')
        other = tmp / "Games/saves/home/Other"
        other.mkdir(parents=True)
        (other / "mapping.yaml").write_text("name: Other\n")
        return prefix.parent, backup, other

    def test_synced_home_save_cleared(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            prefix, backup, other = self._layout(tmp)
            cloud = self._cloud(tmp, {"state": "synced", "nocloud": True, "homeName": NAME, "homePending": False})
            self.assertEqual(asyncio.run(cloud.after_uninstall(GAME)), "removed")
            self.assertFalse(prefix.exists())
            self.assertFalse(backup.exists())
            self.assertTrue(other.exists())

    def test_upload_owed_keeps_everything(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            prefix, backup, _ = self._layout(tmp)
            cloud = self._cloud(tmp, {"state": "synced", "nocloud": True, "homeName": NAME, "homePending": True})
            self.assertEqual(asyncio.run(cloud.after_uninstall(GAME)), "kept")
            self.assertTrue(prefix.exists() and backup.exists())

    def test_failed_or_never_synced_keeps(self):
        for state in ({"state": "error", "nocloud": True, "homeName": NAME}, {}):
            with tempfile.TemporaryDirectory() as t:
                tmp = Path(t)
                prefix, _, _ = self._layout(tmp)
                cloud = self._cloud(tmp, state)
                self.assertEqual(asyncio.run(cloud.after_uninstall(GAME)), "kept", state)
                self.assertTrue(prefix.exists())

    def test_no_cloud_and_home_off_keeps(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            prefix, _, _ = self._layout(tmp)
            cloud = self._cloud(tmp, {"state": "synced", "nocloud": True}, home_on=False)
            self.assertEqual(asyncio.run(cloud.after_uninstall(GAME)), "kept")
            self.assertTrue(prefix.exists())

    def test_not_a_prefix_game(self):
        with tempfile.TemporaryDirectory() as t:
            cloud = self._cloud(Path(t), {"state": "synced"})
            self.assertEqual(asyncio.run(cloud.after_uninstall({"id": "steam:1", "provider": "steam", "extra": {}})), "")


if __name__ == "__main__":
    unittest.main()
