"""When it is not certain which save is newer, neither is overwritten: the
player is asked. Every route, against in-memory stand-ins for Ludusavi with a
home server, legendary with Epic's cloud, and RomM."""
import asyncio
import errno
import os
import shutil
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fake_romm import RomM as RomMServer
from mudosd.providers.base import ProviderError
from mudosd.rpc import RpcError
from mudosd.saves import CloudSaves, SyncConflict, _md5


class Case(unittest.TestCase):
    provider = "epic"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.state = {}
        self.game = {"id": f"{self.provider}:1", "key": "1", "title": "G", "provider": self.provider, "installed": True,
                     "install_path": "/g", "extra": {"appName": "1", "rom_id": 1}}
        self.library = SimpleNamespace(providers={}, _check_not_changing=lambda _g: None)
        self.running = None
        self.saves = CloudSaves(SimpleNamespace(
            paths=SimpleNamespace(games=self.dir / "Games", config=self.dir / "config"), rpc=mock.Mock(),
            launcher=SimpleNamespace(state=lambda: self.running), library=self.library,
            db=SimpleNamespace(setting=lambda k, d=None: self.state.get(k, d), set_setting=self.state.__setitem__,
                               game=lambda _i: self.game)))
        self.save = self.dir / "live/slot1"
        self.save.parent.mkdir()

    def here(self, text=None):
        if text is not None:
            self.save.write_text(text)
        return self.save.read_text() if self.save.exists() else None

    def copies(self):
        return [p.read_text() for p in (self.dir / "Games/saves/snapshots").rglob("*slot1*")]


