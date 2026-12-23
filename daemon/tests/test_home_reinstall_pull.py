"""After a reinstall there is no local copy to compare with: every file looks
new here, so the server's copy comes down instead of being called a conflict."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.saves import CloudSaves, SyncConflict

GAME = {"id": "epic:abc", "provider": "epic", "title": "Soulstorm", "extra": {"appName": "abc"}}
NAME = "Oddworld: Soulstorm Enhanced Edition"


class ReinstallPullTest(unittest.TestCase):
    def _cloud(self, tmp: Path, with_backup: bool):
        cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=tmp / "Games", config=tmp / "config")))
        state = {"homeName": NAME}
        cloud._state = lambda game_id: state
        cloud._set_state = lambda game_id, **kw: state.update(kw)
        cloud.snapshot = lambda game_id, files: None
        calls = []

        async def api(*args):
            calls.append(args)
            if args[:2] == ("backup", "--preview"):
                return {"games": {NAME: {"change": "New", "files": {"/p/save.odd": {}}}}}
            if args[:3] == ("cloud", "upload", "--preview"):
                return {"cloud": {"x": {"change": "Removed"}}}
            return {}

        async def checks(*commands):
            return [await api(*c) for c in commands]
        local = tmp / "Games/saves/home"
        local.mkdir(parents=True)
        if with_backup:
            (local / "Odd").mkdir()
            (local / "Odd/mapping.yaml").write_text(f'name: "{NAME}"\n')
        cloud.home = SimpleNamespace(on=True, local=local, api=api, checks=checks)
        return cloud, calls

    def test_no_local_copy_pulls_before_play(self):
        with tempfile.TemporaryDirectory() as t:
            cloud, calls = self._cloud(Path(t), with_backup=False)
            asyncio.run(cloud._home(GAME, "down", False))
            self.assertIn(("cloud", "download", "--force", NAME), calls)
            self.assertFalse(any(c[:2] == ("cloud", "upload") and "--force" in c for c in calls))

    def test_local_copy_both_changed_is_conflict(self):
        with tempfile.TemporaryDirectory() as t:
            cloud, _ = self._cloud(Path(t), with_backup=True)
            with self.assertRaises(SyncConflict):
                asyncio.run(cloud._home(GAME, "down", False))

    def test_no_local_copy_after_play_is_conflict(self):
        with tempfile.TemporaryDirectory() as t:
            cloud, _ = self._cloud(Path(t), with_backup=False)
            with self.assertRaises(SyncConflict):
                asyncio.run(cloud._home(GAME, "up", False))


class ConflictBeforePlayTest(unittest.TestCase):
    def _run(self, direction, quiet):
        sent = []
        cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=Path("/nonexistent"), config=Path("/nonexistent")),
                                           rpc=SimpleNamespace(notify=lambda m, p: sent.append((m, p)))))
        state = {"nocloud": True, "homeName": NAME}
        cloud._state = lambda game_id: state
        cloud._set_state = lambda game_id, **kw: state.update(kw)
        cloud.home = SimpleNamespace(on=True)

        async def conflict(game, direction, force):
            raise SyncConflict("both")
        cloud._home = conflict
        asyncio.run(cloud._run(GAME, direction, quiet=quiet))
        return cloud, sent

    def test_starting_game_asks(self):
        cloud, sent = self._run("down", quiet=False)
        self.assertTrue(cloud.in_conflict(GAME["id"]))
        self.assertEqual(sent[-1][0], "saves.conflict")
        self.assertTrue(sent[-1][1]["starting"])

    def test_sync_now_and_after_play_only_tell(self):
        for direction, quiet in (("down", True), ("up", False)):
            _, sent = self._run(direction, quiet)
            self.assertFalse(sent[-1][1]["starting"])


if __name__ == "__main__":
    unittest.main()
