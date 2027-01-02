"""What impatient players, power cuts, bad networks and bad data did to a real
daemon (breakage test, 24 December 2026), each kept from coming back."""
import asyncio
import contextlib
import itertools
import http.server
import json
import os
import sqlite3
import shutil
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fake_romm import RomM
from mudosd import companion, storage
from mudosd.compat import CompatibilityService
from mudosd.db import Database
from mudosd.homesaves import HomeSaves
from mudosd.jobs import JobQueue
from mudosd.library import Library
from mudosd.mods import Mods
from mudosd.paths import Paths
from mudosd.providers import emulation, romm
from mudosd.providers.base import ProviderError
from mudosd.providers.local import LocalGameProvider
from mudosd.providers.romm import RommProvider
from mudosd.saves import CloudSaves
from mudosd.rpc import RpcError, RpcServer


class FilesInUse(unittest.TestCase):
    """A game is not started while its files go, nor removed while it runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = {"id": "epic:1", "provider": "epic", "title": "Hades", "installed": True, "extra": {}}
        ctx = SimpleNamespace(paths=SimpleNamespace(data=Path(tmp.name)), rpc=mock.Mock(),
                              launcher=SimpleNamespace(current=None),
                              db=SimpleNamespace(game=lambda _id: self.game))
        ctx.jobs = JobQueue(ctx)
        self.ctx, self.lib = ctx, Library(ctx, [SimpleNamespace(id="epic")])

    def test_no_play_while_being_removed(self):
        self.lib.rpc_uninstall("epic:1")
        with self.assertRaisesRegex(RpcError, "being uninstalled"):
            asyncio.run(self.lib.rpc_launch("epic:1"))

    def test_a_start_without_proton_says_why(self):
        self.game.update(installed=True, platform="windows")
        self.lib.providers["epic"] = SimpleNamespace(id="epic", name="Epic Games", launch=mock.AsyncMock())
        self.ctx.launcher = mock.Mock(current=None)
        self.ctx.prefetch = SimpleNamespace(before_launch=mock.AsyncMock(
            side_effect=ProviderError("Windows games need Proton")))
        with self.assertRaisesRegex(RpcError, "need Proton"):
            asyncio.run(self.lib.rpc_launch("epic:1"))
        self.lib.providers["epic"].launch.assert_not_awaited()

    def test_no_uninstall_while_running(self):
        self.ctx.launcher.current = {"gameId": "epic:1", "state": "running"}
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.rpc_uninstall("epic:1")
        self.assertEqual(self.ctx.jobs.jobs, [])

    def parts(self):
        """Hades with a native version installed for it."""
        from mudosd import library
        port = {"id": "ports:h", "provider": "ports", "key": "h", "title": "Hades", "installed": True,
                "install_size": 5, "extra": {"project": "HadesRecomp"}}
        self.game["install_size"] = 7
        self.ctx.db.game = lambda gid: {"epic:1": self.game, "ports:h": port}.get(gid)
        self.ctx.db.update_game = mock.Mock()
        self.gone = []
        for pid in ("epic", "ports"):
            async def uninstall(game):
                self.gone.append(game["id"])
            self.lib.providers[pid] = SimpleNamespace(id=pid, name=pid, uninstall=uninstall, reads=lambda p, g: True)
        self.lib.touch = self.lib.refresh = mock.Mock()
        patch = mock.patch.dict(library.VIA, {"epic:1": ["ports:h"]}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_uninstall_lists_every_part(self):
        self.parts()
        got = [(p["id"], p["kind"], p["title"], p["size"], p["needsGame"]) for p in self.lib.rpc_uninstall_parts("epic:1")]
        self.assertEqual(got, [("ports:h", "version", "HadesRecomp", 5, True), ("epic:1", "game", "Hades", 7, False)])

    def test_uninstall_takes_the_parts_picked_the_game_last(self):
        self.parts()
        self.lib.rpc_uninstall("epic:1", ["epic:1", "ports:h"])
        self.assertEqual(len(self.ctx.jobs.jobs), 1)
        asyncio.run(self.ctx.jobs.jobs[0].work(mock.Mock()))
        self.assertEqual(self.gone, ["ports:h", "epic:1"])
        with self.assertRaisesRegex(RpcError, "no longer there"):
            self.lib.rpc_uninstall("epic:1", ["ports:other"])

    def test_a_version_that_cannot_go_keeps_the_game(self):
        self.parts()
        self.lib.providers["ports"].uninstall = mock.AsyncMock(side_effect=OSError("busy"))
        self.lib.rpc_uninstall("epic:1", ["epic:1", "ports:h"])
        with self.assertRaises(OSError):
            asyncio.run(self.ctx.jobs.jobs[0].work(mock.Mock()))
        self.assertEqual(self.gone, [])

    def test_no_uninstall_of_the_port_playing_it(self):
        self.ctx.launcher.current = {"gameId": "romm:9", "via": "epic:1", "state": "running"}
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.rpc_uninstall("epic:1")


    def test_no_uninstall_of_a_port_while_its_game_gets_ready(self):
        self.lib._launching, self.lib._launching_via = "romm:9", "epic:1"
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.rpc_uninstall("epic:1")

    def test_no_update_of_the_port_playing_it(self):
        self.lib.providers["epic"].update = mock.AsyncMock()
        self.ctx.launcher.current = {"gameId": "romm:9", "via": "epic:1", "state": "running"}
        self.lib.rpc_update("epic:1")
        with self.assertRaisesRegex(RpcError, "updates after you quit"):
            asyncio.run(self.ctx.jobs.jobs[0].work(mock.Mock()))

    def test_no_install_over_a_running_game(self):
        self.ctx.launcher.current = {"gameId": "epic:1", "state": "running"}
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.queue_install("epic:1")

    def test_nothing_is_installed_or_moved_when_it_cannot_be_written_down(self):
        left = self.ctx.jobs._state_file
        left.write_text('["epic:2"]')
        self.ctx.db.unsaved = True
        for kind in ("install", "move", "update"):
            with self.assertRaisesRegex(RpcError, "Free some space"):
                self.ctx.jobs.submit("epic:1", "x", kind, None)
        self.lib.rpc_uninstall("epic:1")            # the way out
        self.assertEqual(left.read_text(), '["epic:2"]')

    def test_an_install_waits_for_its_drive_after_a_restart(self):
        there = iter((False, False, True))
        self.ctx.storage = SimpleNamespace(is_mounted=lambda _s: next(there, False), drive_name=lambda _s: "Card")
        job = SimpleNamespace(update=mock.Mock(), id=1)
        with mock.patch("mudosd.library.asyncio.sleep", mock.AsyncMock()):
            asyncio.run(self.lib._wait_for_drive(job, "uuid:1"))
            self.ctx.jobs.pause = mock.Mock()
            with self.assertRaisesRegex(RpcError, "Reconnect Card"):
                asyncio.run(self.lib._wait_for_drive(job, "uuid:1"))
        self.ctx.jobs.pause.assert_called_once_with(1)

    def test_cancelled_just_before_its_turn(self):
        async def go():
            work = mock.AsyncMock()
            job = self.ctx.jobs.submit("epic:1", "x", "install", work)
            busy = {"epic": asyncio.create_task(self.ctx.jobs._execute(job, "epic", busy := {}))}
            self.ctx.jobs.cancel(job.id)
            await busy["epic"]
            self.assertEqual(job.state, "cancelled")
            work.assert_not_called()
        asyncio.run(go())


class DamagedFiles(unittest.TestCase):
    """A file cut short or overwritten never stops the console from starting."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_damaged_library_is_carried_over(self):
        path = self.dir / "library.db"
        db = Database(path)
        for n in range(400):
            db.set_setting(f"key{n}", "x" * 200)
        db.set_user("epic:1", favourite=True)
        db.sync_provider("epic", [{"key": "1", "title": "Hades"}])
        db.record_play("epic:1", 100, 700)
        db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        root = db.conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'settings'").fetchone()[0]
        db.conn.close()
        raw = bytearray(path.read_bytes())
        # A page of the settings table lost, not its first (the table's root).
        page = next(p for p in range(root + 3, len(raw) // 4096) if b"key200" in raw[p * 4096:(p + 1) * 4096]
                    and raw[p * 4096] == 13)
        raw[page * 4096:(page + 1) * 4096] = bytes(4096)
        path.write_bytes(raw)
        with self.assertLogs("mudosd.db", "WARNING"):
            db = Database(path)
        self.addCleanup(db.conn.close)
        self.assertEqual(db.setting("key0"), "x" * 200)
        self.assertEqual(db.setting("key399"), "x" * 200)
        self.assertEqual(db.game("epic:1")["playtime"], 600)
        self.assertTrue(db.game("epic:1")["user"]["favourite"])
        self.assertTrue((self.dir / "library.db.damaged").is_file())

    def test_library_that_cannot_be_read_comes_from_the_last_starts_copy(self):
        path = self.dir / "library.db"
        db = Database(path)
        db.set_setting("onboarding_done", True)
        db.conn.close()
        Database(path).conn.close()
        for left in (b"garbage" * 3000, b""):
            path.write_bytes(left)
            with self.assertLogs("mudosd.db", "WARNING"):
                db = Database(path)
            self.assertTrue(db.setting("onboarding_done"))
            db.conn.close()

    def library(self, games=300):
        path = self.dir / "library.db"
        db = Database(path)
        db.sync_provider("epic", [{"key": str(n), "title": f"Game {n}"} for n in range(games)])
        db.set_setting("onboarding_done", True)
        db.conn.close()
        Database(path).conn.close()
        return path

    def games(self, path):
        db = Database(path)
        self.addCleanup(db.conn.close)
        return len(db.games())

    def test_recovery_cut_short_changes_nothing(self):
        """Killed at any step, the next start still has every game."""
        path = self.library()
        for lost, step in itertools.product((False, True), ("_carry_over", "os.fsync", "os.link", "Path.replace")):
            with self.subTest(step, lost=lost), self.assertLogs("mudosd.db", "WARNING"):
                path.unlink() if lost else path.write_bytes(b"garbage" * 3000)
                target = Database if step == "_carry_over" else Path if step == "Path.replace" else os
                with mock.patch.object(target, step.rpartition(".")[2], side_effect=KeyboardInterrupt), \
                        contextlib.suppress(KeyboardInterrupt):
                    Database(path)
                self.assertEqual(self.games(path), 300)
                self.assertFalse((self.dir / "library.db.new").exists())

    def test_recovery_without_room_works_in_memory(self):
        path = self.library()
        path.write_bytes(b"garbage" * 3000)
        full = sqlite3.OperationalError("full")
        full.sqlite_errorcode = sqlite3.SQLITE_FULL
        with mock.patch.object(Database, "_recover", side_effect=full), self.assertLogs("mudosd.db", "WARNING"):
            db = Database(path)
        self.addCleanup(db.conn.close)
        self.assertEqual((db.unsaved, len(db.games())), (True, 300))
        self.assertEqual(path.read_bytes(), b"garbage" * 3000)

    def test_missing_library_comes_from_the_copy(self):
        path = self.library()
        path.unlink()
        with self.assertLogs("mudosd.db", "ERROR"):
            self.assertEqual(self.games(path), 300)

    def test_a_setting_that_does_not_read_comes_from_the_copy(self):
        path = self.library()
        with contextlib.closing(sqlite3.connect(path)) as conn:
            conn.execute("UPDATE settings SET value = 'tr' WHERE key = 'onboarding_done'")
            conn.commit()
        with self.assertLogs("mudosd.db", "WARNING"):
            db = Database(path)
        self.addCleanup(db.conn.close)
        self.assertIs(db.setting("onboarding_done"), True)

    def test_good_copy_is_not_replaced_by_a_much_smaller_library(self):
        path = self.library()
        copy = path.with_name("library.db.bak")
        before = copy.read_bytes()
        with contextlib.closing(sqlite3.connect(path)) as conn:
            conn.execute("DELETE FROM games WHERE CAST(key AS INTEGER) > 20")
            conn.commit()
        with self.assertLogs("mudosd.db", "WARNING"):
            self.games(path)
        self.assertEqual(copy.read_bytes(), before)

    def test_copy_never_takes_the_last_free_space(self):
        path = self.library()
        copy = path.with_name("library.db.bak")
        before = copy.read_bytes()
        with mock.patch("mudosd.db.shutil.disk_usage", return_value=SimpleNamespace(free=1 << 20)), \
                self.assertLogs("mudosd.db", "WARNING"):
            self.games(path)
        with mock.patch.object(Path, "replace", side_effect=OSError(28, "full")), \
                self.assertLogs("mudosd.db", "WARNING"):
            self.games(path)
        self.assertEqual(copy.read_bytes(), before)
        self.assertFalse((self.dir / "library.db.bak.tmp").exists())

    def test_library_that_is_not_a_database(self):
        path = self.dir / "library.db"
        path.write_bytes(b"garbage" * 3000)
        with self.assertLogs("mudosd.db", "WARNING"):
            db = Database(path)
        self.addCleanup(db.conn.close)
        self.assertEqual(db.games(), [])

    def test_compatibility_cache_is_made_again(self):
        (self.dir / "compat.db").write_bytes(b"garbage" * 3000)
        CompatibilityService(SimpleNamespace(paths=SimpleNamespace(data=self.dir))).close()

    def test_home_saves_settings_of_another_shape(self):
        paths = SimpleNamespace(config=self.dir, games=self.dir)
        (self.dir / "home-saves").mkdir()
        for text in ("null", "[]", '"x"', "", "{"):
            (self.dir / "home-saves/settings.json").write_text(text)
            self.assertEqual(HomeSaves(SimpleNamespace(paths=paths)).settings(), {})

    def test_romm_sign_in_of_another_shape(self):
        path = self.dir / "romm/auth.json"
        path.parent.mkdir()
        romm = RommProvider(SimpleNamespace(paths=SimpleNamespace(provider_config=lambda p: self.dir / p)))
        for text in ("null", "[]", "3"):
            path.write_text(text)
            self.assertIsNone(romm._auth())


class RommServer(http.server.BaseHTTPRequestHandler):
    """RomM as a bad network shows it: `mode` is what it answers next."""
    mode, body = "ok", b"R" * 3000

    def log_message(self, *_args):
        pass

    def answer(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("ETag", '"one"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        mode = type(self).mode
        if mode == "page":
            self.answer(200, b"<html>Log in to the hotel's Wi-Fi</html>", "text/html")
        elif isinstance(mode, int):
            self.answer(mode, b"{}")
        elif mode == "cut":
            self.send_response(200)
            self.send_header("Content-Length", "5000")
            self.end_headers()
            self.wfile.write(b'{"a":')
        elif isinstance(mode, bytes):
            self.answer(200, mode)
        elif "/content/" in self.path:
            start = int((self.headers.get("Range") or "bytes=0-")[6:].split("-")[0])
            self.answer(206 if start else 200, self.body[start:], "application/octet-stream")
        elif self.path.startswith("/api/roms"):
            self.answer(200, b'{"items": [], "total": 0}')
        else:
            self.answer(200, b"[]")


class RommOnABadNetwork(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        RommServer.mode = "ok"
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RommServer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        paths = SimpleNamespace(provider_config=lambda p: self.dir / p, install_root=lambda p: self.dir / "Games" / p,
                                bios=self.dir / "bios", data=self.dir)
        (self.dir / "romm").mkdir()
        (self.dir / "romm/auth.json").write_text(json.dumps(
            {"url": f"http://127.0.0.1:{server.server_port}", "token": "rmm_x"}))
        self.games = []
        self.ctx = SimpleNamespace(paths=paths, rpc=mock.Mock(), library=mock.Mock(),
                                   db=SimpleNamespace(games=lambda _p: self.games, update_game=mock.Mock()))
        self.romm = RommProvider(self.ctx)
        self.part = self.dir / "Mario.sfc.part"

    def job(self):
        return SimpleNamespace(total=0, resumable=True, update=lambda **_k: None, run_token=lambda: 1,
                               check_stop=lambda _t: None)

    def test_what_arrived_survives_trouble_and_sign_in_pages(self):
        for mode in (502, 429, 401, "page"):
            with self.subTest(mode):
                self.part.write_bytes(b"R" * 1000)
                self.part.with_name("Mario.sfc.part.tag").write_text('"one"')
                RommServer.mode = mode
                with self.assertRaises(ProviderError):
                    self.romm._download("/api/roms/1/content/Mario.sfc", self.dir / "Mario.sfc", self.job())
                self.assertEqual(self.part.read_bytes(), b"R" * 1000)
                self.assertFalse((self.dir / "Mario.sfc").exists())
        RommServer.mode = "ok"
        got = self.romm._download("/api/roms/1/content/Mario.sfc", self.dir / "Mario.sfc", self.job())
        self.assertEqual(got.read_bytes(), RommServer.body)

    def test_answer_cut_short_reads_as_unreachable(self):
        RommServer.mode = "cut"
        with self.assertRaisesRegex(ProviderError, "Could not reach"):
            self.romm._get_json("/api/platforms")

    def test_unreadable_library_is_not_an_empty_one(self):
        RommServer.mode = b"[]"
        with self.assertRaises(ProviderError):
            asyncio.run(self.romm.catalogue())

    def test_rows_that_cannot_be_used_are_left_out(self):
        good = {"id": 1, "fs_name": "Dr. Mario (v1.2).sfc"}
        self.assertTrue(romm._usable(good))
        for bad in (None, {"id": 1}, {**good, "id": "1/../.."}, {**good, "fs_name": "../../evil.sfc"},
                    {**good, "fs_name": "/etc/x"}, {**good, "fs_name": ".."}, {**good, "fs_name": "a\0"}):
            self.assertFalse(romm._usable(bad), bad)

    def test_part_the_server_will_not_carry_on_starts_over(self):
        """HTTP 416 used to wait for its own lock for ever."""
        self.part.write_bytes(b"R" * 1000)
        self.part.with_name("Mario.sfc.part.tag").write_text('"one"')
        RommServer.mode = "ok"
        real, asked = urllib.request.urlopen, []

        def urlopen(request, **kw):
            asked.append(request.get_header("Range"))
            if asked[-1]:
                raise urllib.error.HTTPError(request.full_url, 416, "", {}, None)
            return real(request, **kw)
        with mock.patch("mudosd.providers.romm.urllib.request.urlopen", urlopen):
            thread = threading.Thread(target=self.romm._download, daemon=True, args=(
                "/api/roms/1/content/Mario.sfc", self.dir / "Mario.sfc", self.job()))
            thread.start()
            thread.join(5)
        self.assertEqual((self.dir / "Mario.sfc").read_bytes(), RommServer.body)
        self.assertEqual(asked, ["bytes=1000-", None])

    def test_names_kept_from_before_they_were_checked(self):
        rows = [{"id": 1, "file": "a.sfc"}, {"id": 2, "file": "../../x"}, {"id": 3, "file": "/etc/x"}, 5]
        self.romm._index_file.write_text(json.dumps(rows))
        self.assertEqual([r["id"] for r in self.romm.rom_index()], [1])
        self.romm._get_json = lambda _p: {"fs_name": "../../evil", "files": [{"id": 1, "file_name": "a"}]}
        self.assertIsNone(self.romm._file_plan({"title": "x", "extra": {"rom_id": 1}}))

    def test_downloaded_game_stays_when_the_server_drops_it(self):
        folder = self.dir / "Games/romm/snes/1"
        folder.mkdir(parents=True)
        (folder / ".mudos-complete").touch()
        game = {"key": "1", "title": "Mario", "platform": "snes", "installed": True, "install_path": str(folder),
                "install_size": 3, "download_size": 3, "art": {}, "extra": {}}
        self.games = [game, {**game, "key": "2", "installed": False}]
        self.assertEqual([e["key"] for e in asyncio.run(self.romm.catalogue())], ["1"])

    def test_install_twice_keeps_the_game(self):
        folder = self.dir / "Games/romm/snes/1"
        folder.mkdir(parents=True)
        (folder / ".mudos-complete").touch()
        (folder / "Mario.sfc").write_bytes(b"R")
        RommServer.mode = 500
        self.romm._check_before = lambda *_a: None
        self.romm._firmware = self.ctx.library.provider.return_value.install = mock.AsyncMock()
        self.ctx.library.provider.return_value.system_for.return_value = SimpleNamespace(id="snes", emulator={})
        asyncio.run(self.romm.install({"title": "Mario", "extra": {
            "system": "snes", "platform_id": 1, "rom_id": 1, "fs_name": "Mario.sfc"}}, self.job()))
        self.assertTrue((folder / "Mario.sfc").is_file())


class MoveCutShort(unittest.TestCase):
    """Until every file is there, a move leaves nothing that looks like the game."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src, self.dst = self.dir / "a/7", self.dir / "b/romm/7"
        self.src.mkdir(parents=True)
        for name in (".mudos-complete", "disc 1.chd", "disc 2.chd"):
            (self.src / name).write_bytes(b"x" * 10)
        self.dst.parent.mkdir(parents=True)

    def move(self, src=None, dst=None, extras=(), update=lambda **_k: None, stop=None):
        storage._move_copy(src or self.src, dst or self.dst, SimpleNamespace(update=update), list(extras),
                           self.dir / "b/.mudos-moving/work", stop or threading.Event())

    def assert_untouched(self, there=()):
        self.assertEqual(sorted(p.name for p in self.dst.parent.iterdir()), sorted(there))
        self.assertFalse((self.dir / "b/.mudos-moving/work").exists())
        self.assertEqual(len(list(self.src.iterdir())), 3)

    def test_cancelled(self):
        """The job ends only once its thread has, and nothing is left."""
        copying, go_on = threading.Event(), threading.Event()

        def update(**_k):
            copying.set()
            go_on.wait(5)

        async def go():
            task = asyncio.create_task(storage._to_the_end(self.move, self.src, self.dst, (), update))
            await asyncio.to_thread(copying.wait, 5)
            task.cancel()
            await asyncio.sleep(0.05)
            self.assertFalse(task.done())
            go_on.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        asyncio.run(go())
        self.assert_untouched()

    def test_what_is_already_there_is_never_replaced(self):
        self.dst.mkdir()
        (self.dst / "save").write_text("80 hours")
        with self.assertRaisesRegex(RpcError, "already something called 7"):
            self.move()
        self.assertEqual((self.dst / "save").read_text(), "80 hours")
        self.assert_untouched(["7"])

    def test_taken_while_it_was_copied(self):
        """The disc's files that were placed already go again; not the player's."""
        cue, track = self.src / "disc 1.chd", self.src / "disc 2.chd"
        with mock.patch.object(storage.os, "sync", lambda: (self.dst.parent / "a.cue").write_text("mine")), \
                self.assertRaisesRegex(RpcError, "already something"):
            self.move(cue, self.dst.parent / "a.cue", [(track, self.dst.parent / "track.bin")])
        self.assertEqual((self.dst.parent / "a.cue").read_text(), "mine")
        self.assert_untouched(["a.cue"])

    def test_a_copy_with_something_missing_is_not_a_copy(self):
        lose = (self.dir / "b/.mudos-moving/work/0/disc 1.chd").unlink
        with mock.patch.object(storage.os, "sync", lose), self.assertRaisesRegex(RpcError, "not complete"):
            self.move()
        self.assert_untouched()

    def test_a_folder_that_cannot_be_read_stops_the_move(self):
        real = os.scandir

        def scandir(path):
            if Path(path).name == "data":
                raise PermissionError(13, "no")
            return real(path)
        (self.src / "disc 1.chd").unlink()
        (self.src / "data").mkdir()
        with mock.patch("os.scandir", scandir), self.assertRaises(PermissionError):
            self.move()
        self.assert_untouched()

    def test_links_that_would_break_are_refused(self):
        (self.src / "disc 1.chd").unlink()
        for to, fits in ((str(self.src / "disc 2.chd"), False), ("../../elsewhere", False), ("/", True), ("disc 2.chd", True)):
            link = self.src / "disc 1.chd"
            link.unlink(missing_ok=True)
            link.symlink_to(to)
            with self.subTest(to):
                if fits:
                    storage._check_movable(self.src, storage._tree(self.src), self.dst)
                else:
                    with self.assertRaisesRegex(RpcError, "link"):
                        self.move()
                    self.assert_untouched()

    def test_only_what_an_earlier_run_left_goes_at_the_start(self):
        folder = self.dir / "b/.mudos-moving"
        old, players = folder / ("move-" + "0" * 40), folder / "abc"
        for left in (old, players):
            (left / "game").mkdir(parents=True)
        precious = self.dir / "precious"
        precious.mkdir()
        (precious / ("move-" + "1" * 40)).mkdir()
        (folder / ("move-" + "2" * 40)).symlink_to(precious)
        manager = storage.StorageManager(SimpleNamespace())
        now = manager._staging(self.dir / "b", self.dir / "b")      # a move begun meanwhile
        now.mkdir()
        manager.drives = lambda: [{"id": "internal", "name": "Internal", "ready": True, "gamesRoot": str(self.dir / "b")}]
        asyncio.run(manager._clear_staging())
        self.assertEqual([p.exists() for p in (old, players, now)], [False, True, True])
        shutil.rmtree(folder)
        folder.symlink_to(precious)
        asyncio.run(manager._clear_staging())
        self.assertEqual(len(list(precious.iterdir())), 1)
        with self.assertRaisesRegex(RpcError, "link"):
            manager._staging(self.dir / "b", self.dir / "b")

    def test_a_disc_two_playlists_share(self):
        a, b, disc = (self.src / n for n in ("a.m3u", "b.m3u", "disc 1.chd"))
        a.write_text("disc 1.chd\n")
        b.write_text("disc 1.chd\n")
        with self.assertRaisesRegex(RpcError, "Another game uses disc 1.chd"):
            storage._disc_members(a, self.dst / "a.m3u")
        asyncio.run(emulation.EmulationProvider.uninstall(mock.Mock(), {"install_path": str(a)}))
        self.assertEqual([p.exists() for p in (a, b, disc)], [False, True, True])


class OddFiles(unittest.TestCase):
    """What players' own ROM folders really hold."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.games = Path(tmp.name) / "Games"
        self.roms = self.games / "roms/psx"
        self.roms.mkdir(parents=True)
        self.inbox = self.games / "Inbox"
        self.inbox.mkdir()
        self.save = self.games / "saves/hero.srm"
        self.save.parent.mkdir()
        self.save.write_text("80 hours")
        ctx = SimpleNamespace(paths=SimpleNamespace(roms=self.games / "roms", inbox=self.inbox,
                                                    bios=self.games / "bios"))
        self.emulation = emulation.EmulationProvider.__new__(emulation.EmulationProvider)
        self.emulation.ctx = ctx
        self.emulation.systems = emulation.load_systems()

    def test_a_disc_keeps_its_tracks_beside_it_or_stays_in_the_inbox(self):
        folder = self.inbox / "psx"
        (folder / "tracks").mkdir(parents=True)
        (folder / "Game.cue").write_text('FILE "tracks/1.bin" BINARY\n')
        (folder / "tracks/1.bin").write_text("mine")
        (self.roms / "tracks").mkdir()
        other = self.roms / "tracks/1.bin"
        other.write_text("another game's")
        self.emulation.sort_inbox()
        self.assertEqual((other.read_text(), (folder / "Game.cue").exists()), ("another game's", True))
        other.unlink()
        self.emulation.sort_inbox()
        self.assertEqual((other.read_text(), (self.roms / "Game.cue").exists()), ("mine", True))

    def test_a_disc_sheet_only_takes_its_own_files_with_it(self):
        text = f'FILE "../../saves/hero.srm" BINARY\nFILE "{self.save}" BINARY\nFILE "game.bin" BINARY\n'
        cue = self.roms / "game.cue"
        cue.write_text(text)
        (self.roms / "game.bin").write_bytes(b"x")
        asyncio.run(self.emulation.uninstall({"install_path": str(cue)}))
        self.assertEqual(list(self.roms.iterdir()), [])
        self.assertTrue(self.save.is_file())
        (self.inbox / "psx").mkdir()
        (self.inbox / "psx/game.cue").write_text(text)
        self.emulation.sort_inbox()
        self.assertTrue((self.roms / "game.cue").is_file())
        self.assertTrue(self.save.is_file())

    def test_playlist_that_lists_itself(self):
        m3u = self.roms / "game.m3u"
        m3u.write_text("game.m3u\ndisc.chd\n")
        self.assertEqual(emulation._referenced(m3u), [self.roms / "disc.chd"])

    def test_one_file_that_cannot_be_moved_leaves_the_rest_sorted(self):
        for name in ("a.sfc", "b.sfc"):
            (self.inbox / name).write_bytes(b"x")
        real = emulation.shutil.move
        with mock.patch.object(emulation.shutil, "move", side_effect=[OSError(28, "No space left"), real]) as move:
            with self.assertLogs(emulation.log, "WARNING"):
                self.emulation.sort_inbox()
        self.assertEqual(move.call_count, 2)

    def test_big_library_lists_on_a_full_disk(self):
        db = Database(self.games / "library.db")
        self.addCleanup(db.conn.close)
        # Its default sorts in /var/tmp, on the console's own disk.
        self.assertEqual(db.conn.execute("PRAGMA temp_store").fetchone()[0], 2)

    def test_name_that_is_not_text_leaves_only_itself_out(self):
        db = Database(self.games / "library.db")
        self.addCleanup(db.conn.close)
        with self.assertLogs("mudosd.db", "WARNING"):
            db.sync_provider("emulation", [{"key": "bad\udcff", "title": "x"}, {"key": "1", "title": "half \ud83d"},
                                           {"key": "2", "title": None}])
        self.assertEqual({g["title"] for g in db.games()}, {"half ?", "2"})
        self.assertFalse(emulation._nameable(Path("/roms/bad\udcff.sfc")))


class SavesKept(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.state = {}
        self.game = {"id": "romm:1", "title": "Mario", "provider": "romm", "installed": True, "extra": {"rom_id": 1}}
        self.ctx = SimpleNamespace(
            paths=SimpleNamespace(games=self.dir / "Games", config=self.dir / "config"), rpc=mock.Mock(),
            launcher=SimpleNamespace(state=lambda: None),
            db=SimpleNamespace(setting=lambda k, d=None: self.state.get(k, d), set_setting=self.state.__setitem__,
                               game=lambda _i: self.game))
        self.saves = CloudSaves(self.ctx)
        self.saves.service = lambda _g: "romm"
        self.saves.sync_profile = mock.AsyncMock()

    def sync(self, stem, local, romm, direction):
        with mock.patch.object(self.saves, "_retro_files", return_value=(stem, local)), \
                mock.patch.object(self.saves, "_romm_auth", return_value={"url": "http://romm.test", "token": "t"}), \
                mock.patch("mudosd.saves._http", romm.http):
            self.saves._romm_sync(self.game, "A", direction, False, {})

    def test_save_of_a_name_with_dots_comes_down_under_that_name(self):
        stem = self.dir / "saves/Dr. Mario (v1.2)"
        romm = RomM()
        romm.put("cloud", name="x.srm")
        self.sync(stem, {}, romm, "down")
        self.assertEqual([p.name for p in stem.parent.iterdir()], ["Dr. Mario (v1.2).srm"])

    def test_name_with_quotes_goes_up_whole(self):
        save = self.dir / 'Say "Hi".srm'
        save.write_bytes(b"x")
        romm = RomM()
        self.sync(self.dir / 'Say "Hi"', {"autosave": save}, romm, "up")
        self.assertEqual((romm.head()["file_name"], romm.text()), ("Say %22Hi%22.srm", "x"))

    def test_snapshot_with_the_clock_behind_is_kept(self):
        save = self.dir / "a.srm"
        save.write_text("80 hours")
        root = self.dir / "Games/saves/snapshots/romm_1"
        for i in range(5):
            (root / f"20990101-00000{i}").mkdir(parents=True)
        self.saves.snapshot("romm:1", [save])
        self.assertEqual([p.read_text() for p in root.rglob("*.srm")], ["80 hours"])
        self.assertEqual(len(list(root.iterdir())), 5)

    def test_snapshot_cut_short_does_not_push_out_a_whole_one(self):
        save = self.dir / "a.srm"
        save.write_text("x")
        root = self.dir / "Games/saves/snapshots/romm_1"
        for i in range(5):
            (root / f"20200101-00000{i}").mkdir(parents=True)
        with mock.patch("mudosd.saves.shutil.copy2", side_effect=OSError(28, "full")), self.assertRaises(OSError):
            self.saves.snapshot("romm:1", [save])
        self.assertEqual(len(list(root.glob("20200101-*"))), 5)
        self.assertEqual(len(list(root.iterdir())), 5)

    def test_failed_download_is_not_reported_as_synced(self):
        async def romm(_game, direction, _force):
            if direction == "down":
                raise ProviderError("RomM error 500.")
            return 1
        self.saves._romm = romm
        with self.assertLogs("mudosd.saves", "WARNING"):
            answer = asyncio.run(self.saves.rpc_sync("romm:1"))
        self.assertEqual((answer["state"], answer["message"]), ("error", "RomM error 500."))

    def test_never_left_syncing(self):
        async def run():
            self.saves._romm = lambda *_a: asyncio.sleep(60)
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(self.saves.before("romm:1"), 0.01)
            self.assertEqual(self.saves._public("romm:1")["state"], "error")
        asyncio.run(run())
        self.state["saves:romm:1"] = {"state": "syncing"}       # the power went during one
        self.assertEqual(CloudSaves._public(self.saves, "romm:1")["state"], "error")


class CompanionInput(unittest.TestCase):
    def test_any_text_can_be_compared(self):
        self.assertFalse(companion._same("\u00e9\u00e9", "ABC123"))
        self.assertTrue(companion._same("ABC123", "ABC123"))

    def test_long_names_fit_the_disk_and_keep_their_extension(self):
        for name in ("\u65e5\u672c\u8a9e" * 60 + ".sfc", "x" * 300 + ".sfc"):
            short = companion.safe_filename(name)
            self.assertLessEqual(len(short.encode()), 200)
            self.assertTrue(short.endswith(".sfc"))
        self.assertEqual(companion.safe_filename("Dr. Mario (v1.2).sfc"), "Dr. Mario (v1.2).sfc")

    def test_names_that_read_as_the_folder_above(self):
        for name in (". ..", ".. .", " . . ", "a/. .."):
            self.assertEqual(companion._safe_relpath(name), "", name)
        self.assertEqual(companion._safe_relpath("a/. .b"), "a/b")

    def test_a_link_goes_not_what_it_points_to(self):
        with tempfile.TemporaryDirectory() as tmp:
            roms, inbox = Path(tmp) / "roms", Path(tmp) / "inbox"
            roms.mkdir()
            inbox.mkdir()
            (roms / "game").mkdir()
            (roms / "game/rom").touch()
            service = companion.Companion.__new__(companion.Companion)
            service._areas = lambda: {"roms": ("ROMs", roms), "inbox": ("Inbox", inbox)}
            service._changed = lambda _a: None
            for name, to in (("folder", roms / "game"), ("file", roms / "game/rom")):
                (inbox / name).symlink_to(to)
                self.assertEqual(service._rename("inbox", name, "x"), "x")
                asyncio.run(service._delete("inbox", "x"))
                self.assertEqual((list(inbox.iterdir()), (roms / "game/rom").is_file()), ([], True))
            with self.assertRaises(PermissionError):
                asyncio.run(service._delete("inbox", ""))
            asyncio.run(service._delete("roms", "game/"))
            self.assertEqual(list(roms.iterdir()), [])

    def test_negative_length_is_refused(self):
        with self.assertRaises(ValueError):
            companion._length({"content-length": "-5"})


class ModsKeepTheGamePlayable(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.game = {"id": "epic:A", "title": "A", "provider": "epic", "platform": "windows", "installed": True,
                     "install_path": str(self.dir), "extra": {}}
        self.jobs = []

        def submit(_id, _title, _kind, _work):
            self.jobs.append(SimpleNamespace(state="running", update=lambda **_k: None, public=lambda: {}))
            return self.jobs[-1]
        self.mods = Mods(SimpleNamespace(
            paths=SimpleNamespace(games=self.dir, inbox=self.dir / "Inbox", data=self.dir), mode="console",
            library=SimpleNamespace(game=lambda _i: self.game), launcher=SimpleNamespace(current=None),
            jobs=SimpleNamespace(submit=submit)))
        self.profile = self.mods._dir("epic:A") / "profile.json"
        self.profile.parent.mkdir(parents=True)

    def test_damaged_list_of_mods(self):
        for text in ("", "{", '{"a": 1}', "null"):
            self.profile.write_text(text)
            with self.assertLogs("mudosd.mods", "WARNING"):
                self.mods.prepare(self.game, SimpleNamespace(argv=[], env={}))
            self.assertTrue(self.profile.with_name("profile.json.damaged").is_file())
            self.assertEqual(self.mods.rpc_status("epic:A")["mods"], [])
        self.profile.write_text('[1, {"id": "x"}, {"id": "..", "enabled": true}, {"id": "a1", "enabled": false}]')
        self.assertEqual([m["id"] for m in self.mods._profile("epic:A")], ["a1"])

    def test_a_patch_outside_the_mods_folder(self):
        folder = self.profile.parent / "a1"
        folder.mkdir()
        (folder / "patch.ips").touch()
        (self.dir / "x.ips").touch()
        mod = {"id": "a1", "enabled": True, "kind": "patch"}
        for file, found in (("patch.ips", True), (str(self.dir / "x.ips"), False), ("../../x.ips", False), (None, False)):
            self.profile.write_text(json.dumps([{**mod, "file": file}]))
            if found:
                self.assertEqual(self.mods.emulator_profile("epic:A")[0], folder / "patch.ips")
            else:
                with self.assertRaisesRegex(RpcError, "missing its patch file"):
                    self.mods.emulator_profile("epic:A")

    def test_damaged_archive_says_so(self):
        inbox = self.dir / "Inbox/Mods"
        inbox.mkdir(parents=True)
        with zipfile.ZipFile(inbox / "a.zip", "w", zipfile.ZIP_DEFLATED) as out:
            out.writestr("a", bytes(range(256)) * 50)
        data = bytearray((inbox / "a.zip").read_bytes())
        data[31:71] = b"\xff" * 40
        (inbox / "a.zip").write_bytes(data)
        with self.assertRaisesRegex(RpcError, "damaged. Download it again"):
            asyncio.run(self.mods.rpc_import("epic:A", "a.zip"))

    def test_second_mod_while_one_installs_is_refused_not_dropped(self):
        async def run():
            with mock.patch("mudosd.mods.thunderstore.community_for", return_value="a"):
                await self.mods.rpc_install_package("epic:A", "Some-One")
                await self.mods.rpc_install_package("epic:A", "Some-One")
                with self.assertRaisesRegex(RpcError, "still installing"):
                    await self.mods.rpc_install_package("epic:A", "Some-Two")
                self.jobs[-1].state = "done"
                await self.mods.rpc_install_package("epic:A", "Some-Two")
        asyncio.run(run())


class InstallsAfterARestart(unittest.TestCase):
    def test_the_chosen_drive_is_remembered(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ctx = SimpleNamespace(paths=SimpleNamespace(data=Path(tmp.name)), rpc=mock.Mock(),
                              launcher=SimpleNamespace(current=None),
                              db=SimpleNamespace(game=lambda i: {"id": i, "provider": "epic", "title": i, "extra": {}}))
        ctx.jobs = JobQueue(ctx)
        library = Library(ctx, [SimpleNamespace(id="epic")])
        library.queue_install("epic:1", "uuid:CARD")
        library.queue_install("epic:2")
        ctx.jobs.pause(ctx.jobs.jobs[0].id)
        after = JobQueue(ctx)
        self.assertEqual(sorted(after.saved_installs()), [("epic:1", True), ("epic:2", False)])
        self.assertEqual(after.saved_storage, {"epic:1": "uuid:CARD"})


class ImportCutShort(unittest.TestCase):
    def test_what_it_left_is_removed_but_not_one_under_way(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "local"
        for name in (".import-left", ".import-busy", "game"):
            (root / name).mkdir(parents=True)
        local = LocalGameProvider(SimpleNamespace(paths=SimpleNamespace(install_root=lambda p: Path(tmp.name) / p,
                                                                    games=Path(tmp.name)), rpc=mock.Mock()))
        self.assertEqual(local.root, root)
        local._keys_taken.add("busy")
        local._sweep_staging()
        self.assertEqual(sorted(p.name for p in root.iterdir()), [".import-busy", "game"])


class DiskThatCannotBeWritten(unittest.TestCase):
    """Full, or read-only after errors: the console still starts, as it was."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_library_is_read_and_worked_on_in_memory(self):
        path = self.dir / "library.db"
        db = Database(path)
        self.assertFalse(db.unsaved)
        db.set_setting("onboarding_done", True)
        db.conn.close()
        for code in (sqlite3.SQLITE_FULL, sqlite3.SQLITE_READONLY):
            err = sqlite3.OperationalError("no")
            err.sqlite_errorcode = code
            real, calls = Database._open, []

            def opening(this, err=err, real=real, calls=calls):
                calls.append(1)
                if len(calls) == 1:
                    raise err
                real(this)
            with mock.patch.object(Database, "_open", opening), self.assertLogs("mudosd.db", "ERROR"):
                db = Database(path)
            self.addCleanup(db.conn.close)
            self.assertTrue(db.unsaved)
            self.assertTrue(db.setting("onboarding_done"))
            db.set_setting("x", 1)
            self.assertEqual(db.setting("x"), 1)

    def test_unwritable_disk_with_nothing_there(self):
        (self.dir / "file").touch()
        data = self.dir / "file/mudos"
        with self.assertLogs("mudosd", "WARNING"):
            db = Database(data / "library.db")
            self.addCleanup(db.conn.close)
            CompatibilityService(SimpleNamespace(paths=SimpleNamespace(data=data))).close()
        self.assertEqual((db.unsaved, db.games()), (True, []))

    def test_a_disk_filled_by_a_game_does_not_keep_it_from_ending(self):
        db = Database(self.dir / "library.db")
        self.addCleanup(db.conn.close)
        db.conn.execute("PRAGMA query_only=ON")
        with self.assertLogs("mudosd", "WARNING") as logs:
            db.record_play("epic:1", 1, 2)
            CloudSaves(SimpleNamespace(db=db, rpc=mock.Mock(), paths=SimpleNamespace(games=self.dir, config=self.dir))
                       )._set_state("epic:1", state="syncing")
        self.assertEqual(len(logs.output), 2)

    def test_folders_that_cannot_be_made(self):
        (self.dir / "file").touch()
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.dir / "file"), "HOME": str(self.dir)}), \
                self.assertLogs("mudosd.paths", "ERROR"):
            Paths.from_env().ensure()

    def test_full_drive_is_said_in_words(self):
        async def go():
            ctx = SimpleNamespace(paths=SimpleNamespace(data=self.dir), rpc=mock.Mock())
            queue = JobQueue(ctx)

            async def work(_job):
                raise OSError(28, "No space left on device")
            job = queue.submit("epic:1", "x", "install", work)
            queue.start()
            with self.assertLogs("mudosd.jobs", "ERROR"):
                while job.state != "failed":
                    await asyncio.sleep(0.01)
            queue._runner.cancel()
            self.assertEqual(job.error, "The drive is full. Free some space, then try again.")
        asyncio.run(asyncio.wait_for(go(), 5))


class RpcInput(unittest.TestCase):
    def test_a_message_that_is_not_a_request_is_answered(self):
        async def go(path):
            server = RpcServer(path)
            await server.start()
            reader, writer = await asyncio.open_unix_connection(str(path))
            for line in (b"[1]\n", b"5\n", b"null\n"):
                writer.write(line)
                answer = json.loads(await asyncio.wait_for(reader.readline(), 2))
                self.assertEqual(answer["error"]["code"], -32600)
            writer.close()
            await server.close()
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(go(Path(tmp) / "s"))


if __name__ == "__main__":
    unittest.main()
