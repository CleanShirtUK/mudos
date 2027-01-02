"""F11: a multi-file RomM game comes a file at a time, so a pause keeps the
files done and the one in progress carries on (no more "starts over")."""
import asyncio
import hashlib
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.jobs import Job  # noqa: E402
from mudosd.providers.romm import RommProvider  # noqa: E402

BASE = b"B" * (3 << 20)
UPDATE = b"U" * (2 << 20)
DLC = b"D" * 1000
FILES = [
    {"id": 1, "file_name": "Game [v0].nsp", "file_path": "roms/switch/Game", "file_size_bytes": len(BASE)},
    {"id": 2, "file_name": "Game [v1].nsp", "file_path": "roms/switch/Game/update", "file_size_bytes": len(UPDATE)},
    {"id": 3, "file_name": "dlc.nsp", "file_path": "roms/switch/Game/dlc", "file_size_bytes": len(DLC)},
]
BODY = {1: BASE, 2: UPDATE, 3: DLC}


class Server(BaseHTTPRequestHandler):
    requests: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/api/roms/7":
            data = json.dumps({"fs_path": "roms/switch", "fs_name": "Game", "files": FILES}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        fid = int(urllib.parse.parse_qs(url.query)["file_ids"][0])
        body, name = BODY[fid], next(f["file_name"] for f in FILES if f["id"] == fid)
        start = 0
        rng = self.headers.get("Range")
        Server.requests.append((fid, rng))
        if rng:
            start, _, end = rng[6:].partition("-")
            start = int(start)
            end = int(end) if end else len(body) - 1
            part = body[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(body)}")
        else:
            part = body
            self.send_response(200)
        self.send_header("ETag", f'"tag{fid}"')
        self.send_header("Content-Disposition", f"attachment; filename=\"{urllib.parse.quote(name)}\"")
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        self.wfile.write(part)


class PerFile(unittest.TestCase):
    def setUp(self):
        Server.requests = []
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        ctx = SimpleNamespace(paths=SimpleNamespace(data=root, install_root=lambda pid: root / pid,
                                                    provider_config=lambda pid: root / "cfg" / pid))
        self.romm = RommProvider(ctx)
        self.romm._save_auth(f"http://127.0.0.1:{self.srv.server_port}", "rmm_t")
        self.game = {"title": "Game", "extra": {"rom_id": 7, "fs_name": "Game", "folder": True}}
        self.folder = root / "switch" / "7"
        self.folder.mkdir(parents=True)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def test_plan_keeps_the_folder_layout(self):
        plan = self.romm._file_plan(self.game)
        self.assertEqual([rel for _, rel, _, _ in plan["files"]],
                         ["Game [v0].nsp", "update/Game [v1].nsp", "dlc/dlc.nsp"])
        self.assertEqual(plan["m3u"], "Game.m3u")

    def test_pause_keeps_files_done_and_resumes_the_rest(self):
        plan = self.romm._file_plan(self.game)
        job = Job(game_id="romm:7", title="Game", kind="install")
        token = job.run_token()
        real = job.update

        def update(**f):   # pause once a megabyte of the update has arrived
            real(**f)
            if f.get("downloaded", 0) >= len(BASE) + (1 << 20):
                job._halted.add(token)
        job.update = update
        Server.requests = []
        with self.assertRaises(asyncio.CancelledError):
            self.romm._download_files(7, plan, self.folder, job)
        self.assertEqual((self.folder / "Game [v0].nsp").read_bytes(), BASE)
        self.assertTrue((self.folder / "update" / "Game [v1].nsp.part").is_file())

        Server.requests = []
        job.update = real
        job._halted.clear()
        self.romm._download_files(7, plan, self.folder, job)
        self.assertEqual((self.folder / "update" / "Game [v1].nsp").read_bytes(), UPDATE)
        self.assertEqual((self.folder / "dlc" / "dlc.nsp").read_bytes(), DLC)
        self.assertEqual([fid for fid, _ in Server.requests], [2, 3])   # the base was not fetched again
        self.assertTrue(Server.requests[0][1].startswith("bytes=1"))       # the update carried on
        self.assertEqual((self.folder / "Game.m3u").read_text().splitlines(),
                         ["Game [v0].nsp", "update/Game [v1].nsp", "dlc/dlc.nsp"])
        self.assertEqual(job.downloaded, len(BASE) + len(UPDATE) + len(DLC))
        self.assertTrue(job.resumable)

    def port(self, files: dict, where="mudos-roms/game/files"):
        """A recomp built on this game, with its copy of the files."""
        top = Path(self.tmp.name) / "ports" / "Recomp"
        for name, body in files.items():
            path = top / where / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        self.romm.ctx.db = SimpleNamespace(
            games=lambda p: [{"install_path": str(top), "extra": {"plays": "romm:7"}},
                             {"install_path": str(top), "extra": {"plays": "romm:8"}}],
            game=lambda i: {"install_path": str(self.folder)} if i == "romm:7" else None)
        return top / where

    def test_a_ports_files_are_not_fetched_again(self):
        for where in ("mudos-roms/game/files", ".mudos-roms/game/.mudos-fetch"):
            with self.subTest(where):
                kept = self.port({"Game [v0].nsp": BASE, "dlc.nsp": b"X" * 1000}, where)
                plan = self.romm._file_plan(self.game)
                plan["files"][2] = (*plan["files"][2][:3], hashlib.sha1(DLC).hexdigest())
                Server.requests = []
                job = Job(game_id="romm:7", title="Game", kind="install")
                self.romm._download_files(7, plan, self.folder, job, self.romm._kept_by_ports(7))
                self.assertEqual([fid for fid, _ in Server.requests], [2, 3])      # the other dlc.nsp is not it
                self.assertTrue((self.folder / "Game [v0].nsp").samefile(kept / "Game [v0].nsp"))
                self.assertEqual((self.folder / "dlc" / "dlc.nsp").read_bytes(), DLC)
                self.assertEqual(job.downloaded, len(BASE) + len(UPDATE) + len(DLC))
                shutil.rmtree(self.folder)
                shutil.rmtree(Path(self.tmp.name) / "ports")

    def test_a_kept_file_renamed_unpacked_or_on_another_drive(self):
        job = Job(game_id="romm:7", title="Game", kind="install")
        kept = self.port({"rom.nsp": BASE, "small.z64": DLC})
        files = self.romm._kept_by_ports(7)
        take = lambda name, size, sha1="": self.romm._take_kept(files, self.folder / name, size, sha1, job)  # noqa: E731
        self.assertIsNone(take("Game.nsp", len(BASE), "0" * 40))
        self.assertIsNone(take("Game.z64", len(DLC)))                      # too small to be sure by its size
        self.assertIsNone(take("Game.zip", 400))
        self.assertEqual(take("Game.zip", 400, hashlib.sha1(DLC).hexdigest()).name, "Game.z64")
        with mock.patch("mudosd.providers.romm.os.link", side_effect=OSError):
            got = take("Game.nsp", len(BASE))
        self.assertEqual(got.read_bytes(), BASE)
        self.assertFalse(got.samefile(kept / "rom.nsp"))

    def test_an_install_looks_from_the_services_thread(self):
        """SQLite answers only the thread that opened it; the download runs in another."""
        kept = self.port({"Game [v0].nsp": BASE, "Game [v1].nsp": UPDATE, "dlc.nsp": DLC})
        games, here = self.romm.ctx.db.games, threading.get_ident()

        def asked(provider):
            self.assertEqual(threading.get_ident(), here)
            return games(provider)
        self.romm.ctx.db.games = asked
        self.romm._system = lambda g: SimpleNamespace(id="switch", kyty=False)
        self.romm._check_before = self.romm._check_after = lambda *a: None
        self.romm._firmware = mock.AsyncMock()
        self.romm.ctx.library = SimpleNamespace(provider=lambda i: SimpleNamespace(install=mock.AsyncMock()))
        self.game["extra"].update(platform_id=1, system="switch")
        asyncio.run(self.romm.install(self.game, Job(game_id="romm:7", title="Game", kind="install"), Path(self.tmp.name)))
        self.assertTrue((self.folder / "dlc" / "dlc.nsp").samefile(kept / "dlc.nsp"))
        self.assertTrue((self.folder / ".mudos-complete").is_file())
        self.assertEqual([r for _, r in Server.requests], ["bytes=0-0"])        # how it would send them, no more

    def test_installed_files_only_when_whole(self):
        self.port({})
        (self.folder / "a.iso").write_bytes(b"a")
        self.assertEqual(self.romm.installed_files(7), [])
        (self.folder / ".mudos-complete").touch()
        self.assertEqual(self.romm.installed_files(7), [self.folder / "a.iso"])
        self.assertEqual(self.romm.installed_files(9), [])

    def test_one_file_comes_alone_without_a_playlist(self):
        saved = FILES[:]
        FILES[:] = FILES[2:]
        FILES[0] = dict(FILES[0], file_path="roms/switch/Game")
        try:
            plan = self.romm._file_plan(self.game)
            self.assertEqual([rel for _, rel, _, _ in plan["files"]], ["dlc.nsp"])
            job = Job(game_id="romm:7", title="Game", kind="install")
            self.romm._download_files(7, plan, self.folder, job)
            self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["dlc.nsp"])
        finally:
            FILES[:] = saved

    def test_server_sending_the_zip_for_a_file_means_the_zip(self):
        with mock.patch("mudosd.providers.romm._served_name", lambda h: "Game.zip"):
            self.assertIsNone(self.romm._file_plan(self.game))

class ClearExcept(unittest.TestCase):
    def test_keeps_only_what_is_named(self):
        from mudosd.providers.romm import _clear_except
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp)
            (f / "update").mkdir()
            (f / "old").mkdir()
            for name in ("a.nsp", "update/b.nsp.part", "old/x", "game.zip.part"):
                (f / name).write_text("x")
            _clear_except(f, {f / "a.nsp", f / "update" / "b.nsp.part"})
            self.assertEqual(sorted(str(p.relative_to(f)) for p in f.rglob("*")),
                             ["a.nsp", "update", "update/b.nsp.part"])


if __name__ == "__main__":
    unittest.main()
