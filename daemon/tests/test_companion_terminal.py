"""Tests for the isolated Companion WebSocket terminal (/api/terminal/ws)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mudosd import remote, terminal
from mudosd.companion import Companion
from test_companion import request
from test_remote import context


def _masked_frame(opcode: int, payload: bytes) -> bytes:
    mask = os.urandom(4)
    header = bytearray([0x80 | opcode])
    n = len(payload)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    header.extend(mask)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    return bytes(header) + masked


async def _read_server_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    head = await asyncio.wait_for(reader.readexactly(2), 5)
    opcode = head[0] & 0x0F
    length = head[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    data = await asyncio.wait_for(reader.readexactly(length), 5) if length else b""
    return opcode, data


async def _ws_open(port: int, cookie: str, origin: str):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    req = (
        f"GET /api/terminal/ws?cols=80&rows=24 HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Origin: {origin}\r\n"
        f"Cookie: {cookie}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    )
    writer.write(req.encode("latin-1"))
    await writer.drain()
    head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    status_line = head.split(b"\r\n", 1)[0].decode("latin-1")
    return status_line, head.decode("latin-1"), key, reader, writer


class CompanionTerminalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mudos-term-"))
        self.ctx, _ = context(self.tmp / "home")
        self.ctx.remote = remote.RemoteAccess(self.ctx)
        self.c = Companion(self.ctx, port=0)
        self.ctx.companion = self.c
        await self.c.start()
        self.port = self.c._server.sockets[0].getsockname()[1]
        self.c.rpc_start_pairing()
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={self.c._pair_code}")
        self.cookie = hdrs["Set-Cookie"].split(";")[0]
        self.origin = f"http://127.0.0.1:{self.port}"

    async def asyncTearDown(self):
        await self.c.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    async def test_security_gates_cookie_origin_and_remote_enabled(self):
        # Unpaired
        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=True)):
            st, _, _, _, w = await _ws_open(self.port, "mudos_device=bad", self.origin)
            w.close()
            self.assertIn("403", st)

            # Cross-origin rejected
            st, _, _, _, w = await _ws_open(self.port, self.cookie, "http://evil.example")
            w.close()
            self.assertIn("403", st)

            # Missing origin rejected
            r, w = await asyncio.open_connection("127.0.0.1", self.port)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            w.write(
                f"GET /api/terminal/ws HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nCookie: {self.cookie}\r\n"
                f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n\r\n".encode("latin-1")
            )
            await w.drain()
            head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 5)
            w.close()
            self.assertIn(b"403", head.split(b"\r\n", 1)[0])

        # Remote access off rejected
        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=False)):
            st, _, _, _, w = await _ws_open(self.port, self.cookie, self.origin)
            w.close()
            self.assertIn("403", st)

    async def test_echo_resize_and_close_on_remote_off(self):
        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=True)), \
             mock.patch.object(terminal, "_in_mudosd_service", return_value=False), \
             mock.patch.object(terminal, "_user_bus_available", return_value=False):
            st, raw_hdr, key, reader, writer = await _ws_open(self.port, self.cookie, self.origin)
            self.assertIn("101", st)
            expected_accept = base64.b64encode(
                hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
            ).decode("ascii")
            self.assertIn(expected_accept, raw_hdr)

            # Send resize JSON and a shell command
            writer.write(_masked_frame(terminal.OP_TEXT, json.dumps({"type": "resize", "cols": 100, "rows": 30}).encode()))
            writer.write(_masked_frame(terminal.OP_BINARY, b"echo MUDOS_TERM_OK\r"))
            await writer.drain()

            buf = b""
            for _ in range(40):
                op, data = await _read_server_frame(reader)
                if op == terminal.OP_BINARY:
                    buf += data
                    if b"MUDOS_TERM_OK" in buf:
                        break
            self.assertIn(b"MUDOS_TERM_OK", buf)
            self.assertEqual(self.c._terminals.active_count, 1)

            # Turning remote access off tears down active terminal
            await self.c.close_terminals("Remote access was turned off.")
            self.assertEqual(self.c._terminals.active_count, 0)
            writer.close()

    async def test_close_on_device_removal(self):
        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=True)), \
             mock.patch.object(terminal, "_in_mudosd_service", return_value=False), \
             mock.patch.object(terminal, "_user_bus_available", return_value=False):
            st, _, _, _, writer = await _ws_open(self.port, self.cookie, self.origin)
            self.assertIn("101", st)
            await asyncio.sleep(0.1)
            self.assertEqual(self.c._terminals.active_count, 1)
            device_id = self.c.rpc_status()["devices"][0]["id"]
            self.c.rpc_remove_device(device_id)
            await asyncio.sleep(0.3)
            self.assertEqual(self.c._terminals.active_count, 0)
            writer.close()

    def test_build_shell_argv_admin(self):
        with mock.patch.object(terminal, "_in_mudosd_service", return_value=False), \
             mock.patch.object(terminal, "_user_bus_available", return_value=False):
            argv, scoped = terminal._build_shell_argv("mudos-terminal-admin.scope", account="admin")
        self.assertFalse(scoped)
        self.assertEqual(argv[-2:], ["-", "admin"])
        self.assertTrue(argv[0].endswith("su"))

    async def test_admin_account_gates_and_invalid_account(self):
        async def _ws_open_acct(account: str):
            r, w = await asyncio.open_connection("127.0.0.1", self.port)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            w.write(
                f"GET /api/terminal/ws?cols=80&rows=24&account={account} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\nOrigin: {self.origin}\r\n"
                f"Cookie: {self.cookie}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode("latin-1")
            )
            await w.drain()
            head = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 5)
            return head.split(b"\r\n", 1)[0].decode("latin-1"), w

        with mock.patch.object(remote.RemoteAccess, "_sshd_active", mock.AsyncMock(return_value=True)):
            st, w = await _ws_open_acct("root")
            w.close()
            self.assertIn("400", st)

            with mock.patch.object(self.ctx.remote, "admin_state", return_value={"exists": True, "passwordSet": False, "keys": []}):
                st, w = await _ws_open_acct("admin")
                w.close()
                self.assertIn("403", st)

            with mock.patch.object(self.ctx.remote, "admin_state", return_value={"exists": True, "passwordSet": True, "keys": []}), \
                 mock.patch.object(terminal, "_build_shell_argv", return_value=(["/bin/sh", "-c", "echo ADMIN_OK"], False)):
                st, w = await _ws_open_acct("admin")
                self.assertIn("101", st)
                await asyncio.sleep(0.1)
                await self.c.close_terminals("Done")
                w.close()

    def test_rfc6455_handshake_vector(self):
        class FakeWriter:
            def __init__(self):
                self.buf = b""

            def write(self, data: bytes) -> None:
                self.buf += data

        w = FakeWriter()
        ok = terminal.accept_handshake(
            {
                "upgrade": "websocket",
                "connection": "Upgrade",
                "sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ==",
            },
            w,
        )
        self.assertTrue(ok)
        self.assertIn(b"Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=\r\n", w.buf)

    def test_fail_closed_in_mudosd_service_without_systemd_run(self):
        with mock.patch.object(terminal, "_in_mudosd_service", return_value=True), \
             mock.patch.object(terminal, "_user_bus_available", return_value=False), \
             self.assertRaises(RuntimeError):
            terminal._build_shell_argv("mudos-terminal-test.scope")


if __name__ == "__main__":
    unittest.main()
