"""Companion page: pairing, access control and uploads, over a real socket."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from unittest import mock

from mudosd import companion as companion_mod
from mudosd.companion import Companion, lan_peer, safe_filename, safe_folder  # noqa: E402
from mudosd.db import Database  # noqa: E402
from mudosd.paths import Paths  # noqa: E402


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

        status, _, _ = await request(self.port, "PUT", "/api/upload/..%2F..%2Fevil.sfc?folder=psx",
                                     body=b"rom-data", headers={"Cookie": cookie})
        self.assertEqual(status, 201)
        self.assertEqual((self.paths.inbox / "psx" / "evil.sfc").read_bytes(), b"rom-data")
        status, _, _ = await request(self.port, "PUT", "/api/upload/evil.sfc", body=b"2",
                                     headers={"Cookie": cookie})
        self.assertTrue((self.paths.inbox / "evil.sfc").exists())
        self.assertIn("companion.received", self.notes)

        # ---- the player's files ----
        roms = self.paths.roms / "snes"
        roms.mkdir(parents=True)
        (roms / "Mario.sfc").write_bytes(b"m")
        get = lambda path: request(self.port, "GET", path, headers={"Cookie": cookie})  # noqa: E731
        post = lambda path: request(self.port, "POST", path, headers={"Cookie": cookie})  # noqa: E731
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
        for origin in ("http://evil.example", "null", "http://x.evil.example", "http://x:81", "http://[bad", ""):
            for method, path in (("POST", "/api/delete?area=roms&path=a.sfc"), ("PUT", "/api/upload/b.sfc"),
                                 ("POST", "/pair"), ("PUT", link + "?name=a"), ("POST", "/controller/t/scan")):
                status, _, _ = await request(self.port, method, path, body=b"z", headers={**cookie, "Origin": origin})
                self.assertEqual(status, 403, (origin, method, path))
        self.assertTrue(rom.exists())
        self.assertFalse((self.paths.inbox / "b.sfc").exists())
        # The console's own page (the tests' Host is "x") and programs with no origin.
        for headers in ({"Origin": "http://x"}, {}):
            rom.write_bytes(b"m")
            status, _, _ = await request(self.port, "POST", "/api/delete?area=roms&path=a.sfc",
                                         headers={**cookie, **headers})
            self.assertEqual(status, 200)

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


if __name__ == "__main__":
    unittest.main()
