import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mudosd import procutil
from mudosd.cloud_login import Login, RpcError, https, request
from mudosd.homesaves import HomeSaves


class Approvals(unittest.IsolatedAsyncioTestCase):
    def test_https(self):
        for url in ("http://example.org", "https://name@example.org", "https://other.invalid"):
            with self.assertRaises(RpcError):
                https(url, "https://example.org")

    async def test_device_grants(self):
        for kind in ("onedrive", "drive", "dropbox"):
            login = Login(kind, {"clientId": "client", "clientSecret": "local"}, "rclone")
            token = {"access_token": "a", "refresh_token": "r", "expires_in": 100}
            answers = [{"user_code": "123", "device_code": "private", "expires_in": 60,
                        "verification_uri": "https://example.org"}, {"error": "authorization_pending"},
                       token, {"id": "disk", "driveType": "personal"}]
            with patch("mudosd.cloud_login.request", side_effect=[token] if kind == "dropbox" else answers):
                public = await login.start()
                self.assertNotIn("private", str(public))
                if kind != "dropbox":
                    self.assertIsNone(await login.poll())
                    login.next_poll = 0
                fields = await login.poll("code")
                self.assertEqual(fields["type"], kind)
                self.assertEqual(json.loads(fields["token"])["refresh_token"], "r")
                if kind == "onedrive":
                    self.assertEqual(fields["drive_id"], "disk")

    async def test_nextcloud(self):
        login = Login("nextcloud", {}, "rclone")
        answers = [{"login": "https://example.org/login", "poll": {"endpoint": "https://example.org/poll",
                    "token": "private"}}, {"loginName": "test", "appPassword": "temporary"}]
        with patch("mudosd.cloud_login.request", side_effect=answers), \
                patch("mudosd.procutil.run", new=AsyncMock(return_value="obscured")) as run:
            self.assertEqual(await login.start("https://example.org"), {"url": "https://example.org/login"})
            fields = await login.poll()
            self.assertNotIn("temporary", str(run.call_args.args))
            self.assertEqual(fields["pass"], "obscured")
            self.assertEqual(fields["url"], "https://example.org/remote.php/dav/files/test/")

    async def test_destination_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = SimpleNamespace(games=Path(tmp), config=Path(tmp), libexec=Path(tmp))
            home = HomeSaves(SimpleNamespace(paths=paths))
            home.dir.mkdir()
            home._write_config("server", 22, "test", "saves")
            before = home.rclone_conf
            (home.dir / "settings.json").write_text('{"host":"server","on":true}')
            home._login = login = Login("webdav", {}, "rclone")
            fields = {"type": "webdav", "url": "https://example.org", "pass": "obscured"}
            with patch("mudosd.procutil.run", side_effect=OSError), self.assertRaises(OSError):
                await home._activate_cloud(login, fields)
            self.assertEqual(home.settings()["host"], "server")
            self.assertEqual(home.rclone_conf, before)
            with patch("mudosd.procutil.run", new=AsyncMock()):
                await home._activate_cloud(login, fields)
            self.assertIn("type = sftp", before.read_text())
            self.assertEqual(home.rclone_conf.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("obscured", str(home.status()))
            self.assertEqual(HomeSaves(home.ctx).rclone_conf, home.rclone_conf)

    def test_default_clients_and_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = SimpleNamespace(games=Path(tmp), config=Path(tmp), libexec=Path(tmp))
            home = HomeSaves(SimpleNamespace(paths=paths))
            clients = home.clients()
            self.assertIn("drive", clients)
            self.assertNotIn("dropbox", clients)
            self.assertTrue(clients["drive"]["clientId"])
            self.assertTrue(clients["drive"]["clientSecret"])
            status = home.status()
            self.assertEqual([s["id"] for s in status["services"]], ["drive"])
            self.assertNotIn(clients["drive"]["clientSecret"], str(status))

            home.dir.mkdir(parents=True, exist_ok=True)
            (home.dir / "clients.json").write_text(json.dumps({
                "drive": None,
                "dropbox": {"clientId": "custom-dropbox"},
            }))
            overridden = home.clients()
            self.assertNotIn("drive", overridden)
            self.assertEqual(overridden["dropbox"]["clientId"], "custom-dropbox")

    def test_oauth_error_statuses_parse_json(self):
        for code, err_name in ((428, "authorization_pending"), (429, "slow_down"), (403, "access_denied")):
            body = io.BytesIO(json.dumps({"error": err_name}).encode())
            http_err = urllib.error.HTTPError("https://oauth2.googleapis.com/token", code, "err", {}, body)
            opener = SimpleNamespace(open=lambda *_a, _e=http_err, **_k: (_ for _ in ()).throw(_e))
            with patch("urllib.request.build_opener", return_value=opener):
                self.assertEqual(request("https://oauth2.googleapis.com/token", {"a": "b"}), {"error": err_name})

    async def test_switch_ssh_to_drive_pulls_and_pushes(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = SimpleNamespace(games=Path(tmp) / "games", config=Path(tmp) / "cfg", libexec=Path(tmp))
            events = []
            rpc = SimpleNamespace(notify=lambda m, p: events.append((m, p)))
            home = HomeSaves(SimpleNamespace(paths=paths, rpc=rpc))
            home.dir.mkdir(parents=True)
            home._write_config("nas.local", 22, "josh", "mudos-saves")
            old_conf = home.rclone_conf
            (home.dir / "settings.json").write_text(json.dumps({
                "on": True, "host": "nas.local", "port": 22, "user": "josh", "folder": "mudos-saves",
            }))

            calls = []

            async def fake_run(argv, **_kwargs):
                calls.append(argv)
                if "copy" in argv:
                    src, dst = argv[-2], argv[-1]
                    if src == "home:mudos-saves":
                        # Simulate pull from old SSH server into staging dir
                        stage = Path(dst)
                        (stage / "Hades").mkdir(parents=True, exist_ok=True)
                        (stage / "Hades" / "mapping.yaml").write_text("backup: 1\n")
                        (stage / "profiles").mkdir(parents=True, exist_ok=True)
                        (stage / "profiles" / "ps2_burnout3.json").write_text('{"res":"2x"}')
                    else:
                        # Push to new Google Drive remote
                        self.assertIn("--update", argv)
                        self.assertTrue((Path(src) / "Hades" / "mapping.yaml").is_file())
                        self.assertEqual(dst, "home:mudos-saves")
                return ""

            home._login = login = Login("drive", {"clientId": "c", "clientSecret": "s"}, "rclone")
            fields = {"type": "drive", "client_id": "c", "client_secret": "s", "scope": "drive.file", "token": "{}"}
            with patch("mudosd.procutil.run", side_effect=fake_run):
                migration = await home._activate_cloud(login, fields)

            self.assertEqual(migration["from"], "nas.local")
            self.assertEqual(migration["source"], "remote")
            self.assertEqual(migration["files"], 2)
            self.assertEqual(home.settings()["cloud"], "drive")
            self.assertIn("type = sftp", old_conf.read_text())
            self.assertTrue((home.local / "Hades" / "mapping.yaml").is_file())
            self.assertFalse((home.local / "profiles").exists())
            self.assertTrue((home.config.parent / "profiles" / "ps2_burnout3.json").is_file())
            copy_confs = [c[c.index("--config") + 1] for c in calls if "copy" in c]
            self.assertEqual(copy_confs[0], str(old_conf))
            self.assertEqual(copy_confs[1], str(home.rclone_conf))
            stages = [p["stage"] for m, p in events if m == "saves.homeMigration"]
            self.assertEqual(stages, ["pull", "push", "done"])

    async def test_switch_cloud_pull_failure_confirms_then_uses_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = SimpleNamespace(games=Path(tmp) / "games", config=Path(tmp) / "cfg", libexec=Path(tmp))
            home = HomeSaves(SimpleNamespace(paths=paths))
            home.dir.mkdir(parents=True)
            home._write_config("dead-nas.local", 22, "josh", "mudos-saves")
            (home.local / "Celeste").mkdir(parents=True, exist_ok=True)
            (home.local / "Celeste" / "save.dat").write_text("local-save")
            (home.dir / "settings.json").write_text(json.dumps({
                "on": True, "host": "dead-nas.local", "port": 22, "user": "josh", "folder": "mudos-saves",
            }))

            pushed_files = []

            async def fake_run(argv, **_kwargs):
                if "copy" in argv and argv[-2] == "home:mudos-saves":
                    raise procutil.CommandError(argv, 1, "connection refused")
                if "copy" in argv and argv[-1] == "home:mudos-saves":
                    for p in Path(argv[-2]).rglob("*"):
                        if p.is_file():
                            pushed_files.append(p.name)
                return ""

            login = Login("drive", {"clientId": "c", "clientSecret": "s"}, "rclone")
            login.poll = AsyncMock(return_value={
                "type": "drive", "client_id": "c", "client_secret": "s", "scope": "drive.file", "token": "{}",
            })
            home._login = login

            with patch("mudosd.procutil.run", side_effect=fake_run):
                first = await home.poll_cloud()
                self.assertFalse(first["ready"])
                self.assertTrue(first["needsConfirm"])
                self.assertEqual(first["oldName"], "dead-nas.local")
                # Old destination untouched until confirmed
                self.assertEqual(home.settings()["host"], "dead-nas.local")
                self.assertIsNotNone(home._pending_cloud_switch)

                # Confirming skips re-auth and pushes local backups
                second = await home.poll_cloud(skip_pull=True)
                self.assertTrue(second["ready"])
                self.assertEqual(second["migration"]["source"], "local")
                self.assertEqual(pushed_files, ["save.dat"])
                self.assertEqual(home.settings()["cloud"], "drive")
                self.assertTrue((home.local / "Celeste" / "save.dat").is_file())

    async def test_switch_drive_to_ssh_preserves_old_on_pull_fail_and_migrates_on_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = SimpleNamespace(games=Path(tmp) / "games", config=Path(tmp) / "cfg", libexec=Path(tmp))
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            for name in ("ludusavi", "rclone"):
                p = bin_dir / name
                p.write_text("#!/bin/sh\n")
                p.chmod(0o755)
            paths.libexec = Path(tmp)
            home = HomeSaves(SimpleNamespace(paths=paths))
            home.dir.mkdir(parents=True)
            home.key.write_text("key")
            home.key.with_suffix(".pub").write_text("ssh-ed25519 AAAA test\n")

            # Seed an existing Google Drive destination
            old_target = "cloud-0123456789abcdef01234567"
            old_base = home.dir / old_target
            old_base.mkdir(parents=True)
            (old_base / "rclone.conf").write_text("[home]\ntype = drive\n")
            (home.dir / "settings.json").write_text(json.dumps({
                "on": True, "cloud": "drive", "folder": "mudos-saves", "target": old_target,
            }))
            home._select(old_target)

            pushed = []

            async def fake_run(argv, **_kwargs):
                if argv[0] == "ssh-keyscan":
                    return "nas.local ssh-ed25519 AAAA\n"
                if argv[0] == "ssh-keygen":
                    return "256 SHA256:abc nas.local (ED25519)\n"
                if argv[0] == "ssh":
                    return ""
                if "copy" in argv:
                    src, dst = argv[-2], argv[-1]
                    if src == "home:mudos-saves":
                        self.assertEqual(argv[argv.index("--config") + 1], str(old_base / "rclone.conf"))
                        (Path(dst) / "Balatro").mkdir(parents=True, exist_ok=True)
                        (Path(dst) / "Balatro" / "profile.jkr").write_text("save")
                    else:
                        pushed.append(argv[argv.index("--config") + 1])
                        self.assertTrue((Path(src) / "Balatro" / "profile.jkr").is_file())
                return ""

            with patch.object(home, "_rclone_bin", return_value=str(bin_dir / "rclone")), \
                    patch("mudosd.procutil.run", side_effect=fake_run):
                result = await home.set_up("nas.local", "josh", "", "mudos-saves", allow_switch_confirm=True)

            self.assertEqual(result["host"], "nas.local")
            self.assertEqual(result["migration"]["from"], "Google Drive")
            self.assertEqual(result["migration"]["source"], "remote")
            self.assertEqual(len(pushed), 1)
            self.assertTrue((home.local / "Balatro" / "profile.jkr").is_file())
