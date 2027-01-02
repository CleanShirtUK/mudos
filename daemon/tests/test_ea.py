"""Unit tests for the Mudos-owned EA provider (maxima-cli v0.14.4) and bootstrap shim."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.launcher import Launcher, _failure_reason
from mudosd.library import PARTNER_STATES, Library
from mudosd.paths import Paths
from mudosd.providers import ea
from mudosd.providers.base import ProviderError
from mudosd.providers.ea import (
    EaProvider,
    _exchange_ea_cookies_for_redirect,
    parse_drop_game_offers,
    parse_ea_active_pc_subscription,
    parse_ea_auth_toml,
    parse_ea_link_capture,
    parse_ea_personas_xbox,
    parse_grant_entitlement_result,
    parse_maxima_games_json,
    parse_maxima_install_line,
    parse_sal_game_offers,
)
from mudosd.rpc import RpcServer
from mudosd.runners import RunnerManager


class _FakeProc:
    def __init__(
        self,
        stdout_lines: list[bytes] | None = None,
        stderr_lines: list[bytes] | None = None,
        returncode: int = 0,
    ) -> None:
        self._stdout_data = b"".join(stdout_lines or [])
        self._stderr_data = b"".join(stderr_lines or [])
        self.returncode = returncode
        self.stdout = asyncio.StreamReader()
        for line in stdout_lines or []:
            self.stdout.feed_data(line)
        self.stdout.feed_eof()
        self.stderr = asyncio.StreamReader()
        for line in stderr_lines or []:
            self.stderr.feed_data(line)
        self.stderr.feed_eof()
        self.terminated = False
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout_data, self._stderr_data

    async def wait(self) -> int:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        if self.returncode is None:
            self.returncode = -15

    def kill(self) -> None:
        self.killed = True
        if self.returncode is None:
            self.returncode = -9


def _write_auth_toml(provider: EaProvider, *, user_id: str = "1001", access: str = "tok-abc", refresh: str = "ref-xyz", expires_at: int | None = None) -> Path:
    exp = int(time.time()) + 3600 if expires_at is None else expires_at
    path = provider._maxima_auth_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'selected = "{user_id}"\n\n'
        f'[accounts."{user_id}"]\n'
        f'user_id = "{user_id}"\n'
        f'access_token = "{access}"\n'
        f'refresh_token = "{refresh}"\n'
        f'expires_at = {exp}\n',
        encoding="utf-8",
    )
    return path


class EaProviderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        # The real maxima-cli login port may be in use on the test machine.
        port = patch("mudosd.providers.ea._login_port_free", return_value=True)
        port.start()
        self.addCleanup(port.stop)
        # And EA itself is not asked from tests.
        for look in ("_ea_answers", "_ea_connects"):
            pt = patch(f"mudosd.providers.ea.{look}", return_value=True)
            pt.start()
            self.addCleanup(pt.stop)

    def _make_env(self, td: str) -> tuple[Path, Context, EaProvider]:
        root = Path(td)
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.jobs = JobQueue(ctx)
        ctx.runners = RunnerManager(ctx)
        provider = EaProvider(ctx)
        ctx.library = Library(ctx, [provider])
        ctx.library.quiet = True
        return root, ctx, provider

    def _install_fake_maxima(self, provider: EaProvider, body: str = "#!/bin/sh\nexit 0\n") -> Path:
        bin_dir = provider.ctx.paths.home.parent / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        fake = bin_dir / "maxima-cli"
        fake.write_text(body, encoding="utf-8")
        fake.chmod(0o755)
        boot = bin_dir / "maxima-bootstrap"
        boot.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        boot.chmod(0o755)
        provider._maxima = lambda: str(fake)
        return fake

    def test_pure_parsers(self) -> None:
        # auth.toml parser
        parsed_auth = parse_ea_auth_toml(
            'selected = "42"\n[accounts."42"]\nuser_id = "42"\naccess_token = "a"\nrefresh_token = "r"\nexpires_at = 123456\n'
        )
        self.assertEqual(parsed_auth["user_id"], "42")
        self.assertEqual(parsed_auth["access_token"], "a")
        self.assertEqual(parsed_auth["refresh_token"], "r")
        self.assertEqual(parsed_auth["expires_at"], 123456)
        self.assertEqual(parse_ea_auth_toml("not toml [[["), {})

        # EA Identity personas parser
        linked = parse_ea_personas_xbox({
            "personas": {
                "persona": [
                    {"namespaceName": "cem_ea_id", "displayName": "EaHero", "status": "ACTIVE"},
                    {"namespaceName": "xbox", "displayName": "XboxHero", "status": "ACTIVE"},
                ]
            }
        })
        self.assertEqual(linked, (True, "XboxHero", "EaHero"))

        unlinked = parse_ea_personas_xbox({
            "personas": {
                "persona": [
                    {"namespaceName": "cem_ea_id", "displayName": "EaSolo", "status": "ACTIVE"},
                    {"namespaceName": "xbox", "displayName": "OldTag", "status": "DELETED"},
                ]
            }
        })
        self.assertEqual(unlinked, (False, "", "EaSolo"))
        self.assertEqual(parse_ea_personas_xbox({}), (None, "", ""))

        # DOM fallback parser
        self.assertEqual(
            parse_ea_link_capture(json.dumps({"text": "Connections\nXbox\nXboxGT\nUnlink\n"})),
            (True, "XboxGT"),
        )
        self.assertEqual(
            parse_ea_link_capture(json.dumps({"text": "Connections\nXbox\nLink\n"})),
            (False, ""),
        )
        self.assertEqual(parse_ea_link_capture(""), (None, ""))

        # JSONL install progress parser
        self.assertEqual(
            parse_maxima_install_line('{"event":"progress","percent":42.5,"build_id":"b1"}'),
            {"progress": 0.425, "stage": "Downloading…"},
        )
        self.assertEqual(
            parse_maxima_install_line('{"event":"progress","percent":150}'),
            {"progress": 1.0, "stage": "Downloading…"},
        )
        self.assertEqual(
            parse_maxima_install_line('{"event":"done","elapsed_secs":12.3}'),
            {"progress": 1.0, "stage": "Finishing install…", "done": True},
        )
        self.assertEqual(
            parse_maxima_install_line('{"event":"error","message":"disk full"}'),
            {"error": "disk full"},
        )
        self.assertEqual(parse_maxima_install_line("plain log noise"), {})

        # list-games JSON parser tolerating leading log line
        games = parse_maxima_games_json('INFO Starting\n[{"slug":"titanfall-2","name":"Titanfall 2"}]')
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0]["slug"], "titanfall-2")

    async def test_oauth_sign_in_complete_cancel_and_sign_out(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            auth_toml = provider._maxima_auth_path()
            script = (
                f"#!{sys.executable}\n"
                "import os, subprocess, sys, time\n"
                "from pathlib import Path\n"
                "oauth_url = 'https://accounts.ea.com/connect/auth?client_id=JUNO_PC_CLIENT&response_type=code'\n"
                "browser = os.environ.get('BROWSER', '')\n"
                "if browser:\n"
                "    subprocess.run([browser, oauth_url], check=True)\n"
                "line = sys.stdin.readline().strip()\n"
                "if 'code=OKCODE' not in line:\n"
                "    sys.stderr.write('missing code\\n')\n"
                "    sys.exit(1)\n"
                f"p = Path({json.dumps(str(auth_toml))})\n"
                "p.parent.mkdir(parents=True, exist_ok=True)\n"
                "p.write_text('selected = \"999\"\\n[accounts.\"999\"]\\nuser_id = \"999\"\\n"
                "access_token = \"fresh-tok\"\\nrefresh_token = \"fresh-ref\"\\n"
                "expires_at = ' + str(int(time.time()) + 3600) + '\\n')\n"
                "print('INFO Username: EaPlayerOne')\n"
                "print('INFO User ID: 999')\n"
            )
            self._install_fake_maxima(provider, script)

            # Start + complete happy path
            signin = await provider.sign_in_start()
            self.assertEqual(signin.method, "webview")
            self.assertTrue(signin.url.startswith("https://accounts.ea.com/connect/auth"))
            self.assertEqual(signin.capture_cookie_domain, "ea.com")
            self.assertEqual(signin.capture_cookie_names, ["remid", "sid"])
            signin_dict = signin.as_dict()
            self.assertEqual(signin_dict["captureCookieDomain"], "ea.com")
            self.assertEqual(signin_dict["captureCookieNames"], ["remid", "sid"])
            with patch("mudosd.providers.ea._http_get_ea_personas", return_value=(200, {
                "personas": {"persona": [
                    {"namespaceName": "cem_ea_id", "displayName": "EaPlayerOne", "status": "ACTIVE"},
                    {"namespaceName": "xbox", "displayName": "XboxGT99", "status": "ACTIVE"},
                ]}
            })):
                await provider.sign_in_complete("qrc:///html/login_successful.html?code=OKCODE\n")

            self.assertTrue(provider.has_credentials())
            acct = await provider.account()
            self.assertEqual(acct, {"name": "EaPlayerOne", "id": "999"})
            link = await provider.xbox_link_status()
            self.assertIsNotNone(link)
            self.assertTrue(link["linked"])
            self.assertEqual(link["gamertag"], "XboxGT99")
            self.assertEqual(link["source"], "ea_identity")

            # Start + cancel cleans up pending process and temp dir
            await provider.sign_in_start()
            self.assertIsNotNone(provider._pending_signin)
            _, tmpdir, _ = provider._pending_signin
            self.assertTrue(tmpdir.exists())
            await provider.sign_in_cancel()
            self.assertIsNone(provider._pending_signin)
            self.assertFalse(tmpdir.exists())

            # Sign out removes auth files and caches
            provider._save_cached_catalogue([{"slug": "it-takes-two", "name": "It Takes Two"}])
            await provider.sign_out()
            self.assertFalse(provider.has_credentials())
            self.assertFalse(provider._maxima_auth_path().exists())
            self.assertFalse(provider.auth_file.exists())
            self.assertFalse(provider.catalogue_file.exists())
            self.assertIsNone(await provider.account())

    async def test_sign_in_refused_while_login_port_is_held(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            self._install_fake_maxima(provider)
            with (
                patch("mudosd.providers.ea._login_port_free", return_value=False),
                self.assertRaises(ProviderError) as ctx,
            ):
                await provider.sign_in_start()
            self.assertIn("31033", str(ctx.exception))
            self.assertIsNone(provider._pending_signin)

    async def test_sign_in_helper_exited_early_says_why(self) -> None:
        # maxima-cli opens the login URL, then fails to bind its port and exits:
        # completing must explain that, not raise asyncio's "Connection lost".
        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            script = (
                f"#!{sys.executable}\n"
                "import os, subprocess, sys\n"
                "subprocess.run([os.environ['BROWSER'], 'https://accounts.ea.com/connect/auth?x=1'], check=True)\n"
                "print('ERROR - [maxima-cli/src/main.rs:482] - Address in use (os error 98)', flush=True)\n"
                "sys.exit(1)\n"
            )
            self._install_fake_maxima(provider, script)
            await provider.sign_in_start()
            proc, tmpdir, _ = provider._pending_signin
            await proc.wait()
            with self.assertRaises(ProviderError) as ctx:
                await provider.sign_in_complete("qrc:///html/login_successful.html?code=OKCODE\n")
            self.assertIn("Another EA sign-in is still open", str(ctx.exception))
            self.assertFalse(tmpdir.exists())

            script = script.replace("Address in use (os error 98)", "token endpoint unreachable")
            self._install_fake_maxima(provider, script)
            await provider.sign_in_start()
            proc, _, _ = provider._pending_signin
            await proc.wait()
            with self.assertRaises(ProviderError) as ctx:
                await provider.sign_in_complete("qrc:///html/login_successful.html?code=OKCODE\n")
            self.assertIn("Can't reach EA", str(ctx.exception))

    async def test_oauth_cookie_exchange_and_remid_fallback(self) -> None:
        # _exchange_ea_cookies_for_redirect captures Location from 302 without following qrc://
        headers = Message()
        headers["Location"] = "qrc:///html/login_successful.html?code=XYZ123"
        redir = urllib.error.HTTPError(
            "https://accounts.ea.com/connect/auth", 302, "Found", headers, None
        )

        class _FakeOpener:
            def open(self, req, timeout=15):
                raise redir

        with patch("mudosd.providers.ea.urllib.request.build_opener", return_value=_FakeOpener()):
            loc = _exchange_ea_cookies_for_redirect(
                "https://accounts.ea.com/connect/auth?client_id=JUNO_PC_CLIENT",
                {"remid": "abc", "sid": "def"},
            )
        self.assertEqual(loc, "qrc:///html/login_successful.html?code=XYZ123")

        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            auth_toml = provider._maxima_auth_path()
            script = (
                f"#!{sys.executable}\n"
                "import os, subprocess, sys, time\n"
                "from pathlib import Path\n"
                "oauth_url = 'https://accounts.ea.com/connect/auth?client_id=JUNO_PC_CLIENT&response_type=code'\n"
                "browser = os.environ.get('BROWSER', '')\n"
                "if browser:\n"
                "    subprocess.run([browser, oauth_url], check=True)\n"
                "line = sys.stdin.readline().strip()\n"
                "if 'code=OKCODE' not in line and not line.startswith('remid='):\n"
                "    sys.stderr.write(f'unexpected input: {line}\\n')\n"
                "    sys.exit(1)\n"
                f"p = Path({json.dumps(str(auth_toml))})\n"
                "p.parent.mkdir(parents=True, exist_ok=True)\n"
                "p.write_text('selected = \"888\"\\n[accounts.\"888\"]\\nuser_id = \"888\"\\n"
                "access_token = \"fresh-tok\"\\nrefresh_token = \"fresh-ref\"\\n"
                "expires_at = ' + str(int(time.time()) + 3600) + '\\n')\n"
                "print('INFO Username: EaCookieUser')\n"
                "print('INFO User ID: 888')\n"
            )
            self._install_fake_maxima(provider, script)

            # Cookie exchange happy path
            await provider.sign_in_start()
            with (
                patch(
                    "mudosd.providers.ea._exchange_ea_cookies_for_redirect",
                    return_value="qrc:///html/login_successful.html?code=OKCODE",
                ) as mock_exchange,
                patch("mudosd.providers.ea._http_get_ea_personas", return_value=(200, {
                    "personas": {"persona": [
                        {"namespaceName": "cem_ea_id", "displayName": "EaCookieUser", "status": "ACTIVE"},
                    ]}
                })),
            ):
                await provider.sign_in_complete(json.dumps({"cookies": {"remid": "R1", "sid": "S1"}}))
            self.assertEqual(mock_exchange.call_count, 1)
            self.assertTrue(provider.has_credentials())

            # Fallback to remid=... when redirect exchange returns empty
            await provider.sign_out()
            await provider.sign_in_start()
            with (
                patch("mudosd.providers.ea._exchange_ea_cookies_for_redirect", return_value=""),
                patch("mudosd.providers.ea._http_get_ea_personas", return_value=(200, {
                    "personas": {"persona": [
                        {"namespaceName": "cem_ea_id", "displayName": "EaCookieUser", "status": "ACTIVE"},
                    ]}
                })),
            ):
                await provider.sign_in_complete(json.dumps({"cookies": {"remid": "R" * 40}}))
            self.assertTrue(provider.has_credentials())

    async def test_xbox_link_throttle_dom_fallback_and_rate_limit(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            self._install_fake_maxima(provider)
            _write_auth_toml(provider)
            provider._save_auth({
                "signedIn": True,
                "username": "EaUser",
                "userId": "1001",
                "xboxLinked": False,
                "xboxGamertag": "",
                "xboxCheckedAt": time.time(),
                "xboxCheckSource": "ea_identity",
            })

            # REST returns 403 -> DOM fallback accepts verified Unlink state
            with patch("mudosd.providers.ea._http_get_ea_personas", return_value=(403, None)) as mock_http:
                res = await provider.complete_xbox_link(json.dumps({
                    "url": "https://myaccount.ea.com/cp-ui/connectaccounts/index",
                    "text": "Connected Accounts\nXbox\nGamerTagX\nUnlink\n",
                }))
                self.assertEqual(mock_http.call_count, 1)
                self.assertTrue(res["linked"])
                self.assertEqual(res["gamertag"], "GamerTagX")
                self.assertEqual(res["source"], "connections_page")

                # Immediate non-completed probe is throttled by _LINK_PROBE_MIN_INTERVAL
                await provider.complete_xbox_link(json.dumps({
                    "url": "https://myaccount.ea.com/cp-ui/connectaccounts/index",
                    "text": "Loading...",
                }))
                self.assertEqual(mock_http.call_count, 1)

            # HTTP 429 triggers cooldown
            provider._last_link_rest_at = 0.0
            with patch("mudosd.providers.ea._http_get_ea_personas", return_value=(429, None)) as mock_429:
                await provider.xbox_link_status(refresh=True)
                self.assertEqual(mock_429.call_count, 1)
                await provider.complete_xbox_link("{}")
                self.assertEqual(mock_429.call_count, 1)

    async def test_catalogue_cache_and_javelin_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, _, provider = self._make_env(td)
            self._install_fake_maxima(provider)
            _write_auth_toml(provider)

            installed_dir = root / "home/Games/ea/Some EA Game"
            (installed_dir / "__Installer/EAAntiCheat").mkdir(parents=True, exist_ok=True)
            (installed_dir / "__Installer/EAAntiCheat/EAAntiCheat.Installer.exe").write_bytes(b"MZ")
            provider._save_installed({
                "some-ea-game": {"path": str(installed_dir), "title": "Some EA Game", "offerId": "OFR.1", "contentId": "C1"},
            })

            owned = json.dumps([
                {"slug": "it-takes-two", "name": "It Takes Two", "offer_id": "OFR.ITT", "content_id": "C.ITT", "display_name": "It Takes Two", "has_cloud_save": True},
                {"slug": "some-ea-game", "name": "Some EA Game", "offer_id": "OFR.1", "content_id": "C1", "display_name": "Some EA Game"},
                {"slug": "bf6", "name": "Battlefield 6", "offer_id": "OFR.BF6", "content_id": "C.BF6", "display_name": "Battlefield 6"},
            ]).encode("utf-8")
            calls = 0

            async def fake_exec(*args, **kwargs):
                nonlocal calls
                calls += 1
                return _FakeProc(stdout_lines=[owned], returncode=0)

            with patch("mudosd.providers.ea.asyncio.create_subprocess_exec", side_effect=fake_exec):
                items = await provider.catalogue()
                self.assertEqual(calls, 1)
                by_key = {item["key"]: item for item in items}
                self.assertFalse(by_key["it-takes-two"]["installed"])
                self.assertFalse(by_key["it-takes-two"]["extra"]["managedInstall"])
                self.assertTrue(by_key["some-ea-game"]["installed"])
                self.assertIn("EA Javelin Anticheat", by_key["some-ea-game"]["extra"]["unsupported"])
                self.assertIn("EA Javelin Anticheat", by_key["bf6"]["extra"]["unsupported"])

                # Second instance uses disk cache (no extra subprocess call)
                provider._catalogue_cache = (0.0, [])
                items2 = await provider.catalogue()
                self.assertEqual(len(items2), 3)
                self.assertEqual(calls, 1)

    async def test_headless_game_pass_install_dedup_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, ctx, provider = self._make_env(td)
            self._install_fake_maxima(provider)
            _write_auth_toml(provider)
            provider._save_auth({
                "signedIn": True,
                "username": "EaPlayer",
                "userId": "1001",
                "xboxLinked": True,
                "xboxGamertag": "XBTag",
                "xboxCheckedAt": time.time(),
            })
            ctx.db.sync_provider("xodus", [{
                "key": "9NEA001",
                "title": "It Takes Two",
                "platform": "windows",
                "installed": False,
                "extra": {"partnerLauncher": "ea"},
            }])
            ctx.library.update_partners()
            state = PARTNER_STATES["xodus:9NEA001"]
            self.assertTrue(state["partnerNativeInstall"])
            self.assertTrue(state["partnerClientReady"])
            self.assertTrue(state["partnerXboxLinked"])
            self.assertFalse(state["partnerNeedsSetup"])

            owned_json = json.dumps([
                {"slug": "it-takes-two", "name": "It Takes Two", "offer_id": "OFR.ITT", "content_id": "C.ITT", "display_name": "It Takes Two"}
            ]).encode("utf-8")
            recorded_cmds: list[tuple[str, ...]] = []

            async def fake_exec(*args, **kwargs):
                recorded_cmds.append(tuple(str(a) for a in args))
                if "list-games" in args:
                    return _FakeProc(stdout_lines=[owned_json], returncode=0)
                if "install" in args:
                    dest = Path(args[args.index("--path") + 1])
                    dest.mkdir(parents=True, exist_ok=True)
                    (dest / "ItTakesTwo.exe").write_bytes(b"MZ" + b"\x00" * 64)
                    return _FakeProc(
                        stdout_lines=[
                            b'{"event":"progress","percent":25.0,"build_id":"b1"}\n',
                            b'{"event":"progress","percent":80.0,"build_id":"b1"}\n',
                            b'{"event":"done","elapsed_secs":2.0,"offer_id":"OFR.ITT"}\n',
                        ],
                        stderr_lines=[b"INFO rust log on stderr\n"],
                        returncode=0,
                    )
                return _FakeProc(returncode=0)

            ctx.jobs.start()
            self.addCleanup(lambda: ctx.jobs._runner and ctx.jobs._runner.cancel())
            with patch("mudosd.providers.ea.asyncio.create_subprocess_exec", side_effect=fake_exec):
                queued = ctx.library.rpc_install("xodus:9NEA001")
                job_id = queued["id"]
                job = None
                for _ in range(100):
                    job = next((j for j in ctx.jobs.jobs if j.id == job_id), None)
                    if job and job.state in ("done", "failed"):
                        break
                    await asyncio.sleep(0.05)

            self.assertIsNotNone(job)
            self.assertEqual(job.state, "done", f"job failed: {job.error}")
            self.assertTrue(any("register-install" in cmd for cmd in recorded_cmds))

            ctx.library.update_partners()
            self.assertEqual(PARTNER_STATES["xodus:9NEA001"]["partnerGameId"], "ea:it-takes-two")
            self.assertTrue(PARTNER_STATES["ea:it-takes-two"]["gamePass"])

            ea_game = ctx.db.game("ea:it-takes-two")
            self.assertIsNotNone(ea_game)
            self.assertTrue(ea_game["installed"])
            self.assertFalse(ea_game["extra"]["managedInstall"])
            install_dir = Path(ea_game["install_path"])
            self.assertTrue(install_dir.is_dir())

            # Reject unsafe path outside EA library
            with self.assertRaises(ProviderError):
                await provider.uninstall({"key": "bad", "install_path": str(provider.ctx.paths.home)})

            # Clean uninstall removes files and registry record
            await provider.uninstall(ea_game)
            self.assertFalse(install_dir.exists())
            self.assertNotIn("it-takes-two", provider._load_installed())

    async def test_launch_registers_the_folder_only_when_the_prefix_does_not_have_it(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, _, provider = self._make_env(td)
            self._install_fake_maxima(provider)
            _write_auth_toml(provider)
            game_dir = root / "home/Games/ea/Titanfall 2"
            game_dir.mkdir(parents=True)
            game = {"id": "ea:titanfall-2", "key": "titanfall-2", "provider": "ea", "title": "Titanfall 2",
                    "install_path": str(game_dir), "extra": {"slug": "titanfall-2", "installDir": str(game_dir)}}
            reg = provider._maxima_dir() / "wine/prefix/system.reg"
            reg.parent.mkdir(parents=True)

            def section(key: str, folder: Path) -> str:
                value = ("Z:" + str(folder).replace("/", "\\") + "\\").replace("\\", "\\\\")
                return f'[{key}] 1798024084\n#time=1dd92cde1b26b70\n"Install Dir"="{value}"\n\n'
            native, wow = r"Software\\Respawn\\Titanfall2", r"Software\\Wow6432Node\\Respawn\\Titanfall2"
            cases = {
                "no prefix yet": (None, True),
                "both views": (section(native, game_dir) + section(wow, game_dir), False),
                "one view": (section(native, game_dir), True),
                "moved": (section(native, root / "old") + section(wow, root / "old"), True),
            }
            for name, (text, registers) in cases.items():
                with self.subTest(name):
                    reg.unlink(missing_ok=True)
                    if text is not None:
                        reg.write_text(text, encoding="utf-8")
                    provider._recent_launches.clear()
                    run = AsyncMock(return_value=(0, "", ""))
                    with (patch("mudosd.providers.ea.umu_run", return_value="/usr/bin/umu-run"),
                          patch("mudosd.providers.ea.proton_path", return_value=str(root)),
                          patch.object(provider, "_run_maxima", run)):
                        await provider.launch(game)
                    self.assertEqual(run.await_count, int(registers))

    async def test_peggle_repairs_missing_archive_before_launch_from_exe_folder(self):
        with tempfile.TemporaryDirectory() as td:
            root, _, provider = self._make_env(td)
            maxima = self._install_fake_maxima(provider)
            _write_auth_toml(provider)
            folder = root / "home/Games/ea/Peggle"
            folder.mkdir(parents=True)
            exe = folder / "Peggle.exe"
            exe.touch()
            (folder / "Peggle.par").write_bytes(bytes(163))
            game = {"id": "ea:peggle", "provider": "ea", "key": "peggle", "title": "Peggle",
                    "install_path": str(folder), "extra": {"slug": "peggle"}}

            async def repair(*args, **kwargs):
                self.assertEqual(args, ("verify", "peggle", "--path", str(folder), "--repair", "--json"))
                (folder / "main.pak").write_bytes(b"archive")
                return 0, "", ""

            with (patch.object(ea, "umu_run", return_value="/usr/bin/umu-run"),
                  patch.object(ea, "proton_path", return_value=str(root)),
                  patch.object(provider, "_install_registered", return_value=True),
                  patch.object(provider, "_run_maxima", side_effect=repair) as run):
                spec = await provider.launch(game)
                self.assertEqual(spec.argv, [str(maxima), "launch", "peggle", "--game-path", str(exe)])
                self.assertEqual(spec.cwd, str(folder))
                self.assertEqual(spec.env["STEAM_COMPAT_INSTALL_PATH"], str(folder))
                await provider.launch(game)
                run.assert_awaited_once()
                (folder / "main.pak").unlink()
                run.side_effect = None
                run.return_value = (0, "", "")
                with self.assertRaisesRegex(ProviderError, "resources are missing"):
                    await provider.launch(game)

    async def test_peggle_stages_post_locale_files_before_repair_check(self):
        with tempfile.TemporaryDirectory() as td:
            root, _, provider = self._make_env(td)
            maxima = self._install_fake_maxima(provider)
            _write_auth_toml(provider)
            folder = root / "home/Games/ea/Peggle"
            post_en = folder / "POST/en_US"
            post_fr = folder / "POST/fr_FR"
            (post_en / "properties").mkdir(parents=True)
            (post_fr / "properties").mkdir(parents=True)
            exe = folder / "Peggle.exe"
            exe.write_bytes(b"ROOT_EXE")
            (folder / "Peggle.par").write_bytes(b"par")
            (post_en / "Peggle.exe").write_bytes(b"POST_EXE")
            (post_en / "main.pak").write_bytes(b"EN_PAK")
            (post_en / "properties/resources.xml").write_text("<r>en</r>")
            (post_fr / "main.pak").write_bytes(b"FR_PAK")
            (post_fr / "properties/resources.xml").write_text("<r>fr</r>")
            # Existing 0-byte root file should be replaced; non-empty root file kept.
            (folder / "empty.dat").write_bytes(b"")
            (post_en / "empty.dat").write_bytes(b"FILLED")

            with patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANG": "en_GB.UTF-8"}, clear=False):
                copied = ea._stage_post_locale_files(folder)
            self.assertEqual(copied, 3)
            self.assertEqual(exe.read_bytes(), b"ROOT_EXE")
            self.assertEqual((folder / "main.pak").read_bytes(), b"EN_PAK")
            self.assertEqual((folder / "properties/resources.xml").read_text(), "<r>en</r>")
            self.assertEqual((folder / "empty.dat").read_bytes(), b"FILLED")
            # Idempotent on second call.
            self.assertEqual(ea._stage_post_locale_files(folder), 0)

            # Launch uses staged files without invoking verify --repair.
            game = {"id": "ea:peggle", "provider": "ea", "key": "peggle", "title": "Peggle",
                    "install_path": str(folder), "extra": {"slug": "peggle"}}
            with (patch.object(ea, "umu_run", return_value="/usr/bin/umu-run"),
                  patch.object(ea, "proton_path", return_value=str(root)),
                  patch.object(provider, "_install_registered", return_value=True),
                  patch.object(provider, "_run_maxima", AsyncMock()) as run):
                spec = await provider.launch(game)
            self.assertEqual(spec.argv, [str(maxima), "launch", "peggle", "--game-path", str(exe)])
            run.assert_not_awaited()

    async def test_recent_launch_guard_and_failure_reason(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, _, provider = self._make_env(td)
            self._install_fake_maxima(provider)
            _write_auth_toml(provider)

            def make_game(slug: str, title: str) -> dict:
                game_dir = root / "home/Games/ea" / slug
                game_dir.mkdir(parents=True, exist_ok=True)
                return {
                    "id": f"ea:{slug}",
                    "key": slug,
                    "provider": "ea",
                    "title": title,
                    "install_path": str(game_dir),
                    "extra": {"slug": slug, "installDir": str(game_dir)},
                }

            tf2 = make_game("titanfall-2", "Titanfall 2")
            wrc = make_game("wrc", "WRC")
            now = 1000.0

            with (
                patch("mudosd.providers.ea.umu_run", return_value="/usr/bin/umu-run"),
                patch("mudosd.providers.ea.proton_path", return_value=str(root)),
                patch.object(provider, "_install_registered", return_value=True),
                patch("mudosd.providers.ea.time.monotonic", side_effect=lambda: now),
            ):
                # 3 starts within 20 minutes are allowed.
                spec = await provider.launch(tf2)
                now += 60.0
                await provider.launch(tf2)
                now += 60.0
                await provider.launch(tf2)

                # Different slug has its own counter and is unaffected.
                await provider.launch(wrc)

                # 4th start of the same game within 20 minutes warns and resets.
                now += 60.0
                with self.assertRaises(ProviderError) as err:
                    await provider.launch(tf2)
                self.assertIn("Three starts in 20 minutes", str(err.exception))
                self.assertIn("press Play again", str(err.exception))

                # Immediate 5th retry proceeds cleanly.
                await provider.launch(tf2)

                # After 20 minutes elapse, earlier attempts expire and 3 fresh starts succeed.
                now += 20 * 60 + 1.0
                await provider.launch(tf2)
                await provider.launch(tf2)
                await provider.launch(tf2)
                with self.assertRaises(ProviderError):
                    await provider.launch(tf2)

            msg = _failure_reason(
                spec.failure_reasons,
                ["Too many computers have accessed this account's version of Titanfall 2 recently."],
            )
            self.assertEqual(msg, "EA has paused access to this game. Try again later.")
            slow_msg = await spec.explain_failure(
                ["Too many computers have accessed this account's version of Titanfall 2 recently."]
            )
            self.assertEqual(slow_msg, "EA has paused access to this game. Try again later.")

    def test_wine_command_is_the_wrapper_when_installed(self) -> None:
        with tempfile.TemporaryDirectory() as td, patch("mudosd.providers.ea.umu_run", return_value="/usr/bin/umu-run"):
            _, _, provider = self._make_env(td)
            fake = self._install_fake_maxima(provider)
            self.assertEqual(provider._maxima_env()["MAXIMA_WINE_COMMAND"], "/usr/bin/umu-run")
            wrapper = fake.parent / "maxima-umu-run"
            wrapper.write_text("#!/bin/sh\n")
            wrapper.chmod(0o755)
            command = provider._maxima_env()["MAXIMA_WINE_COMMAND"]
            self.assertEqual(command, str(wrapper))
            self.assertTrue(command.endswith("umu-run"))     # or Maxima forces its own DLL overrides

    async def test_launch_spec_and_bootstrap_shim(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root, _, provider = self._make_env(td)
            fake_maxima = self._install_fake_maxima(provider)
            _write_auth_toml(provider)

            proton_dir = root / "proton-ge"
            proton_dir.mkdir(parents=True)
            game_dir = root / "home/Games/ea/Titanfall 2"
            game_dir.mkdir(parents=True)
            provider._save_installed({"titanfall-2": {"path": str(game_dir), "title": "Titanfall 2"}})

            calls: list[tuple[str, ...]] = []

            async def fake_exec(*args, **kwargs):
                calls.append(tuple(str(a) for a in args))
                return _FakeProc(returncode=0)

            with (
                patch("mudosd.providers.ea.umu_run", return_value="/usr/bin/umu-run"),
                patch("mudosd.providers.ea.proton_path", return_value=str(proton_dir)),
                patch("mudosd.providers.ea.asyncio.create_subprocess_exec", side_effect=fake_exec),
            ):
                spec = await provider.launch({
                    "id": "ea:titanfall-2",
                    "key": "titanfall-2",
                    "provider": "ea",
                    "title": "Titanfall 2",
                    "install_path": str(game_dir),
                    "extra": {"slug": "titanfall-2", "installDir": str(game_dir)},
                })

            self.assertEqual(spec.argv, [str(fake_maxima), "launch", "titanfall-2"])
            self.assertNotIn("--game-path", spec.argv)
            self.assertEqual(spec.env["PROTONPATH"], str(proton_dir))
            self.assertEqual(spec.env["MAXIMA_WINE_COMMAND"], "/usr/bin/umu-run")
            self.assertEqual(spec.env["MAXIMA_DISABLE_WINE_VERIFICATION"], "1")
            self.assertEqual(spec.env["MAXIMA_DISABLE_QRC"], "1")
            self.assertEqual(spec.env["MAXIMA_PACKAGED"], "1")
            self.assertEqual(spec.env["MAXIMA_SKIP_TOUCHUP"], "1")
            self.assertEqual(spec.env["LANG"], "C.UTF-8")
            self.assertEqual(spec.env["LC_ALL"], "C.UTF-8")
            self.assertTrue((provider._maxima_dir() / "wine/proton").is_symlink())
            self.assertEqual((provider._maxima_dir() / "wine/proton").resolve(), proton_dir.resolve())
            self.assertTrue(any("register-install" in c for c in calls))

            # Directly exercise system/lib/mudos-maxima-bootstrap
            bootstrap = Path(__file__).resolve().parents[2] / "system/lib/mudos-maxima-bootstrap"
            noop = await asyncio.to_thread(
                subprocess.run, [str(bootstrap), "--noop"], check=False, capture_output=True, text=True
            )
            self.assertEqual(noop.returncode, 0)

            capture_file = root / "wine-exec.json"
            fake_wine = root / "fake-wine.py"
            fake_wine.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\n"
                "from pathlib import Path\n"
                f"Path({json.dumps(str(capture_file))}).write_text(json.dumps({{\n"
                "    'argv': sys.argv[1:],\n"
                "    'PROTONPATH': os.environ.get('PROTONPATH'),\n"
                "    'EALsxPort': os.environ.get('EALsxPort'),\n"
                "    'LD_PRELOAD': os.environ.get('LD_PRELOAD'),\n"
                "    'STORE': os.environ.get('STORE'),\n"
                "    'WINEPREFIX': os.environ.get('WINEPREFIX'),\n"
                "}))\n",
                encoding="utf-8",
            )
            fake_wine.chmod(0o755)
            payload_b64 = base64.b64encode(
                json.dumps({"path": str(game_dir / "Titanfall2.exe"), "args": ["-novid", "-windowed"]}).encode("utf-8")
            ).decode("ascii")
            env = {
                **os.environ,
                "XDG_DATA_HOME": str(root / "home/.local/share"),
                "MAXIMA_WINE_COMMAND": str(fake_wine),
                "PROTONPATH": str(proton_dir),
                "EALsxPort": "3216",
                "LD_PRELOAD": "/tmp/preload.so",
            }
            res = await asyncio.to_thread(
                subprocess.run,
                [str(bootstrap), "launch", payload_b64],
                check=False,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            captured = json.loads(capture_file.read_text(encoding="utf-8"))
            self.assertEqual(captured["argv"], [str(game_dir / "Titanfall2.exe"), "-novid", "-windowed"])
            self.assertEqual(captured["PROTONPATH"], str(proton_dir))
            self.assertEqual(captured["EALsxPort"], "3216")
            self.assertEqual(captured["LD_PRELOAD"], "")
            self.assertEqual(captured["STORE"], "ea")
            self.assertEqual(captured["WINEPREFIX"], str(root / "home/.local/share/maxima/wine/prefix"))

    def test_ea_play_vault_parsers(self) -> None:
        sub_xgp = parse_ea_active_pc_subscription({
            "data": {"me": {"subscriptions": [
                {"status": "EXPIRED", "platform": "PC", "acquisitionMethod": "EA"},
                {"status": "ACTIVE", "platform": "CONSOLE", "acquisitionMethod": "XGP_LINKING"},
                {"status": "ACTIVE", "platform": "PC", "acquisitionMethod": "EA"},
                {"status": "ACTIVE", "platform": "PC", "acquisitionMethod": "XGP_LINKING", "level": "STANDARD"},
            ]}}
        })
        self.assertIsNotNone(sub_xgp)
        self.assertEqual(sub_xgp["acquisitionMethod"], "XGP_LINKING")
        self.assertIsNone(parse_ea_active_pc_subscription({"data": {"me": {"subscriptions": [
            {"status": "ACTIVE", "platform": "CONSOLE"},
        ]}}}))

        drop_offers = parse_drop_game_offers({
            "subscriptionInfo": {"play": {"ANNUAL": {"offerId": "Origin.OFR.50.0000751"}}},
            "lowestPriceGameEdition": {"checkoutId": "Origin.OFR.50.0005669", "title": "EA SPORTS WRC"},
            "editions": [
                {"checkoutId": "Origin.OFR.50.0005270", "edition": "EA Play Pro Edition"},
                {"checkoutId": "Origin.OFR.50.0004928", "edition": "Standard Edition"},
            ],
            "platformDetails": [{"editions": [{"checkoutId": "Origin.OFR.50.0004322", "edition": "Trial"}]}],
        })
        self.assertEqual(drop_offers, ["Origin.OFR.50.0005669", "Origin.OFR.50.0004928"])
        self.assertNotIn("Origin.OFR.50.0000751", drop_offers)

        slug, sal_offers = parse_sal_game_offers({
            "data": {"game": {"slug": "wrc", "products": {"items": [
                {"originOfferId": "Origin.OFR.50.0004322", "edition": "Trial", "trialDetails": {"trialType": "OPEN_TRIAL"}, "purchaseStatus": {"purchasable": True}},
                {"originOfferId": "Origin.OFR.50.0005270", "edition": "EA Play Pro Edition", "name": "WRC Pro", "purchaseStatus": {"purchasable": False}},
                {"originOfferId": "Origin.OFR.50.0004928", "edition": "Standard Edition", "name": "WRC", "purchaseStatus": {"purchasable": True}},
                {"originOfferId": "Origin.OFR.50.0005669", "edition": "EA SPORTS WRC", "name": "EA SPORTS WRC", "purchaseStatus": {"purchasable": True}},
            ]}}}
        })
        self.assertEqual(slug, "wrc")
        self.assertEqual(sal_offers, ["Origin.OFR.50.0004928", "Origin.OFR.50.0005669"])

        self.assertEqual(
            parse_grant_entitlement_result({"data": {"grantEntitlement": {
                "success": True, "entitledOfferIds": ["Origin.OFR.50.0005669"], "errors": [],
            }}}),
            (True, ["Origin.OFR.50.0005669"], []),
        )
        self.assertEqual(
            parse_grant_entitlement_result({"data": {"grantEntitlement": {
                "success": False, "entitledOfferIds": [],
                "errors": [{"__typename": "GrantEntitlementUpstreamConflictError"}],
            }}}),
            (True, [], ["GrantEntitlementUpstreamConflictError"]),
        )
        self.assertEqual(
            parse_grant_entitlement_result({"data": {"grantEntitlement": {
                "success": False, "entitledOfferIds": [],
                "errors": [{"__typename": "GrantEntitlementNotFreeOrNoAppropriateSubscriptionError"}],
            }}}),
            (False, [], ["GrantEntitlementNotFreeOrNoAppropriateSubscriptionError"]),
        )

    async def test_install_auto_claims_ea_play_vault_game_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, ctx, provider = self._make_env(td)
            self._install_fake_maxima(provider)
            _write_auth_toml(provider)
            provider._save_auth({
                "signedIn": True,
                "username": "LostBass3165",
                "userId": "1026457861634",
                "xboxLinked": True,
                "xboxGamertag": "LostBass3165",
                "xboxCheckedAt": time.time(),
            })

            claimed = False
            gql_ops: list[str] = []
            install_cmds: list[tuple[str, ...]] = []

            def fake_gql(token, op, query, variables=None):
                nonlocal claimed
                gql_ops.append(op)
                if op == "GetSubscriptionStatus":
                    return 200, {"data": {"me": {"subscriptions": [
                        {"status": "ACTIVE", "platform": "PC", "acquisitionMethod": "XGP_LINKING", "level": "STANDARD"},
                    ]}}}
                if op == "getGameProducts":
                    return 200, {"data": {"gameProducts": {"items": [
                        {"originOfferId": "Origin.OFR.50.0005669", "gameSlug": "wrc", "name": "EA SPORTS WRC"},
                    ]}}}
                if op == "GetGameProductOfferIds":
                    return 200, {"data": {"game": {"slug": "wrc", "products": {"items": [
                        {"originOfferId": "Origin.OFR.50.0004928", "edition": "Standard Edition", "name": "WRC", "purchaseStatus": {"purchasable": True}},
                    ]}}}}
                if op == "grantEntitlement":
                    self.assertEqual(variables["input"]["offerId"], "Origin.OFR.50.0005669")
                    self.assertEqual(variables["input"]["source"], "XGP")
                    claimed = True
                    return 200, {"data": {"grantEntitlement": {
                        "success": True, "entitledOfferIds": ["Origin.OFR.50.0005669"], "errors": [],
                    }}}
                return 404, None

            async def fake_exec(*args, **kwargs):
                install_cmds.append(tuple(str(a) for a in args))
                if "list-games" in args:
                    body = (
                        json.dumps([{"slug": "wrc", "name": "EA SPORTS™ WRC", "offer_id": "Origin.OFR.50.0005669", "content_id": "C.WRC"}])
                        if claimed else "[]"
                    ).encode("utf-8")
                    return _FakeProc(stdout_lines=[body], returncode=0)
                if "install" in args:
                    dest = Path(args[args.index("--path") + 1])
                    dest.mkdir(parents=True, exist_ok=True)
                    return _FakeProc(stdout_lines=[b'{"event":"done","elapsed_secs":1.0}\n'], returncode=0)
                return _FakeProc(returncode=0)

            ctx.db.sync_provider("xodus", [{
                "key": "9NRDH9Z85Q9B",
                "title": "EA SPORTS™ WRC",
                "platform": "windows",
                "installed": False,
                "extra": {"partnerLauncher": "ea"},
            }])
            ctx.jobs.start()
            self.addCleanup(lambda: ctx.jobs._runner and ctx.jobs._runner.cancel())
            with (
                patch("mudosd.providers.ea._http_fetch_ea_play_vault", return_value=[{"slug": "wrc-24", "title": "EA SPORTS™ WRC"}]),
                patch("mudosd.providers.ea._http_fetch_drop_game", return_value={"lowestPriceGameEdition": {"checkoutId": "Origin.OFR.50.0005669", "title": "EA SPORTS WRC"}}),
                patch("mudosd.providers.ea._http_ea_graphql", side_effect=fake_gql),
                patch("mudosd.providers.ea.asyncio.create_subprocess_exec", side_effect=fake_exec),
            ):
                queued = ctx.library.rpc_install("xodus:9NRDH9Z85Q9B")
                job = None
                for _ in range(100):
                    job = next((j for j in ctx.jobs.jobs if j.id == queued["id"]), None)
                    if job and job.state in ("done", "failed"):
                        break
                    await asyncio.sleep(0.05)

            self.assertIsNotNone(job)
            self.assertEqual(job.state, "done", f"job failed: {job.error}")
            self.assertEqual(gql_ops, ["GetSubscriptionStatus", "getGameProducts", "GetGameProductOfferIds", "grantEntitlement"])
            self.assertTrue(any("install" in cmd and "wrc" in cmd for cmd in install_cmds))

            # Inactive subscription surfaces a clear subscription error
            provider._invalidate_catalogue()
            with (
                patch("mudosd.providers.ea._http_ea_graphql", return_value=(200, {"data": {"me": {"subscriptions": []}}})),
                patch("mudosd.providers.ea.asyncio.create_subprocess_exec", return_value=_FakeProc(stdout_lines=[b"[]"], returncode=0)),
            ):
                with self.assertRaises(ProviderError) as sub_err:
                    await provider._claim_ea_play_game("EA SPORTS™ WRC")
                self.assertIn("active EA Play", str(sub_err.exception))

            # Not-in-tier error surfaces a clear tier error
            def tier_gql(token, op, query, variables=None):
                if op == "GetSubscriptionStatus":
                    return 200, {"data": {"me": {"subscriptions": [{"status": "ACTIVE", "platform": "PC"}]}}}
                if op == "grantEntitlement":
                    return 200, {"data": {"grantEntitlement": {
                        "success": False, "entitledOfferIds": [],
                        "errors": [{"__typename": "GrantEntitlementNotFreeOrNoAppropriateSubscriptionError"}],
                    }}}
                return 200, {"data": {}}

            with (
                patch("mudosd.providers.ea._http_fetch_ea_play_vault", return_value=[{"slug": "wrc-24", "title": "EA SPORTS™ WRC"}]),
                patch("mudosd.providers.ea._http_fetch_drop_game", return_value={"lowestPriceGameEdition": {"checkoutId": "Origin.OFR.50.0005669"}}),
                patch("mudosd.providers.ea._http_ea_graphql", side_effect=tier_gql),
            ):
                with self.assertRaises(ProviderError) as tier_err:
                    await provider._claim_ea_play_game("EA SPORTS™ WRC")
                self.assertIn("not included in your current EA Play", str(tier_err.exception))

            # Eventual consistency after grantEntitlement: first offer denied (tier error),
            # second offer granted, first list-games poll empty, second poll returns the game.
            list_calls = 0

            def race_gql(token, op, query, variables=None):
                if op == "GetSubscriptionStatus":
                    return 200, {"data": {"me": {"subscriptions": [
                        {"status": "ACTIVE", "platform": "PC", "acquisitionMethod": "XGP_LINKING"},
                    ]}}}
                if op == "getGameProducts":
                    return 200, {"data": {"gameProducts": {"items": [
                        {"originOfferId": "Origin.OFR.50.0005669", "gameSlug": "wrc"},
                    ]}}}
                if op == "GetGameProductOfferIds":
                    return 200, {"data": {"game": {"slug": "wrc", "products": {"items": [
                        {"originOfferId": "Origin.OFR.50.0004928", "edition": "Standard Edition", "name": "WRC", "purchaseStatus": {"purchasable": True}},
                    ]}}}}
                if op == "grantEntitlement":
                    oid = variables["input"]["offerId"]
                    if oid == "Origin.OFR.50.0005669":
                        return 200, {"data": {"grantEntitlement": {
                            "success": False, "entitledOfferIds": [],
                            "errors": [{"__typename": "GrantEntitlementNotFreeOrNoAppropriateSubscriptionError"}],
                        }}}
                    return 200, {"data": {"grantEntitlement": {
                        "success": True, "entitledOfferIds": [oid], "errors": [],
                    }}}
                return 404, None

            async def race_exec(*args, **kwargs):
                nonlocal list_calls
                if "list-games" in args:
                    list_calls += 1
                    body = (
                        json.dumps([{"slug": "wrc", "name": "EA SPORTS™ WRC", "offer_id": "Origin.OFR.50.0004928", "content_id": "16425636"}])
                        if list_calls >= 2 else "[]"
                    ).encode("utf-8")
                    return _FakeProc(stdout_lines=[body], returncode=0)
                return _FakeProc(returncode=0)

            provider._invalidate_catalogue()
            with (
                patch("mudosd.providers.ea._CLAIM_POLL_DELAYS", (0.0, 0.0)),
                patch("mudosd.providers.ea._http_fetch_ea_play_vault", return_value=[{"slug": "wrc-24", "title": "EA SPORTS™ WRC"}]),
                patch("mudosd.providers.ea._http_fetch_drop_game", return_value={"lowestPriceGameEdition": {"checkoutId": "Origin.OFR.50.0005669"}}),
                patch("mudosd.providers.ea._http_ea_graphql", side_effect=race_gql),
                patch("mudosd.providers.ea.asyncio.create_subprocess_exec", side_effect=race_exec),
            ):
                claimed_item = await provider._claim_ea_play_game("EA SPORTS™ WRC")
            self.assertIsNotNone(claimed_item)
            self.assertEqual(claimed_item["slug"], "wrc")
            self.assertEqual(list_calls, 2)


if __name__ == "__main__":
    unittest.main()


# maxima-cli 0.14.4 as it is, checked against the shipped binary without a
# network: any failed check of the sign-in is "signed out", its login spawns
# $BROWSER before it takes the port, errors exit 0, and --json mutes them.
MAXIMA_LIKE = r"""#!{python}
import json, os, subprocess, sys
from pathlib import Path
state = Path({state!r})
cmd = sys.argv[1]
with open(state / "calls", "a") as fh:
    fh.write(cmd + "\n")
