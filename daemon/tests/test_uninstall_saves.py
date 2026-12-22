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

    def test_stale_synced_after_a_play_keeps(self):
        """P1-8: "synced" from the pre-play download, then a power-off: the
        upload is still owed, so the prefix stays."""
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            prefix, _, _ = self._layout(tmp)
            for state, game in (
                ({"state": "synced", "nocloud": True, "homeName": NAME, "uploadOwed": True}, GAME),
                ({"state": "synced", "nocloud": True, "homeName": NAME, "lastUpload": 100.0},
                 {**GAME, "last_played": 200.0}),
                ({"state": "synced", "nocloud": True, "homeName": NAME}, {**GAME, "last_played": 200.0}),
            ):
                cloud = self._cloud(tmp, state)
                self.assertEqual(asyncio.run(cloud.after_uninstall(game)), "kept", state)
                self.assertTrue(prefix.exists())

    def test_uploaded_after_last_play_removes_and_keeps_a_copy(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            prefix, _, _ = self._layout(tmp)
            users = prefix / "drive_c/users/steamuser/AppData"
            users.mkdir(parents=True)
            (users / "slot1.sav").write_text("progress")
            cloud = self._cloud(tmp, {"state": "synced", "nocloud": True, "homeName": NAME,
                                      "uploadOwed": False, "lastUpload": 300.0})
            self.assertEqual(asyncio.run(cloud.after_uninstall({**GAME, "last_played": 200.0})), "removed")
            self.assertFalse(prefix.exists())
            copies = list((tmp / "Games/saves/snapshots/epic_abc").rglob("slot1.sav"))
            self.assertEqual([c.read_text() for c in copies], ["progress"])

    def test_owed_flag_set_by_play_and_cleared_by_upload(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            store = {}
            cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=tmp / "Games", config=tmp / "config")))
            cloud._state = lambda gid: dict(store)
            cloud._set_state = lambda gid, **f: store.update(f) or dict(store)
            cloud.ctx.db = SimpleNamespace(game=lambda gid: dict(GAME, title="Odd"))
            cloud.service = lambda game: "epic"

            async def fake_epic(game, direction, force):
                return 1
            cloud._epic = fake_epic
            asyncio.run(cloud.before("epic:abc"))
            self.assertTrue(store["uploadOwed"])
            asyncio.run(cloud._run(GAME, "up"))
            self.assertFalse(store["uploadOwed"])
            self.assertGreater(store["lastUpload"], 0)
            store["uploadOwed"] = True
            asyncio.run(cloud.before("epic:abc", quiet=True))   # rpc_sync's: not a play
            self.assertTrue(store["uploadOwed"])

    def test_not_a_prefix_game(self):
        with tempfile.TemporaryDirectory() as t:
            cloud = self._cloud(Path(t), {"state": "synced"})
            self.assertEqual(asyncio.run(cloud.after_uninstall({"id": "steam:1", "provider": "steam", "extra": {}})), "")


if __name__ == "__main__":
    unittest.main()