class HomeServer(Case):
    """Ludusavi: a local backup beside the live saves, and the server's copy."""

    def setUp(self):
        super().setUp()
        self.server, self.fails = None, ""
        self.saves.home = SimpleNamespace(api=self.api, checks=self.checks, local=self.dir / "Games/saves/home")
        self.saves._home_name = mock.AsyncMock(return_value="G")
        self.saves._home_prefix = lambda _g: []

    def backup(self, text=None):
        path = self.saves.home.local / "G/slot1"
        if text is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            (path.parent / "mapping.yaml").write_text("name: G\n")
            path.write_text(text)
        return path.read_text() if path.exists() else None

    async def api(self, *args):
        what = args[1] if args[0] == "cloud" else args[0]
        if "--preview" not in args and self.fails.startswith(what):
            if what == "restore":
                self.here("half")
            if self.fails.endswith("slow"):
                await asyncio.sleep(60)
            return {"errors": {"cloudSyncFailed": {}}}
        if args[:3] == ("cloud", "upload", "--preview"):
            return {"cloud": {"slot1": {}} if self.server not in (None, self.backup()) else {}}
        if what == "upload":
            self.server = self.backup()
        elif what == "download":
            self.backup(self.server)
        elif what == "restore":
            self.here(self.backup())
        elif "--preview" not in args:
            self.backup(self.here())
        if self.here() is None:
            return {"games": {}}
        change = "Same" if self.here() == self.backup() else "New" if self.backup() is None else "Different"
        return {"games": {"G": {"change": change, "files": {str(self.save): {}}}}}

    async def checks(self, *commands):
        return [await self.api(*c) for c in commands]

    def sync(self, direction="up", force=False, timeout=None):
        async def go():
            await asyncio.wait_for(self.saves._home(self.game, direction, force), timeout)
        asyncio.run(go())

    def assert_asked(self, here, server):
        for direction in ("down", "up"):
            with self.assertRaises(SyncConflict):
                self.sync(direction)
            self.assertEqual((self.here(), self.server), (here, server))

    def agreed(self):
        self.here("1h")
        self.sync()
        self.assertEqual(self.server, "1h")

    def test_one_side_changed(self):
        self.agreed()
        self.here("2h")
        self.sync()
        self.assertEqual(self.server, "2h")
        self.server = "3h"
        self.sync("down")
        self.assertEqual(self.here(), "3h")
        self.assertEqual(self.copies(), ["2h"])

    def test_download_failed_or_too_slow_then_played(self):
        for fails, error in (("download", ProviderError), ("download slow", TimeoutError),
                             ("restore", ProviderError), ("restore slow", TimeoutError)):
            with self.subTest(fails):
                self.agreed()
                self.server, self.fails = "2h there", fails
                with self.assertRaises(error):
                    self.sync("down", timeout=0.2)
                self.assertEqual((self.here(), self.backup()), ("1h", "1h"))
                self.fails = ""
                self.here("9h here")
                self.assert_asked("9h here", "2h there")
                self.sync("down", force=True)
                self.assertEqual(self.here(), "2h there")
                self.assertIn("9h here", self.copies())
                self.server = None
                self.save.unlink()
                self.backup("")

    def test_upload_failed_then_another_console_played(self):
        self.agreed()
        self.here("5h here")
        self.fails = "upload"
        with self.assertRaises(ProviderError):
            self.sync()
        self.fails, self.server = "", "8h there"
        self.assert_asked("5h here", "8h there")

    def test_upload_failed_and_nobody_else_played(self):
        self.agreed()
        self.here("5h here")
        self.fails = "upload"
        with self.assertRaises(ProviderError):
            self.sync()
        self.fails = ""
        self.sync()
        self.assertEqual(self.server, "5h here")

    def test_nothing_to_tell_by(self):
        self.here("5h here")
        self.server = "8h there"
        self.assert_asked("5h here", "8h there")

    def test_new_console_or_saves_gone(self):
        self.server = "8h there"
        self.sync("down")
        self.assertEqual(self.here(), "8h there")
        self.save.unlink()
        self.sync("down")
        self.assertEqual(self.here(), "8h there")

    def test_state_left_by_an_older_release(self):
        self.here("9h here")
        self.backup("2h there")
        self.server = "2h there"
        self.state["saves:epic:1"] = {"homeRestoreOwed": True}
        self.assert_asked("9h here", "2h there")
        self.backup("9h here")
        self.state["saves:epic:1"] = {"homePending": True}
        self.assert_asked("9h here", "2h there")

    def test_power_cut_during_a_download(self):
        self.agreed()
        self.saves._keep_agreed("G")
        self.backup(None)
        self.backup("half")
        self.server = "2h there"
        self.sync("down")
        self.assertEqual((self.here(), self.backup()), ("2h there", "2h there"))
        self.assertFalse(self.saves._agreed_copy("G").exists())

    def test_sync_killed_before_cleanup_does_not_ask(self):
        # First sync completed, killed right before _drop_agreed (empty kept copy).
        self.here("1h")
        self.backup("1h")
        self.server = "1h"
        self.saves._agreed_copy("G").mkdir(parents=True)
        self.sync("down")
        self.assertEqual((self.here(), self.backup(), self.server), ("1h", "1h", "1h"))
        self.assertFalse(self.saves._agreed_copy("G").exists())

        # Later sync completed (all three hold "2h"), killed right before _drop_agreed.
        self.saves._keep_agreed("G")  # keeps old "1h"
        self.here("2h")
        self.backup("2h")
        self.server = "2h"
        self.sync("down")
        self.assertEqual((self.here(), self.backup(), self.server), ("2h", "2h", "2h"))
        self.assertFalse(self.saves._agreed_copy("G").exists())

        # Mid-upload kill (server still holds "1h"): must restore old backup and upload.
        self.saves._keep_agreed("G")  # keeps "2h"
        self.here("3h")
        self.backup("3h")
        self.sync("up")
        self.assertEqual((self.here(), self.backup(), self.server), ("3h", "3h", "3h"))
        self.assertFalse(self.saves._agreed_copy("G").exists())

        # Mid-download kill (live still holds "3h", backup has "4h"): must restore old backup and re-download.
        self.saves._keep_agreed("G")  # keeps "3h"
        self.here("3h")
        self.backup("4h")
        self.server = "4h"
        self.sync("down")
        self.assertEqual((self.here(), self.backup(), self.server), ("4h", "4h", "4h"))
        self.assertFalse(self.saves._agreed_copy("G").exists())

        # Mid-restore kill (live is half-written, backup has "5h"): must restore old backup and ask.
        self.saves._keep_agreed("G")  # keeps "4h"
        self.here("half")
        self.backup("5h")
        self.server = "5h"
        self.assert_asked("half", "5h")
        self.assertEqual(self.backup(), "4h")
        self.assertFalse(self.saves._agreed_copy("G").exists())

    def test_sync_killed_before_cleanup_offline_keeps_backup(self):
        self.agreed()
        self.saves._keep_agreed("G")  # keeps old "1h"
        self.here("2h")
        self.backup("2h")
        self.server = "2h"
        real_checks = self.checks

        async def offline(*commands):
            return [{"errors": {"cloudSyncFailed": {}}} for _ in commands]

        self.saves.home.checks = offline
        with self.assertRaises(ProviderError):
            self.sync("down")
        self.assertEqual(self.backup(), "2h")
        self.assertTrue(self.saves._agreed_copy("G").is_dir())
        self.saves.home.checks = real_checks
        self.sync("down")
        self.assertEqual((self.here(), self.backup(), self.server), ("2h", "2h", "2h"))
        self.assertFalse(self.saves._agreed_copy("G").exists())

    def test_resolving_waits_for_the_game_to_end(self):
        self.running = {"gameId": "epic:1"}
        with self.assertRaisesRegex(RpcError, "Quit the game"):
            asyncio.run(self.saves.rpc_resolve("epic:1", "cloud"))

    def test_no_sync_when_it_cannot_be_written_down(self):
        self.here("5h")
        self.saves.ctx.db.unsaved = True
        self.saves.service = lambda _g: "home"
        asyncio.run(self.saves._run(self.game, "up"))
        self.assertIsNone(self.server)
        self.assertIn("Free some space", self.state["saves:epic:1"]["message"])

    def test_uninstall_does_not_go_on_over_a_sync(self):
        async def go():
            async with self.saves._locks.setdefault("epic:1", asyncio.Lock()):
                with self.assertRaisesRegex(RpcError, "still syncing"):
                    await self.saves.wait_pending("epic:1", timeout=0.01)
        asyncio.run(go())

    def test_saves_in_the_games_own_folder_outlive_it(self):
        game = {**self.game, "install_path": str(self.dir / "live")}
        self.here("80h")
        self.saves._in_game(game, [self.save, Path("/elsewhere/save")])
        with mock.patch.object(self.saves, "snapshot", side_effect=OSError(28, "full")), \
                self.assertRaisesRegex(RpcError, "not uninstalled"):
            self.saves.put_aside("epic:1", self.saves.saves_in_game("epic:1"))
        self.assertEqual(self.here(), "80h")
        copy = self.saves.put_aside("epic:1", self.saves.saves_in_game("epic:1"))
        self.assertEqual((self.here(), self.copies()), (None, ["80h"]))
        self.saves._undo(copy)              # the uninstall failed
        self.assertEqual(self.here(), "80h")

    def test_refused_uninstall_leaves_every_save_in_the_game(self):
        saves = [self.save.with_name(f"slot{i}") for i in range(3)]
        for path in saves:
            path.write_text("80h")
        there, real, copy2 = sorted(saves), os.rename, shutil.copy2

        def rename(source, target, fails=errno.EXDEV):
            if Path(source) == saves[1]:
                raise OSError(fails, "no")
            real(source, target)
        full = mock.patch("mudosd.saves.shutil.copy2", side_effect=OSError(errno.ENOSPC, "full"))
        for patch in (full, mock.patch("mudosd.saves.os.rename", lambda s, t: rename(s, t, errno.EIO))):
            with mock.patch("mudosd.saves.os.rename", rename), patch, self.assertRaisesRegex(RpcError, "not uninstalled"):
                self.saves.put_aside("epic:1", saves)
            self.assertEqual((sorted(self.save.parent.iterdir()), self.copies()), (there, []))
        with mock.patch("mudosd.saves.os.rename", rename), mock.patch("mudosd.saves.shutil.copy2", copy2):
            self.saves.put_aside("epic:1", saves)       # another drive: copied, the uninstall deletes it
        self.assertEqual(self.copies(), ["80h"])

    def test_uninstall_cut_off_is_put_back_at_the_start(self):
        folder = self.save.parent
        self.game = {**self.game, "install_path": str(folder)}
        saves = [folder / "slot1", folder / "slot2", folder / "more", folder / "slot4"]
        for path in saves[:2]:
            path.write_text("80h")
        saves[2].mkdir()
        (saves[2] / "a").write_text("80h")
        saves[3].write_text("80h")
        real = os.rename

        def rename(source, target):
            if source == saves[3]:
                raise KeyboardInterrupt         # the power goes
            real(source, target)
        with mock.patch("mudosd.saves.os.rename", rename), self.assertRaises(KeyboardInterrupt):
            self.saves.put_aside("epic:1", saves)
        self.assertEqual([p.exists() for p in saves], [False, False, False, True])
        saves[1].write_text("81h")
        self.saves.put_back()
        self.assertEqual([p.read_text() for p in (saves[0], saves[1], saves[2] / "a", saves[3])],
                         ["80h", "81h", "80h", "80h"])
        self.assertEqual([p.read_text() for p in (self.dir / "Games").rglob("*slot2")], ["80h"])
        for installed in (True, False):         # an uninstall that ended leaves them aside
            self.here("90h")
            self.saves.put_aside("epic:1", [self.save])
            if installed:
                self.saves.aside_done("epic:1")
            self.game["installed"] = installed
            self.saves.put_back()
            self.assertIsNone(self.here())
        self.game["installed"] = True           # installed again since
        self.saves.put_back()
        self.assertIsNone(self.here())

    def test_no_room_for_saves_from_another_drive(self):
        self.here("80h")
        real = Path.stat

        def stat(path, **kw):
            found = real(path, **kw)
            return SimpleNamespace(st_dev=-1, st_mode=found.st_mode) if path == self.save else found
        with mock.patch.object(Path, "stat", stat), mock.patch("mudosd.saves.os.rename") as rename, \
                mock.patch("mudosd.saves.shutil.disk_usage", return_value=SimpleNamespace(free=2)), \
                self.assertRaisesRegex(RpcError, "not uninstalled"):
            self.saves.put_aside("epic:1", [self.save])
        rename.assert_not_called()
        self.assertEqual((self.here(), self.copies()), ("80h", []))

    def test_prefix_saves_are_moved_whatever_their_size_or_not_at_all(self):
        prefix = self.dir / "Games/prefixes/local-1"
        save = prefix / "drive_c/users/steamuser/slot1"
        save.parent.mkdir(parents=True)
        save.write_text("80h")
        with mock.patch("mudosd.saves.os.rename", side_effect=OSError(28, "full")), \
                self.assertLogs("mudosd.saves", "WARNING"):
            self.assertFalse(self.saves.keep_prefix_saves("local:1", prefix))
        self.assertTrue(save.is_file())
        self.assertTrue(self.saves.keep_prefix_saves("local:1", prefix))
        self.assertEqual(self.copies(), ["80h"])


