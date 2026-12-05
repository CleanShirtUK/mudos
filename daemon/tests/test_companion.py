"""Companion page: pairing, access control and uploads, over a real socket."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.companion import Companion, safe_filename, safe_folder  # noqa: E402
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
        self.assertIn(b"Add files", page)

        status, _, _ = await request(self.port, "PUT", "/api/upload/..%2F..%2Fevil.sfc?folder=psx",
                                     body=b"rom-data", headers={"Cookie": cookie})
        self.assertEqual(status, 201)
        self.assertEqual((self.paths.inbox / "psx" / "evil.sfc").read_bytes(), b"rom-data")
        status, _, _ = await request(self.port, "PUT", "/api/upload/evil.sfc", body=b"2",
                                     headers={"Cookie": cookie})
        self.assertTrue((self.paths.inbox / "evil.sfc").exists())
        self.assertIn("companion.received", self.notes)

        device = self.c.rpc_status()["devices"][0]["id"]
        self.c.rpc_remove_device(device)
        status, _, _ = await request(self.port, "GET", "/api/inbox", headers={"Cookie": cookie})
        self.assertEqual(status, 403)                       # removed devices lose access


if __name__ == "__main__":
    unittest.main()
