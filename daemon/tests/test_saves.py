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
    """A RomM download stopped part way carries on from its .part."""

    def test_resumes_from_part(self):
        import hashlib, tempfile, threading, urllib.request
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from pathlib import Path
        from types import SimpleNamespace
        from mudosd.providers.romm import RommProvider
        body = bytes(range(256)) * 4096
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                rng = self.headers.get("Range")
                seen.append(rng)
                start = int(rng[6:-1]) if rng else 0
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(body) - start))
                self.end_headers()
                self.wfile.write(body[start:])

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            fake = SimpleNamespace(_request=lambda path: urllib.request.Request(url + path))
            job = SimpleNamespace(total=0, update=lambda **k: None)
            with tempfile.TemporaryDirectory() as d:
                dest = Path(d) / "game.bin"
                Path(d, "game.bin.part").write_bytes(body[:300000])
                got = RommProvider._download(fake, "/f", dest, job, hashlib.sha1(body).hexdigest())
                self.assertEqual(got.read_bytes(), body)
            self.assertEqual(seen, ["bytes=300000-"])
        finally:
            server.shutdown()
