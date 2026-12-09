import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.saves import CloudSaves, epic_save_path, gog_save_path

C = Path("/p/drive_c")
USER = C / "users/steamuser"


class PathTest(unittest.TestCase):
    def test_epic(self):
        self.assertEqual(epic_save_path("{AppData}/../LocalLow/Playtonic Ltd/Yooka-Laylee/Saves/", C, "/g", "acc"),
                         USER / "AppData/LocalLow/Playtonic Ltd/Yooka-Laylee/Saves")
        self.assertEqual(epic_save_path("{UserSavedGames}/Maker/{EpicID}", C, "/g", "acc"),
                         USER / "Saved Games/Maker/acc")
        self.assertEqual(epic_save_path("{InstallDir}/save", C, "/g/Game", "acc"), Path("/g/Game/save"))
        self.assertIsNone(epic_save_path("{Unknown}/x", C, "/g", "acc"))

    def test_gog(self):
        self.assertEqual(gog_save_path("<?APPLICATION_DATA_LOCAL_LOW?>/Team17/Overcooked2/Saves", C, "/g"),
                         USER / "AppData/LocalLow/Team17/Overcooked2/Saves")
        self.assertEqual(gog_save_path("<?INSTALL?>\\saves", C, "/g/Game"), Path("/g/Game/saves"))
        self.assertIsNone(gog_save_path("<?NOPE?>/x", C, "/g"))


class SnapshotTest(unittest.TestCase):
    def test_kept_aside_and_trimmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            saves = tmp / "save"
            saves.mkdir()
            (saves / "slot1").write_text("progress")
            cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=tmp / "Games", config=tmp / "config")))
            import mudosd.saves as mod
            stamps = iter(f"2026010{i}-000000" for i in range(9))
            real = mod.time.strftime
            mod.time.strftime = lambda fmt: next(stamps)
            try:
                for _ in range(7):
                    cloud.snapshot("epic:abc", [saves, tmp / "missing"])
            finally:
                mod.time.strftime = real
            kept = sorted((tmp / "Games/saves/snapshots/epic_abc").iterdir())
            self.assertEqual(len(kept), 5)
            self.assertEqual((kept[-1] / "0-save" / "slot1").read_text(), "progress")

    def test_nothing_to_keep(self):
        with tempfile.TemporaryDirectory() as tmp:
            cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=Path(tmp), config=Path(tmp))))
            cloud.snapshot("g", [Path(tmp) / "none"])
            self.assertFalse((Path(tmp) / "saves").exists())


if __name__ == "__main__":
    unittest.main()


class HomeServerTest(unittest.TestCase):
    def test_host_and_folder(self):
        from mudosd.homesaves import check_folder, check_host
        from mudosd.rpc import RpcError
        self.assertEqual(check_host("192.168.0.197"), ("192.168.0.197", 22))
        self.assertEqual(check_host(" nas.local:2222 "), ("nas.local", 2222))
        for bad in ("-oProxyCommand=x", "a b", "host;rm", ""):
            with self.assertRaises(RpcError):
                check_host(bad)
        self.assertEqual(check_folder("mudos-saves/"), "mudos-saves")
        self.assertEqual(check_folder("/srv/backups/saves"), "/srv/backups/saves")
        for bad in ("../etc", "a/$(x)", "", 'x"y'):
            with self.assertRaises(RpcError):
                check_folder(bad)
