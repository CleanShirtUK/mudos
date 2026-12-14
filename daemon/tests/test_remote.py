"""Remote access: SSH key checks, the authorized_keys file, log bundles, and the companion endpoint."""

import asyncio
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import remote  # noqa: E402
from mudosd.companion import Companion  # noqa: E402
from mudosd.db import Database  # noqa: E402
from mudosd.paths import Paths  # noqa: E402
from mudosd.rpc import RpcError  # noqa: E402

from test_companion import request  # noqa: E402


def make_key(comment="dev@pc"):
    d = Path(tempfile.mkdtemp())
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", str(d / "k")], check=True)
    pub = (d / "k.pub").read_text().strip()
    fp = subprocess.run(["ssh-keygen", "-l", "-f", str(d / "k.pub")], capture_output=True, text=True).stdout.split()[1]
    return pub, fp


def context(home):
    paths = Paths(home=home, runtime=home / "run")
    paths.ensure()
    notes = []
    ctx = SimpleNamespace(paths=paths, db=Database(home / "lib.db"),
                          rpc=SimpleNamespace(notify=lambda m, p: notes.append((m, p))),
                          library=SimpleNamespace(refresh=lambda *_: None))
    return ctx, notes


class Keys(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.ctx, self.notes = context(self.home)
        self.r = remote.RemoteAccess(self.ctx)

    def test_parse_rejects_non_keys(self):
        pub, _ = make_key()
        for bad in ["", "hello", "-----BEGIN OPENSSH PRIVATE KEY-----", 'command="sh" ' + pub,
                    pub.replace("ssh-ed25519", "ssh-rsa", 1), "ssh-ed25519 AAAA!!!"]:
            with self.assertRaises(RpcError, msg=bad):
                remote.parse_key(bad)

    async def test_fingerprint_matches_ssh_keygen(self):
        pub, fp = make_key()
        _, blob, comment = remote.parse_key(pub + "\n")
        self.assertEqual(remote.fingerprint(blob), fp)
        self.assertEqual(comment, "dev@pc")

    async def test_add_list_remove(self):
        pub, fp = make_key()
        self.r.add_key(pub, "Firefox on Linux")
        self.r.add_key(pub)                      # the same key again: kept once
        f = self.home / ".ssh" / "authorized_keys"
        self.assertEqual(len(f.read_text().splitlines()), 1)
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        self.assertEqual(f.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.r.keys(), [{"id": fp, "type": "ssh-ed25519", "name": "dev@pc"}])
        self.assertIn("remote.keyAdded", [m for m, _ in self.notes])
        # A line written by hand (options) is listed and kept when another goes.
        other, other_fp = make_key("other")
        f.write_text(f.read_text() + 'from="192.168.0.0/16" ' + other + "\n")
        self.assertEqual({k["id"] for k in self.r.keys()}, {fp, other_fp})
        self.r.rpc_remove_key(fp)
        self.assertEqual([k["id"] for k in self.r.keys()], [other_fp])
        self.assertIn("from=", f.read_text())
        await asyncio.sleep(0)   # let the pushed status go out

    async def test_unnamed_key_named_after_device(self):
        pub, _ = make_key()
        bare = " ".join(pub.split()[:2])
        self.r.add_key(bare, "Safari on Mac")
        self.assertEqual(self.r.keys()[0]["name"], "Key from Safari on Mac")

    async def test_set_enabled_uses_helper(self):
        calls = []

        async def helper(action, timeout=60):
            calls.append(action)
            return ""
        with mock.patch.object(remote.procutil, "run_helper", helper), \
             mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=True)):
            status = await self.r.rpc_set_enabled(True)
        self.assertEqual(calls, ["remote-on"])
        self.assertTrue(status["enabled"])

    async def test_export_logs_bundle(self):
        async def capture(argv):
            return (" ".join(argv) + "\n").encode()
        with mock.patch.object(remote, "_capture", capture), \
             mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=False)):
            status = await self.r.rpc_export_logs()
        path = self.home / "Games" / "logs" / status["saved"]
        with tarfile.open(path) as tar:
            names = {Path(n).name for n in tar.getnames()}
            self.assertIn("journal-previous-boot.txt", names)
            member = next(m for m in tar.getmembers() if m.name.endswith("journal-previous-boot.txt"))
            self.assertIn(b"-b -1", tar.extractfile(member).read())
        self.assertEqual(status["logs"][0]["name"], status["saved"])


class CompanionEndpoint(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.ctx, _ = context(self.home)
        self.ctx.remote = remote.RemoteAccess(self.ctx)
        self.c = Companion(self.ctx, port=0)
        await self.c.start()
        self.port = self.c._server.sockets[0].getsockname()[1]
        self.c.rpc_start_pairing()
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={self.c._pair_code}")
        self.cookie = {"Cookie": hdrs["Set-Cookie"].split(";")[0]}

    async def asyncTearDown(self):
        await self.c.close()

    async def test_add_key_needs_pairing_and_a_real_key(self):
        pub, fp = make_key()
        body = json.dumps({"key": pub}).encode()
        hdr = {"Content-Type": "application/json"}
        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=False)):
            status, _, _ = await request(self.port, "POST", "/api/remote/key", body, hdr)
            self.assertEqual(status, 403)
            status, _, msg = await request(self.port, "POST", "/api/remote/key",
                                           json.dumps({"key": "nope"}).encode(), {**hdr, **self.cookie})
            self.assertEqual(status, 400)
            self.assertIn(b"public key", msg)
            status, _, payload = await request(self.port, "POST", "/api/remote/key", body, {**hdr, **self.cookie})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["keys"][0]["id"], fp)
        await asyncio.sleep(0)


if __name__ == "__main__":
    unittest.main()
