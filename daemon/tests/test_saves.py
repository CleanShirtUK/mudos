import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import patch

from fake_romm import RomM
from mudosd.providers.base import ProviderError
from mudosd.saves import CloudSaves, epic_save_path, gog_save_path

C = Path("/p/drive_c")
USER = C / "users/steamuser"


class CloudStatusTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = {"id": "steam:42", "provider": "steam", "key": "42", "installed": True, "extra": {}}
        self.settings = {}
        self.providers = {}
        self.ctx = SimpleNamespace(
            paths=SimpleNamespace(home=self.root, games=self.root / "Games", config=self.root / "config"),
            rpc=mock.Mock(), library=SimpleNamespace(providers=self.providers),
            db=SimpleNamespace(game=lambda _: self.game, setting=self.settings.get, set_setting=self.settings.__setitem__))
        self.cloud = CloudSaves(self.ctx)
        self.steam = self.root / ".local/share/Steam"
        self.cache = self.steam / "userdata/17/42/remotecache.vdf"

    async def status(self, provider="steam", **state):
        game_id = f"{provider}:42"
        self.game.update(id=game_id, provider=provider)
        self.settings[f"saves:{game_id}"] = state
        return await self.cloud.rpc_status(game_id)

    async def test_steam_fresh_install_and_cloud_list(self):
        self.assertEqual((await self.status())["state"], "automatic")
        empty = await self.status(state="empty")
        self.assertTrue(empty["automatic"])
        self.assertEqual(empty["state"], "empty")
        steam = SimpleNamespace(_json=mock.AsyncMock(return_value={"files": []}))
        self.providers["steam"] = steam
        result = await self.status()
        self.assertEqual(result["state"], "empty")
        self.assertEqual(result["files"], 0)
        self.assertTrue(result["automatic"])
        steam._json.return_value = {"files": [{"timestamp": 123}]}
        result = await self.status()
        self.assertEqual((result["state"], result["syncedAt"]), ("synced", 123))
        self.assertTrue(result["automatic"])

    async def test_steam_empty_remotecache_reports_empty(self):
        self.cache.parent.mkdir(parents=True)
        self.cache.write_text('"42" { }')
        result = await self.status()
        self.assertEqual((result["state"], result["syncedAt"], result["files"]), ("empty", 0, 0))

    async def test_steam_cache_is_live_and_never_authorizes_prefix_deletion(self):
        self.cache.parent.mkdir(parents=True)
        self.cache.write_text('"42" { "a" { "remotetime" "100" "syncstate" "1" } '
                              '"b" { "remotetime" "200" "syncstate" "1" } }')
        result = await self.status()
        self.assertEqual((result["state"], result["syncedAt"], result["files"]), ("synced", 200, 2))
        self.assertFalse(self.cloud.safe_elsewhere(self.game))
        for flag, expected in [('"dirty" "1"', "unsynced"), ('"syncstate" "2"', "unsynced"),
                               ('"localtime" "101"', "unsynced"), ('"conflict" "1"', "conflict")]:
            with self.subTest(flag=flag):
                self.cache.write_text('"42" { "a" { "remotetime" "100" ' + flag + ' } }')
                result = await self.status(state="synced", at=98)
                self.assertEqual((result["state"], result["syncedAt"]), (expected, 100))

    async def test_steam_selects_recent_account_and_respects_disabled_cloud(self):
        self.cache.parent.mkdir(parents=True)
        self.cache.write_text('"42" { "a" { "remotetime" "50" "syncstate" "1" } }')
        (self.steam / "userdata/18").mkdir()
        (self.steam / "config").mkdir()
        (self.steam / "config/loginusers.vdf").write_text('"users" { "76561197960265745" { "MostRecent" "1" } }')
        self.assertEqual((await self.status())["syncedAt"], 50)
        config = self.steam / "userdata/17/config/localconfig.vdf"
        config.parent.mkdir()
        config.write_text('"UserLocalConfigStore" { "Software" { "Valve" { "Steam" { "apps" { '
                          '"42" { "CloudEnabled" "0" } } } } } }')
        self.assertFalse((await self.status())["supported"])

    async def test_launcher_games_and_explicit_failures(self):
        for provider in ("xodus", "xbox", "ea", "ubisoft", "battlenet"):
            with self.subTest(provider=provider):
                result = await self.status(provider)
                self.assertTrue(result["supported"])
                self.assertTrue(result["automatic"])
                self.assertEqual(result["state"], "empty")
                self.assertEqual(result["syncedAt"], 0)
                await self.cloud.before(self.game["id"])
                await self.cloud.after(self.game["id"])
                self.assertEqual((await self.status(provider, **self.settings[f"saves:{self.game['id']}"]))["state"], "synced")
                await self.cloud.after(self.game["id"], returncode=1)
                crashed = self.settings[f"saves:{self.game['id']}"]
                self.assertEqual(crashed["state"], "unsynced")
                self.assertIn("did not close cleanly", crashed["message"])
                self.assertEqual((await self.status(provider, at=123))["state"], "synced")
                for state in ("conflict", "syncing", "error", "unsynced", "empty"):
                    result = await self.status(provider, state=state, at=100)
                    self.assertEqual((result["state"], result["syncedAt"]), (state, 100))
        # Xodus prefix with save files but no sync record reports unsynced + file count.
        pkg_dir = self.root / "Games/prefixes/xodus-42/pfx/drive_c/users/steamuser/AppData/Local/Packages/Game"
        pkg_dir.mkdir(parents=True)
        (pkg_dir / "save.dat").write_bytes(b"data")
        result = await self.status("xodus")
        self.assertEqual((result["state"], result["files"]), ("unsynced", 1))
        self.game["extra"]["hasCloudSave"] = False
        self.assertFalse((await self.status("ea"))["supported"])

    async def test_local_dirty_check_flags_newer_save_files(self):
        import os
        save_dir = self.root / "epic-saves"
        save_dir.mkdir(parents=True)
        save_file = save_dir / "slot1.sav"
        save_file.write_bytes(b"old")
        os.utime(save_file, (1000, 1000))
        clean = await self.status("epic", state="synced", at=1000, lastPaths=[str(save_dir)])
        self.assertEqual(clean["state"], "synced")
        os.utime(save_file, (1010, 1010))
        dirty = await self.status("epic", state="synced", at=1000, lastPaths=[str(save_dir)])
        self.assertEqual(dirty["state"], "unsynced")
        self.assertEqual(dirty["message"], "Local save changes pending upload")

    async def test_managed_clouds_keep_their_sync_results(self):
        self.game["extra"] = {"rom_id": 7, "system": "gba"}
        self.providers["emulation"] = SimpleNamespace(systems={"gba": SimpleNamespace(core="mgba")})
        for provider in ("epic", "gog", "romm", "local"):
            with self.subTest(provider=provider), mock.patch.object(self.cloud, "home", on=True):
                result = await self.status(provider, state="synced", at=321, homeName="Game")
                self.assertTrue(result["supported"])
                self.assertFalse(result["automatic"])
                self.assertEqual((result["state"], result["syncedAt"]), ("synced", 321))
                self.assertEqual((await self.status(provider, state="synced", homeName="Game"))["state"], "synced")
                self.assertEqual((await self.status(provider, state="conflict", at=321, homeName="Game"))["state"],
                                 "conflict")

    async def test_managed_clouds_report_pending_upload_even_with_previous_timestamp(self):
        for provider in ("epic", "gog"):
            result = await self.status(provider, state="synced", lastUpload=42, uploadOwed=True)
            self.assertEqual((result["state"], result["syncedAt"]), ("unsynced", 42))
        with mock.patch.object(self.cloud, "home", on=True):
            result = await self.status("local", state="synced", homeName="Game", homePending=True, at=123)
            self.assertEqual(result["state"], "unsynced")

    async def test_epic_and_gog_without_cloud_support(self):
        self.providers["epic"] = SimpleNamespace(_json=mock.AsyncMock(return_value={"game": {}}))
        self.game["extra"]["appName"] = "42"
        self.assertFalse((await self.status("epic"))["supported"])
        with mock.patch.object(self.cloud, "_gog_locations", return_value=[]):
            self.assertFalse((await self.status("gog"))["supported"])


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
                for n in range(7):
                    (saves / "slot1").write_text("progress" if n == 6 else str(n))
                    cloud.snapshot("epic:abc", [saves, tmp / "missing"])
            finally:
                mod.time.strftime = real
            kept = sorted((tmp / "Games/saves/snapshots/epic_abc").iterdir())
            self.assertEqual(len(kept), 5)
            self.assertEqual((kept[-1] / "0-save" / "slot1").read_text(), "progress")

    def test_same_second_snapshots_do_not_overwrite(self):
        """P2-9: two snapshots in one second get folders of their own."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            saves = tmp / "save"
            saves.mkdir()
            (saves / "slot1").write_text("before")
            cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=tmp / "Games", config=tmp / "config")))
            import mudosd.saves as mod
            real = mod.time.strftime
            mod.time.strftime = lambda fmt: "20260101-000000"
            try:
                cloud.snapshot("romm:1", [saves])
                (saves / "slot1").write_text("downloaded")
                cloud.snapshot("romm:1", [saves])
            finally:
                mod.time.strftime = real
            kept = sorted((tmp / "Games/saves/snapshots/romm_1").iterdir())
            self.assertEqual([k.name for k in kept], ["20260101-000000", "20260101-000000-01"])
            self.assertEqual((kept[0] / "0-save" / "slot1").read_text(), "before")

    def test_romm_download_snapshots_once_per_sync(self):
        """P2-9: several slots coming down take one snapshot, not one each."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cloud = CloudSaves(SimpleNamespace(paths=SimpleNamespace(games=tmp / "Games", config=tmp / "config")))
            stem = tmp / "saves/Game"
            stem.parent.mkdir(parents=True)
            (tmp / "saves/Game.srm").write_text("mine")
            (tmp / "saves/Game.rtc").write_text("mine")
            local = {"autosave": tmp / "saves/Game.srm", "autosave.rtc": tmp / "saves/Game.rtc"}
            romm = RomM()
            romm.put("theirs", "autosave", "Game.srm")
            romm.put("theirs", "autosave.rtc", "Game.rtc")
            snaps = []
            with patch.object(cloud, "_retro_files", return_value=(stem, local)), \
                    patch.object(cloud, "_romm_auth", return_value={"url": "http://romm.test", "token": "t"}), \
                    patch("mudosd.saves._http", romm.http), \
                    patch.object(cloud, "snapshot", side_effect=lambda g, f: snaps.append(list(f))):
                cloud._romm_sync({"id": "romm:1", "extra": {"rom_id": 1}}, "A", "down", True, {})
            self.assertEqual((local["autosave"].read_text(), local["autosave.rtc"].read_text()), ("theirs",) * 2)
            self.assertEqual(len(snaps), 1)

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


