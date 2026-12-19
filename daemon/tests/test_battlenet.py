"""Tests for the Mudos-owned Battle.net provider and headless Agent.exe API."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers import battlenet as bn
from mudosd.providers import battlenet_agent as agent_mod
from mudosd.providers import managed_launchers as managed
from mudosd.providers.base import ProviderError
from mudosd.providers.xodus import XodusProvider


def _varint(value: int) -> bytes:
    out = bytearray()
    while value >= 128:
        out.append((value & 127) | 128)
        value >>= 7
    return bytes(out) + bytes([value])


def _proto(field: int, value: int | str | bytes) -> bytes:
    if isinstance(value, int):
        return _varint(field * 8) + _varint(value)
    if isinstance(value, str):
        value = value.encode()
    return _varint(field * 8 + 2) + _varint(len(value)) + value


class _MockAgentServer:
    """In-process fake Blizzard Agent.exe HTTP server for deterministic tests."""

    def __init__(self, *, install_steps: list[dict], update_steps: list[dict] | None = None) -> None:
        self.requests: list[tuple[str, str, dict | None, str, str]] = []
        self.install_steps = list(install_steps)
        self.update_steps = list(update_steps or [{"progress": 1.0, "download_complete": True}])
        self.auth_token = "agent-secret-token"
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt, *_args):
                return

            def _read_json(self):
                length = int(self.headers.get("Content-Length") or 0)
                if not length:
                    return None
                return json.loads(self.rfile.read(length).decode("utf-8"))

            def _send(self, code: int, body: dict):
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                ua = self.headers.get("User-Agent", "")
                auth = self.headers.get("Authorization", "")
                outer.requests.append(("GET", self.path, None, ua, auth))
                if self.path == "/agent":
                    self._send(200, {"authorization": outer.auth_token, "version": "2.35.0"})
                    return
                if self.path.startswith("/install/"):
                    step = outer.install_steps.pop(0) if len(outer.install_steps) > 1 else outer.install_steps[0]
                    self._send(200, step)
                    return
                if self.path.startswith("/update/"):
                    step = outer.update_steps.pop(0) if len(outer.update_steps) > 1 else outer.update_steps[0]
                    self._send(200, step)
                    return
                self._send(404, {})

            def do_POST(self):
                ua = self.headers.get("User-Agent", "")
                auth = self.headers.get("Authorization", "")
                body = self._read_json()
                outer.requests.append(("POST", self.path, body, ua, auth))
                if self.path == "/install":
                    uid = (body or {}).get("uid", "fenris")
                    self._send(200, {"response_uri": f"/install/{uid}"})
                    return
                if self.path == "/update":
                    uid = (body or {}).get("uid", "fenris")
                    self._send(200, {"response_uri": f"/update/{uid}"})
                    return
                if self.path.startswith("/install/") or self.path == "/uninstall":
                    self._send(200, {"ok": True})
                    return
                self._send(404, {})

            def do_DELETE(self):
                ua = self.headers.get("User-Agent", "")
                auth = self.headers.get("Authorization", "")
                outer.requests.append(("DELETE", self.path, None, ua, auth))
                self._send(200, {"ok": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class BattleNetAgentTests(unittest.IsolatedAsyncioTestCase):
    def test_product_resolution_and_helpers(self):
        self.assertEqual(agent_mod.resolve_battle_product({"title": "Diablo® IV PC"})[:3], ("fenris", "Fen", "fenris"))
        self.assertEqual(
            agent_mod.resolve_battle_product({"key": "9NMW7RJ8FP94", "title": "Crash Bandicoot 4"})[:3],
            ("wlby", "WLBY", "wlby"),
        )
        self.assertEqual(
            agent_mod.resolve_battle_product({"key": "9N9DKMNL85XZ"})[:3],
            ("d3", "D3", "diablo3"),
        )
        self.assertEqual(
            agent_mod.resolve_battle_product({"title": "Crash Bandicoot™ 4: It’s About Time (PC)"})[:3],
            ("wlby", "WLBY", "wlby"),
        )
        self.assertEqual(agent_mod.resolve_battle_product({"key": "osi"})[:3], ("osi", "OSI", "osi"))
        self.assertEqual(agent_mod.resolve_battle_product({"title": "StarCraft: Remastered"})[:3], ("s1", "S1", "s1"))
        self.assertIsNone(agent_mod.resolve_battle_product({"title": "Totally Unknown Game"}))

        with tempfile.TemporaryDirectory() as tmp:
            wine_root = Path(tmp)
            agent_dir = wine_root / "drive_c/ProgramData/Battle.net/Agent"
            (agent_dir / "Agent.9900").mkdir(parents=True)
            (agent_dir / "Agent.9922").mkdir(parents=True)
            (agent_dir / "Agent.exe").touch()
            (agent_dir / "Agent.9900/Agent.exe").touch()
            newest = agent_dir / "Agent.9922/Agent.exe"
            newest.touch()
            self.assertEqual(agent_mod.find_agent_exe(wine_root), newest)

            in_prefix = wine_root / "drive_c/Games/Diablo IV"
            self.assertEqual(agent_mod.to_windows_path(in_prefix, wine_root), r"C:\Games\Diablo IV")
            external = Path("/mnt/sd/MudosLibrary/battlenet/Diablo IV")
            self.assertEqual(agent_mod.to_windows_path(external, wine_root), r"Z:\mnt\sd\MudosLibrary\battlenet\Diablo IV")

    async def test_agent_install_update_and_uninstall_over_http(self):
        mock_srv = _MockAgentServer(
            install_steps=[
                {"progress": 0.25, "download_rate": 10_000_000, "download_complete": False},
                {"progress": 0.75, "download_rate": 12_000_000, "download_complete": False},
                {"progress": 1.0, "download_complete": True},
            ]
        )
        self.addCleanup(mock_srv.close)

        with tempfile.TemporaryDirectory() as tmp:
            wine_root = Path(tmp) / "pfx"
            (wine_root / "drive_c").mkdir(parents=True)
            target = Path(tmp) / "Games/battlenet/Diablo IV"

            agent = agent_mod.BattleNetAgent(wine_root, Path(tmp), {})
            with patch.object(agent_mod, "_loopback_listening_ports", return_value=[mock_srv.port]):
                self.assertTrue(await agent._probe_existing())
            self.assertEqual(agent.port, mock_srv.port)
            self.assertEqual(agent.auth_token, mock_srv.auth_token)
            job = Mock()
            await agent.install_product("fenris", "fenris", target, job=job, poll_interval=0.01)
            self.assertTrue(target.is_dir())
            await agent.update_product("fenris", job=job, poll_interval=0.01)
            await agent.uninstall_product("fenris")
            await agent.stop()
            expected_win_dir = agent_mod.to_windows_path(target, wine_root)

        # Verify Agent HTTP contract headers and final install payload.
        post_installs = [r for r in mock_srv.requests if r[0] == "POST" and r[1] == "/install/fenris"]
        self.assertEqual(len(post_installs), 1)
        _, _, payload, ua, auth = post_installs[0]
        self.assertEqual(ua, agent_mod.AGENT_USER_AGENT)
        self.assertEqual(auth, mock_srv.auth_token)
        self.assertTrue(payload["finalized"])
        self.assertEqual(payload["game_dir"], expected_win_dir)
        self.assertTrue(any(r[0] == "POST" and r[1] == "/update" for r in mock_srv.requests))
        self.assertTrue(any(r[0] == "POST" and r[1] == "/uninstall" for r in mock_srv.requests))
        self.assertTrue(any(r[0] == "DELETE" and r[1] == "/agent" for r in mock_srv.requests))
        # Job progress updates were emitted across install steps.
        self.assertTrue(any(call.kwargs.get("progress") == 0.25 for call in job.update.call_args_list))
        self.assertTrue(any(call.kwargs.get("progress") == 1.0 for call in job.update.call_args_list))

    async def test_agent_maps_entitlement_and_auth_errors_clearly(self):
        for payload, needle in (
            ({"error": 2221}, "not available for download"),
            ({"error": 100, "form": {"authentication": {"error": 1}}}, "signing in"),
            ({"error": 3001}, "entitlement"),
        ):
            with self.subTest(payload=payload):
                mock_srv = _MockAgentServer(install_steps=[payload])
                self.addCleanup(mock_srv.close)
                with tempfile.TemporaryDirectory() as tmp:
                    wine_root = Path(tmp) / "pfx"
                    (wine_root / "drive_c").mkdir(parents=True)
                    agent = agent_mod.BattleNetAgent(wine_root, Path(tmp), {})
                    agent.port = mock_srv.port
                    agent.auth_token = mock_srv.auth_token
                    with self.assertRaisesRegex(ProviderError, needle):
                        await agent.install_product("fenris", "fenris", Path(tmp) / "out", poll_interval=0.01)


class BattleNetProviderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        paths = Paths(home, home / "run")
        paths.ensure()
        self.ctx = SimpleNamespace(
            paths=paths,
            db=Database(paths.database),
            rpc=Mock(),
            metadata=Mock(),
            mode="console",
        )
        self.addCleanup(self.ctx.db.conn.close)
        self.ctx.jobs = JobQueue(self.ctx)
        self.bnet = bn.BattleNetProvider(self.ctx)
        self.xodus = XodusProvider(self.ctx)
        self.library = self.ctx.library = Library(self.ctx, [self.xodus, self.bnet])
        self.library.anticheat.table = AsyncMock(return_value={})
        self.ctx.launcher = Mock(current=None, launch=AsyncMock(return_value={"state": "running"}))
        self.ctx.saves = Mock(before=AsyncMock(), wait_pending=AsyncMock(), after_uninstall=AsyncMock(),
                              in_conflict=Mock(return_value=False))
        self.ctx.framegen = Mock(env_for=Mock(return_value={}))
        for patcher in (
            patch.object(bn, "umu_run", return_value="/usr/bin/umu-run"),
            patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"),
            patch.object(managed, "umu_env", new=AsyncMock(return_value={})),
            patch.object(managed, "prepare_prefix", new=AsyncMock()),
            patch.object(bn, "prepare_prefix", new=AsyncMock()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _make_runtime_ready(self, *, with_token: bool = True):
        self.bnet.exe.parent.mkdir(parents=True, exist_ok=True)
        self.bnet.exe.touch()
        direct = self.bnet.exe.with_name("Battle.net.exe")
        direct.touch()
        cfg = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('{"Client": {"SavedAccountNames": "josh@example.com"}}')
        reg = self.bnet.wine_root / "user.reg"
        if with_token:
            reg.write_text(
                '[Software\\\\Blizzard Entertainment\\\\Battle.net\\\\UnifiedAuth] 1797713261\n'
                '#time=1dc71234\n'
                '"token"=hex:01,02,03\n'
            )
        else:
            reg.write_text(
                '[Software\\\\Blizzard Entertainment\\\\Battle.net\\\\UnifiedAuth] 1797713261\n'
                '#time=1dc71234\n'
            )

    def test_parse_capture_json_and_dom_fallback(self):
        captured_json = (
            "https://account.battle.net/connections\n"
            + json.dumps({
                "overview": {"accountDetails": {"battleTag": {"name": "CleanShirt", "code": "2468"}}},
                "connections": {
                    "accounts": [
                        {"platform": "STEAM", "connected": True, "accountName": "cleanshirt"},
                        {"platform": "XBOX", "connected": True, "accountName": "LostBass3165"},
                    ]
                },
            })
        )
        parsed = bn.parse_battlenet_capture(captured_json)
        self.assertEqual(parsed["battleTag"], "CleanShirt#2468")
        self.assertTrue(parsed["xboxLinked"])
        self.assertEqual(parsed["xboxGamertag"], "LostBass3165")

        unlinked_dom = (
            "https://account.battle.net/connections\n"
            "CleanShirt#2468\n"
            "Connected Accounts\n"
            "Xbox Network\n"
            "+ Connect\n"
        )
        parsed_dom = bn.parse_battlenet_capture(unlinked_dom)
        self.assertEqual(parsed_dom["battleTag"], "CleanShirt#2468")
        self.assertFalse(parsed_dom["xboxLinked"])

        linked_dom_ui_copy = (
            "https://account.battle.net/connections\n"
            "FlameKodo#25304\n"
            "Xbox Network\n"
            "Check your Xbox Game Pass status\n"
            "Disconnect\n"
        )
        parsed_copy = bn.parse_battlenet_capture(linked_dom_ui_copy)
        self.assertTrue(parsed_copy["xboxLinked"])
        self.assertEqual(parsed_copy["xboxGamertag"], "")

    async def test_account_sign_in_xbox_link_verification_and_log_upgrade(self):
        req = await self.bnet.sign_in_start()
        self.assertEqual(req.method, "webview")
        self.assertEqual(req.url, bn.CONNECTIONS_URL)
        self.assertIn("mudos-capture", req.capture_script)

        # Empty UnifiedAuth section with stale SavedAccountNames must NOT report signedIn.
        self._make_runtime_ready(with_token=False)
        self.assertFalse(self.bnet.client_signed_in())
        self.assertFalse(self.bnet.client_ready())

        # client_sign_in prefers Battle.net.exe directly, disables Xalia so B in the
        # browser/keyboard never cancels Battle.net's OAuth popup, and clears stale SavedAccountNames.
        sign_in_spec = await self.bnet.client_sign_in()
        self.assertEqual(Path(sign_in_spec.argv[1]).name, "Battle.net.exe")
        self.assertEqual(sign_in_spec.env.get("PROTON_USE_XALIA"), "0")
        self.assertTrue(sign_in_spec.retry_quick_exit)
        cfg = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config"
        self.assertEqual(json.loads(cfg.read_text())["Client"]["SavedAccountNames"], "")

        # Sign in with Xbox NOT linked yet.
        await self.library.rpc_complete_sign_in(
            "battlenet",
            "https://account.battle.net/connections\n"
            + json.dumps({
                "overview": {"battleTag": "CleanShirt#2468"},
                "connections": [{"platform": "XBOX", "connected": False}],
            }),
        )
        self.assertEqual(os.stat(self.bnet.auth_file).st_mode & 0o777, 0o600)
        state = await self.library.provider_state(self.bnet)
        self.assertTrue(state["needsAccount"])
        self.assertFalse(state["supportsNativeInstall"])
        self.assertTrue(state["supportsGuidedInstall"])
        self.assertNotIn("managedLauncher", state)
        self.assertEqual(state["account"], {"name": "CleanShirt#2468"})
        self.assertFalse(state["xboxLink"]["linked"])
        self.assertTrue(state["xboxLink"]["probeScript"])
        self.assertFalse(state["client"]["signedIn"])

        # Linking Xbox via library.completeXboxLink updates auth and provider state.
        link_status = await self.library.rpc_complete_xbox_link(
            "battlenet",
            json.dumps({
                "connections": [{"platform": "Xbox Network", "status": "CONNECTED", "gamertag": "LostBass3165"}]
            }),
        )
        self.assertTrue(link_status["linked"])
        self.assertEqual(link_status["gamertag"], "LostBass3165")

        # A pre-login hasActiveXboxConnection=false log must NOT downgrade an already verified link.
        log_file = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Local/Battle.net/Logs/battle.net-20261219.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text("I [UAuth] hasActiveXboxConnection=false\n")
        future = time.time() + 10
        os.utime(log_file, (future, future))
        refreshed = await self.bnet.xbox_link_status()
        self.assertTrue(refreshed["linked"])

        # And a Battle.net log showing active Game Pass features upgrades an unlinked state to True.
        await self.library.rpc_complete_xbox_link(
            "battlenet",
            json.dumps({"connections": [{"platform": "Xbox Network", "connected": False}]}),
        )
        self.assertFalse((await self.bnet.xbox_link_status())["linked"])
        log_file.write_text(
            "I [UAuth] hasActiveXboxConnection=false\n"
            "I [FeatureManager] Feature changed: external_license_game_pass_pc=true\n"
        )
        future2 = time.time() + 20
        os.utime(log_file, (future2, future2))
        upgraded = await self.bnet.xbox_link_status()
        self.assertTrue(upgraded["linked"])

    async def test_guided_game_pass_install_and_mudos_owned_uninstall(self):
        # Seed an Xodus Game Pass listing for Crash Bandicoot 4 using its official MS Store ID.
        self.ctx.db.sync_provider("xodus", [{
            "key": "9NMW7RJ8FP94",
            "title": "Crash Bandicoot™ 4: It’s About Time (PC)",
            "platform": "windows",
            "installed": False,
            "extra": {"partnerLauncher": "battlenet", "gamePass": True},
        }])

        def view(gid: str) -> dict:
            return next(g for g in self.library.rpc_list() if g["id"] == gid)

        # Before Battle.net sign-in: account flow flags show what's missing.
        before = view("xodus:9NMW7RJ8FP94")
        self.assertTrue(before["partnerAccountFlow"])
        self.assertTrue(before["partnerGuidedInstall"])
        self.assertFalse(before["partnerAccountSignedIn"])
        self.assertFalse(before["partnerXboxLinked"])
        self.assertFalse(before["partnerClientReady"])
        self.assertTrue(before["partnerNeedsSetup"])

        # Sign in, link Xbox, and mark runtime ready with a live UnifiedAuth token.
        await self.library.rpc_complete_sign_in(
            "battlenet",
            "https://account.battle.net/connections\n"
            + json.dumps({
                "overview": {"battleTag": "CleanShirt#2468"},
                "connections": [{"platform": "XBOX", "connected": True, "gamertag": "LostBass3165"}],
            }),
        )
        self._make_runtime_ready(with_token=True)
        ready = view("xodus:9NMW7RJ8FP94")
        self.assertTrue(ready["partnerAccountSignedIn"])
        self.assertTrue(ready["partnerXboxLinked"])
        self.assertTrue(ready["partnerClientReady"])
        self.assertFalse(ready["partnerNeedsSetup"])

        # Guided install launches Blizzard's own signed Battle.net.exe straight to Crash 4's install dialog.
        installed_dir = self.ctx.paths.install_root("battlenet") / "Crash Bandicoot 4"
        await self.library.rpc_install("xodus:9NMW7RJ8FP94")
        pseudo, spec = self.ctx.launcher.launch.call_args.args
        self.assertEqual(pseudo["id"], "system:battlenet-install")
        self.assertTrue(spec.pointer)
        self.assertIn("--install", spec.argv)
        self.assertIn("--game=wlby", spec.argv)
        self.assertIn("--webinstall", spec.argv)
        self.assertIn(f"--gamepath={agent_mod.to_windows_path(installed_dir, self.bnet.wine_root)}", spec.argv)

        # Simulate Battle.net finishing installation into installed_dir + product.db.
        (installed_dir / "Lava.exe").touch()
        dosdevices = self.bnet.wine_root / "dosdevices"
        dosdevices.mkdir(parents=True, exist_ok=True)
        z_link = dosdevices / "z:"
        if not z_link.exists():
            z_link.symlink_to("/")
        db_path = self.bnet.wine_root / "drive_c/ProgramData/Battle.net/Agent/product.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        win_path = agent_mod.to_windows_path(installed_dir, self.bnet.wine_root)
        db_path.write_bytes(
            _proto(1, _proto(2, "wlby") + _proto(3, _proto(1, win_path)) + _proto(4, _proto(1, _proto(1, 1))))
        )
        await spec.after_exit()

        self.assertTrue(installed_dir.is_dir())
        linked = view("xodus:9NMW7RJ8FP94")
        self.assertTrue(linked["installed"])
        self.assertEqual(linked["partnerGameId"], "battlenet:wlby")
        bnet_game = view("battlenet:wlby")
        self.assertFalse(bnet_game["managedInstall"])

        # Mudos owns uninstall directly without calling Agent.exe.
        self.ctx.jobs.start()
        self.addCleanup(lambda: self.ctx.jobs._runner and self.ctx.jobs._runner.cancel())

        def find_job(jid: int):
            return next((j for j in self.ctx.jobs.jobs if j.id == jid), None)

        u_job = self.library.rpc_uninstall("battlenet:wlby")
        for _ in range(100):
            await asyncio.sleep(0.02)
            active = find_job(u_job["id"])
            if active and active.state in ("done", "failed"):
                break
        self.assertEqual(find_job(u_job["id"]).state, "done")
        self.assertFalse(installed_dir.exists())

    def test_sync_local_callback_cert_strictly_trusts_localbattle_peer_only(self):
        fake_der = b"DER-CERT-BYTES"

        class FakeTLS:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def getpeercert(self, binary_form=False):
                return fake_der if binary_form else {}

        class FakeRaw:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        class FakeCtx:
            def wrap_socket(self, _raw, server_hostname=""):
                return FakeTLS()

        calls = []

        def fake_run(argv, **_kw):
            calls.append(argv)
            if argv[0] == "/usr/bin/openssl":
                return SimpleNamespace(
                    returncode=0,
                    stdout=(
                        b"subject=CN=Blizzard Battle.net Local Cert\n"
                        b"X509v3 Subject Alternative Name:\n"
                        b"    DNS:localbattle.net\n"
                    ),
                    stderr=b"",
                )
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        with patch.object(bn.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), patch.object(
            bn, "_loopback_listening_ports", return_value=[22885]
        ), patch.object(bn.socket, "create_connection", return_value=FakeRaw()), patch.object(
            bn.ssl, "SSLContext", return_value=FakeCtx()
        ), patch.object(bn.subprocess, "run", side_effect=fake_run):
            self.assertTrue(self.bnet.sync_local_callback_cert())
            # Cached digest avoids re-running certutil on repeat calls.
            self.assertTrue(self.bnet.sync_local_callback_cert())

        add_calls = [c for c in calls if c[0] == "/usr/bin/certutil" and "-A" in c]
        self.assertEqual(len(add_calls), 1)
        self.assertIn("P,,", add_calls[0])
        self.assertNotIn("C,,", add_calls[0])

        # Multi-domain cert must be rejected.
        self.bnet._trusted_cert_sha256 = ""

        def evil_run(argv, **_kw):
            if argv[0] == "/usr/bin/openssl":
                return SimpleNamespace(
                    returncode=0,
                    stdout=(
                        b"subject=CN=Blizzard Battle.net Local Cert\n"
                        b"X509v3 Subject Alternative Name:\n"
                        b"    DNS:localbattle.net, DNS:example.com\n"
                    ),
                    stderr=b"",
                )
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        with patch.object(bn.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), patch.object(
            bn, "_loopback_listening_ports", return_value=[22885]
        ), patch.object(bn.socket, "create_connection", return_value=FakeRaw()), patch.object(
            bn.ssl, "SSLContext", return_value=FakeCtx()
        ), patch.object(bn.subprocess, "run", side_effect=evil_run):
            self.assertFalse(self.bnet.sync_local_callback_cert())


if __name__ == "__main__":
    unittest.main()
