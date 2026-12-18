import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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
            self.assertIn("dropbox", clients)
            self.assertTrue(clients["drive"]["clientId"])
            self.assertTrue(clients["drive"]["clientSecret"])
            self.assertTrue(clients["dropbox"]["clientId"])
            status = home.status()
            self.assertEqual([s["id"] for s in status["services"]], ["drive", "dropbox"])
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