say = (lambda *_: None) if "--json" in sys.argv else (lambda t: print(t, flush=True))
say("\x1b[32mINFO\x1b[37m - [maxima_cli] - Starting Maxima...")
if (state / "down").exists() or (state / "refused").exists():
    print("Failed to connect: failed to lookup address information: Try again")
    say("\x1b[32mINFO\x1b[37m - [maxima_cli] - Logging in...")
    try:
        subprocess.run([os.environ["BROWSER"], "https://accounts.ea.com/connect/auth?x=1"])
    except OSError:
        say("\x1b[31mERROR\x1b[37m - [maxima-cli/src/main.rs:482] - No such file or directory (os error 2): "
            "No such file or directory (os error 2)")
        sys.exit(0)
    (state / "port-held").touch()
    sys.exit(0)
if cmd == "list-games":
    print((state / "games").read_text())
if cmd == "install":
    print(json.dumps({{"event": "done", "elapsed_secs": 1.0}}))
"""
WRC = {"slug": "wrc", "name": "WRC", "offer_id": "O", "content_id": "C"}


class EaOutOfReachTests(unittest.IsolatedAsyncioTestCase):
    """No network is not a sign-out: Maxima says it is, Mudos must not."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        paths = Paths(home=self.root / "home", runtime=self.root / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.provider = EaProvider(self.ctx)
        self.ctx.library = Library(self.ctx, [self.provider])
        self.ctx.library.quiet = True
        self.state = self.root / "state"
        self.state.mkdir()
        self.owned(WRC)
        fake = self.root / "maxima-cli"
        fake.write_text(MAXIMA_LIKE.format(python=sys.executable, state=str(self.state)))
        fake.chmod(0o755)
        boot = self.root / "maxima-bootstrap"
        boot.write_text("#!/bin/sh\n")
        boot.chmod(0o755)
        self.provider._maxima = lambda: str(fake)
        _write_auth_toml(self.provider)
        self.saved = self.provider._maxima_auth_path().read_bytes()

        def up(*_args) -> bool:
            return not (self.state / "down").exists()

        for target, new in (("_ea_answers", up), ("_ea_connects", up), ("_login_port_free", lambda *_: True),
                            ("_BACK_DELAYS", (0.05,)), ("_DISK_CATALOGUE_TTL", 0), ("_CATALOGUE_TTL", 0)):
            pt = patch(f"mudosd.providers.ea.{target}", new)
            pt.start()
            self.addCleanup(pt.stop)

    async def asyncTearDown(self) -> None:
        self.provider._ea_back()

    def owned(self, *games: dict) -> None:
        (self.state / "games").write_text(json.dumps(games))

    def network(self, up: bool) -> None:
        if up:
            (self.state / "down").unlink(missing_ok=True)
        else:
            (self.state / "down").touch()

    def calls(self) -> list[str]:
        f = self.state / "calls"
        return f.read_text().split() if f.exists() else []

    async def refresh(self) -> dict:
        await self.ctx.library.refresh_now("ea")
        return await self.ctx.library.provider_state(self.provider)

    def titles(self) -> list[str]:
        return sorted(g["title"] for g in self.ctx.db.games("ea"))

    def assert_still_signed_in(self) -> None:
        self.assertTrue(self.provider.has_credentials())
        self.assertEqual(self.provider._maxima_auth_path().read_bytes(), self.saved)
        self.assertFalse((self.state / "port-held").exists(), "EA's login was opened")

    async def test_boot_without_network_then_the_network_comes_up(self) -> None:
        await self.refresh()                    # an earlier session
        provider = EaProvider(self.ctx)         # and a new boot
        provider._maxima = self.provider._maxima
        self.provider = provider
        self.ctx.library = Library(self.ctx, [provider])
        self.ctx.library.quiet = True
        self.network(False)
        state = await self.refresh()
        self.assertEqual(self.titles(), ["WRC"])
        self.assertTrue(state["account"])
        self.assertEqual(state["error"], "", "the first misses are quiet")
        self.assertTrue(state["refreshing"])
        self.assert_still_signed_in()
        self.owned(WRC, {**WRC, "slug": "fc", "name": "FC"})
        self.network(True)
        for _ in range(200):                    # by itself, once EA answers
            if len(self.titles()) == 2:
                break
            await asyncio.sleep(0.02)
        self.assertEqual(self.titles(), ["FC", "WRC"])

    async def test_a_drop_mid_session_keeps_the_library_and_says_why_if_it_lasts(self) -> None:
        await self.refresh()
        self.network(False)
        with patch("mudosd.providers.ea._BACK_DELAYS", (60.0,)):
            for _ in range(3):
                state = await self.refresh()
        self.assertEqual(self.titles(), ["WRC"])
        self.assertIn("Can't reach EA", state["error"])
        self.assertNotIn("expired", state["error"])
        self.assertTrue(state["account"])
        self.assert_still_signed_in()

    async def _launch(self) -> object:
        with (patch("mudosd.providers.ea.umu_run", return_value="/usr/bin/umu-run"),
              patch("mudosd.providers.ea.proton_path", return_value=str(self.root))):
            return await self.provider.launch({"id": "ea:wrc", "key": "wrc", "provider": "ea", "title": "WRC", "extra": {}})

    async def test_an_offline_launch_says_so_at_once(self) -> None:
        self.network(False)
        with self.assertRaises(ProviderError) as err:
            await self._launch()
        self.assertIn("Can't reach EA", str(err.exception))
        self.assertEqual(self.calls(), [])
        self.assert_still_signed_in()

    def _start(self, spec) -> list[str]:
        out = subprocess.run(spec.argv, env=spec.env, capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0)
        return out.stdout.splitlines()

    async def test_a_drop_during_a_launch_is_not_a_sign_out(self) -> None:
        spec = await self._launch()
        self.network(False)
        log = self._start(spec)
        self.assertIn("Can't reach EA", await spec.explain_failure(log))
        # Back by the time Mudos looks: the sign-in is tried again, and works.
        self.network(True)
        self.assertIn("Can't reach EA", await spec.explain_failure(log))
        self.assert_still_signed_in()

    async def test_a_sign_in_ea_refuses_is_called_that(self) -> None:
        spec = await self._launch()
        (self.state / "refused").touch()
        self.assertIn("sign-in expired", await spec.explain_failure(self._start(spec)))
        with self.assertRaises(ProviderError) as err:
            await self.provider.catalogue()
        self.assertIn("sign-in expired", str(err.exception))
        self.assertIsNone(self.provider._back_task, "waiting for the network would not help")
        self.assert_still_signed_in()

    async def test_a_game_that_ran_is_not_explained(self) -> None:
        spec = await self._launch()
        self.assertEqual(await spec.explain_failure(self._start(spec)), "")
        self.assertEqual(self.calls(), ["launch"])

    async def test_an_offline_install_does_not_count_as_installed(self) -> None:
        game = {"id": "ea:wrc", "key": "wrc", "provider": "ea", "title": "WRC", "extra": {"slug": "wrc"}}
        self.network(False)
        with self.assertRaises(ProviderError) as err:
            await self.provider.install(game, MagicMock(), self.root / "games")
        self.assertIn("Can't reach EA", str(err.exception))
        self.assertEqual(self.provider._load_installed(), {})
        self.network(True)
        await self.provider.install(game, MagicMock(), self.root / "games")
        self.assertIn("wrc", self.provider._load_installed())

    async def test_signing_in_offline_keeps_the_saved_sign_in(self) -> None:
        self.network(False)
        with self.assertRaises(ProviderError) as err:
            await self.provider.sign_in_start()
        self.assertIn("Can't reach EA", str(err.exception))
        self.assert_still_signed_in()

    async def test_only_a_sign_in_gets_a_browser(self) -> None:
        self.ctx.launcher = SimpleNamespace(session_env={"BROWSER": "/usr/lib/mudos/mudos-open-url"})
        env = self.provider._maxima_env()
        self.assertFalse(Path(env["BROWSER"]).exists())
        self.assertEqual(env["MUDOS_GAME_BROWSER"], "/usr/lib/mudos/mudos-open-url")
        (self.state / "refused").touch()      # signed out: Maxima opens its login
        signin = await self.provider.sign_in_start()
        await self.provider._pending_signin[0].wait()
        self.assertTrue(signin.url.startswith("https://accounts.ea.com/"))
        self.assertTrue((self.state / "port-held").exists())
        await self.provider.sign_in_cancel()

    def test_an_empty_library_is_an_answer(self) -> None:
        for text in ("[]", "[\n  {}\n]", 'Failed to connect: x\n[{"slug": "a"}]'):
            self.assertTrue(ea._has_games_json(text), text)
        for text in ("", "Failed to connect: failed to lookup address information: Try again\n", "\x1b[32mINFO\x1b[37m"):
            self.assertFalse(ea._has_games_json(text), text)

    async def test_the_launcher_tells_it_however_long_the_start_took(self) -> None:
        for explained, userquit in (("Can't reach EA.", False), ("", False), ("Can't reach EA.", True)):
            with self.subTest(explained=explained, userquit=userquit):
                ctx = MagicMock()
                lch = Launcher(ctx)
                lch.current = {"gameId": "ea:wrc", "unit": "u", "started": time.time() - 120, "state": "running",
                               "title": "WRC", "userQuit": userquit}
                lch._proc = SimpleNamespace(wait=AsyncMock(return_value=0))
                lch._explain_failure = AsyncMock(return_value=explained)
                lch._any_active = AsyncMock(return_value=False)
                lch._sync_saves_after = AsyncMock()
                with patch("mudosd.launcher._unit_log", AsyncMock(return_value=[])), \
                        patch("mudosd.launcher._end_unit", AsyncMock()), patch.object(lch, "_write_game_file"):
                    await lch._wait("ea:wrc")
                failed = [c.args[1]["error"] for c in ctx.rpc.notify.call_args_list if c.args[0] == "game.failed"]
                if explained and not userquit:
                    self.assertEqual(failed, ["WRC could not start: Can't reach EA."])
                    ctx.db.record_play.assert_not_called()
                else:
                    self.assertEqual(failed, [])
                    ctx.db.record_play.assert_called_once()


