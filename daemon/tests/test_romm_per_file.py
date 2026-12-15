"""F11: a multi-file RomM game comes a file at a time, so a pause keeps the
files done and the one in progress carries on (no more "starts over")."""
import asyncio
import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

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
        from unittest import mock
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
