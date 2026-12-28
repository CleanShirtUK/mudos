"""Tests for the Mudos-owned Battle.net provider and headless Agent.exe API."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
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


# OBS-08: what account.battle.net's games endpoints answer (games-and-subs, classic-games).
OWNED_GAMES_AND_SUBS = {
    "gameAccounts": [
        {"titleId": 5730135, "localizedGameName": "World of Warcraft", "gameAccountStatus": "Good"},
        {"titleId": 17459, "localizedGameName": "Diablo® III", "gameAccountStatus": "Good"},
        {"titleId": 5272175, "localizedGameName": "Overwatch", "gameAccountStatus": "Good"},
        {"titleId": 1, "localizedGameName": "Diablo IV", "gameAccountStatus": "Cancelled"},
        {"titleId": 21298},                                   # listed by id only
        {"localizedGameName": "Some Future Game", "gameAccountStatus": "Good"},
    ],
    "subscriptions": [],
}
OWNED_CLASSIC = {"classicGames": [{"localizedGameName": "Warcraft III: Reforged"},
                                  {"localizedGameName": "Diablo II: Resurrected"}]}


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

    def test_login_signs_are_only_those_since_the_sign_in_began(self):
        import os as _os
        import time as _time
        self._make_runtime_ready(with_token=False)
        user = self.bnet.wine_root / "drive_c/users/steamuser/AppData"
        cfg = user / "Roaming/Battle.net/Battle.net.config"
        log_file = user / "Local/Battle.net/Logs/battle.net-1.log"
        log_file.parent.mkdir(parents=True)
        log_file.write_text("I [BNLogin] {Main} Logged into Battle.net successfully. |x\n")
        since = _time.time() - 5
        for old in (cfg, log_file):
            _os.utime(old, (since - 60, since - 60))
        self.assertEqual(self.bnet.client_login_signs(since), (False, False))   # from before this sign-in
        cfg.write_text('{"Client": {"SavedAccountNames": ""}}')
        self.assertEqual(self.bnet.client_login_signs(since), (False, False))   # written, but no login yet
        cfg.write_text('{"Client": {"SavedAccountNames": "player@example.com"}}')
        self.assertEqual(self.bnet.client_login_signs(since), (True, False))
        log_file.touch()
        self.assertEqual(self.bnet.client_login_signs(since), (True, True))

    def _save_callback_cert(self, values=("LocalBattlenetCertificate", "LocalBattlenetPrivateKey")):
        reg = self.bnet.wine_root / "system.reg"
        reg.parent.mkdir(parents=True, exist_ok=True)
        reg.write_text("WINE REGISTRY Version 2\n\n"
                       "[Software\\\\Wow6432Node\\\\Blizzard Entertainment\\\\Battle.net] 1797954924\n#time=1\n"
                       + "".join(f'"{name}"=hex:30,82,\\\n  01,02\n' for name in values))

    async def _watch_sign_in(self, *, name_at=None, logged_in_at=None, token_at=None, token_on_quit=False,
                             closed_at=None, cert_at=0):
        """Run a sign-in on a made-up clock: when it was closed (None: by
        itself), and the notices shown."""
        self._make_runtime_ready(with_token=False)
        reg = self.bnet.wine_root / "user.reg"
        game_id = "system:battlenet-client"
        launcher = self.ctx.launcher
        launcher.current = {"gameId": game_id}
        clock = {"now": 1000.0}
        quits = []

        def past(at):
            return at is not None and clock["now"] - 1000 >= at

        def save():
            reg.write_text('[Software\\\\Blizzard Entertainment\\\\Battle.net\\\\UnifiedAuth] 1\n"token"=hex:01\n')

        async def sleep(seconds):
            clock["now"] += seconds
            if past(token_at):
                save()
            if past(cert_at):
                self._save_callback_cert()
            if past(closed_at):
                launcher.current = None
            self.assertLess(clock["now"], 3000, "the sign-in was never closed")

        async def quit_():
            quits.append(clock["now"] - 1000)
            if token_on_quit:
                save()
            launcher.current = None
        launcher.quit = AsyncMock(side_effect=quit_)
        with patch.object(self.bnet, "account", AsyncMock(return_value={"name": "x"})), \
                patch.object(self.bnet, "client_close", AsyncMock()) as close, \
                patch.object(self.bnet, "client_login_signs",
                             side_effect=lambda _since: (past(name_at), past(logged_in_at))), \
                patch("mudosd.library.asyncio.sleep", sleep), \
                patch("mudosd.library.time", SimpleNamespace(time=lambda: 0.0, monotonic=lambda: clock["now"])):
            await self.library._watch_client(self.bnet, game_id)
        self.assertEqual(close.await_count, len(quits))
        notices = [c.args[1] for c in self.ctx.rpc.notify.call_args_list if c.args and c.args[0] == "notice"]
        return (quits[0] if quits else None), notices

    async def test_sign_in_waits_for_its_saved_token(self):
        """B39: it closed 3 s after the account name, before the token was saved."""
        closed, notices = await self._watch_sign_in(name_at=20, logged_in_at=24, token_at=52)
        self.assertGreaterEqual(closed, 52)
        self.assertLess(closed, 62)
        self.assertEqual(notices, [])

    async def test_logged_in_is_not_proof_that_it_was_saved(self):
        from mudosd import library
        closed, notices = await self._watch_sign_in(name_at=20, logged_in_at=24)
        self.assertGreaterEqual(closed, 24 + library.LOGIN_SAVE_WAIT)
        self.assertLess(closed, 24 + library.LOGIN_SAVE_WAIT + 10)
        self.assertEqual([n["text"] for n in notices], ["Its sign-in wasn't saved. Try again in System › Accounts."])

    async def test_a_token_saved_as_it_closes_counts(self):
        closed, notices = await self._watch_sign_in(name_at=20, logged_in_at=24, token_on_quit=True)
        self.assertIsNotNone(closed)
        self.assertEqual(notices, [])

    async def test_a_saved_name_alone_leaves_time_to_finish_signing_in(self):
        """A seeded client writes its name with the login page still open."""
        closed, notices = await self._watch_sign_in(name_at=3, logged_in_at=200, token_at=225)
        self.assertGreaterEqual(closed, 225)
        self.assertEqual(notices, [])
        self.ctx.rpc.notify.reset_mock()
        from mudosd import library
        closed, notices = await self._watch_sign_in(name_at=3)
        self.assertGreaterEqual(closed, library.LOGIN_NAME_WAIT)
        self.assertEqual(len(notices), 1)

    def test_callback_certificate_is_read_from_the_registry(self):
        self.assertFalse(self.bnet.callback_cert_saved())
        self._save_callback_cert(("LocalBattlenetCertificate",))
        self.assertFalse(self.bnet.callback_cert_saved(), "no key: not usable")
        self._save_callback_cert()
        self.assertTrue(self.bnet.callback_cert_saved())

    async def test_seeded_sign_in_does_not_cut_setup_short(self):
        """B40: the stick's token closed Battle.net in the middle of its Setup,
        before its callback certificate was made."""
        from mudosd import library
        closed, notices = await self._watch_sign_in(token_at=3, cert_at=60)
        self.assertGreaterEqual(closed, 60)
        self.assertLess(closed, 70)
        self.assertEqual(notices, [])
        (self.bnet.wine_root / "system.reg").unlink()
        closed, _ = await self._watch_sign_in(token_at=3, cert_at=None)
        self.assertGreaterEqual(closed, library.CALLBACK_CERT_WAIT)     # never made: not for ever

    async def _sign_in_starts(self, *, cert_at=None, closed_at=None):
        """client_sign_in on a made-up clock: the quiet windows of each start."""
        clock = {"now": 1000.0}
        launcher = self.ctx.launcher
        launcher.current = None
        starts, quits, tasks = [], [], []

        async def launch(pseudo, spec):
            starts.append(tuple(spec.quiet_windows))
            launcher.current = {"gameId": pseudo["id"]}
            return {"state": "running"}

        async def quit_():
            quits.append(clock["now"] - 1000)
            launcher.current = None

        async def sleep(seconds):
            clock["now"] += seconds
            if cert_at is not None and clock["now"] - 1000 >= cert_at:
                self._save_callback_cert()
            if closed_at is not None and clock["now"] - 1000 >= closed_at:
                launcher.current = None
            self.assertLess(clock["now"], 3000)
        launcher.launch = AsyncMock(side_effect=launch)
        launcher.quit = AsyncMock(side_effect=quit_)
        with patch.object(self.bnet, "available", AsyncMock(return_value=(True, ""))), \
                patch.object(self.library, "_watch_client", new=Mock(return_value=None)) as watch, \
                patch("mudosd.library.asyncio.sleep", sleep), \
                patch("mudosd.library.asyncio.create_task", side_effect=lambda c: tasks.append(c)), \
                patch("mudosd.library.time", SimpleNamespace(time=lambda: 0.0, monotonic=lambda: clock["now"])):
            await self.library.rpc_client_sign_in("battlenet")
            for task in tasks:          # grows as the second start is made
                if task is not None:
                    await task
        return starts, quits, watch.call_count

    async def test_missing_certificate_is_made_out_of_sight_first(self):
        """B40: the client looks for it only as it starts, so it needs a second start."""
        self._make_runtime_ready(with_token=False)
        starts, quits, watched = await self._sign_in_starts(cert_at=30)
        self.assertEqual(starts, [bn.BATTLENET_QUIET_WINDOWS, ()])
        self.assertEqual(len(quits), 1)
        self.assertGreaterEqual(quits[0], 30)
        self.assertEqual(watched, 1, "only the real sign-in is watched for a login")

    async def test_certificate_never_made_still_opens_the_sign_in_once(self):
        self._make_runtime_ready(with_token=False)
        starts, quits, _ = await self._sign_in_starts()
        self.assertEqual(starts, [bn.BATTLENET_QUIET_WINDOWS, ()])
        self.assertEqual(len(quits), 1)
        # Trying again does not wait for it again.
        self.assertEqual((await self._sign_in_starts())[:2], ([()], []))

    async def test_player_closing_the_preparation_ends_it(self):
        self._make_runtime_ready(with_token=False)
        starts, quits, _ = await self._sign_in_starts(closed_at=10)
        self.assertEqual((len(starts), quits), (1, []))

    async def test_no_extra_start_when_it_is_not_needed(self):
        self._make_runtime_ready(with_token=False)
        self._save_callback_cert()
        self.assertEqual((await self._sign_in_starts())[0], [()])
        (self.bnet.wine_root / "system.reg").unlink()
        self._make_runtime_ready()                  # has a token: signs in without the browser
        self.assertEqual((await self._sign_in_starts())[0], [()])

    async def test_closed_by_the_player_while_it_waits(self):
        closed, notices = await self._watch_sign_in(name_at=20, logged_in_at=24, closed_at=30)
        self.assertIsNone(closed)
        self.assertEqual(len(notices), 1)

    async def test_runtime_is_marked_needed_and_a_seeded_sign_in_shown(self):
        """B32: Install asks for the runtime first, saying the stick's sign-in is used."""
        from mudosd import seed_accounts
        with patch.object(self.bnet, "account", AsyncMock(return_value={"name": "x"})):
            client = await self.bnet.client()
            self.assertTrue(client["neededToInstall"])
            self.assertFalse(client["seeded"])
            stash = seed_accounts.runtime_stash(self.ctx.paths.config)
            stash.mkdir(parents=True, exist_ok=True)
            (stash / f"{seed_accounts.BATTLENET_RUNTIME}.json").write_text("{}")
            client = await self.bnet.client()
            self.assertTrue(client["seeded"])
            self.assertFalse(client["signedIn"])
            with self.assertRaisesRegex(bn.ProviderError, "USB stick"):
                await self.bnet.install({"id": "battlenet:wlby", "title": "Crash Bandicoot 4", "key": "wlby"},
                                        Mock())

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

    # ---- OBS-08: owned library discovery ----------------------------------
    def _capture(self, **extra):
        body = {"overview": {"battleTag": "CleanShirt#2468"},
                "connections": [{"platform": "XBOX", "connected": False}]}
        body.update(extra)
        return "https://account.battle.net/connections\n" + json.dumps(body)

    def test_capture_script_reads_owned_games_same_origin(self):
        self.assertIn("/api/games-and-subs", bn.CAPTURE_SCRIPT)
        self.assertIn("/api/classic-games", bn.CAPTURE_SCRIPT)
        self.assertNotIn("document.cookie", bn.CAPTURE_SCRIPT)

    def test_parse_owned_products(self):
        payload = {"games": OWNED_GAMES_AND_SUBS, "classicGames": OWNED_CLASSIC}
        self.assertEqual(bn.parse_owned_products(payload), ["d3", "osi", "pro", "s2", "w3", "wow"])
        # Product codes and agent uids are understood too.
        self.assertEqual(bn.parse_owned_products({"games": [{"uid": "prometheus"}, {"productCode": "FEN"}]}),
                         ["fenris", "pro"])
        # One endpoint answering is enough; an empty answer is "owns nothing".
        self.assertEqual(bn.parse_owned_products({"games": None, "classicGames": OWNED_CLASSIC}), ["osi", "w3"])
        self.assertEqual(bn.parse_owned_products({"games": {"gameAccounts": []}}), [])
        # Neither answered (endpoint moved, page not signed in): unknown, not empty.
        self.assertIsNone(bn.parse_owned_products({}))
        self.assertIsNone(bn.parse_owned_products({"games": None, "classicGames": None}))
        self.assertIsNone(bn.parse_battlenet_capture("https://account.battle.net/connections\nCleanShirt#2468")["ownedProducts"])

    async def test_owned_games_listed_uninstalled_and_kept_when_capture_misses(self):
        await self.bnet.sign_in_complete(self._capture(games=OWNED_GAMES_AND_SUBS, classicGames=OWNED_CLASSIC))
        self.assertEqual(self.bnet.owned_products(), ["d3", "osi", "pro", "s2", "w3", "wow"])
        installed = [{"key": "wow", "title": "World of Warcraft", "platform": "windows", "installed": True,
                      "install_path": "/x", "extra": {"managedInstall": True}}]
        with patch.object(managed.ManagedLauncher, "catalogue", new=AsyncMock(return_value=installed)):
            entries = await self.bnet.catalogue()
        by_key = {e["key"]: e for e in entries}
        self.assertTrue(by_key["wow"]["installed"])                 # installed: not duplicated
        self.assertNotIn("managedInstall", by_key["wow"]["extra"])
        self.assertEqual(sorted(by_key), ["d3", "osi", "pro", "s2", "w3", "wow"])
        d3 = by_key["d3"]
        self.assertFalse(d3["installed"])
        self.assertEqual((d3["title"], d3["extra"]["battleProduct"], d3["extra"]["owned"]),
                         ("Diablo III", "d3", True))
        # It installs through the existing silent Agent UID install.
        self.assertEqual(agent_mod.resolve_battle_product(d3)[2], "diablo3")
        self.assertEqual(agent_mod.resolve_battle_product(by_key["pro"])[2], "prometheus")

        # A later capture that could not read the games keeps the known list...
        await self.bnet.complete_xbox_link(self._capture())
        self.assertEqual(self.bnet.owned_products(), ["d3", "osi", "pro", "s2", "w3", "wow"])
        await self.bnet.sign_in_complete(self._capture())
        self.assertEqual(self.bnet.owned_products(), ["d3", "osi", "pro", "s2", "w3", "wow"])
        # ...and one that read them replaces it.
        await self.bnet.complete_xbox_link(self._capture(games={"gameAccounts": [{"localizedGameName": "Hearthstone"}]}))
        self.assertEqual(self.bnet.owned_products(), ["hsb"])

        # Signed out: nothing owned is offered.
        await self.bnet.sign_out()
        with patch.object(managed.ManagedLauncher, "catalogue", new=AsyncMock(return_value=[])):
            self.assertEqual(await self.bnet.catalogue(), [])

    async def test_owned_call_of_duty_is_marked_unsupported(self):
        await self.bnet.sign_in_complete(self._capture(games={"gameAccounts": [
            {"localizedGameName": "Call of Duty®: Black Ops 6"}]}))
        with patch.object(managed.ManagedLauncher, "catalogue", new=AsyncMock(return_value=[])):
            (cod,) = await self.bnet.catalogue()
        self.assertEqual(cod["key"], "codhq")
        self.assertIn("RICOCHET", cod["extra"]["unsupported"])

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
        self.assertTrue(state["supportsNativeInstall"])
        self.assertFalse(state["supportsGuidedInstall"])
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

    def test_parse_install_and_launch_logs(self):
        install_log = (
            "I [InstallFlow] Starting InstallFlow. uid=wlby region=\n"
            "D [InstallInfo] Operation status changed: opType=Install oldStatus=Off newStatus=Pending agentUid=wlby\n"
            "D [InstallInfo] Operation status changed: opType=Install oldStatus=Pending newStatus=On agentUid=wlby\n"
            "D [XboxIPCManager] InstallState (wlby/9NMW7RJ8FP94): dlProgress=progBytes=12315112722 playableBytes=12315112722 totalBytes=24630225444 bps=14974107"
        )
        parsed = bn.parse_install_log(install_log, "wlby")
        self.assertTrue(parsed["flow_started"])
        self.assertTrue(parsed["started"])
        self.assertFalse(parsed["completed"])
        self.assertEqual(parsed["downloaded"], 12315112722)
        self.assertEqual(parsed["total"], 24630225444)
        self.assertEqual(parsed["rate"], 14974107.0)
        self.assertAlmostEqual(parsed["progress"], 0.5, places=3)
        self.assertEqual(parsed["stage"], "Downloading…")

        done_log = install_log + "\nI [XboxIPCManager] InstallState (wlby/9NMW7RJ8FP94): installOpState=Complete state=Installed\n"
        done = bn.parse_install_log(done_log, "wlby")
        self.assertTrue(done["completed"])
        self.assertEqual(done["progress"], 1.0)
        self.assertEqual(done["stage"], "Installed")

        launch_ready = (
            "I [Frontend] Attempting to show main window. isMinimizedOnStartup=false isExpectingLogin=false\n"
            "D [GameController] Active product set to: WLBY_retail\n"
        )
        lstate = bn.parse_launch_log(launch_ready, "wlby")
        self.assertTrue(lstate["ready"])
        self.assertFalse(lstate["login_required"])
        self.assertFalse(lstate["running"])

        launch_running = launch_ready + (
            "I [GameLaunchController] LaunchBinary: uid=wlby selectedRegion=EU binaryType=game\n"
            "D [InstallManager] Game is running: wlby\n"
        )
        rstate = bn.parse_launch_log(launch_running, "wlby")
        self.assertTrue(rstate["launching"])
        self.assertTrue(rstate["running"])
        self.assertFalse(rstate["exited"])

        launch_exited = launch_running + "D [InstallManager] Game is no longer running: wlby\n"
        estate = bn.parse_launch_log(launch_exited, "wlby")
        self.assertTrue(estate["running"])
        self.assertTrue(estate["exited"])

    async def test_silent_game_pass_install_and_mudos_owned_uninstall(self):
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
        self.assertTrue(before["partnerNativeInstall"])
        self.assertFalse(before["partnerGuidedInstall"])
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

        # Fake Xvfb + Battle.net processes that write realistic install progress to the session log.
        log_dir = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Local/Battle.net/Logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        installed_dir = self.ctx.paths.install_root("battlenet") / "Crash Bandicoot 4"
        dosdevices = self.bnet.wine_root / "dosdevices"
        dosdevices.mkdir(parents=True, exist_ok=True)
        z_link = dosdevices / "z:"
        if not z_link.exists():
            z_link.symlink_to("/")
        spawned_argvs: list[tuple[str, ...]] = []
        ipc_calls: list[str] = []
        session_log = log_dir / "battle.net-20261220T120000.000000.log"

        class FakeProc:
            def __init__(self) -> None:
                self.returncode: int | None = None
                self._done = asyncio.Event()

            def terminate(self) -> None:
                self.returncode = 0
                self._done.set()

            def kill(self) -> None:
                self.returncode = -9
                self._done.set()

            async def wait(self) -> int:
                await self._done.wait()
                return self.returncode or 0

        bnet_fake = FakeProc()

        async def fake_spawn(*argv, **_kw):
            spawned_argvs.append(tuple(str(a) for a in argv))
            if Path(str(argv[0])).name == "Xvfb":
                return FakeProc()
            # Simulate Battle.net starting its InstallFlow on Xvfb.
            session_log.write_text(
                "I [InstallFlow] Starting InstallFlow. uid=wlby region=\n"
                "D [InstallInfo] Operation status changed: opType=Install oldStatus=Off newStatus=Pending agentUid=wlby\n"
            )
            return bnet_fake

        async def fake_click(_display: str) -> bool:
            # Clicking Start Install triggers download progress, writes game files + product.db, and finishes.
            installed_dir.mkdir(parents=True, exist_ok=True)
            (installed_dir / "CrashBandicoot4.exe").touch()
            db_path = self.bnet.wine_root / "drive_c/ProgramData/Battle.net/Agent/product.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            win_path = agent_mod.to_windows_path(installed_dir, self.bnet.wine_root)
            db_path.write_bytes(
                _proto(1, _proto(2, "wlby") + _proto(3, _proto(1, win_path)) + _proto(4, _proto(1, _proto(1, 1))))
            )
            with session_log.open("a", encoding="utf-8") as fh:
                fh.write(
                    "D [InstallInfo] Operation status changed: opType=Install oldStatus=Pending newStatus=On agentUid=wlby\n"
                    "D [XboxIPCManager] InstallState (wlby/9NMW7RJ8FP94): dlProgress=progBytes=500 playableBytes=500 totalBytes=1000 bps=250\n"
                    "I [XboxIPCManager] InstallState (wlby/9NMW7RJ8FP94): installOpState=Complete state=Installed\n"
                )
            return True

        async def fake_ipc(arg: str, **_kw) -> bool:
            ipc_calls.append(arg)
            if arg == "--exec=shutdown":
                bnet_fake.terminate()
            return True

        self.ctx.jobs.start()
        self.addCleanup(lambda: self.ctx.jobs._runner and self.ctx.jobs._runner.cancel())

        def find_job(jid: int):
            return next((j for j in self.ctx.jobs.jobs if j.id == jid), None)

        orig_install = self.bnet.install

        async def fast_install(game, job, install_root=None):
            await orig_install(
                game, job, install_root=install_root,
                poll_interval=0.01, dialog_settle=0.0, click_retry=0.01, xvfb_ready_wait=0.0,
            )

        with patch.object(bn.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), patch.object(
            bn, "_pick_xvfb_display", return_value=":98"
        ), patch.object(bn.asyncio, "create_subprocess_exec", side_effect=fake_spawn), patch.object(
            self.bnet, "_click_install_dialog", side_effect=fake_click
        ), patch.object(self.bnet, "_send_ipc", side_effect=fake_ipc), patch.object(
            self.bnet, "_kill_wineserver", new=AsyncMock()
        ), patch.object(self.bnet, "install", side_effect=fast_install):
            job_info = self.library.rpc_install("xodus:9NMW7RJ8FP94")
            for _ in range(150):
                await asyncio.sleep(0.02)
                active = find_job(job_info["id"])
                if active and active.state in ("done", "failed"):
                    break

        finished = find_job(job_info["id"])
        self.assertEqual(finished.state, "done", finished.error)
        self.assertEqual(finished.progress, 1.0)
        self.assertIn("--exec=shutdown", ipc_calls)
        # Battle.net.config DefaultInstallPath was pointed at Mudos's install root.
        cfg = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config"
        cfg_data = json.loads(cfg.read_text())
        expected_base = agent_mod.to_windows_path(self.ctx.paths.install_root("battlenet"), self.bnet.wine_root).replace("\\", "/")
        self.assertEqual(cfg_data["Client"]["Install"]["DefaultInstallPath"], expected_base)
        self.assertEqual(cfg_data["Client"]["CreateSharedDesktopShortcut"], "false")
        # Battle.net was launched silently with --install --game=wlby --webinstall (never on Launcher).
        self.ctx.launcher.launch.assert_not_called()
        bnet_argv = next(a for a in spawned_argvs if "--install" in a)
        self.assertIn("--game=wlby", bnet_argv)
        self.assertIn("--webinstall", bnet_argv)

        # Deduplication & Mudos-owned install view.
        self.assertTrue(installed_dir.is_dir())
        linked = view("xodus:9NMW7RJ8FP94")
        self.assertTrue(linked["installed"])
        self.assertEqual(linked["partnerGameId"], "battlenet:wlby")
        bnet_game = view("battlenet:wlby")
        self.assertFalse(bnet_game["managedInstall"])

        # Mudos owns uninstall directly without calling Agent.exe.
        u_job = self.library.rpc_uninstall("battlenet:wlby")
        for _ in range(100):
            await asyncio.sleep(0.02)
            active = find_job(u_job["id"])
            if active and active.state in ("done", "failed"):
                break
        self.assertEqual(find_job(u_job["id"]).state, "done")
        self.assertFalse(installed_dir.exists())

    async def _install_with_log(self, *offline: str, starts: bool = False, flow: bool = True,
                                exits: bool = False, answers: bool = True) -> list[int]:
        """install() against a client that logs these isOffline values, then
        opens its install dialog (if `flow`) or closes (if `exits`); a click
        starts the download only if `starts`. `answers`: Battle.net does."""
        log_dir = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Local/Battle.net/Logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        for old in log_dir.glob("*.log"):
            old.unlink()
        # An earlier session's word on it is not this one's.
        (log_dir / "battle.net-20261220T110000.000000.log").write_text(
            "I [LoginController] {Main} Offline mode changed (isOffline=true)\n")
        session_log = log_dir / "battle.net-20261220T120000.000000.log"
        clicks: list[int] = []

        async def fake_spawn(*argv, **_kw):
            done = asyncio.Event()
            proc = SimpleNamespace(returncode=None)

            def stop() -> None:
                proc.returncode = 0
                done.set()
            proc.terminate = proc.kill = stop
            proc.wait = done.wait
            if Path(str(argv[0])).name != "Xvfb":
                session_log.write_text("".join(
                    f"I [LoginController] {{Main}} Offline mode changed (isOffline={v})\n" for v in offline)
                    + ("I [InstallFlow] {Main} Starting InstallFlow. uid=wlby region=\n" if flow else ""))
                self._stop_client = stop
                if exits:
                    proc.returncode = 3
            return proc

        async def click(_display: str) -> bool:
            clicks.append(1)
            if starts:
                with session_log.open("a", encoding="utf-8") as fh:
                    fh.write("D [InstallInfo] opType=Install oldStatus=Pending newStatus=On agentUid=wlby\n"
                             "I [XboxIPCManager] InstallState (wlby/9NMW7RJ8FP94): installOpState=Complete state=Installed\n")
            return True

        async def ipc(*_a, **_kw) -> bool:
            self._stop_client()
            return True

        real = time.monotonic
        fast = SimpleNamespace(**{**vars(time), "monotonic": lambda: real() * 100})   # its 6 s wait, in 60 ms
        with patch.object(bn.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), \
                patch.object(bn, "_pick_xvfb_display", return_value=":98"), patch.object(bn, "time", fast), \
                patch.object(bn, "_battlenet_answers", return_value=answers), \
                patch.object(bn.asyncio, "create_subprocess_exec", side_effect=fake_spawn), \
                patch.object(self.bnet, "account", new=AsyncMock(return_value={"name": "me"})), \
                patch.object(self.bnet, "_click_install_dialog", side_effect=click), \
                patch.object(self.bnet, "_send_ipc", side_effect=ipc), \
                patch.object(self.bnet, "_kill_wineserver", new=AsyncMock()):
            await self.bnet.install({"key": "wlby", "title": "Crash 4", "extra": {}}, Mock(),
                                    poll_interval=0.01, dialog_settle=0.0, click_retry=0.0, xvfb_ready_wait=0.0)
        return clicks

    async def test_an_install_that_never_starts_names_the_network_when_offline(self):
        self._make_runtime_ready(with_token=True)
        unreachable = "Can't reach Battle.net. Check the internet connection, then try again."
        other = "Battle.net did not start downloading after confirming installation."
        for offline, want in ((("true",), unreachable), (("false",), other), ((), other),
                              (("true", "false"), other), (("false", "true"), unreachable)):
            with self.subTest(offline), self.assertRaises(ProviderError) as err:
                await self._install_with_log(*offline)
            self.assertEqual(str(err.exception), want)

    async def test_no_install_flow_or_a_closed_client_names_the_network_when_out_of_reach(self):
        self._make_runtime_ready(with_token=True)
        for how, reachable in (({"flow": False}, "Xbox account is linked"), ({"exits": True}, "exit code 3")):
            for offline, answers, want in (((), False, bn.UNREACHABLE), ((), True, reachable),
                                           (("true",), True, bn.UNREACHABLE), (("false",), True, reachable),
                                           (("true", "false"), True, reachable),
                                           (("true", "false"), False, bn.UNREACHABLE)):
                with self.subTest(how=how, offline=offline, answers=answers), \
                        self.assertRaises(ProviderError) as err:
                    await self._install_with_log(*offline, answers=answers, **how)
                self.assertIn(want, str(err.exception))

    def test_battlenet_answers(self):
        def http(code: int) -> urllib.error.HTTPError:
            return urllib.error.HTTPError("https://x", code, "", None, None)
        for raised, want in ((http(403), True), (http(503), False), (http(429), False),
                             (urllib.error.URLError("no name"), False), (TimeoutError(), False)):
            with self.subTest(raised), patch.object(bn.urllib.request, "urlopen", side_effect=raised):
                self.assertIs(bn._battlenet_answers(), want)

    async def test_offline_at_first_does_not_fail_an_install(self):
        self._make_runtime_ready(with_token=True)
        self.assertEqual(await self._install_with_log("true", starts=True), [1])

    async def test_direct_launch_ipc_and_auto_shutdown(self):
        self._make_runtime_ready(with_token=True)
        log_dir = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Local/Battle.net/Logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with patch.object(bn, "umu_env", new=AsyncMock(return_value={"WINEPREFIX": str(self.bnet.prefix)})):
            spec = await self.bnet.launch({"key": "wlby", "title": "Crash Bandicoot 4"})

        self.assertEqual(spec.quiet_windows, bn.BATTLENET_QUIET_WINDOWS)
        self.assertEqual(spec.env.get("PROTON_USE_XALIA"), "0")
        self.assertIsNotNone(spec.background_task)
        cfg = self.bnet.wine_root / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config"
        cfg_data = json.loads(cfg.read_text())
        self.assertEqual(cfg_data["Client"]["GameLaunchWindowBehavior"], "1")
        self.assertEqual(cfg_data["Client"]["RestoreWindowOnGameEnd"], "false")

        # Simulate Battle.net starting, receiving IPC launch, running Crash 4, then exiting.
        running = {"alive": True}
        stages: list[tuple[str, str]] = []
        revealed: list[tuple[str, ...]] = []
        ipc_sent: list[str] = []
        session_log = log_dir / "battle.net-20261220T130000.000000.log"
        session_log.write_text(
            "I [Frontend] Attempting to show main window. isMinimizedOnStartup=false isExpectingLogin=false\n"
        )

        class FakeHandle:
            def __init__(self) -> None:
                self.session_env = {"DISPLAY": ":0"}

            def is_running(self) -> bool:
                return running["alive"]

            def set_stage(self, stage: str, detail: str = "") -> None:
                stages.append((stage, detail))

            def reveal_launcher(self, patterns=()) -> None:
                revealed.append(tuple(patterns))

            async def stop(self) -> None:
                running["alive"] = False

        async def fake_ipc(arg: str, **_kw) -> bool:
            ipc_sent.append(arg)
            if arg == "--exec=launch WLBY":
                with session_log.open("a", encoding="utf-8") as fh:
                    fh.write(
                        "I [GameLaunchController] LaunchBinary: uid=wlby selectedRegion=EU binaryType=game\n"
                        "D [InstallManager] Game is running: wlby\n"
                        "D [InstallManager] Game is no longer running: wlby\n"
                    )
            elif arg == "--exec=shutdown":
                running["alive"] = False
            return True

        with patch.object(self.bnet, "_send_ipc", side_effect=fake_ipc):
            await self.bnet._drive_game_launch(
                FakeHandle(), "wlby", "WLBY", "Crash Bandicoot 4", set(),
                poll_interval=0.01, ipc_retry_interval=0.01, ready_settle=0.0, exit_grace=0.01,
            )

        self.assertEqual(ipc_sent, ["--exec=launch WLBY", "--exec=shutdown"])
        self.assertEqual(revealed, [])
        self.assertTrue(any("Crash Bandicoot 4" in s for s, _ in stages))

        # Expired session reveals Battle.net instead of hiding the login screen.
        login_log = log_dir / "battle.net-20261220T140000.000000.log"
        login_log.write_text(
            "I [Frontend] Attempting to show main window. isMinimizedOnStartup=false isExpectingLogin=true\n"
        )
        running["alive"] = True

        class LoginHandle(FakeHandle):
            def reveal_launcher(self, patterns=()) -> None:
                super().reveal_launcher(patterns)
                running["alive"] = False

        await self.bnet._drive_game_launch(
            LoginHandle(), "wlby", "WLBY", "Crash Bandicoot 4", {session_log.name},
            poll_interval=0.01, ipc_retry_interval=0.01, ready_settle=0.0, exit_grace=0.01,
        )
        self.assertEqual(revealed, [bn.BATTLENET_QUIET_WINDOWS])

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

    def test_overwatch_store_id_resolves_to_pro(self):
        from mudosd.providers.battlenet_agent import resolve_battle_product

        self.assertEqual(
            resolve_battle_product({"key": "C1C4DZJPBC2V", "title": "Overwatch®"}),
            ("pro", "Pro", "prometheus", "Overwatch"),
        )


if __name__ == "__main__":
    unittest.main()