class EditionMatchTest(unittest.TestCase):
    """UAT 2026-12-22: Xbox's edition titles find EA Play's game, and a sequel is not the original."""

    VAULT = tuple({"slug": s, "title": t} for s, t in (
        ("need-for-speed", "Need for Speed"), ("need-for-speed-payback", "Need for Speed™ Payback"),
        ("need-for-speed-heat", "Need for Speed™ Heat"), ("need-for-speed-rivals", "Need for Speed™ Rivals")))

    def match(self, title):
        from mudosd.providers.ea import EaProvider
        p = EaProvider.__new__(EaProvider)
        found = p._match_vault_entry(title, list(self.VAULT))
        return found and found["slug"]

    def test_an_edition_finds_its_game(self):
        self.assertEqual(self.match("Need for Speed™ Payback - Deluxe Edition"), "need-for-speed-payback")
        self.assertEqual(self.match("Need for Speed™ Heat Deluxe Edition"), "need-for-speed-heat")
        self.assertEqual(self.match("Need for Speed™ Payback"), "need-for-speed-payback")

    def test_titles_ea_writes_another_way(self):
        from mudosd.providers.ea import EaProvider
        p = EaProvider.__new__(EaProvider)
        vault = [{"slug": t, "title": t} for t in (
            "Battlefield 1", "Battlefield V", "Dragon Age 2", "Dragon Age™: Origins", "Dead Space™", "Dead Space™ (2008)",
            "Mass Effect™ (2007)", "Mass Effect™ 2 (2010)", "Mass Effect™ Legendary Edition", "Peggle® Nights",
            "STAR WARS™ Battlefront™", "STAR WARS™ Battlefront™ II", "The Sims™ 4", "MySims™: Cozy Bundle")]
        for title, want in (
            ("Battlefield™ 1 Revolution", "Battlefield 1"), ("Battlefield™ V Year 2 Edition", "Battlefield V"),
            ("Dragon Age™ II", "Dragon Age 2"), ("Dead Space", "Dead Space™"), ("Dead Space - 2008", "Dead Space™ (2008)"),
            ("Mass Effect™", "Mass Effect™ (2007)"), ("Mass Effect 2 (2010 Edition)", "Mass Effect™ 2 (2010)"),
            ("STAR WARS™ Battlefront™ II: Celebration Edition", "STAR WARS™ Battlefront™ II"),
            ("The Sims™ 4 EA Play Edition", "The Sims™ 4"), ("MySims™", "MySims™: Cozy Bundle"),
            ("Peggle®", None), ("Madden NFL 25", None),
        ):
            with self.subTest(title=title):
                found = p._match_vault_entry(title, vault)
                self.assertEqual(found and found["title"], want)

    def test_older_games_have_offers_of_another_kind(self):
        for offer in ("OFB-EAST:58738", "DR:225064100", "Origin.OFR.50.0002535"):
            self.assertEqual(parse_drop_game_offers({"editions": [{"checkoutId": offer}]}), [offer])
            self.assertEqual(parse_sal_game_offers({"data": {"game": {"slug": "g", "products": {"items": [{"originOfferId": offer}]}}}}),
                             ("g", [offer]))
        self.assertEqual(parse_drop_game_offers({"editions": [{"checkoutId": "SKU 1"}]}), [])

    def test_a_32_bit_game_finds_eas_client(self):
        from mudosd.providers.ea import EaProvider
        with tempfile.TemporaryDirectory() as tmp:
            home, proton = Path(tmp) / "home", Path(tmp) / "proton"
            p = EaProvider.__new__(EaProvider)
            p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home))
            p._give_client(proton)                       # no prefix yet: nothing to do
            there = home / ".local/share/maxima/wine/prefix/drive_c/windows/syswow64"
            there.mkdir(parents=True)
            (there / "conhost.exe").symlink_to(Path(tmp) / "gone.exe")
            source = proton / "files/lib/wine/i386-windows/conhost.exe"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"MZ")
            p._give_client(proton)
            self.assertEqual((there / "conhost.exe").read_bytes(), b"MZ")
            self.assertFalse((there / "conhost.exe").is_symlink())

    def test_another_game_of_the_series_is_not_the_first(self):
        self.assertIsNone(self.match("Need for Speed™ Hot Pursuit Remastered"))
        self.assertIsNone(self.match("Need for Speed Carbon"))

    def test_owned_games_match_the_same_way(self):
        from mudosd.providers.ea import EaProvider
        p = EaProvider.__new__(EaProvider)
        owned = [{"slug": "nfs", "name": "Need for Speed"}, {"slug": "nfs-payback", "name": "Need for Speed Payback"}]
        self.assertEqual(p._match_owned_game("Need for Speed™ Payback - Deluxe Edition", owned)["slug"], "nfs-payback")
