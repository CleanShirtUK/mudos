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

    def _make_runtime_ready(self):
        self.bnet.exe.parent.mkdir(parents=True, exist_ok=True)
        self.bnet.exe.touch()
        cfg = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('{"Client": {"SavedAccountNames": "josh@example.com"}}')
        agent_exe = self.bnet.wine_root / "drive_c/ProgramData/Battle.net/Agent/Agent.9922/Agent.exe"
        agent_exe.parent.mkdir(parents=True, exist_ok=True)
        agent_exe.touch()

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

    async def test_account_sign_in_xbox_link_verification_and_log_upgrade(self):
        req = await self.bnet.sign_in_start()
        self.assertEqual(req.method, "webview")
        self.assertEqual(req.url, bn.CONNECTIONS_URL)
        self.assertIn("mudos-capture", req.capture_script)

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
        self.assertTrue(state["supportsNativeInstall"])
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

        # Newer Battle.net log with hasActiveXboxConnection=false overrides older check.
        log_file = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Local/Battle.net/Logs/battle.net-20261219.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_file.write_text("I [UAuth] hasActiveXboxConnection=false\n")
        future = time.time() + 10
        os.utime(log_file, (future, future))
        refreshed = await self.bnet.xbox_link_status()
        self.assertFalse(refreshed["linked"])

    async def test_native_game_pass_install_and_uninstall_owned_by_mudos(self):
        # Seed an Xodus Game Pass listing for Diablo IV.
        self.ctx.db.sync_provider("xodus", [{
            "key": "DIABLO4",
            "title": "Diablo® IV PC",
            "platform": "windows",
            "installed": False,
            "extra": {"partnerLauncher": "battlenet", "gamePass": True},
        }])

        def view(gid: str) -> dict:
            return next(g for g in self.library.rpc_list() if g["id"] == gid)

        # Before Battle.net sign-in: native install flags show what's missing.
        before = view("xodus:DIABLO4")
        self.assertTrue(before["partnerNativeInstall"])
        self.assertFalse(before["partnerAccountSignedIn"])
        self.assertFalse(before["partnerXboxLinked"])
        self.assertFalse(before["partnerClientReady"])
        self.assertTrue(before["partnerNeedsSetup"])

        # Sign in, link Xbox, and mark runtime ready.
        await self.library.rpc_complete_sign_in(
            "battlenet",
            "https://account.battle.net/connections\n"
            + json.dumps({
                "overview": {"battleTag": "CleanShirt#2468"},
                "connections": [{"platform": "XBOX", "connected": True, "gamertag": "LostBass3165"}],
            }),
        )
        self._make_runtime_ready()
        ready = view("xodus:DIABLO4")
        self.assertTrue(ready["partnerAccountSignedIn"])
        self.assertTrue(ready["partnerXboxLinked"])
        self.assertTrue(ready["partnerClientReady"])
        self.assertFalse(ready["partnerNeedsSetup"])

        # Install queues a real Mudos download job (NOT opening Battle.net GUI) and
        # writes product.db so Mudos immediately discovers & deduplicates the game.
        installed_dir = self.ctx.paths.install_root("battlenet") / "Diablo IV"

        async def fake_agent_install(_self, product, uid, install_dir, job=None):
            self.assertEqual((product, uid), ("fenris", "fenris"))
            install_dir.mkdir(parents=True, exist_ok=True)
            (install_dir / "Diablo IV.exe").touch()
            # Map Z: inside dosdevices so installed_folder resolves host path.
            dosdevices = self.bnet.wine_root / "dosdevices"
            dosdevices.mkdir(parents=True, exist_ok=True)
            z_link = dosdevices / "z:"
            if not z_link.exists():
                z_link.symlink_to("/")
            db_path = self.bnet.wine_root / "drive_c/ProgramData/Battle.net/Agent/product.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            win_path = agent_mod.to_windows_path(install_dir, self.bnet.wine_root)
            db_path.write_bytes(
                _proto(1, _proto(2, "fenris") + _proto(3, _proto(1, win_path)) + _proto(4, _proto(1, _proto(1, 1))))
            )
            if job:
                job.update(stage="Downloading", progress=1.0, force=True)

        self.ctx.jobs.start()
        self.addCleanup(lambda: self.ctx.jobs._runner and self.ctx.jobs._runner.cancel())

        def find_job(jid: int):
            return next((j for j in self.ctx.jobs.jobs if j.id == jid), None)

        with patch.object(bn.BattleNetAgent, "start", new=AsyncMock()), patch.object(
            bn.BattleNetAgent, "stop", new=AsyncMock()
        ), patch.object(bn.BattleNetAgent, "install_product", new=fake_agent_install):
            job_info = self.library.rpc_install("xodus:DIABLO4")
            self.assertIsInstance(job_info, dict)
            self.assertEqual(job_info["kind"], "install")
            for _ in range(100):
                await asyncio.sleep(0.02)
                active = find_job(job_info["id"])
                if active and active.state in ("done", "failed"):
                    break
            self.assertEqual(find_job(job_info["id"]).state, "done")

        self.ctx.launcher.launch.assert_not_called()
        self.assertTrue(installed_dir.is_dir())
        linked = view("xodus:DIABLO4")
        self.assertTrue(linked["installed"])
        self.assertEqual(linked["partnerGameId"], "battlenet:fenris")
        bnet_game = view("battlenet:fenris")
        self.assertFalse(bnet_game["managedInstall"])

        # Mudos owns uninstall too.
        with patch.object(bn.BattleNetAgent, "start", new=AsyncMock()), patch.object(
            bn.BattleNetAgent, "stop", new=AsyncMock()
        ), patch.object(bn.BattleNetAgent, "uninstall_product", new=AsyncMock()):
            u_job = self.library.rpc_uninstall("battlenet:fenris")
            for _ in range(100):
                await asyncio.sleep(0.02)
                active = find_job(u_job["id"])
                if active and active.state in ("done", "failed"):
                    break
            self.assertEqual(find_job(u_job["id"]).state, "done")
        self.assertFalse(installed_dir.exists())


if __name__ == "__main__":
    unittest.main()
