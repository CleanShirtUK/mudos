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
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mudosd import remote
from mudosd.companion import Companion
from mudosd.db import Database
from mudosd.paths import Paths
from mudosd.rpc import RpcError
from test_companion import request


def make_key(comment="dev@pc"):
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", comment, "-f", str(d / "k")], check=True)
        pub = (d / "k.pub").read_text().strip()
        fp = subprocess.run(["ssh-keygen", "-l", "-f", str(d / "k.pub")],
                            capture_output=True, text=True, check=True).stdout.split()[1]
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
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.ctx, self.notes = context(self.home)
        self.addCleanup(self.ctx.db.conn.close)
        self.r = remote.RemoteAccess(self.ctx)
        patcher = mock.patch.object(self.r, "_sshd_active", mock.AsyncMock(return_value=True))
        self.active = patcher.start()
        self.addCleanup(patcher.stop)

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
        request = await self.r.request_key(pub, "device", "Firefox on Linux")
        same = await self.r.request_key(pub, "device", "Firefox on Linux")
        self.assertEqual(request, same)
        f = self.home / ".ssh" / "authorized_keys"
        self.assertFalse(f.exists())
        status = await self.r.rpc_status()
        pending = status["pending"][0]
        self.assertEqual(pending["fingerprint"], fp)
        self.assertEqual(pending["deviceName"], "Firefox on Linux")
        self.assertEqual(pending["name"], "dev@pc")
        self.assertNotIn("blob", pending)
        self.assertIn("remote.keyRequest", [m for m, _ in self.notes])
        await self.r.rpc_approve_key(request["requestId"])
        self.assertEqual((await self.r.request_key(pub, "device", "Firefox on Linux"))["requestState"], "approved")
        self.assertEqual(self.r.device_requests("device")[-1]["state"], "approved")
        self.assertEqual(len(f.read_text().splitlines()), 1)
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        self.assertEqual(f.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.r.keys(), [{"id": fp, "type": "ssh-ed25519", "name": "dev@pc"}])
        self.assertIn("remote.keyAdded", [m for m, _ in self.notes])
        # A line written by hand (options) is listed and kept when another goes.
        other, other_fp = make_key("other")
        f.write_text(f.read_text() + 'from="192.168.0.0/16" ' + other + "\n")
        keys = self.r.keys()
        self.assertEqual({k["id"] for k in keys}, {fp, other_fp})
        await self.r.rpc_remove_key(fp)
        keys = self.r.keys()
        self.assertEqual([k["id"] for k in keys], [other_fp])
        self.assertIn("from=", f.read_text())
        await asyncio.sleep(0)   # let the pushed status go out

    async def test_unnamed_key_named_after_device(self):
        pub, _ = make_key()
        bare = " ".join(pub.split()[:2])
        request = await self.r.request_key(bare, "device", "Safari on Mac")
        await self.r.rpc_approve_key(request["requestId"])
        self.assertEqual(self.r.keys()[0]["name"], "Key from Safari on Mac")

    async def test_reject_expiry_and_duplicate_from_other_device(self):
        pub, _ = make_key()
        request = await self.r.request_key(pub, "first", "One")
        with self.assertRaisesRegex(RpcError, "already waiting"):
            await self.r.request_key(pub, "other", "Two")
        self.assertEqual(self.r.device_requests("other"), [])
        await self.r.rpc_reject_key(request["requestId"])
        self.assertEqual(self.r.device_requests("first")[-1]["state"], "rejected")
        with self.assertRaises(RpcError):
            await self.r.rpc_approve_key(request["requestId"])
        self.assertFalse(self.r._keys_file.exists())

        with mock.patch.object(remote, "KEY_REQUEST_TTL", 0.01):
            next_request = await self.r.request_key(pub, "first", "One")
            self.assertNotEqual(next_request["requestId"], request["requestId"])
            await asyncio.sleep(0.03)
        self.assertEqual((await self.r.rpc_status())["pending"], [])
        self.assertEqual(self.r.device_requests("first")[-1]["state"], "expired")
        with self.assertRaises(RpcError):
            await self.r.rpc_approve_key(next_request["requestId"])
        self.assertFalse(self.r._keys_file.exists())
        self.assertIn("remote.changed", [m for m, _ in self.notes])

    async def test_cap_and_turn_off_invalidates_pending(self):
        self.assertGreater(remote.MAX_PENDING_KEYS, 1)
        for _ in range(remote.MAX_PENDING_KEYS):
            pub, _ = make_key()
            request = await self.r.request_key(pub, "device", "One")
        pub, _ = make_key()
        with self.assertRaisesRegex(RpcError, "Too many"):
            await self.r.request_key(pub, "device", "One")
        self.active.return_value = False
        with self.assertRaises(remote.RemoteAccessDisabled):
            await self.r.rpc_approve_key(request["requestId"])
        self.assertEqual((await self.r.rpc_status())["pending"], [])
        with self.assertRaises(remote.RemoteAccessDisabled):
            await self.r.request_key(pub, "device", "One")
        self.assertFalse(self.r._keys_file.exists())

    async def test_removing_a_device_offers_its_keys(self):
        page = Companion(self.ctx, port=0)
        self.ctx.remote = self.r
        page._save_devices({d: {"token": "fake-" + d, "name": n} for d, n in (("a", "Laptop"), ("b", "Phone"))})
        prints = {}
        for name, device in (("one", "a"), ("two", "a"), ("three", "b")):
            pub, prints[name] = make_key(name)
            request = await self.r.request_key(pub, device, device)
            await self.r.rpc_approve_key(request["requestId"])
        old, prints["old"] = make_key("old")          # approved before Mudos kept the device
        self.r._write(self.r._lines() + [old])

        def listed():
            return {d["id"]: [k["name"] for k in d["sshKeys"]] for d in page.rpc_status()["devices"]}
        self.assertEqual(listed(), {"a": ["one", "two"], "b": ["three"]})
        await self.r.rpc_remove_key(prints["one"])
        self.assertEqual(listed(), {"a": ["two"], "b": ["three"]})

        with mock.patch.object(self.r, "_write", side_effect=OSError(28, "No space left on device")), \
             self.assertRaisesRegex(RpcError, "still paired"):
            page.rpc_remove_device("a", remove_keys=True)
        self.assertEqual(listed(), {"a": ["two"], "b": ["three"]})
        page.rpc_remove_device("b")                   # as before: its key stays
        page.rpc_remove_device("a", remove_keys=True)
        self.assertEqual(listed(), {})
        self.assertEqual([k["name"] for k in self.r.keys()], ["three", "old"])  # noqa: SIM118

    async def test_an_unreadable_keys_file_is_not_an_empty_one(self):
        page = Companion(self.ctx, port=0)
        self.ctx.remote = self.r
        page._save_devices({d: {"token": "fake-" + d, "name": d} for d in ("a", "b")})
        pub, fp = make_key("laptop")
        await self.r.rpc_approve_key((await self.r.request_key(pub, "a", "a"))["requestId"])
        f = self.r._keys_file
        with open(f, "ab") as out:  # noqa: ASYNC230
            out.write(b"# caf\xe9, by hand\n")           # not UTF-8: kept as it is
        before = f.read_bytes()
        real = Path.read_text

        def denied(path, *args, **kwargs):
            if path == f:
                raise PermissionError(13, "Permission denied")
            return real(path, *args, **kwargs)
        with mock.patch.object(Path, "read_text", denied):
            for remove_keys in (False, True):
                with self.assertRaisesRegex(RpcError, "could not be read.*still paired"):
                    page.rpc_remove_device("a", remove_keys=remove_keys)
            with self.assertRaisesRegex(RpcError, "could not be read"):
                await self.r.rpc_remove_key(fp)
            other, _ = make_key("other")
            with self.assertRaisesRegex(RpcError, "could not be read"):
                await self.r.request_key(other, "b", "b")
            # The pages still open, and can say it.
            status = {d["id"]: d for d in page.rpc_status()["devices"]}
            self.assertIn("could not be read", status["a"]["sshKeysError"])
            self.assertIn("could not be read", (await self.r.rpc_status())["keysError"])
        self.assertEqual(f.read_bytes(), before)
        self.assertEqual(list(page._devices()), ["a", "b"])
        self.assertEqual([k["name"] for k in page.rpc_status()["devices"][0]["sshKeys"]], ["laptop"])
        page.rpc_remove_device("a", remove_keys=True)
        self.assertEqual(f.read_bytes(), b"# caf\xe9, by hand\n")

    async def test_remove_device_discards_requests(self):
        pub, _ = make_key()
        request = await self.r.request_key(pub, "device", "One")
        self.r.revoke_device("device")
        with self.assertRaises(RpcError):
            await self.r.rpc_approve_key(request["requestId"])
        self.assertEqual(self.r.keys(), [])

    def test_sshd_policy_precedes_dev_iso_config(self):
        helper = (Path(__file__).resolve().parents[2] / "system/lib/mudos-helper").read_text()
        policy = helper.split("remote-on)", 1)[1].split("EOF", 2)[1]
        for line in ("PermitRootLogin no", "AllowUsers mudos admin", "PubkeyAuthentication yes",
                     "AuthenticationMethods publickey", "PasswordAuthentication no",
                     "KbdInteractiveAuthentication no"):
            self.assertIn(line, policy.splitlines())
        self.assertIn("/etc/ssh/sshd_config.d/00-mudos-remote.conf", helper)
        # SSH is opened to the home network only, through mudos-firewall (P1-1).
        self.assertIn("mudos-firewall ssh-on", helper)
        firewall = (Path(__file__).resolve().parents[2] / "system/lib/mudos-firewall").read_text()
        self.assertIn("10.0.0.0/8 172.16.0.0/12 192.168.0.0/16", firewall)


    async def test_set_enabled_uses_helper(self):
        calls = []

        async def helper(action, timeout=60):
            calls.append(action)
            return ""
        with mock.patch.object(remote.procutil, "run_helper", helper), \
             mock.patch.object(self.r, "_sshd_active", mock.AsyncMock(return_value=True)):
            status = await self.r.rpc_set_enabled(True)
        self.assertEqual(calls, ["remote-on"])
        self.assertTrue(status["enabled"])

    async def test_export_logs_bundle(self):
        async def capture(argv):
            return (" ".join(argv) + "\n").encode()
        with mock.patch.object(remote, "_capture", capture), \
             mock.patch.object(self.r, "_sshd_active", mock.AsyncMock(return_value=False)):
            status = await self.r.rpc_export_logs()
        path = self.home / "Games" / "logs" / status["saved"]
        with tarfile.open(path) as tar:
            names = {Path(n).name for n in tar.getnames()}
            self.assertIn("journal-previous-boot.txt", names)
            self.assertIn("mudos-version.txt", names)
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

    async def test_add_key_requires_pairing_enabled_access_and_console_approval(self):
        pub, fp = make_key()
        body = json.dumps({"key": pub}).encode()
        hdr = {"Content-Type": "application/json"}
        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=False)):
            status, _, _ = await request(self.port, "POST", "/api/remote/key", body, hdr)
            self.assertEqual(status, 403)
            status, _, msg = await request(self.port, "POST", "/api/remote/key", body, {**hdr, **self.cookie})
            self.assertEqual(status, 403)
            self.assertIn(b"Turn on Remote access", msg)
        self.assertFalse(self.ctx.remote._keys_file.exists())
        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=True)):
            status, _, msg = await request(self.port, "POST", "/api/remote/key",
                                           json.dumps({"key": "nope"}).encode(), {**hdr, **self.cookie})
            self.assertEqual(status, 400)
            self.assertIn(b"public key", msg)
            status, _, payload = await request(self.port, "POST", "/api/remote/key", body, {**hdr, **self.cookie})
            self.assertEqual(status, 200)
            reply = json.loads(payload)
            self.assertEqual(reply["keys"], [])
            self.assertEqual(reply["requestState"], "pending")
            self.assertEqual(reply["pending"][0]["fingerprint"], fp)
            self.assertFalse(self.ctx.remote._keys_file.exists())
            await self.ctx.remote.rpc_approve_key(reply["requestId"])
            status, _, payload = await request(self.port, "GET", "/api/remote", headers=self.cookie)
            self.assertEqual(status, 200)
            reply = json.loads(payload)
            self.assertEqual(reply["keys"][0]["id"], fp)
            self.assertEqual(reply["requests"][-1]["state"], "approved")
            self.assertEqual(reply["pending"], [])

    async def test_admin_key_and_password_and_lock_and_terminal_close(self):
        pub, fp = make_key("boss@laptop")
        hdr = {"Content-Type": "application/json", **self.cookie}
        stage_dir = self.home / "stage"
        state_file = self.home / "admin-state.json"
        self.ctx.remote.admin_stage_dir = stage_dir
        self.ctx.remote.admin_state_file = state_file
        self.ctx.companion = self.c
        calls = []

        async def fake_helper(action, timeout=60):
            calls.append(action)
            if action == "admin-sync-keys":
                ak = (stage_dir / "authorized_keys").read_text(encoding="utf-8")
                state_file.write_text(json.dumps({
                    "exists": True, "passwordSet": False, "keys": [ln for ln in ak.splitlines() if ln.strip()],
                }), encoding="utf-8")
            elif action == "admin-set-password":
                pw_hash = (stage_dir / "pw.hash").read_text(encoding="utf-8").strip()
                self.assertTrue(pw_hash.startswith("$6$"))
                mode = (stage_dir / "pw.hash").stat().st_mode & 0o777
                self.assertEqual(mode, 0o600)
                cur = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {"exists": True, "keys": []}
                cur["passwordSet"] = True
                state_file.write_text(json.dumps(cur), encoding="utf-8")
            elif action == "admin-lock":
                cur = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {"exists": True, "keys": []}
                cur["passwordSet"] = False
                state_file.write_text(json.dumps(cur), encoding="utf-8")
            return ""

        with mock.patch.object(remote.procutil, "run_helper", fake_helper), \
             mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=True)):
            # Admin SSH key request + approve
            status, _, payload = await request(
                self.port, "POST", "/api/remote/key",
                json.dumps({"key": pub, "account": "admin"}).encode(), hdr,
            )
            self.assertEqual(status, 200)
            reply = json.loads(payload)
            self.assertEqual(reply["pending"][0]["account"], "admin")
            await self.ctx.remote.rpc_approve_key(reply["requestId"])
            self.assertIn("admin-sync-keys", calls)
            self.assertFalse((stage_dir / "authorized_keys").exists())
            st = await self.ctx.remote.rpc_status()
            self.assertEqual(st["adminKeys"][0]["id"], fp)
            self.assertEqual(st["adminKeys"][0]["account"], "admin")

            # Short password rejected
            status, _, _ = await request(
                self.port, "POST", "/api/remote/admin-password",
                json.dumps({"password": "short"}).encode(), hdr,
            )
            self.assertEqual(status, 400)

            # Password request never leaks hash
            secret_pw = "CorrectHorseBattery9!"
            status, _, payload = await request(
                self.port, "POST", "/api/remote/admin-password",
                json.dumps({"password": secret_pw}).encode(), hdr,
            )
            self.assertEqual(status, 200)
            self.assertNotIn(secret_pw.encode(), payload)
            self.assertNotIn(b"_hash", payload)
            self.assertNotIn(b"$6$", payload)
            pw_req = json.loads(payload)["requestId"]
            await self.ctx.remote.rpc_approve_admin_password(pw_req)
            self.assertIn("admin-set-password", calls)
            self.assertFalse((stage_dir / "pw.hash").exists())
            st = await self.ctx.remote.rpc_status()
            self.assertTrue(st["adminConfigured"])

            # Lock admin
            st = await self.ctx.remote.rpc_lock_admin()
            self.assertIn("admin-lock", calls)
            self.assertFalse(st["adminConfigured"])

            # Remove admin key
            st = await self.ctx.remote.rpc_remove_key(fp, account="admin")
            self.assertEqual(st["adminKeys"], [])

        # Turning remote access off closes active terminals
        with mock.patch.object(remote.procutil, "run_helper", fake_helper), \
             mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=False)), \
             mock.patch.object(self.c, "close_terminals", mock.AsyncMock()) as close_terms:
            await self.ctx.remote.rpc_set_enabled(False)
            close_terms.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