class RetroSavePathTest(unittest.TestCase):
    """RetroArch 1.22 sorted saves by core too (saves/145/mGBA/Apotris.srm),
    where save sync never looked: Apotris's score never reached RomM."""

    def _setup(self, tmp):
        games = Path(tmp) / "Games"
        rom_dir = games / "romm/gba/145"
        rom_dir.mkdir(parents=True)
        (rom_dir / "Apotris.gba").write_bytes(b"x" * 4096)
        (rom_dir / "WINDOWS_build.bat").write_bytes(b"x")
        saves = CloudSaves.__new__(CloudSaves)
        saves.ctx = SimpleNamespace(paths=SimpleNamespace(games=games))
        game = {"id": "romm:145", "provider": "romm", "install_path": str(rom_dir), "extra": {}}
        return saves, game, games / "saves/145"

    def test_save_in_a_core_folder_is_found_and_moved_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            (where / "mGBA").mkdir(parents=True)
            (where / "mGBA/Apotris.srm").write_bytes(b"score")
            stem, found = saves._retro_files(game)
            self.assertEqual(found, {"autosave": where / "Apotris.srm"})
            self.assertEqual((where / "Apotris.srm").read_bytes(), b"score")
            self.assertFalse((where / "mGBA/Apotris.srm").exists())

    def test_newer_copy_wins(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            (where / "mGBA").mkdir(parents=True)
            (where / "Apotris.srm").write_bytes(b"newer")
            (where / "mGBA/Apotris.srm").write_bytes(b"older")
            os.utime(where / "mGBA/Apotris.srm", (1000, 1000))
            stem, found = saves._retro_files(game)
            self.assertEqual(found["autosave"].read_bytes(), b"newer")

    def test_save_where_expected_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            game = {**game, "extra": {"rom_id": 145}}
            where.mkdir(parents=True)
            (where / "Apotris.srm").write_bytes(b"s")
            self.assertEqual(saves._retro_files(game)[1], {"autosave": where / "Apotris.srm"})

    def test_save_matched_case_insensitively(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            game = {**game, "extra": {"rom_id": 145}}
            where.mkdir(parents=True)
            (where / "apotris.SRM").write_bytes(b"s")
            (where / "Apotris2.srm").write_bytes(b"other")
            self.assertEqual(saves._retro_files(game)[1], {"autosave": where / "Apotris.srm"})
            self.assertEqual((where / "Apotris.srm").read_bytes(), b"s")
            self.assertNotIn("apotris.SRM", [p.name for p in where.iterdir()])

    def test_core_sorted_save_matched_case_insensitively(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            (where / "mGBA").mkdir(parents=True)
            (where / "mGBA/APOTRIS.srm").write_bytes(b"score")
            _stem, found = saves._retro_files(game)
            self.assertEqual(found, {"autosave": where / "Apotris.srm"})
            self.assertEqual((where / "Apotris.srm").read_bytes(), b"score")
            self.assertNotIn("APOTRIS.srm", [p.name for p in where.iterdir()])

    def test_unique_case_variant_normalized_and_download_writes_expected_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            game = {**game, "extra": {"rom_id": 145}}
            where.mkdir(parents=True)
            (where / "APOTRIS.srm").write_bytes(b"old")
            saves.snapshot = lambda _gid, _paths: None
            saves._romm_tell = lambda _device, _agreed: None
            saves._romm_done = lambda _plan, _done, _failed: None

            def fake_call(method, path, body=None, raw=False):
                if path == "/api/sync/negotiate":
                    return {
                        "session_id": 7,
                        "operations": [{
                            "slot": "autosave",
                            "save_id": 99,
                            "action": "download",
                            "file_name": "APOTRIS.srm",
                            "server_content_hash": __import__("hashlib").md5(b"from-cloud").hexdigest(),
                            "server_updated_at": "2026-01-01T00:00:00+00:00",
                        }],
                    }
                if path == "/api/saves/99/content":
                    return b"from-cloud"
                raise AssertionError(f"unexpected call: {method} {path}")

            saves._romm_call = fake_call
            done, _agreed = saves._romm_sync(game, "dev1", "down", True, {})
            self.assertEqual(done, 1)
            self.assertEqual([p.name for p in where.iterdir()], ["Apotris.srm"])
            self.assertEqual((where / "Apotris.srm").read_bytes(), b"from-cloud")

    def test_identical_case_variant_duplicates_are_consolidated(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            game = {**game, "extra": {"rom_id": 145}}
            where.mkdir(parents=True)
            (where / "Apotris.srm").write_bytes(b"same")
            (where / "APOTRIS.srm").write_bytes(b"same")
            (where / "apotris.SRM").write_bytes(b"same")
            _stem, found = saves._retro_files(game)
            self.assertEqual(found, {"autosave": where / "Apotris.srm"})
            self.assertEqual([p.name for p in where.iterdir()], ["Apotris.srm"])
            self.assertEqual((where / "Apotris.srm").read_bytes(), b"same")

        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            game = {**game, "extra": {"rom_id": 145}}
            where.mkdir(parents=True)
            (where / "APOTRIS.srm").write_bytes(b"same")
            (where / "apotris.srm").write_bytes(b"same")
            _stem, found = saves._retro_files(game)
            self.assertEqual(found, {"autosave": where / "Apotris.srm"})
            self.assertEqual([p.name for p in where.iterdir()], ["Apotris.srm"])

    def test_identical_different_extension_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            game = {**game, "extra": {"rom_id": 145}}
            where.mkdir(parents=True)
            (where / "Apotris.srm").write_bytes(b"same")
            (where / "Apotris.sav").write_bytes(b"same")
            _stem, found = saves._retro_files(game)
            self.assertEqual(found, {"autosave": where / "Apotris.sav"})
            self.assertEqual(sorted(p.name for p in where.iterdir()), ["Apotris.sav", "Apotris.srm"])

    def test_conflicting_case_variant_saves_still_raise(self):
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            game = {**game, "extra": {"rom_id": 145}}
            where.mkdir(parents=True)
            (where / "Apotris.srm").write_bytes(b"one")
            (where / "apotris.srm").write_bytes(b"two")
            with self.assertRaisesRegex(ProviderError, "two different saves"):
                saves._retro_files(game)
            self.assertEqual(sorted(p.name for p in where.iterdir()), ["Apotris.srm", "apotris.srm"])

    def test_core_migration_preserves_older_divergent_case_variant(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            (where / "mGBA").mkdir(parents=True)
            old = where / "APOTRIS.srm"
            new = where / "mGBA/Apotris.srm"
            old.write_bytes(b"older-top-level")
            new.write_bytes(b"newer-core-folder")
            os.utime(old, (1000, 1000))
            os.utime(new, (2000, 2000))
            with self.assertRaisesRegex(ProviderError, "two different saves"):
                saves._retro_files(game)
            self.assertEqual(old.read_bytes(), b"older-top-level")
            self.assertEqual(new.read_bytes(), b"newer-core-folder")

    def test_core_migration_never_unlinks_samefile_alias(self):
        import os
        from unittest.mock import patch
        from mudosd.saves import _normalize_case_variants

        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            (where / "mGBA").mkdir(parents=True)
            old = where / "APOTRIS.srm"
            new = where / "mGBA/Apotris.srm"
            old.write_bytes(b"same")
            new.write_bytes(b"same")
            os.utime(old, (1000, 1000))
            os.utime(new, (2000, 2000))
            # Simulate case-insensitive FS where APOTRIS.srm and Apotris.srm share identity.
            with patch("mudosd.saves._same_file", return_value=True):
                _stem, found = saves._retro_files(game)
            self.assertTrue(old.exists())
            self.assertTrue((where / "Apotris.srm").exists())
            self.assertEqual(found["autosave"].read_bytes(), b"same")

        with tempfile.TemporaryDirectory() as tmp:
            where = Path(tmp)
            canon = where / "Apotris.srm"
            alias = where / "APOTRIS.srm"
            canon.write_bytes(b"same")
            alias.write_bytes(b"same")
            with patch("mudosd.saves._same_file", return_value=True):
                chosen = _normalize_case_variants([canon, alias], canon)
            self.assertEqual(chosen, canon)
            self.assertTrue(canon.exists())
            self.assertTrue(alias.exists())

    def test_core_migration_skips_unlink_when_samefile_errors(self):
        import os
        from unittest.mock import patch
        from mudosd.saves import _normalize_case_variants

        with tempfile.TemporaryDirectory() as tmp:
            saves, game, where = self._setup(tmp)
            (where / "mGBA").mkdir(parents=True)
            old = where / "APOTRIS.srm"
            new = where / "mGBA/Apotris.srm"
            old.write_bytes(b"same")
            new.write_bytes(b"same")
            os.utime(old, (1000, 1000))
            os.utime(new, (2000, 2000))
            with patch("mudosd.saves.os.path.samefile", side_effect=OSError(5, "I/O error")):
                _stem, found = saves._retro_files(game)
            self.assertTrue(old.exists())
            self.assertTrue((where / "Apotris.srm").exists())
            self.assertEqual(found["autosave"].read_bytes(), b"same")

        with tempfile.TemporaryDirectory() as tmp:
            where = Path(tmp)
            canon = where / "Apotris.srm"
            alias = where / "APOTRIS.srm"
            canon.write_bytes(b"same")
            alias.write_bytes(b"same")
            with patch("mudosd.saves.os.path.samefile", side_effect=OSError(5, "I/O error")):
                chosen = _normalize_case_variants([canon, alias], canon)
            self.assertEqual(chosen, canon)
            self.assertTrue(canon.exists())
            self.assertTrue(alias.exists())

    def test_retroarch_config_turns_core_sorting_off(self):
        import inspect
        from mudosd.providers import emulation
        src = inspect.getsource(emulation.EmulationProvider._retroarch_config)
        self.assertIn('"sort_savefiles_enable": "false"', src)
        self.assertIn('"sort_savestates_enable": "false"', src)


class FlycastMemoryCardTest(unittest.TestCase):
    """Flycast kept one memory card for every Dreamcast game in the BIOS
    folder, where save sync never looked: Crazy Taxi's save stayed local."""

    def test_per_game_card_is_synced_as_its_own_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            games = Path(tmp) / "Games"
            rom_dir = games / "romm/dreamcast/2106"
            rom_dir.mkdir(parents=True)
            (rom_dir / "Crazy Taxi.chd").write_bytes(b"x" * 100)
            where = games / "saves/2106"
            where.mkdir(parents=True)
            (where / "Crazy Taxi.A1.bin").write_bytes(b"card")
            (where / "Crazy Taxi.txt").write_bytes(b"not a save")
            saves = CloudSaves.__new__(CloudSaves)
            saves.ctx = SimpleNamespace(paths=SimpleNamespace(games=games))
            game = {"id": "romm:2106", "provider": "romm", "install_path": str(rom_dir), "extra": {}}
            self.assertEqual(saves._retro_files(game)[1], {"autosave.A1.bin": where / "Crazy Taxi.A1.bin"})

    def test_card_named_after_the_product_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            games = Path(tmp) / "Games"
            rom_dir = games / "romm/dreamcast/2106"
            rom_dir.mkdir(parents=True)
            (rom_dir / "Crazy Taxi.chd").write_bytes(b"x")
            where = games / "saves/2106"
            where.mkdir(parents=True)
            (where / "MK-51035.A1.bin").write_bytes(b"card")
            saves = CloudSaves.__new__(CloudSaves)
            saves.ctx = SimpleNamespace(paths=SimpleNamespace(games=games))
            game = {"id": "romm:2106", "provider": "romm", "install_path": str(rom_dir), "extra": {}}
            self.assertEqual(saves._retro_files(game)[1], {"autosave.A1.bin": where / "MK-51035.A1.bin"})

    def test_slots(self):
        from mudosd.saves import _retro_slot
        self.assertEqual(_retro_slot(".srm"), "autosave")
        self.assertEqual(_retro_slot(".RTC"), "autosave.rtc")
        self.assertEqual(_retro_slot(".A1.bin"), "autosave.A1.bin")
        self.assertIsNone(_retro_slot(".bin"))
        self.assertIsNone(_retro_slot(".E1.bin"))

    def test_core_options_set_and_others_kept(self):
        from mudosd.providers.emulation import set_core_options
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            opt = home / "config/Flycast/Flycast.opt"
            opt.parent.mkdir(parents=True)
            opt.write_text('reicast_per_content_vmus = "disabled"\nreicast_internal_resolution = "1280x960"\n')
            set_core_options("flycast", home)
            text = opt.read_text()
            self.assertIn('reicast_per_content_vmus = "VMU A1"', text)
            self.assertIn('reicast_internal_resolution = "1280x960"', text)
            self.assertNotIn("disabled", text)
            set_core_options("mgba", home)       # no options wanted: nothing written
            self.assertFalse((home / "config/mGBA").exists())

    def test_core_options_file_made_if_missing(self):
        from mudosd.providers.emulation import set_core_options
        with tempfile.TemporaryDirectory() as tmp:
            set_core_options("flycast", Path(tmp))
            self.assertEqual((Path(tmp) / "config/Flycast/Flycast.opt").read_text(),
                             'reicast_per_content_vmus = "VMU A1"\n')

    def test_first_card_starts_from_the_shared_one(self):
        from mudosd.providers.emulation import adopt_shared_vmu
        with tempfile.TemporaryDirectory() as tmp:
            bios, saves = Path(tmp) / "bios", Path(tmp) / "saves"
            (bios / "dc").mkdir(parents=True)
            (bios / "dc/vmu_save_A1.bin").write_bytes(b"shared")
            rom = Path(tmp) / "romm/dreamcast/2106/Crazy Taxi.chd"
            adopt_shared_vmu(bios, saves, rom)
            card = saves / "2106/Crazy Taxi.A1.bin"
            self.assertEqual(card.read_bytes(), b"shared")
            card.write_bytes(b"mine")
            adopt_shared_vmu(bios, saves, rom)    # never over a card the game has
            self.assertEqual(card.read_bytes(), b"mine")

    def test_no_copy_once_flycast_renamed_the_card(self):
        from mudosd.providers.emulation import adopt_shared_vmu
        with tempfile.TemporaryDirectory() as tmp:
            bios, saves = Path(tmp) / "bios", Path(tmp) / "saves"
            (bios / "dc").mkdir(parents=True)
            (bios / "dc/vmu_save_A1.bin").write_bytes(b"shared, older")
            (saves / "2106").mkdir(parents=True)
            (saves / "2106/MK-51035.A1.bin").write_bytes(b"the game's newer card")
            adopt_shared_vmu(bios, saves, Path(tmp) / "romm/dreamcast/2106/Crazy Taxi.chd")
            self.assertEqual(sorted(p.name for p in (saves / "2106").iterdir()), ["MK-51035.A1.bin"])


class ZippedRomChecksumTest(unittest.TestCase):
    def test_inner_rom(self):
        import hashlib, zipfile
        from mudosd.providers.romm import _zip_holds
        with tempfile.TemporaryDirectory() as tmp:
            z = Path(tmp) / "game.zip"
            with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
                f.writestr("Game (USA).nes", b"rom bytes" * 100)
            self.assertTrue(_zip_holds(z, hashlib.sha1(b"rom bytes" * 100).hexdigest()))
            self.assertFalse(_zip_holds(z, "0" * 40))
            plain = Path(tmp) / "game.nes"
            plain.write_bytes(b"x")
            self.assertFalse(_zip_holds(plain, hashlib.sha1(b"x").hexdigest()))


class PickBootTest(unittest.TestCase):
    """RomM's .m3u for a multi-file bundle is not a playlist of discs."""

    def _system(self, exts):
        from types import SimpleNamespace
        return SimpleNamespace(extensions=exts, emulator={})

    def test_bundle_m3u_is_skipped(self):
        import tempfile
        from pathlib import Path
        from mudosd.providers.romm import pick_boot
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "tools").mkdir()
            for name in ("tools/base.gba", "Game.gba", "build.sh"):
                (d / name).write_bytes(b"x")
            (d / "Game.m3u").write_text("tools/base.gba\nGame.gba\nbuild.sh\n")
            roms = sorted(p for p in d.rglob("*") if p.is_file())
            self.assertEqual(pick_boot(self._system(["gba"]), roms).name, "Game.gba")

    def test_disc_m3u_is_used(self):
        import tempfile
        from pathlib import Path
        from mudosd.providers.romm import pick_boot
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for name in ("Disc 1.chd", "Disc 2.chd"):
                (d / name).write_bytes(b"x")
            (d / "Game.m3u").write_text("Disc 1.chd\nDisc 2.chd\n")
            roms = sorted(p for p in d.iterdir())
            self.assertEqual(pick_boot(self._system(["pbp"]), roms).name, "Game.m3u")

    def test_bundle_files_stay_playable(self):
        import tempfile
        from pathlib import Path
        from mudosd.providers.emulation import _games_in
        from mudosd.providers.romm import pick_boot
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); (d / "tools").mkdir()
            for name in ("tools/base.gba", "Game.gba", "build.sh"):
                (d / name).write_bytes(b"x")
            (d / "Game.m3u").write_text("tools/base.gba\nGame.gba\nbuild.sh\n")
            self.assertEqual(pick_boot(self._system(["gba"]), _games_in(d)).name, "Game.gba")


class ResumeDownloadTest(unittest.TestCase):
    """A RomM download stopped part way carries on from its .part, but only
    while the server's file is the same one (If-Range on its ETag)."""

    def _serve(self, body, etag, seen):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                rng, cond = self.headers.get("Range"), self.headers.get("If-Range")
                seen.append((rng, cond))
                start = int(rng[6:-1]) if rng and cond == etag else 0
                self.send_response(206 if start else 200)
                self.send_header("ETag", etag)
                self.send_header("Content-Length", str(len(body) - start))
                self.end_headers()
                self.wfile.write(body[start:])

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def _fetch(self, server, d, sha1=""):
        import urllib.request
        from pathlib import Path
        from types import SimpleNamespace
        from mudosd.providers.romm import RommProvider
        url = f"http://127.0.0.1:{server.server_port}"
        fake = SimpleNamespace(_request=lambda path: urllib.request.Request(url + path))
        job = SimpleNamespace(total=0, update=lambda **k: None)
        return RommProvider._download(fake, "/f", Path(d) / "game.bin", job, sha1)

    def test_resumes_same_file(self):
        import hashlib, tempfile
        from pathlib import Path
        body, seen = bytes(range(256)) * 4096, []
        server = self._serve(body, '"v1"', seen)
        try:
            with tempfile.TemporaryDirectory() as d:
                Path(d, "game.bin.part").write_bytes(body[:300000])
                Path(d, "game.bin.part.tag").write_text('"v1"')
                got = self._fetch(server, d, hashlib.sha1(body).hexdigest())
                self.assertEqual(got.read_bytes(), body)
                self.assertFalse(Path(d, "game.bin.part.tag").exists())
            self.assertEqual(seen, [("bytes=300000-", '"v1"')])
        finally:
            server.shutdown()

    def test_changed_file_starts_over(self):
        import tempfile
        from pathlib import Path
        body, seen = bytes(reversed(range(256))) * 4096, []
        server = self._serve(body, '"v2"', seen)
        try:
            with tempfile.TemporaryDirectory() as d:
                Path(d, "game.bin.part").write_bytes(b"x" * 300000)
                Path(d, "game.bin.part.tag").write_text('"v1"')
                self.assertEqual(self._fetch(server, d).read_bytes(), body)
        finally:
            server.shutdown()

    def test_cut_short_keeps_part_then_resumes(self):
        """The server ends the transfer early (no error, just fewer bytes than
        it said): the .part stays, and the next try carries on from it."""
        import tempfile, threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from pathlib import Path
        from mudosd.providers.romm import _Interrupted
        body, seen, cut = bytes(range(256)) * 4096, [], [200000]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                rng, cond = self.headers.get("Range"), self.headers.get("If-Range")
                seen.append((rng, cond))
                start = int(rng[6:-1]) if rng and cond == '"v1"' else 0
                self.send_response(206 if start else 200)
                self.send_header("ETag", '"v1"')
                self.send_header("Content-Length", str(len(body) - start))
                self.end_headers()
                end = cut.pop() if cut else len(body)
                self.wfile.write(body[start:end])
                self.close_connection = True

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                with self.assertRaises(_Interrupted):
                    self._fetch(server, d)
                self.assertEqual(Path(d, "game.bin.part").stat().st_size, 200000)
                self.assertEqual(self._fetch(server, d).read_bytes(), body)
            self.assertEqual(seen, [(None, None), ("bytes=200000-", '"v1"')])
        finally:
            server.shutdown()

    def test_no_tag_no_resume(self):
        import tempfile
        from pathlib import Path
        body, seen = b"abc" * 100000, []
        server = self._serve(body, '"v1"', seen)
        try:
            with tempfile.TemporaryDirectory() as d:
                Path(d, "game.bin.part").write_bytes(b"x" * 1000)
                self.assertEqual(self._fetch(server, d).read_bytes(), body)
            self.assertEqual(seen, [(None, None)])
        finally:
            server.shutdown()


class GogLauncherTest(unittest.TestCase):
    """A GOG game whose primary task is a settings launcher starts its own exe."""

    def test_skips_launcher(self):
        import json, tempfile
        from pathlib import Path
        from mudosd.providers.gog import skip_launcher
        with tempfile.TemporaryDirectory() as d:
            info = {"playTasks": [
                {"isPrimary": True, "name": "Game", "path": "launcher.EXE", "category": "game", "type": "FileTask"},
                {"name": "Game", "path": "bin/game.exe", "category": "game", "type": "FileTask"},
                {"name": "Readme", "path": "readme.txt", "category": "document", "type": "FileTask"}]}
            Path(d, "goggame-1.info").write_text(json.dumps(info))
            self.assertEqual(skip_launcher(Path(d), "1"), 1)
            info["playTasks"][0]["path"] = "game.exe"
            Path(d, "goggame-1.info").write_text(json.dumps(info))
            self.assertIsNone(skip_launcher(Path(d), "1"))