class EpicCloud(Case):
    """legendary as 0.20.34 behaves: dates only, told in its log."""

    def setUp(self):
        super().setUp()
        self.cloud, self.stop = None, False
        self.library.providers["epic"] = SimpleNamespace(
            _json=mock.AsyncMock(return_value={"game": {"cloud_save_folder": "x"}}),
            session=mock.AsyncMock(return_value={}), _run=self.legendary)
        patch = mock.patch("mudosd.saves.epic_save_path", return_value=self.save.parent)
        patch.start()
        self.addCleanup(patch.stop)

    def here(self, text=None, at=None):
        if text is not None:
            super().here(text)
            os.utime(self.save, (at, at))
        return super().here()

    async def legendary(self, *args, timeout, said):
        here = self.save.stat().st_mtime if self.save.exists() else 0
        date = lambda t: datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d %H:%M:%S")
        if "--force-download" in args:
            self.save.unlink(missing_ok=True)
            if self.stop:
                raise ProviderError("gone")
            self.here(*self.cloud)
        elif "--force-upload" in args:
            self.cloud = (self.here(), here)
        elif self.cloud and here and abs(here - self.cloud[1]) < 60:
            said.append("Save game is up to date, skipping...")
        elif self.cloud or here:
            said.append(f"- Cloud save date: {date(self.cloud[1]) if self.cloud else 'N/A'}\n")

    def sync(self, direction="up", force=False):
        asyncio.run(self.saves._epic(self.game, direction, force))

    def test_one_side_changed(self):
        self.here("1h", 1000)
        self.sync()
        self.cloud = ("2h", 5000)
        self.sync("up")
        self.assertEqual(self.here(), "1h")
        self.sync("down")
        self.assertEqual(self.here(), "2h")
        self.here("2h01", 5030)             # within legendary's minute
        self.sync("up")
        self.assertEqual(self.cloud[0], "2h01")

    def test_both_changed_whichever_is_newer(self):
        for at in (4000, 9000):
            self.here("1h", 1000)
            self.sync("up", force=True)
            self.here("3h here", at)
            self.cloud = ("6h there", 6000)
            for direction in ("down", "up"):
                with self.assertRaises(SyncConflict):
                    self.sync(direction)
            self.assertEqual((self.here(), self.cloud[0]), ("3h here", "6h there"))

    def test_nothing_to_tell_by(self):
        self.here("5h here", 1000)
        self.cloud = ("8h there", 9000)
        with self.assertRaises(SyncConflict):
            self.sync("down")
        self.cloud = ("5h here", 1000)      # the same on both sides: that is the start
        self.sync("down")
        self.assertTrue(self.state["saves:epic:1"]["epicAgreed"])

    def test_failed_download_puts_the_saves_back(self):
        self.here("1h", 1000)
        self.sync()
        self.cloud, self.stop = ("2h", 5000), True
        with self.assertRaises(ProviderError):
            self.sync("down")
        self.assertEqual(self.here(), "1h")

    def test_no_saves_sync_does_not_cause_later_prompt(self):
        # First sync finds no saves anywhere: must not record a truthy empty agreed state.
        self.sync("down")
        self.assertFalse(self.state["saves:epic:1"]["epicAgreed"])

        # Later both sides hold the same save and legendary prints its date and "up to date".
        real = self.legendary

        async def with_date(*args, timeout, said):
            if "--skip-upload" in args and "--skip-download" in args:
                said.append("- Cloud save date: 1970-01-01 00:16:40\n")
                said.append("Save game is up to date, skipping...")
                return
            await real(*args, timeout=timeout, said=said)

        self.library.providers["epic"]._run = with_date
        for prior in ({}, {"holds": "", "cloud": 0}):
            with self.subTest(prior=prior):
                self.state["saves:epic:1"] = {"epicAgreed": prior}
                self.here("5h here", 1000)
                self.cloud = ("5h here", 1000)
                self.sync("down")
                self.assertEqual(self.here(), "5h here")
                self.assertTrue(self.state["saves:epic:1"]["epicAgreed"]["holds"])


