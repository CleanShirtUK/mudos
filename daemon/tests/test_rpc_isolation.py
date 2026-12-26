"""Tests for 2d: mudos.sock game isolation, console-shell gating, and confirm tokens."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from mudosd import remote, rpc, storage


class _FakeWriter:
    def __init__(self) -> None:
        self.messages: list[dict] = []
        self.closed = False

    def is_closing(self) -> bool:
        return self.closed

    def write(self, data: bytes) -> None:
        self.messages.append(json.loads(data.decode("utf-8")))

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None

    def get_extra_info(self, name: str):
        return None


class _FakeReader:
    async def readline(self) -> bytes:
        return b""


class CgroupAndPeerIsolationTests(unittest.TestCase):
    def test_isolated_cgroups(self) -> None:
        for cg in (
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/mudos-game-ea_it-takes-two.scope\n",
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-flatpak-org.supertuxproject.SuperTux-123.scope\n",
            "0::/user.slice/user-1000.slice/user@1000.service/mudos-aurelia.service\n",
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-steam-123.scope\n",
            "0::/user.slice/user-1000.slice/user@1000.service/sunshine.service\n",
            "0::/user.slice/user-1000.slice/user@1000.service/mudos-sunshine.service\n",
        ):
            self.assertTrue(rpc.is_isolated_cgroup(cg), cg)
        for cg in (
            "0::/system.slice/mudos-session.service\n",
            "0::/system.slice/mudos-recovery.service\n",
            "0::/user.slice/user-1000.slice/session-12.scope\n",
            "0::/user.slice/user-1000.slice/user@1000.service/mudosd.service\n",
        ):
            self.assertFalse(rpc.is_isolated_cgroup(cg), cg)

    def test_console_shell_peer_requires_exact_exe_and_session(self) -> None:
        shell_peer = rpc.PeerInfo(101, 1000, 1000, "0::/system.slice/mudos-session.service\n", "/usr/bin/mudos-shell")
        self.assertTrue(rpc.is_console_shell_peer(shell_peer))

        recovery_peer = rpc.PeerInfo(102, 1000, 1000, "0::/system.slice/mudos-recovery.service\n", "/usr/lib/mudos/mudos-recovery (deleted)")
        self.assertTrue(rpc.is_console_shell_peer(recovery_peer))

        python_peer = rpc.PeerInfo(103, 1000, 1000, "0::/system.slice/mudos-session.service\n", "/usr/bin/python3.14")
        self.assertFalse(rpc.is_console_shell_peer(python_peer))

        ssh_peer = rpc.PeerInfo(104, 1000, 1000, "0::/user.slice/user-1000.slice/session-5.scope\n", "/usr/bin/mudos-shell")
        with mock.patch("mudosd.rpc._is_console_session_scope", return_value=False):
            self.assertFalse(rpc.is_console_shell_peer(ssh_peer))
        with mock.patch("mudosd.rpc._is_console_session_scope", return_value=True):
            self.assertTrue(rpc.is_console_shell_peer(ssh_peer))


class RpcGatingAndTokenTests(unittest.IsolatedAsyncioTestCase):
    def _make_server(self) -> rpc.RpcServer:
        return rpc.RpcServer(
            Path(tempfile.gettempdir()) / "unused-mudos-test.sock",
            console_shell_only=True,
            shell_only_methods=frozenset({
                "storage.prepareFormat",
                "storage.format",
                "remote.prepareEnable",
                "remote.approveKey",
                "updates.restoreSnapshot",
            }),
            shell_only_predicates={
                "remote.setEnabled": lambda params: bool(params.get("enabled")),
            },
        )

    async def test_isolated_cgroup_connection_closed_immediately(self) -> None:
        srv = self._make_server()
        writer = _FakeWriter()
        bad_peer = rpc.PeerInfo(999, 1000, 1000, "0::/user.slice/user-1000.slice/user@1000.service/app.slice/mudos-game-test.scope\n", "/usr/bin/wine")
        with mock.patch("mudosd.rpc._read_peer", return_value=bad_peer):
            await srv._serve(_FakeReader(), writer)
        self.assertTrue(writer.closed)
        self.assertNotIn(writer, srv._clients)

        # Missing peer credentials or empty cgroup fail closed in console mode.
        for empty in (None, rpc.PeerInfo(999, 1000, 1000, "", "/usr/bin/mudos-shell")):
            w = _FakeWriter()
            with mock.patch("mudosd.rpc._read_peer", return_value=empty):
                await srv._serve(_FakeReader(), w)
            self.assertTrue(w.closed)
            self.assertNotIn(w, srv._clients)

    async def test_client_moving_into_isolated_cgroup_closed_on_dispatch(self) -> None:
        srv = self._make_server()
        srv.register("library.list", lambda: [])
        writer = _FakeWriter()
        srv._clients.add(writer)
        srv._peers[writer] = rpc.PeerInfo(201, 1000, 1000, "0::/system.slice/mudos-session.service\n", "/usr/bin/mudos-shell")
        moved_cg = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/mudos-game-foo.scope\n"
        with mock.patch("mudosd.rpc._read_cgroup", return_value=moved_cg):
            await srv._dispatch({"jsonrpc": "2.0", "id": 1, "method": "library.list", "params": {}}, writer)
        self.assertTrue(writer.closed)
        self.assertNotIn(writer, srv._clients)
        self.assertEqual(writer.messages, [])

    async def test_notify_rechecks_peer_cgroup_and_closes_idle_client(self) -> None:
        for fresh_cg in (
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/mudos-game-foo.scope\n",
            "",
        ):
            srv = self._make_server()
            writer = _FakeWriter()
            srv._clients.add(writer)
            srv._peers[writer] = rpc.PeerInfo(202, 1000, 1000, "0::/system.slice/mudos-session.service\n", "/usr/bin/mudos-shell")
            with mock.patch("mudosd.rpc._read_cgroup", return_value=fresh_cg):
                srv.notify("library.changed", {"count": 1})
            self.assertTrue(writer.closed)
            self.assertNotIn(writer, srv._clients)
            self.assertNotIn(writer, srv._peers)
            self.assertEqual(writer.messages, [])

        # Valid idle peer still receives notifications.
        srv = self._make_server()
        writer = _FakeWriter()
        ok_cg = "0::/system.slice/mudos-session.service\n"
        srv._clients.add(writer)
        srv._peers[writer] = rpc.PeerInfo(203, 1000, 1000, ok_cg, "/usr/bin/mudos-shell")
        with mock.patch("mudosd.rpc._read_cgroup", return_value=ok_cg):
            srv.notify("library.changed", {"count": 2})
        self.assertFalse(writer.closed)
        self.assertEqual(len(writer.messages), 1)
        self.assertEqual(writer.messages[0]["method"], "library.changed")

    async def test_non_shell_peer_denied_on_gated_methods(self) -> None:
        srv = self._make_server()
        calls: list[str] = []
        for name in ("storage.prepareFormat", "storage.format", "remote.prepareEnable", "remote.setEnabled", "remote.approveKey", "updates.restoreSnapshot", "library.list"):
            srv.register(name, lambda _n=name, **kw: (calls.append(_n) or {"ok": True}))

        writer = _FakeWriter()
        peer_cg = "0::/user.slice/user-1000.slice/session-9.scope\n"
        srv._peers[writer] = rpc.PeerInfo(200, 1000, 1000, peer_cg, "/usr/bin/bash")
        with mock.patch("mudosd.rpc._read_cgroup", return_value=peer_cg), \
                mock.patch("mudosd.rpc.is_console_shell_peer", return_value=False):
            for idx, (m, p) in enumerate([
                ("storage.prepareFormat", {}),
                ("storage.format", {"device": "sdzza"}),
                ("remote.prepareEnable", {}),
                ("remote.setEnabled", {"enabled": True}),
                ("remote.approveKey", {"requestId": "x"}),
                ("updates.restoreSnapshot", {"id": 1}),
            ], 1):
                await srv._dispatch({"jsonrpc": "2.0", "id": idx, "method": m, "params": p}, writer)
            await srv._dispatch({"jsonrpc": "2.0", "id": 98, "method": "remote.setEnabled", "params": {"enabled": False}}, writer)
            await srv._dispatch({"jsonrpc": "2.0", "id": 99, "method": "library.list", "params": {}}, writer)

        for msg in writer.messages[:6]:
            self.assertEqual(msg["error"]["code"], 403, msg)
        self.assertEqual(writer.messages[6]["result"], {"ok": True})
        self.assertEqual(writer.messages[7]["result"], {"ok": True})
        self.assertEqual(calls, ["remote.setEnabled", "library.list"])

    async def test_storage_format_confirm_token_lifecycle(self) -> None:
        ctx = types.SimpleNamespace(rpc=self._make_server())
        ctx.rpc.notify = lambda *_a, **_kw: None
        mgr = object.__new__(storage.StorageManager)
        mgr.ctx = ctx
        drive = {"id": "d1", "devName": "sdzza", "formatId": "fmt-1", "total": 1000, "needsFormat": True, "diskSeq": "9", "osDisk": "", "ready": False, "mountPoint": ""}
        mgr.drives = lambda force=False: [drive]
        mgr._run_helper = mock.AsyncMock()
        mgr.rpc_list = lambda: {"drives": []}

        shell_a = rpc.PeerInfo(301, 1000, 1000, "0::/system.slice/mudos-session.service\n", "/usr/bin/mudos-shell")
        shell_b = rpc.PeerInfo(302, 1000, 1000, "0::/system.slice/mudos-session.service\n", "/usr/bin/mudos-shell")

        tok_ctx = rpc.current_peer.set(shell_a)
        try:
            # Missing token refused.
            with self.assertRaises(rpc.RpcError) as cm:
                await mgr.rpc_format(device="sdzza", id="fmt-1", total=1000)
            self.assertEqual(cm.exception.code, 403)

            prep = mgr.rpc_prepare_format(device="sdzza", id="fmt-1", total=1000)
            token = prep["confirmToken"]

            # Wrong PID refused (and consumes token).
            rpc.current_peer.set(shell_b)
            with self.assertRaises(rpc.RpcError) as cm:
                await mgr.rpc_format(device="sdzza", id="fmt-1", total=1000, confirm_token=token)
            self.assertEqual(cm.exception.code, 403)

            # Reuse after failure refused.
            rpc.current_peer.set(shell_a)
            with self.assertRaises(rpc.RpcError) as cm:
                await mgr.rpc_format(device="sdzza", id="fmt-1", total=1000, confirm_token=token)
            self.assertEqual(cm.exception.code, 403)

            # Expired token refused.
            prep2 = mgr.rpc_prepare_format(device="sdzza", id="fmt-1", total=1000)
            tok2 = prep2["confirmToken"]
            exp, *rest = mgr._format_tokens[tok2]
            mgr._format_tokens[tok2] = (time.monotonic() - 1, *rest)
            with self.assertRaises(rpc.RpcError) as cm:
                await mgr.rpc_format(device="sdzza", id="fmt-1", total=1000, confirm_token=tok2)
            self.assertEqual(cm.exception.code, 403)

            # Valid single-use token succeeds once, then fails on replay.
            prep3 = mgr.rpc_prepare_format(device="sdzza", id="fmt-1", total=1000)
            tok3 = prep3["confirmToken"]
            with mock.patch("mudosd.storage.asyncio.sleep", new=mock.AsyncMock()):
                await mgr.rpc_format(device="sdzza", id="fmt-1", total=1000, confirm_token=tok3)
            mgr._run_helper.assert_awaited_once()
            with self.assertRaises(rpc.RpcError) as cm:
                await mgr.rpc_format(device="sdzza", id="fmt-1", total=1000, confirm_token=tok3)
            self.assertEqual(cm.exception.code, 403)
        finally:
            rpc.current_peer.reset(tok_ctx)

    async def test_remote_enable_confirm_token_lifecycle(self) -> None:
        ctx = types.SimpleNamespace(rpc=self._make_server())
        ctx.rpc.notify = lambda *_a, **_kw: None
        ra = object.__new__(remote.RemoteAccess)
        ra.ctx = ctx
        ra._lock = asyncio.Lock()
        ra._check_enabled = mock.AsyncMock(return_value=True)
        ra._publish = lambda en: {"enabled": en}

        shell = rpc.PeerInfo(401, 1000, 1000, "0::/system.slice/mudos-session.service\n", "/usr/bin/mudos-shell")
        tok_ctx = rpc.current_peer.set(shell)
        try:
            with mock.patch("mudosd.remote.procutil.run_helper", new=mock.AsyncMock()) as run_h:
                with self.assertRaises(rpc.RpcError) as cm:
                    await ra.rpc_set_enabled(True)
                self.assertEqual(cm.exception.code, 403)

                # Turning OFF needs no token.
                await ra.rpc_set_enabled(False)
                run_h.assert_awaited_with("remote-off", timeout=60)

                prep = ra.rpc_prepare_enable()
                tok = prep["confirmToken"]
                await ra.rpc_set_enabled(True, confirm_token=tok)
                run_h.assert_awaited_with("remote-on", timeout=60)

                # Replay fails.
                with self.assertRaises(rpc.RpcError) as cm:
                    await ra.rpc_set_enabled(True, confirm_token=tok)
                self.assertEqual(cm.exception.code, 403)
        finally:
            rpc.current_peer.reset(tok_ctx)


if __name__ == "__main__":
    unittest.main()
