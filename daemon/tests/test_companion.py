"""Companion page: pairing, access control and uploads, over a real socket."""

import asyncio
import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from unittest import mock

from mudosd import companion as companion_mod
from mudosd.companion import Companion, lan_peer, safe_filename, safe_folder
from mudosd.db import Database
from mudosd.paths import Paths


async def request(port, method, path, body=b"", headers=None):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    lines = [f"{method} {path} HTTP/1.1", "Host: x", f"Content-Length: {len(body)}"]
    lines += [f"{k}: {v}" for k, v in (headers or {}).items()]
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode() + body)
    await writer.drain()
    data = await reader.read()
    writer.close()
    head, _, payload = data.partition(b"\r\n\r\n")
    status = int(head.split(b" ")[1])
    hdrs = dict(l.decode().split(": ", 1) for l in head.split(b"\r\n")[1:] if b": " in l)
    if hdrs.get("Transfer-Encoding", "").lower() == "chunked":
        decoded = bytearray()
        pos = 0
        while pos < len(payload):
            end = payload.find(b"\r\n", pos)
            if end == -1:
                break
            size = int(payload[pos:end].split(b";", 1)[0], 16)
            pos = end + 2
            if size == 0:
                break
            decoded.extend(payload[pos:pos + size])
            pos += size + 2
        payload = bytes(decoded)
    return status, hdrs, payload


class Names(unittest.TestCase):
    def test_sanitising(self):
        self.assertEqual(safe_filename("../../etc/passwd"), "passwd")
        self.assertEqual(safe_filename("..\\x\\.hidden.bin"), "hidden.bin")
        self.assertEqual(safe_filename("Zelda (USA) [!].z64"), "Zelda (USA) [!].z64")
        self.assertEqual(safe_folder("psx"), "psx")
        self.assertEqual(safe_folder("../x"), "")


class LanOnly(unittest.TestCase):
    """P1-1: the companion answers the home network only."""

    def test_lan_peers(self):
        for ok in ("192.168.0.20", "10.1.2.3", "172.16.5.4", "172.31.255.1", "127.0.0.1",
                   "169.254.1.1", "fe80::1%wlan0", "fd12:3456::1", "::1", "::ffff:192.168.1.5"):
            self.assertTrue(lan_peer(ok), ok)
        for bad in ("8.8.8.8", "172.32.0.1", "100.64.1.1", "2001:db8::1", "2a00:1450::1",
                    "::ffff:8.8.8.8", "", "garbage", "0.0.0.0"):
            self.assertFalse(lan_peer(bad), bad)