class GogCloud(Case):
    provider = "gog"

    def test_conflict_is_only_in_its_log(self):
        self.game["extra"] = {"gogId": "1"}
        self.saves._gog_cache["1"] = [{"name": "a", "location": "x"}]
        self.library.providers["gog"] = SimpleNamespace(_cli=lambda *a: list(a))

        async def run(_argv, timeout, said):
            said.append("[SAVES] WARNING: Files in conflict force downloading or uploading of files")
            return "1700000000.5"
        with mock.patch("mudosd.saves.gog_save_path", return_value=self.save.parent), \
                mock.patch("mudosd.saves.procutil.run", run), self.assertRaises(SyncConflict):
            asyncio.run(self.saves._gog(self.game, "up", False))
        self.assertNotIn("gogTs", self.state.get("saves:gog:1", {}))


class RomM(Case):
    provider = "romm"

    def test_two_different_saves_for_one_slot(self):
        roms, where = self.dir / "Games/romm/snes/7", self.dir / "Games/saves/7"
        roms.mkdir(parents=True)
        where.mkdir(parents=True)
        (roms / "Game.sfc").write_bytes(b"rom")
        (where / "Game.sav").write_text("one")
        (where / "Game.srm").write_text("one")
        del self.saves._retro_files         # the real one
        game = {**self.game, "install_path": str(roms)}
        self.assertEqual(list(self.saves._retro_files(game)[1]), ["autosave"])
        (where / "Game.srm").write_text("two")
        with self.assertRaisesRegex(ProviderError, "Game.sav and Game.srm"):
            self.saves._retro_files(game)

    def setUp(self):
        super().setUp()
        self.romm = RomMServer()
        self.library.providers["romm"] = SimpleNamespace(_auth=lambda: {"url": "http://romm.test", "token": "t"})
        patch = mock.patch("mudosd.saves._http", self.http)
        patch.start()
        self.addCleanup(patch.stop)
        self.save, self.clock = self.dir / "live/slot1.srm", self.dir / "live/slot1.rtc"
        self.saves.service = lambda _g: "romm"
        self.saves._retro_files = lambda _g: (self.dir / "live/slot1", {
            s: p for s, p in (("autosave", self.save), ("autosave.rtc", self.clock)) if p.exists()})

    def http(self, *args, **kw):
        return self.romm.http(*args, **kw)

    def play(self, text, clock=None):
        """Start the game, play on, quit. Returns the save it started with."""
        self.sync("down")
        started = self.here()
        for path, value in ((self.save, text), (self.clock, clock)):
            if value:
                self.romm.now += 60
                path.write_text(value)
                os.utime(path, (self.romm.now, self.romm.now))
        self.sync("up")
        return started

    def sync(self, direction, force=False):
        asyncio.run(self.saves._run(self.game, direction, force=force))
        return self.state["saves:romm:1"]["state"]

    def asked(self):
        return sum(c.args[0] == "saves.conflict" for c in self.saves.ctx.rpc.notify.call_args_list)

    def test_two_consoles_in_turn_are_never_asked(self):
        self.play("A 1h", "a")
        self.romm.put("B 2h")
        self.romm.put("b", "autosave.rtc", "G.rtc")
        self.assertEqual(self.play("A 3h", "a3"), "B 2h")
        self.play("A 4h")
        self.play("A 5h", "a5")
        self.romm.put("B 6h")
        self.assertEqual(self.play(None), "B 6h")
        self.assertEqual((self.romm.text(), self.asked(), self.sync("up")), ("B 6h", 0, "synced"))

    def test_both_played_asks_whichever_date_is_newer(self):
        for later in ("here", "there"):
            with self.subTest(later):
                self.romm.rows.clear()
                self.play("base " + later)
                self.romm.put("B 9h", at=self.romm.now + (500 if later == "there" else 1))
                self.here("A 20h")
                os.utime(self.save, (self.romm.now + 100,) * 2)
                self.assertEqual([self.sync("down"), self.sync("up")], ["conflict"] * 2)
                self.assertEqual((self.here(), self.romm.text()), ("A 20h", "B 9h"))
        self.assertEqual(self.sync("up", force=True), "synced")
        self.assertEqual(self.romm.text(), "A 20h")
        self.assertEqual(self.play("A 21h"), "A 20h")
        self.romm.put("B 22h")
        self.here("A 23h")
        self.assertEqual(self.sync("down"), "conflict")
        self.assertEqual((self.sync("down", force=True), self.here()), ("synced", "B 22h"))
        self.assertIn("A 23h", self.copies())

    def test_different_saves_that_never_met_ask(self):
        self.romm.put("B 9h")
        self.here("A 20h")
        self.assertEqual(self.sync("down"), "conflict")
        self.saves._set_state("romm:1", rommAgreed={"device": "another server's", "slots": {
            "autosave": {"here": _md5(self.save), "there": "x"}}})
        self.assertEqual(self.sync("down"), "conflict")

    def test_same_save_on_both_sides_is_agreed(self):
        self.romm.put("same")
        self.here("same")
        self.assertEqual(self.sync("down"), "synced")
        self.assertEqual(self.play("A 2h"), "same")
        self.assertEqual((self.romm.text(), self.asked()), ("A 2h", 0))

    def test_romm_installed_anew_registers_once_and_asks(self):
        self.play("A 5h")
        self.romm.install_anew("A2")
        self.romm.put("B 9h")
        self.assertEqual((self.sync("down"), self.here(), self.romm.text()), ("conflict", "A 5h", "B 9h"))
        self.assertEqual(self.sync("up", force=True), "synced")
        self.assertEqual((self.play("A 6h"), self.romm.text()), ("A 5h", "A 6h"))
        # The choice was made about the old server's save.
        self.romm.install_anew("A3")
        self.romm.put("B 10h")
        self.assertEqual((self.sync("up", force=True), self.romm.text()), ("conflict", "B 10h"))
        self.romm.log.clear()
        self.romm.http = self.never_known(self.romm.http)
        with self.assertLogs("mudosd.saves", "WARNING"):
            self.assertEqual(self.sync("down"), "error")
        self.assertEqual(self.romm.log.count("devices"), 1)

    def never_known(self, real):
        def http(*args, **kw):
            self.romm.known.clear()
            return real(*args, **kw)
        return http

    def test_another_404_keeps_the_registration(self):
        self.play("A 5h")
        self.romm.log.clear()
        self.romm.fails["negotiate"] = 404
        with self.assertLogs("mudosd.saves", "WARNING"):
            self.assertEqual(self.sync("down"), "error")
        self.assertEqual((self.state["romm.device"], self.romm.log.count("devices")), ("A", 0))

    def test_device_registration_disambiguates_same_profile_consoles(self):
        captured = []

        def fake_call(method, path, body=None, **_kw):
            captured.append((method, path, body))
            return {"device_id": "dev-1"}

        self.saves._romm_call = fake_call
        with mock.patch("mudosd.saves.os.uname", return_value=SimpleNamespace(nodename="mudos-handheld")), \
                mock.patch("mudosd.saves._machine_id", return_value="e4709727043e44579caa4b9da26fd88f"):
            device = asyncio.run(self.saves._device())
        self.assertEqual(device, "dev-1")
        self.assertEqual(len(captured), 1)
        method, path, body = captured[0]
        self.assertEqual((method, path), ("POST", "/api/devices"))
        self.assertEqual(body["name"], "Mudos (mudos-handheld)")
        self.assertEqual(body["hostname"], "mudos-handheld-e4709727")
        self.assertEqual(body["allow_existing"], True)

    def test_a_save_turned_off_and_on_again_asks(self):
        self.play("A 5h")
        off = ("A", self.romm.put("B 6h")["id"])
        self.romm.untracked.add(off)
        self.assertEqual(self.play("A 20h"), "A 5h")
        self.assertEqual((self.romm.text(), self.asked()), ("B 6h", 0))
        self.romm.untracked.clear()
        self.assertEqual((self.sync("down"), self.here(), self.romm.text()), ("conflict", "A 20h", "B 6h"))

    def test_a_save_deleted_on_romm_stays_here(self):
        self.play("A 5h")
        self.romm.delete()
        self.assertEqual((self.play(None), self.romm.text(), self.asked()), ("A 5h", None, 0))
        self.assertEqual((self.play("A 6h"), self.romm.text()), ("A 5h", "A 6h"))

    def test_unconfirmed_download_stays_and_is_told_later(self):
        self.play("A 1h")
        self.romm.put("B 2h")
        self.romm.fails["/downloaded"] = 500
        self.assertEqual((self.sync("down"), self.here()), ("synced", "B 2h"))
        self.assertIn("untold", self.state["saves:romm:1"]["rommAgreed"]["slots"]["autosave"])
        self.romm.fails.clear()
        self.assertEqual(self.play("A 3h"), "B 2h")
        self.assertEqual((self.romm.text(), self.asked()), ("A 3h", 0))
        self.assertNotIn("untold", self.state["saves:romm:1"]["rommAgreed"]["slots"]["autosave"])

    def test_several_files_all_come_down_or_none(self):
        self.play("A 1h", "a")
        for data, slot, name in (("B 9h", "autosave", "G.srm"), ("b", "autosave.rtc", "G.rtc")):
            last = self.romm.put(data, slot, name)
        for part in (f"{last['id']}/content", f"{last['id'] - 1}/content"):
            self.romm.log.clear()
            self.romm.fails = {part: 500}
            with self.assertLogs("mudosd.saves", "WARNING"):
                self.assertEqual(self.sync("down"), "error")
            self.assertEqual((self.here(), self.clock.read_text()), ("A 1h", "a"))
            self.assertNotIn("downloaded", self.romm.log)
        with mock.patch("mudosd.saves.os.utime", side_effect=[None, OSError(5, "gone")]), \
                self.assertLogs("mudosd.saves", "WARNING"):
            self.assertEqual(self.sync("down"), "error")
        self.assertEqual((self.here(), self.clock.read_text()), ("A 1h", "a"))
        self.assertNotIn("downloaded", self.romm.log)
        self.assertEqual(sorted(p.name for p in self.save.parent.iterdir()), ["slot1.rtc", "slot1.srm"])
        self.romm.fails.clear()
        self.assertEqual((self.play("A 10h", "a10"), self.romm.text(), self.asked()), ("B 9h", "A 10h", 0))

    def test_another_console_saves_while_this_one_sends(self):
        self.play("A 1h")
        self.here("A 2h")
        real = self.romm.upload

        def upload(*args):
            self.romm.upload = real
            self.romm.put("B 9h")
            return real(*args)
        self.romm.upload = upload
        self.assertEqual((self.sync("up"), self.romm.text()), ("conflict", "B 9h"))

    def test_a_slot_of_another_name_never_replaces_the_save(self):
        self.romm.put("old", "quicksave", "G.srm")
        self.sync("down")
        self.assertEqual(self.here(), "old")            # nothing here yet: better than none
        self.play("A 5h")
        self.romm.put("older still", "quicksave", "G.srm")
        self.assertEqual((self.sync("down"), self.here()), ("synced", "A 5h"))

    def test_a_download_stopped_at_launch_writes_nothing_later(self):
        release, fetching = threading.Event(), threading.Event()
        self.play("mine")
        self.romm.put("cloud")

        def http(url, *args, **kw):
            if url.endswith("/content"):
                fetching.set()
                release.wait(5)
            return self.romm.http(url, *args, **kw)
        self.http = http

        async def go():
            work = asyncio.create_task(self.saves._romm(self.game, "down", False))
            await asyncio.to_thread(fetching.wait, 5)
            work.cancel()
            await asyncio.sleep(0.05)
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await work
        with mock.patch("mudosd.saves._http", http):
            asyncio.run(go())
        self.assertEqual(self.here(), "mine")
        self.assertEqual([p.name for p in self.save.parent.iterdir()], ["slot1.srm"])

    def test_non_retroarch_save_kept_local_does_not_reprompt_until_new_save_id(self):
        # Local save exists; RomM holds another emulator's .zip in autosave.
        self.save.write_text("mine")
        zip_row = self.romm.put("zip-v1", "autosave", "G.zip")
        zip_id = zip_row["id"]
        # First sync sees both sides changed -> conflict.
        self.assertEqual(self.sync("down"), "conflict")
        # Keep local (resolve -> up, force=True). Simulate RomM continuing to
        # advertise the original non-RetroArch save_id on subsequent negotiates.
        real_http = self.romm.http

        def sticky_http(url, data=None, headers=None, method=None, raw=False, timeout=60):
            if url.endswith("/api/sync/negotiate"):
                body = real_http(url, data=data, headers=headers, method=method, raw=raw, timeout=timeout)
                body["operations"] = [{
                    "slot": "autosave",
                    "save_id": zip_id,
                    "file_name": "G.zip",
                    "action": "download",
                    "server_content_hash": zip_row["content_hash"],
                    "server_updated_at": "",
                }]
                return body
            return real_http(url, data=data, headers=headers, method=method, raw=raw, timeout=timeout)

        with mock.patch("mudosd.saves._http", sticky_http):
            self.assertEqual(self.sync("up", force=True), "synced")
            agreed = self.state["saves:romm:1"]["rommAgreed"]["slots"]["autosave"]
            self.assertEqual(agreed.get("ignored"), zip_id)
            asked_before = self.asked()
            # Subsequent sync with the same non-RetroArch save_id does not re-prompt.
            self.assertEqual(self.sync("down"), "synced")
            self.assertEqual(self.asked(), asked_before)
            self.assertEqual(self.here(), "mine")
            # Explicit download of RomM's non-RetroArch save still gives a clear error.
            self.assertEqual(self.sync("down", force=True), "error")
            self.assertIn("another emulator", self.state["saves:romm:1"]["message"])

        # A NEW non-RetroArch save_id on RomM triggers again.
        new_row = self.romm.put("zip-v2", "autosave", "G.zip")
        self.assertNotEqual(new_row["id"], zip_id)
        self.assertEqual(self.sync("down"), "error")
        self.assertIn("another emulator", self.state["saves:romm:1"]["message"])

    def test_romm_download_streams_in_chunks_and_stops_promptly(self):
        from mudosd import saves as saves_mod

        reads = []
        stop = threading.Event()
        chunks = [b"a" * 65536, b"b" * 65536, b"c" * 65536]

        class FakeResp:
            def __init__(self, data, stop_after=None):
                self._chunks = list(data)
                self._stop_after = stop_after
                self.closed = False

            def read(self, n=-1):
                reads.append(n)
                if not self._chunks:
                    return b""
                chunk = self._chunks.pop(0)
                if self._stop_after is not None and len(reads) >= self._stop_after:
                    stop.set()
                return chunk

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.closed = True

        tmp = self.dir / "live/slot1.srm.part"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        resp_abort = FakeResp(chunks, stop_after=1)
        with mock.patch.object(saves_mod, "_http", saves_mod._DEFAULT_HTTP), \
             mock.patch("urllib.request.urlopen", return_value=resp_abort):
            with self.assertRaisesRegex(ProviderError, "did not finish"):
                self.saves._romm_download_to(7, tmp, stop)
        self.assertEqual(reads, [65536])
        self.assertTrue(resp_abort.closed)
        self.assertFalse(tmp.exists())

        reads.clear()
        resp_full = FakeResp(chunks)
        with mock.patch.object(saves_mod, "_http", saves_mod._DEFAULT_HTTP), \
             mock.patch("urllib.request.urlopen", return_value=resp_full):
            self.saves._romm_download_to(7, tmp, threading.Event())
        self.assertEqual(reads, [65536, 65536, 65536, 65536])
        self.assertEqual(tmp.read_bytes(), b"".join(chunks))

    def test_romm_download_checks_stop_between_files(self):
        self.romm.put("srm-data", "autosave", "G.srm")
        self.romm.put("rtc-data", "autosave.rtc", "G.rtc")
        stop = threading.Event()
        fetched = []
        real_http = self.romm.http

        def http(url, *args, **kw):
            if url.endswith("/content"):
                fetched.append(url)
                stop.set()
            return real_http(url, *args, **kw)

        with mock.patch("mudosd.saves._http", http):
            with self.assertRaisesRegex(ProviderError, "did not finish"):
                self.saves._romm_sync(self.game, "A", "down", True, {}, stop)
        self.assertEqual(len(fetched), 1)
        self.assertEqual(list(self.save.parent.iterdir()), [])

    def test_romm_download_rejects_truncated_content_length_and_bad_hash(self):
        from mudosd import saves as saves_mod

        self.save.write_text("valid-save")

        class ShortResp:
            headers = {"Content-Length": "8"}

            def __init__(self):
                self._sent = False

            def read1(self, n=-1):
                if self._sent:
                    return b""
                self._sent = True
                return b"abc"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        tmp = self.dir / "live/slot1.srm.part"
        with mock.patch.object(saves_mod, "_http", saves_mod._DEFAULT_HTTP), \
             mock.patch("urllib.request.urlopen", return_value=ShortResp()):
            with self.assertRaisesRegex(ProviderError, "incomplete"):
                self.saves._romm_download_to(7, tmp, threading.Event())
        self.assertFalse(tmp.exists())
        self.assertEqual(self.here(), "valid-save")

        # Mismatched server_content_hash must reject the entire batch before replacing valid save.
        self.romm.put("cloud-good", "autosave", "G.srm")
        real_http = self.romm.http

        def bad_hash_http(url, *args, **kw):
            if url.endswith("/content"):
                return b"corrupted-bytes"
            return real_http(url, *args, **kw)

        with mock.patch("mudosd.saves._http", bad_hash_http):
            self.assertEqual(self.sync("down", force=True), "error")
            self.assertIn("checksum", self.state["saves:romm:1"]["message"])
        self.assertEqual(self.here(), "valid-save")
        self.assertEqual([p.name for p in self.save.parent.iterdir()], ["slot1.srm"])

    def test_romm_download_read1_cancels_trickling_response_promptly(self):
        from mudosd import saves as saves_mod

        stop = threading.Event()
        calls = []

        class TrickleResp:
            headers = {}

            def read1(self, n=-1):
                calls.append(("read1", n))
                if len(calls) == 1:
                    stop.set()
                    return b"x"
                return b"y"

            def read(self, n=-1):
                raise AssertionError("should prefer read1() over blocking read()")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        tmp = self.dir / "live/slot1.srm.part"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(saves_mod, "_http", saves_mod._DEFAULT_HTTP), \
             mock.patch("urllib.request.urlopen", return_value=TrickleResp()):
            with self.assertRaisesRegex(ProviderError, "did not finish"):
                self.saves._romm_download_to(7, tmp, stop)
        self.assertEqual(calls, [("read1", 65536)])
        self.assertFalse(tmp.exists())

    def test_romm_download_bounds_socket_timeout_to_remaining_deadline(self):
        from mudosd import saves as saves_mod

        timeouts = []
        clock = [100.0]

        class FakeSock:
            def settimeout(self, val):
                timeouts.append(val)

        class FakeRaw:
            _sock = FakeSock()

        class FakeFP:
            raw = FakeRaw()

        class ChunkedTrickleResp:
            headers = {}
            fp = FakeFP()

            def read1(self, n=-1):
                # Advance past remaining deadline on the second read (like a slow chunk header).
                clock[0] += 0.6
                if clock[0] >= 101.0:
                    raise TimeoutError("timed out reading chunk header")
                return b"a"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        tmp = self.dir / "live/slot1.srm.part"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(saves_mod, "_http", saves_mod._DEFAULT_HTTP), \
             mock.patch("urllib.request.urlopen", return_value=ChunkedTrickleResp()), \
             mock.patch("mudosd.saves.time.monotonic", side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ProviderError, "took too long"):
                self.saves._romm_download_to(7, tmp, threading.Event(), timeout=15.0, max_seconds=1.0)
        self.assertEqual(len(timeouts), 2)
        self.assertAlmostEqual(timeouts[0], 1.0, places=2)
        self.assertAlmostEqual(timeouts[1], 0.4, places=2)
        self.assertFalse(tmp.exists())

    def test_romm_download_rejects_eof_past_deadline(self):
        from mudosd import saves as saves_mod

        clock = [100.0]

        class SlowEofResp:
            headers = {}

            def read1(self, n=-1):
                clock[0] += 150.0
                return b""

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        tmp = self.dir / "live/slot1.srm.part"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(saves_mod, "_http", saves_mod._DEFAULT_HTTP), \
             mock.patch("urllib.request.urlopen", return_value=SlowEofResp()), \
             mock.patch("mudosd.saves.time.monotonic", side_effect=lambda: clock[0]):
            with self.assertRaisesRegex(ProviderError, "took too long"):
                self.saves._romm_download_to(7, tmp, threading.Event(), timeout=15.0, max_seconds=120.0)
        self.assertFalse(tmp.exists())


if __name__ == "__main__":
    unittest.main()