class Server(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        home = Path(tempfile.mkdtemp())
        self.paths = Paths(home=home, runtime=home / "run")
        self.paths.ensure()
        self.notes = []
        self.refreshed = 0

        def refresh(*_):
            self.refreshed += 1

        ctx = SimpleNamespace(paths=self.paths, db=Database(home / "lib.db"),
                              rpc=SimpleNamespace(notify=lambda m, p: self.notes.append(m)),
                              library=SimpleNamespace(refresh=refresh))
        self.c = Companion(ctx, port=0)
        await self.c.start()
        self.port = self.c._server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        await self.c.close()

    async def test_sign_in_link(self):
        with mock.patch.object(companion_mod, "_lan_address", return_value="192.168.1.8"), \
                mock.patch.object(companion_mod.secrets, "token_urlsafe", return_value="random-link") as generate:
            link = self.c.rpc_start_sign_in("gog", "https://login.example/?a=1&b=2")
        generate.assert_called_once_with(12)
        self.assertEqual(link, {"token": "random-link", "url": f"http://192.168.1.8:{self.port}/signin/random-link"})
        path = "/signin/" + link["token"]
        self.c.ctx.library.providers = {"gog": SimpleNamespace(name="GOG & Friends")}
        status, headers, body = await request(self.port, "GET", path)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn(b"GOG &amp; Friends", body)
        self.assertIn(b'href="https://login.example/?a=1&amp;b=2"', body)
        self.assertIn(b'target="_blank" rel="noopener noreferrer"', body)
        self.assertIn(b"Open sign-in page", body)
        self.assertIn(b'name="captured"', body)
        self.assertIn(b"Complete sign-in on console", body)
        self.c.rpc_cancel_sign_in(link["token"])
        self.c.rpc_cancel_sign_in(link["token"])
        for gone in (path, path + "x", "/signin/"):
            for method in ("GET", "POST"):
                status, _, body = await request(self.port, method, gone, b"captured=unused")
                self.assertEqual(status, 404)
                self.assertNotIn(b"login.example", body)

    async def test_sign_in_expires_even_if_scanned(self):
        with mock.patch.object(companion_mod, "time") as clock:
            clock.monotonic.return_value = 1000.0
            link = self.c.rpc_start_sign_in("epic", "https://login.example/")
            path = "/signin/" + link["token"]
            clock.monotonic.return_value += 599
            self.assertEqual((await request(self.port, "GET", path))[0], 200)
            clock.monotonic.return_value += 1
            for method in ("POST", "GET"):
                status, _, body = await request(self.port, method, path, b"captured=unused")
                self.assertEqual(status, 404)
                self.assertNotIn(b"login.example", body)

    async def test_phone_sign_in_replacement_invalidates_only_the_old_attempt(self):
        first = self.c.rpc_start_sign_in("epic", "https://login.example/")
        other = self.c.rpc_start_sign_in("gog", "https://login.example/")
        latest = self.c.rpc_start_sign_in("epic", "https://login.example/")
        self.assertNotEqual(first["token"], latest["token"])
        self.assertEqual((await request(self.port, "GET", "/signin/" + first["token"]))[0], 404)
        for link in (other, latest):
            self.assertEqual((await request(self.port, "GET", "/signin/" + link["token"]))[0], 200)

    async def test_phone_sign_in_completes_once(self):
        complete = self.c.ctx.library.rpc_complete_sign_in = mock.AsyncMock()
        notify = self.c.ctx.rpc.notify = mock.Mock()
        link = self.c.rpc_start_sign_in("itchio", "https://itch.io/user/oauth", "attempt")
        path = "/signin/" + link["token"]
        captured = "https://callback.example/?code=phone%2Bcode&state=attempt"
        form = urllib.parse.urlencode({"captured": captured}).encode()
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://x"}
        status, _, body = await request(self.port, "POST", path, form, headers)
        self.assertEqual(status, 200)
        self.assertIn(b"Signed in!", body)
        self.assertNotIn(b"phone%2Bcode", body)
        for method in ("GET", "POST"):
            self.assertEqual((await request(self.port, method, path, form, headers))[0], 404)
        complete.assert_awaited_once_with("itchio", captured, "attempt")
        notify.assert_called_once_with("companion.signInCompleted", {"provider": "itchio", "ok": True})

    async def test_phone_sign_in_retries_without_echoing_credentials(self):
        complete = self.c.ctx.library.rpc_complete_sign_in = mock.AsyncMock()
        link = self.c.rpc_start_sign_in("epic", "https://login.example/", "private-session")
        path = "/signin/" + link["token"]
        headers = {"Content-Type": "application/json"}
        captured = "https://callback.example/?code=private-code"
        data = json.dumps({"captured": captured}).encode()
        complete.side_effect = [companion_mod.RpcError("Epic refused <this> code. Try again."),
                                companion_mod.ProviderError(f"Invalid {captured} private-session private-code"),
                                RuntimeError("private-code"), None]
        with self.assertNoLogs(companion_mod.log, level="WARNING"):
            for i in range(3):
                status, _, body = await request(self.port, "POST", path, data, headers)
                self.assertEqual(status, 400)
                if i == 0:
                    self.assertIn(b"Epic refused &lt;this&gt; code. Try again.", body)
                self.assertIn(b'name="captured"', body)
                self.assertNotIn(b"private-code", body)
                self.assertNotIn(b"private-session", body)
                self.assertNotIn(link["token"].encode(), body)
        self.assertEqual(self.notes, [])
        status, _, _ = await request(self.port, "POST", path, b'{"captured":"new-code"}', headers)
        self.assertEqual(status, 200)
        complete.assert_awaited_with("epic", "new-code", "private-session")
        self.assertEqual(self.notes, ["companion.signInCompleted"])

    async def test_phone_sign_in_refuses_invalid_input(self):
        complete = self.c.ctx.library.rpc_complete_sign_in = mock.AsyncMock()
        with self.assertRaises(companion_mod.RpcError):
            self.c.rpc_start_sign_in("gog", "javascript:alert(1)")
        link = self.c.rpc_start_sign_in("gog", "https://login.example/")
        path = "/signin/" + link["token"]
        for data in (b"{}", b"[]", b"{", b'{"captured":true}', b'{"captured":" "}'):
            status, _, _ = await request(self.port, "POST", path, data, {"Content-Type": "application/json"})
            self.assertEqual(status, 400)
        for form in (b"", b"captured=+", b"captured=" + b"x" * 16384):
            self.assertEqual((await request(self.port, "POST", path, form))[0], 400)
        status, _, _ = await request(self.port, "POST", path, b"captured=code", {"Origin": "http://other.example"})
        self.assertEqual(status, 403)
        complete.assert_not_awaited()
        self.assertEqual((await request(self.port, "GET", path))[0], 200)

    async def test_phone_sign_in_reserves_code_during_exchange(self):
        started, finish = asyncio.Event(), asyncio.Event()

        async def exchange(*_):
            started.set()
            await finish.wait()

        complete = self.c.ctx.library.rpc_complete_sign_in = mock.AsyncMock(side_effect=exchange)
        link = self.c.rpc_start_sign_in("gog", "https://login.example/")
        path = "/signin/" + link["token"]
        first = asyncio.create_task(request(self.port, "POST", path, b"captured=one"))
        try:
            await asyncio.wait_for(started.wait(), 2)
            self.assertEqual((await request(self.port, "POST", path, b"captured=two"))[0], 409)
        finally:
            finish.set()
        self.assertEqual((await first)[0], 200)
        complete.assert_awaited_once_with("gog", "one", "")
        self.assertEqual(self.notes, ["companion.signInCompleted"])

    async def test_brand_assets_public_and_allowlisted(self):
        expected = {
            "/favicon.svg": "image/svg+xml",
            "/favicon.ico": "image/x-icon",
            "/apple-touch-icon.png": "image/png",
            "/header-mark.svg": "image/svg+xml",
        }
        for path, ctype in expected.items():
            status, hdrs, body = await request(self.port, "GET", path)
            self.assertEqual(status, 200, path)
            self.assertEqual(hdrs.get("Content-Type"), ctype, path)
            self.assertTrue(len(body) > 0, path)
        for blocked in ("/companion.html", "/../companion.py"):
            status, _, _ = await request(self.port, "GET", blocked)
            self.assertEqual(status, 403, blocked)

    async def test_phone_can_search_for_controllers(self):
        # The page's "Scan for devices" passed an argument the scan doesn't
        # have, so it never searched. The real signature, not a loose mock.
        from mudosd.system import System
        self.c.ctx.system = mock.create_autospec(System, instance=True)
        self.c.ctx.system.rpc_bluetooth_scan.return_value = {"available": True, "devices": []}
        path = "/controller/" + self.c.rpc_controller_pair_link()["url"].rsplit("/", 1)[1]
        status, _, body = await request(self.port, "POST", path + "/scan")
        self.assertEqual((status, b"devices" in body), (200, True))
        self.c.ctx.system.rpc_bluetooth_scan.assert_awaited_once_with(seconds=6)

    async def test_flow(self):
        status, _, _ = await request(self.port, "GET", "/")
        self.assertEqual(status, 403)                       # not paired
        status, _, _ = await request(self.port, "GET", "/pair?code=nope")
        self.assertEqual(status, 403)                       # no pairing open

        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        status, hdrs, _ = await request(self.port, "GET", f"/pair?code={code}",
                                        headers={"User-Agent": "Mozilla (iPhone)"})
        self.assertEqual(status, 303)
        cookie = hdrs["Set-Cookie"].split(";")[0]
        status, _, _ = await request(self.port, "GET", f"/pair?code={code}")
        self.assertEqual(status, 403)                       # one device per code
        self.assertEqual(self.c.rpc_status()["devices"][0]["name"], "iPhone")

        status, _, page = await request(self.port, "GET", "/", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        self.assertIn(b"Send files", page)
        self.assertNotIn(b"Let the console decide", page)
        self.assertIn(b'id="kind"', page)
        self.assertIn(b'id="system"', page)

        status, _, sys_body = await request(self.port, "GET", "/api/systems", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        sys_ids = {s["id"] for s in json.loads(sys_body)["systems"]}
        for sid in ("switch", "switch2", "xbox", "psvita"):
            self.assertIn(sid, sys_ids)

        status, _, _ = await request(self.port, "PUT", "/api/upload/..%2F..%2Fevil.sfc?folder=psx",
                                     body=b"rom-data", headers={"Cookie": cookie})
        self.assertEqual(status, 201)
        self.assertEqual((self.paths.inbox / "psx" / "evil.sfc").read_bytes(), b"rom-data")
        # Undeclared uploads (no kind or known system folder) are refused.
        for bad_url in (
            "/api/upload/evil.sfc",
            "/api/upload/evil.sfc?kind=rom",
            "/api/upload/evil.sfc?kind=rom&system=nope",
            "/api/upload/prod.keys?kind=bios",
            "/api/upload/prod.keys?kind=bios&system=nope",
            "/api/upload/foo.bin?kind=bogus",
        ):
            status, _, _ = await request(self.port, "PUT", bad_url, body=b"2", headers={"Cookie": cookie})
            self.assertEqual(status, 400, bad_url)
        self.assertFalse((self.paths.inbox / "evil.sfc").exists())
        self.assertFalse((self.paths.inbox / "prod.keys").exists())
        self.assertFalse((self.paths.inbox / "foo.bin").exists())

        status, _, _ = await request(self.port, "PUT", "/api/upload/game.chd?kind=rom&system=psx",
                                     body=b"disc", headers={"Cookie": cookie})
        self.assertEqual(status, 201)
        self.assertEqual((self.paths.inbox / "psx" / "game.chd").read_bytes(), b"disc")
        status, _, _ = await request(self.port, "PUT", "/api/upload/prod.keys?kind=bios&system=switch2",
                                     body=b"keys", headers={"Cookie": cookie})
        self.assertEqual(status, 201)
        self.assertEqual((self.paths.inbox / "bios" / "switch2" / "prod.keys").read_bytes(), b"keys")
        status, _, _ = await request(self.port, "PUT", "/api/upload/patch.ips?kind=mod",
                                     body=b"ips", headers={"Cookie": cookie})
        self.assertEqual(status, 201)
        self.assertEqual((self.paths.inbox / "Mods" / "patch.ips").read_bytes(), b"ips")
        self.assertIn("companion.received", self.notes)

        # ---- the player's files ----
        roms = self.paths.roms / "snes"
        roms.mkdir(parents=True)
        (roms / "Mario.sfc").write_bytes(b"m")
        get = lambda path: request(self.port, "GET", path, headers={"Cookie": cookie})
        post = lambda path: request(self.port, "POST", path, headers={"Cookie": cookie})
        status, _, body = await get("/api/files?area=roms&path=snes")
        self.assertEqual(status, 200)
        self.assertIn(b'"Mario.sfc"', body)
        status, hdrs, body = await get("/api/download?area=roms&path=snes/Mario.sfc")
        self.assertEqual((status, body), (200, b"m"))
        self.assertIn("attachment", hdrs["Content-Disposition"])
        for bad in ("/api/files?area=roms&path=..", "/api/download?area=roms&path=../../lib.db",
                    "/api/files?area=prefixes&path="):
            status, _, _ = await get(bad)
            self.assertIn(status, (403, 404), bad)
        (roms / "escape").symlink_to(self.paths.home)        # a link out of the areas
        status, _, _ = await get("/api/files?area=roms&path=snes/escape")
        self.assertEqual(status, 403)
        status, _, _ = await post("/api/rename?area=roms&path=snes/Mario.sfc&to=Super%20Mario.sfc")
        self.assertEqual(status, 200)
        self.assertTrue((roms / "Super Mario.sfc").exists())
        status, _, _ = await post("/api/delete?area=roms&path=")
        self.assertEqual(status, 403)                       # never a whole area
        status, _, _ = await post("/api/delete?area=roms&path=snes/Super%20Mario.sfc")
        self.assertEqual(status, 200)
        self.assertFalse((roms / "Super Mario.sfc").exists())
        status, _, _ = await request(self.port, "PUT", "/api/upload/Zelda.sfc?area=roms&path=snes",
                                     body=b"z", headers={"Cookie": cookie})
        self.assertEqual(status, 201)
        self.assertTrue((roms / "Zelda.sfc").exists())

        device = self.c.rpc_status()["devices"][0]["id"]
        self.c.rpc_remove_device(device)
        status, _, _ = await request(self.port, "GET", "/api/inbox", headers={"Cookie": cookie})
        self.assertEqual(status, 403)                       # removed devices lose access

    async def test_tokens_are_hashed_in_db_and_legacy_plaintext_migrates(self):
        import hashlib

        # Newly paired device stores only sha256:<hex>, never the raw token.
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        status, hdrs, _ = await request(self.port, "GET", f"/pair?code={code}",
                                        headers={"User-Agent": "Mozilla (iPhone)"})
        self.assertEqual(status, 303)
        cookie = hdrs["Set-Cookie"].split(";")[0]
        raw_token = cookie.split("=", 1)[1]
        stored_devices = self.c.ctx.db.setting("companion.devices", {})
        self.assertEqual(len(stored_devices), 1)
        device_id, entry = next(iter(stored_devices.items()))
        expected_hash = f"sha256:{hashlib.sha256(raw_token.encode()).hexdigest()}"
        self.assertEqual(entry["token"], expected_hash)
        self.assertNotIn(raw_token, entry["token"])
        self.assertNotIn("token", self.c.rpc_status()["devices"][0])

        # Valid cookie authenticates; wrong cookie is rejected.
        status, _, _ = await request(self.port, "GET", "/api/inbox", headers={"Cookie": cookie})
        self.assertEqual(status, 200)
        status, _, _ = await request(self.port, "GET", "/api/inbox",
                                     headers={"Cookie": f"mudos_device={raw_token}x"})
        self.assertEqual(status, 403)

        # A literal stored hash value must NOT be accepted as a cookie token.
        status, _, _ = await request(self.port, "GET", "/api/inbox",
                                     headers={"Cookie": f"mudos_device={expected_hash}"})
        self.assertEqual(status, 403)

        # Legacy plaintext token in library.db keeps working and migrates transparently.
        legacy_token = "legacy-plain-device-token-12345"
        self.c.ctx.db.set_setting("companion.devices", {
            "old1": {"token": legacy_token, "name": "Old Phone", "added": 1.0, "lastSeen": 1.0},
        })
        status, _, _ = await request(self.port, "GET", "/api/inbox",
                                     headers={"Cookie": f"mudos_device={legacy_token}"})
        self.assertEqual(status, 200)
        migrated = self.c.ctx.db.setting("companion.devices", {})["old1"]["token"]
        self.assertEqual(migrated, f"sha256:{hashlib.sha256(legacy_token.encode()).hexdigest()}")
        self.assertNotEqual(migrated, legacy_token)

        # Revoking removes the hashed entry and rejects the token.
        self.c.rpc_remove_device("old1")
        status, _, _ = await request(self.port, "GET", "/api/inbox",
                                     headers={"Cookie": f"mudos_device={legacy_token}"})
        self.assertEqual(status, 403)
        self.assertNotEqual(device_id, "old1")

    async def test_pin_pairing_and_lockout(self):
        status, _, body = await request(self.port, "GET", "/")
        self.assertEqual(status, 403)
        self.assertIn(b'<form class="pair-form" method="post" action="/pair">', body)
        self.assertIn(b'name="pin"', body)

        started = self.c.rpc_start_pairing()
        pin = started["pairPin"]
        self.assertRegex(pin, r"^[A-HJ-NP-Z2-9]{3}-[A-HJ-NP-Z2-9]{3}$")
        self.assertEqual(self.c.rpc_status()["pairPin"], pin)

        self.c.rpc_stop_pairing()
        self.assertEqual(self.c.rpc_status()["pairPin"], "")

        started = self.c.rpc_start_pairing()
        pin = started["pairPin"]
        url_code = started["pairUrl"].split("code=")[1]
        plain = pin.replace("-", "").lower()

        status, hdrs, _ = await request(
            self.port,
            "POST",
            "/pair",
            body=f"pin={plain}".encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Mozilla (X11; Linux)"},
        )
        self.assertEqual(status, 303)
        cookie = hdrs["Set-Cookie"].split(";")[0]
        # Both PIN and QR token are invalidated once one device pairs.
        status, _, _ = await request(self.port, "GET", f"/pair?code={url_code}")
        self.assertEqual(status, 403)
        status, _, err_body = await request(
            self.port, "POST", "/pair", body=f"pin={pin}".encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(status, 403)
        self.assertIn(b"did not match or has expired", err_body)
        status, _, _ = await request(self.port, "GET", "/", headers={"Cookie": cookie})
        self.assertEqual(status, 200)

        # Five wrong PIN attempts invalidate the pairing session.
        fresh = self.c.rpc_start_pairing()
        fresh_pin = fresh["pairPin"]
        for _ in range(5):
            status, _, err_body = await request(
                self.port, "POST", "/pair", body=b"pin=ZZZ-ZZZ",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            self.assertEqual(status, 403)
            self.assertIn(b"did not match or has expired", err_body)
        self.assertEqual(self.c.rpc_status()["pairPin"], "")
        status, _, _ = await request(
            self.port, "POST", "/pair", body=f"pin={fresh_pin}".encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(status, 403)
        # The QR code a phone may be scanning still works, also once the
        # console's page has asked for a new PIN.
        self.assertEqual(self.c.rpc_status()["pairUrl"], fresh["pairUrl"])
        again = self.c.rpc_start_pairing()
        self.assertEqual(again["pairUrl"], fresh["pairUrl"])
        self.assertNotIn(again["pairPin"], ("", fresh_pin))
        status, _, _ = await request(self.port, "GET", "/pair?code=" + fresh["pairUrl"].split("code=")[1])
        self.assertEqual(status, 303)
        self.assertNotEqual(self.c.rpc_start_pairing()["pairUrl"], fresh["pairUrl"])    # used: a new one

    async def test_other_sites_cannot_change_anything(self):
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={code}")
        cookie = {"Cookie": hdrs["Set-Cookie"].split(";")[0]}
        rom = self.paths.roms / "a.sfc"
        rom.write_bytes(b"m")
        self.c.request_file(key="k", title="", ask="", note="", extensions=[], accept=lambda p: "x")
        link = "/send/" + next(iter(self.c._requests))
        for sent in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://x.evil.example"},
                     {"Origin": "http://x:81"}, {"Origin": "https://x"}, {"Origin": "http://[bad"},
                     {"Origin": "null", "Referer": "http://evil.example/x"}, {"Referer": "http://evil.example/http://x/"},
                     {"Origin": "http://evil.example", "Referer": "http://x/"}):
            for method, path in (("POST", "/api/delete?area=roms&path=a.sfc"), ("PUT", "/api/upload/b.sfc"),
                                 ("POST", "/pair"), ("PUT", link + "?name=a"), ("POST", "/controller/t/scan")):
                status, _, _ = await request(self.port, method, path, body=b"z", headers={**cookie, **sent})
                self.assertEqual(status, 403, (sent, method, path))
        self.assertTrue(rom.exists())
        self.assertFalse((self.paths.inbox / "b.sfc").exists())
        # The console's own page (the tests' Host is "x") and programs with no origin.
        for headers in ({"Origin": "http://x"}, {"Origin": "http://X:80"}, {"Origin": "null", "Referer": "http://x/"},
                        {"Referer": "http://x/pair?code=1"}, {}):
            rom.write_bytes(b"m")
            status, _, _ = await request(self.port, "POST", "/api/delete?area=roms&path=a.sfc",
                                         headers={**cookie, **headers})
            self.assertEqual(status, 200)

    async def test_a_link_cannot_use_up_the_pin(self):
        started = self.c.rpc_start_pairing()
        for pin in ["ZZZ-ZZZ"] * 6 + [started["pairPin"]]:
            status, _, _ = await request(self.port, "GET", f"/pair?pin={pin}")
            self.assertEqual(status, 403)
        self.assertEqual(self.c.rpc_status()["pairPin"], started["pairPin"])
        self.assertEqual(self.c.rpc_status()["devices"], [])
        status, _, _ = await request(self.port, "GET", "/pair?code=" + started["pairUrl"].split("code=")[1])
        self.assertEqual(status, 303)       # one scan of the QR code is enough

    async def test_controller_link_ends_when_it_said(self):
        now = 1000.0
        with mock.patch.object(companion_mod.time, "monotonic", lambda: now):
            first = self.c.rpc_controller_pair_link()
            for _ in range(13):
                now += 60
                again = self.c.rpc_controller_pair_link()
                self.assertEqual(again["url"], first["url"])
            self.assertEqual(again["expires"], 120)
            now += 61
            self.assertNotEqual(self.c.rpc_controller_pair_link()["url"], first["url"])

    async def test_one_controller_connects_at_a_time(self):
        going, finish = asyncio.Event(), asyncio.Event()

        async def connect(address):
            going.set()
            await finish.wait()
            return {"devices": [{"address": address, "connected": True, "isController": True}]}
        self.c.ctx.system = SimpleNamespace(rpc_bluetooth_connect=connect)
        link = "/controller/" + self.c.rpc_controller_pair_link()["url"].rsplit("/", 1)[1] + "/connect?address="
        first = asyncio.create_task(request(self.port, "POST", link + "AA:BB:CC:00:00:01"))
        await going.wait()
        status, _, body = await request(self.port, "POST", link + "AA:BB:CC:00:00:02")
        self.assertEqual(status, 409)
        self.assertIn(b"Try again in a moment", body)
        finish.set()
        self.assertEqual((await first)[0], 200)
        status, _, _ = await request(self.port, "POST", link + "AA:BB:CC:00:00:02")
        self.assertEqual(status, 404)       # used up
        self.assertFalse(self.c._bt_connecting)

    async def test_no_page_can_be_framed(self):
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={code}")
        cookie = hdrs["Set-Cookie"].split(";")[0]
        for headers in ({}, {"Cookie": cookie}):
            _, hdrs, _ = await request(self.port, "GET", "/", headers=headers)
            self.assertEqual(hdrs["Content-Security-Policy"], "frame-ancestors 'none'")

    async def test_controller_link_is_used_up_by_a_controller(self):
        devices = [{"address": "AA:BB:CC:00:00:01", "name": "Headphones", "connected": True, "isController": False},
                   {"address": "AA:BB:CC:00:00:02", "name": "Pad", "connected": True, "isController": True}]
        connect = mock.AsyncMock(return_value={"available": True, "devices": devices})
        self.c.ctx.system = SimpleNamespace(rpc_bluetooth_connect=connect, rpc_bluetooth_status=connect)
        link = "/controller/" + self.c.rpc_controller_pair_link()["url"].rsplit("/", 1)[1]
        status, _, _ = await request(self.port, "POST", link + "/connect?address=AA:BB:CC:00:00:01")
        self.assertEqual(status, 200)
        status, _, body = await request(self.port, "POST", link + "/connect?address=aa:bb:cc:00:00:02")
        self.assertEqual(status, 200)
        self.assertIn(b'"used": true', body)
        for method, sub in (("POST", "/connect?address=AA:BB:CC:00:00:01"), ("GET", "/devices"), ("GET", "")):
            status, _, _ = await request(self.port, method, link + sub)
            self.assertEqual(status, 404)
        self.assertEqual(connect.await_count, 2)
        self.assertNotIn(link, self.c.rpc_controller_pair_link()["url"])

    async def test_public_peer_is_refused_before_any_route(self):
        with mock.patch.object(companion_mod, "lan_peer", return_value=False):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            writer.write(b"GET /pair?code=x HTTP/1.1\r\nHost: x\r\n\r\n")
            await writer.drain()
            try:
                data = await asyncio.wait_for(reader.read(), 2)
            except ConnectionResetError:
                data = b""
            writer.close()
        self.assertEqual(data, b"")

    async def test_remove_device_refreshes_database_backup(self):
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        status, _, _ = await request(self.port, "GET", f"/pair?code={code}")
        self.assertEqual(status, 303)
        device = self.c.rpc_status()["devices"][0]["id"]
        # Simulate a start that wrote library.db.bak while the phone was still paired.
        self.c.ctx.db.refresh_backup()
        self.c.rpc_remove_device(device)
        db_path = self.c.ctx.paths.database
        self.c.ctx.db.conn.close()
        # Corrupt library.db so startup recovers from library.db.bak.
        db_path.write_bytes(b"corrupt" * 100)
        recovered = Database(db_path)
        self.c.ctx.db = recovered
        self.addCleanup(recovered.conn.close)
        self.assertEqual(recovered.setting("companion.devices", {}), {})
        self.assertEqual(self.c.rpc_status()["devices"], [])

    async def test_local_upload_duplicate_sanitized_names_kept_separate(self):
        import json as _json

        from mudosd.providers.local import LocalGameProvider

        local = LocalGameProvider(self.c.ctx)
        self.c.ctx.library.providers = {"local": local}
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={code}")
        cookie = {"Cookie": hdrs["Set-Cookie"].split(";")[0]}
        status, _, body = await request(self.port, "POST", "/api/local/session", headers=cookie)
        self.assertEqual(status, 200)
        session = _json.loads(body)["session"]

        # Both raw filenames sanitize to "a_b.bin" and must not overwrite each other.
        st1, _, b1 = await request(self.port, "PUT", f"/api/local/upload/a%3Ab.bin?session={session}",
                                   body=b"first", headers=cookie)
        st2, _, b2 = await request(self.port, "PUT", f"/api/local/upload/a%3Fb.bin?session={session}",
                                   body=b"second", headers=cookie)
        self.assertEqual((st1, st2), (201, 201))
        name1 = _json.loads(b1)["name"]
        name2 = _json.loads(b2)["name"]
        self.assertEqual(name1, "a_b.bin")
        self.assertEqual(name2, "a_b (2).bin")
        up_dir = local.upload_dir(session)
        self.assertEqual((up_dir / name1).read_bytes(), b"first")
        self.assertEqual((up_dir / name2).read_bytes(), b"second")

    async def test_remove_device_fails_if_revocation_cannot_be_persisted(self):
        from mudosd.rpc import RpcError
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        status, _, _ = await request(self.port, "GET", f"/pair?code={code}")
        self.assertEqual(status, 303)
        device = self.c.rpc_status()["devices"][0]["id"]
        with (
            mock.patch.object(self.c.ctx.db, "record_revoked_device", side_effect=OSError(28, "No space left on device")),
            self.assertRaisesRegex(RpcError, "still paired"),
        ):
            self.c.rpc_remove_device(device)
        self.assertEqual([d["id"] for d in self.c.rpc_status()["devices"]], [device])

    async def test_local_upload_no_hardlink_fallback_never_overwrites_competing_file(self):
        import errno as _errno
        import json as _json
        import os as _os

        from mudosd.providers.local import LocalGameProvider

        local = LocalGameProvider(self.c.ctx)
        self.c.ctx.library.providers = {"local": local}
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={code}")
        cookie = {"Cookie": hdrs["Set-Cookie"].split(";")[0]}
        status, _, body = await request(self.port, "POST", "/api/local/session", headers=cookie)
        self.assertEqual(status, 200)
        session = _json.loads(body)["session"]
        up_dir = local.upload_dir(session)
        raced = False
        real_open = _os.open

        def race_open(path, flags, mode=0o777):
            nonlocal raced
            if not raced and (flags & _os.O_EXCL) and Path(path) == up_dir / "race.bin":
                raced = True
                Path(path).write_bytes(b"competing")
            return real_open(path, flags, mode)

        with mock.patch("mudosd.companion.os.link", side_effect=OSError(_errno.EPERM, "no hardlinks")), \
             mock.patch("mudosd.companion.os.open", side_effect=race_open):
            st, _, payload = await request(self.port, "PUT", f"/api/local/upload/race.bin?session={session}",
                                           body=b"mine", headers=cookie)
        self.assertEqual(st, 201)
        self.assertTrue(raced)
        self.assertEqual(_json.loads(payload)["name"], "race (2).bin")
        self.assertEqual((up_dir / "race.bin").read_bytes(), b"competing")
        self.assertEqual((up_dir / "race (2).bin").read_bytes(), b"mine")


if __name__ == "__main__":
    unittest.main()
