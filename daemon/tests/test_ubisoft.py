"""Unit tests for the Mudos-owned Ubisoft Connect provider (optima-cli v0.4.0)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.library import PARTNER_STATES, Library
from mudosd.paths import Paths
from mudosd.providers.base import ProviderError
from mudosd.providers.ubisoft import (
    _GP_TICKET_CACHE,
    UBISOFT_QUIET_WINDOWS,
    UbisoftProvider,
    _friendly_optima_error,
    _http_check_gamepass_ownership,
    parse_optima_install_line,
    parse_ubisoft_capture,
    parse_ubisoft_link_capture,
    parse_ubisoft_profiles_xbox,
    ubisoft_display_title,
)
from mudosd.rpc import RpcServer
from mudosd.runners import RunnerManager


class _FakeProc:
    def __init__(self, stdout_lines: list[bytes] | None = None, stderr: bytes = b"", returncode: int = 0) -> None:
        self._stdout_data = b"".join(stdout_lines or [])
        self._stderr_data = stderr
        self.returncode = returncode
        self.stdout = asyncio.StreamReader()
        if stdout_lines:
            for line in stdout_lines:
                self.stdout.feed_data(line)
        self.stdout.feed_eof()
        self.terminated = False
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout_data, self._stderr_data

    async def wait(self) -> int:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True


class _FakeLaunchHandle:
    def __init__(self, running_steps: int = 3) -> None:
        self._steps = running_steps
        self.stages: list[tuple[str, str]] = []
        self.revealed: list[tuple[str, ...]] = []

    def is_running(self) -> bool:
        if self._steps <= 0:
            return False
        self._steps -= 1
        return True

    def set_stage(self, stage: str, detail: str = "") -> None:
        self.stages.append((stage, detail))

    def reveal_launcher(self, patterns: tuple[str, ...]) -> None:
        self.revealed.append(patterns)


class UbisoftProviderTests(unittest.IsolatedAsyncioTestCase):
    def _make_env(self, td: str) -> tuple[Path, Context, UbisoftProvider]:
        root = Path(td)
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.jobs = JobQueue(ctx)
        ctx.runners = RunnerManager(ctx)
        provider = UbisoftProvider(ctx)
        ctx.library = Library(ctx, [provider])
        ctx.library.quiet = True
        return root, ctx, provider

    def _install_fake_optima(self, provider: UbisoftProvider) -> Path:
        bin_dir = provider.ctx.paths.home.parent / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        fake = bin_dir / "optima-cli"
        fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake.chmod(0o755)
        provider._optima = lambda: str(fake)
        return fake

    def test_parse_ubisoft_capture_and_link_parsers(self) -> None:
        nested = (
            "https://connect.ubisoft.com/logged-in.html?appId=123\n"
            + json.dumps({
                "url": "https://connect.ubisoft.com/logged-in.html",
                "loginData": {
                    "ticket": "tok-123",
                    "sessionId": "sid-456",
                    "profileId": "prof-1",
                    "userId": "user-1",
                    "nameOnPlatform": "UbiTester",
                    "expiration": "2099-01-01T00:00:00Z",
                    "rememberMeTicket": "rm-789",
                },
            })
        )
        parsed = parse_ubisoft_capture(nested)
        self.assertEqual(parsed["ticket"], "tok-123")
        self.assertEqual(parsed["sessionId"], "sid-456")
        self.assertEqual(parsed["userId"], "user-1")
        self.assertEqual(parsed["nameOnPlatform"], "UbiTester")
        self.assertEqual(parsed["rememberMeTicket"], "rm-789")

        direct = parse_ubisoft_capture(json.dumps({"ticket": "t2", "session_id": "s2"}))
        self.assertEqual(direct["ticket"], "t2")
        self.assertEqual(direct["sessionId"], "s2")
        self.assertEqual(parse_ubisoft_capture("not json")["ticket"], "")

        linked = parse_ubisoft_profiles_xbox({
            "profiles": [
                {"platformType": "uplay", "nameOnPlatform": "UbiHero"},
                {"platformType": "xbl", "nameOnPlatform": "XboxHero"},
            ]
        })
        self.assertEqual(linked, (True, "XboxHero", "UbiHero"))

        unlinked = parse_ubisoft_profiles_xbox({
            "profiles": [{"platformType": "uplay", "nameOnPlatform": "UbiSolo"}]
        })
        self.assertEqual(unlinked, (False, "", "UbiSolo"))
        self.assertEqual(parse_ubisoft_profiles_xbox({}), (None, "", ""))

        dom_linked = parse_ubisoft_link_capture(json.dumps({
            "text": "Linked accounts\nXbox\nXboxGamer\nUnlink\n"
        }))
        self.assertEqual(dom_linked, (True, "XboxGamer"))
        dom_unlinked = parse_ubisoft_link_capture(json.dumps({
            "text": "Linked accounts\nXbox\nLink\n"
        }))
        self.assertEqual(dom_unlinked, (False, ""))
        dom_portal_done = parse_ubisoft_link_capture(json.dumps({
            "text": "Your access is already granted\nIt seems you have already activated your access."
        }))
        self.assertEqual(dom_portal_done, (True, ""))

        self.assertEqual(
            parse_optima_install_line("  [500/1000 B] 0.00/0.00 GB — file.bin"),
            {"downloaded": 500, "total": 1000, "progress": 0.5, "stage": "Downloading…"},
        )
        self.assertEqual(
            parse_optima_install_line("[install] hash-checked 3 existing file(s)"),
            {"stage": "Verifying files…"},
        )

    async def test_sign_in_complete_writes_auth_toml_verifies_xbox_and_sign_out(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            self._install_fake_optima(provider)
            captured = json.dumps({
                "loginData": {
                    "ticket": "ubi-ticket",
                    "sessionId": "ubi-sid",
                    "profileId": "prof-42",
                    "userId": "user-42",
                    "nameOnPlatform": "UbiPlayer",
                    "expiration": "2099-01-01T00:00:00Z",
                    "rememberMeTicket": "rm-secret",
                }
            })

            async def fake_exec(*args, **kwargs):
                if "login" in args:
                    # Simulate optima-cli writing a partial auth.toml without remember_me_ticket
                    provider._write_optima_auth({
                        "ticket": "exchanged-ticket",
                        "session_id": "ubi-sid",
                        "profile_id": "prof-42",
                        "user_id": "user-42",
                        "name_on_platform": "UbiPlayer",
                        "expiration": "",
                        "remember_me_ticket": "",
                    })
                    return _FakeProc(returncode=0)
                return _FakeProc(returncode=0)

            profiles_resp = {
                "profiles": [
                    {"platformType": "uplay", "nameOnPlatform": "UbiPlayer"},
                    {"platformType": "xbl", "nameOnPlatform": "FlameXbox"},
                ]
            }
            with (
                patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}),
                patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                patch("mudosd.providers.ubisoft.asyncio.create_subprocess_exec", side_effect=fake_exec),
                patch("mudosd.providers.ubisoft._http_get_profiles", return_value=(200, profiles_resp)),
                patch("mudosd.providers.ubisoft._http_check_gamepass_ownership", return_value=(200, True)),
            ):
                await provider.sign_in_complete(captured)
                auth_toml = provider._optima_auth_path()
                self.assertTrue(auth_toml.is_file())
                self.assertEqual(stat.S_IMODE(auth_toml.stat().st_mode), 0o600)
                loaded = provider._load_optima_auth()
                self.assertEqual(loaded["ticket"], "exchanged-ticket")
                self.assertEqual(loaded["remember_me_ticket"], "rm-secret")

                acct = await provider.account()
                self.assertEqual(acct, {"name": "UbiPlayer"})
                status = await provider.xbox_link_status()
                self.assertTrue(status["linked"])
                self.assertTrue(status["known"])
                self.assertEqual(status["gamertag"], "FlameXbox")

                await provider.sign_out()
                self.assertFalse(provider.auth_file.exists())
                self.assertFalse(auth_toml.exists())
                self.assertIsNone(await provider.account())

    async def test_xbox_link_status_refresh_on_401_and_complete_xbox_link(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, ctx, provider = self._make_env(td)
            self._install_fake_optima(provider)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._write_optima_auth({
                    "ticket": "expired-ticket",
                    "session_id": "sid-1",
                    "profile_id": "p1",
                    "user_id": "u1",
                    "name_on_platform": "UbiOne",
                    "expiration": "",
                    "remember_me_ticket": "rm-1",
                })
                provider._save_auth({
                    "signedIn": True,
                    "username": "UbiOne",
                    "userId": "u1",
                    "xboxLinked": False,
                    "xboxGamertag": "",
                    "checkedAt": time.time() - 600,
                })
                ctx.db.sync_provider("xodus", [{
                    "key": "MSUBI1",
                    "title": "Assassin's Creed Valhalla",
                    "platform": "windows",
                    "installed": False,
                    "extra": {"partnerLauncher": "ubisoft"},
                }])

                calls: list[tuple[str, ...]] = []

                async def fake_exec(*args, **kwargs):
                    calls.append(tuple(str(a) for a in args))
                    if "refresh" in args:
                        provider._write_optima_auth({
                            "ticket": "fresh-ticket",
                            "session_id": "sid-2",
                            "profile_id": "p1",
                            "user_id": "u1",
                            "name_on_platform": "UbiOne",
                            "expiration": "2099-01-01T00:00:00Z",
                            "remember_me_ticket": "rm-2",
                        })
                    return _FakeProc(returncode=0)

                responses = [
                    (401, None),
                    (200, {"profiles": [{"platformType": "uplay", "nameOnPlatform": "UbiOne"}, {"platformType": "xbl", "nameOnPlatform": "LinkedGT"}]}),
                ]
                with (
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft.asyncio.create_subprocess_exec", side_effect=fake_exec),
                    patch("mudosd.providers.ubisoft._http_get_profiles", side_effect=responses),
                    patch("mudosd.providers.ubisoft._http_check_gamepass_ownership", return_value=(200, True)),
                ):
                    result = await ctx.library.rpc_complete_xbox_link("ubisoft", "{}")
                self.assertTrue(any("refresh" in c for c in calls))
                self.assertTrue(result["linked"])
                self.assertEqual(result["gamertag"], "LinkedGT")
                self.assertTrue(PARTNER_STATES["xodus:MSUBI1"]["partnerXboxLinked"])

    async def test_headless_game_pass_install_dedup_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, ctx, provider = self._make_env(td)
            self._install_fake_optima(provider)
            install_root = Path(td) / "games"
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._write_optima_auth({
                    "ticket": "ok",
                    "session_id": "s",
                    "profile_id": "p",
                    "user_id": "u",
                    "name_on_platform": "UbiPlayer",
                    "expiration": "",
                    "remember_me_ticket": "rm",
                })
                provider._save_auth({
                    "signedIn": True,
                    "username": "UbiPlayer",
                    "userId": "u",
                    "xboxLinked": True,
                    "xboxGamertag": "XB",
                    "checkedAt": time.time(),
                })
                ctx.db.sync_provider("xodus", [{
                    "key": "9NUBI001",
                    "title": "Far Cry 5 (PC)",
                    "platform": "windows",
                    "installed": False,
                    "extra": {"partnerLauncher": "ubisoft"},
                }])
                ctx.library.update_partners()
                self.assertTrue(PARTNER_STATES["xodus:9NUBI001"]["partnerNativeInstall"])

                owned_json = json.dumps([
                    {"product_id": 1803, "name": "Far Cry 5", "installable": True}
                ]).encode("utf-8")

                async def fake_exec(*args, **kwargs):
                    if "list-games" in args:
                        return _FakeProc(stdout_lines=[owned_json], returncode=0)
                    if "install" in args:
                        dest = Path(args[args.index("--path") + 1])
                        dest.mkdir(parents=True, exist_ok=True)
                        (dest / "FarCry5.exe").write_bytes(b"MZ" + b"\x00" * 32)
                        return _FakeProc(
                            stdout_lines=[
                                b"[install] requesting ownership token...\n",
                                b"  [500/1000 B] 0.00/0.00 GB - file\n",
                                b"  [1000/1000 B] 0.00/0.00 GB - done\n",
                                b"Installed Far Cry 5\n",
                            ],
                            returncode=0,
                        )
                    return _FakeProc(returncode=0)

                ctx.jobs.start()
                self.addCleanup(lambda: ctx.jobs._runner and ctx.jobs._runner.cancel())
                with (
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft.asyncio.create_subprocess_exec", side_effect=fake_exec),
                ):
                    queued = ctx.library.rpc_install("xodus:9NUBI001")
                    job_id = queued["id"]
                    job = None
                    for _ in range(400):   # up to 20 s: 5 s ran out under the full suite's load
                        job = next((j for j in ctx.jobs.jobs if j.id == job_id), None)
                        if job and job.state in ("done", "failed"):
                            break
                        await asyncio.sleep(0.05)
                    self.assertIsNotNone(job)
                    self.assertEqual(job.state, "done", job.error)
                    self.assertEqual(job.progress, 1.0)

                    # Deduplication links xodus entry to installed ubisoft:1803 without managedInstall.
                    self.assertEqual(PARTNER_STATES["xodus:9NUBI001"].get("partnerGameId"), "ubisoft:1803")
                    self.assertTrue(PARTNER_STATES["ubisoft:1803"].get("gamePass"))
                    bgame = ctx.db.game("ubisoft:1803")
                    self.assertIsNotNone(bgame)
                    self.assertFalse(bgame["extra"].get("managedInstall", False))
                    inst_dir = Path(bgame["install_path"])
                    self.assertTrue(inst_dir.is_dir())

                    # Mudos-owned uninstall deletes files and drops installed state.
                    await provider.uninstall(bgame)
                    self.assertFalse(inst_dir.exists())
                    self.assertEqual(provider._load_installed(), {})
                    _ = install_root

    async def test_uninstall_removes_only_a_library_game_folder(self) -> None:
        """P2-18: a bad recorded path or a registry InstallDir is refused."""
        with tempfile.TemporaryDirectory() as td:
            root, ctx, provider = self._make_env(td)
            keep = root / "home/Documents"
            keep.mkdir(parents=True)
            (keep / "letter.txt").write_text("x")
            outside = root / "elsewhere/Game"
            outside.mkdir(parents=True)
            for bad in (keep, outside, ctx.paths.install_root("ubisoft"), ctx.paths.games):
                with self.subTest(path=bad), self.assertRaises(ProviderError):
                    await provider.uninstall({"key": "1", "install_path": str(bad)})
            self.assertTrue((keep / "letter.txt").exists())
            self.assertTrue(outside.exists())
            game = ctx.paths.install_root("ubisoft") / "Far Cry"
            game.mkdir(parents=True)
            await provider.uninstall({"key": "1", "install_path": str(game)})
            self.assertFalse(game.exists())
            connect = provider.connect_prefix / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/games/AC"
            connect.mkdir(parents=True)
            await provider.uninstall({"key": "2", "install_path": str(connect)})
            self.assertFalse(connect.exists())

    async def test_client_runtime_sign_in_and_safe_close(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            self._install_fake_optima(provider)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._save_auth({"signedIn": True, "username": "UbiUser"})
                info = await provider.client()
                self.assertEqual(info["name"], "Ubisoft Connect runtime")
                self.assertFalse(info["signedIn"])

                exe = provider.connect_prefix / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
                dat = provider.connect_prefix / "drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher/ConnectSecureStorage.dat"

                stages: list[tuple[str, str]] = []
                setup_calls: list[tuple[str, ...]] = []

                async def fake_exec(*args, **kwargs):
                    setup_calls.append(tuple(str(a) for a in args))
                    if "setup" in args:
                        exe.parent.mkdir(parents=True, exist_ok=True)
                        exe.write_bytes(b"MZ")
                    return _FakeProc(returncode=0)

                with (
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft.asyncio.create_subprocess_exec", side_effect=fake_exec),
                ):
                    spec = await provider.client_sign_in(on_stage=lambda s, d="": stages.append((s, d)))
                self.assertTrue(any("setup" in c for c in setup_calls))
                self.assertTrue(stages)
                self.assertEqual(spec.argv[-2:], ["connect", "signin"])
                self.assertEqual(spec.env["PROTON_USE_XALIA"], "0")
                self.assertTrue(spec.pointer)

                dat.parent.mkdir(parents=True, exist_ok=True)
                dat.write_bytes(b"token-bytes")
                self.assertTrue(provider.client_ready())
                self.assertTrue((await provider.client())["signedIn"])

                with patch.object(provider, "_upc_running", return_value=False):
                    await provider.client_close()

    async def test_launch_spec_quiet_windows_proton_override_and_reveal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, ctx, provider = self._make_env(td)
            self._install_fake_optima(provider)
            compat = ctx.runners.user_compat_dir
            pdir = compat / "GE-Proton11-20-x86_64"
            pdir.mkdir(parents=True)
            (pdir / "proton").write_text("#!/bin/sh\n", encoding="utf-8")

            game_dir = Path(td) / "installed-game"
            game_dir.mkdir(parents=True)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._save_installed({"1803": {"path": str(game_dir), "title": "Far Cry 5"}})
                ctx.db.sync_provider("ubisoft", [{
                    "key": "1803",
                    "title": "Far Cry 5",
                    "platform": "windows",
                    "installed": True,
                    "install_path": str(game_dir),
                    "extra": {"ubisoftId": "1803"},
                }])
                ctx.runners.rpc_set_game("ubisoft:1803", proton="GE-Proton11-20-x86_64")
                game = ctx.db.game("ubisoft:1803")

                with (
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft.proton_path", return_value="/old/proton"),
                ):
                    spec = await provider.launch(game)
                self.assertEqual(spec.quiet_windows, UBISOFT_QUIET_WINDOWS)
                self.assertEqual(spec.argv[-4:], ["launch", "1803", "--path", str(game_dir)])
                ctx.runners.apply_to_spec(game, spec)
                self.assertEqual(spec.env["PROTONPATH"], str(pdir))
                self.assertEqual(spec.env["OPTIMA_PROTON"], str(pdir))
                self.assertEqual(spec.env["OPTIMA_CONNECT_PROTON"], str(pdir))

                handle = _FakeLaunchHandle(running_steps=2)
                await spec.background_task(handle)
                self.assertEqual(handle.revealed, [UBISOFT_QUIET_WINDOWS])
                self.assertIn("Sign in to Ubisoft Connect…", handle.stages[0][0])

    async def test_xbox_profile_linked_without_gamepass_activation_reports_unlinked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, ctx, provider = self._make_env(td)
            self._install_fake_optima(provider)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._write_optima_auth({
                    "ticket": "valid-ticket",
                    "session_id": "sid-1",
                    "profile_id": "p1",
                    "user_id": "u1",
                    "name_on_platform": "cleanshirtuk2",
                    "expiration": "2099-01-01T00:00:00Z",
                    "remember_me_ticket": "rm-1",
                })
                provider._save_auth({
                    "signedIn": True,
                    "username": "cleanshirtuk2",
                    "userId": "u1",
                    "xboxLinked": None,
                    "xboxGamertag": "",
                    "checkedAt": 0.0,
                })
                ctx.db.sync_provider("xodus", [{
                    "key": "9NN1M88HL5M6",
                    "title": "Assassin's Creed 2",
                    "platform": "windows",
                    "installed": False,
                    "extra": {"partnerLauncher": "ubisoft"},
                }])
                profiles_resp = {
                    "profiles": [
                        {"platformType": "uplay", "nameOnPlatform": "cleanshirtuk2"},
                        {"platformType": "xbl", "nameOnPlatform": "LostBass3165"},
                    ]
                }
                with (
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft._http_get_profiles", return_value=(200, profiles_resp)),
                    patch("mudosd.providers.ubisoft._http_check_gamepass_ownership", return_value=(200, False)),
                ):
                    status = await provider.xbox_link_status()
                ctx.library.update_partners()
                self.assertFalse(status["linked"])
                self.assertTrue(status["known"])
                self.assertEqual(status["gamertag"], "LostBass3165")
                self.assertEqual(status["linkUrl"], "https://gamepass.ubisoft.com")
                self.assertFalse(PARTNER_STATES["xodus:9NN1M88HL5M6"]["partnerXboxLinked"])

                # Simulate user completing activation on gamepass.ubisoft.com.
                provider._catalogue_cache = (time.monotonic(), [{"product_id": 1803, "name": "Far Cry 5"}])
                with (
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft._http_get_profiles", return_value=(200, profiles_resp)),
                    patch("mudosd.providers.ubisoft._http_check_gamepass_ownership", return_value=(200, True)),
                ):
                    done = await ctx.library.rpc_complete_xbox_link("ubisoft", "{}")
                self.assertTrue(done["linked"])
                self.assertEqual(provider._catalogue_cache[1], [])
                self.assertTrue(PARTNER_STATES["xodus:9NN1M88HL5M6"]["partnerXboxLinked"])

    def test_gamepass_ticket_cache_and_401_eviction(self) -> None:
        _GP_TICKET_CACHE.clear()
        try:
            with (
                patch("mudosd.providers.ubisoft._http_exchange_gamepass_ticket", return_value=(200, "gp-1", 300.0)) as ex_mock,
                patch("mudosd.providers.ubisoft._http_probe_gamepass_ownership", return_value=(200, False)) as probe_mock,
            ):
                self.assertEqual(_http_check_gamepass_ownership("src-1"), (200, False))
                self.assertEqual(_http_check_gamepass_ownership("src-1"), (200, False))
                self.assertEqual(ex_mock.call_count, 1)
                self.assertEqual(probe_mock.call_count, 2)

            with (
                patch("mudosd.providers.ubisoft._http_exchange_gamepass_ticket", return_value=(200, "gp-2", 300.0)) as ex_mock,
                patch("mudosd.providers.ubisoft._http_probe_gamepass_ownership", return_value=(401, None)),
            ):
                self.assertEqual(_http_check_gamepass_ownership("src-1"), (401, None))
                self.assertEqual(ex_mock.call_count, 0)  # used cached gp-1, evicted on 401
                self.assertNotIn("src-1", _GP_TICKET_CACHE)
        finally:
            _GP_TICKET_CACHE.clear()

    async def test_complete_xbox_link_throttles_and_429_backs_off(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _, provider = self._make_env(td)
            self._install_fake_optima(provider)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._write_optima_auth({
                    "ticket": "valid-ticket",
                    "session_id": "sid-1",
                    "profile_id": "p1",
                    "user_id": "u1",
                    "name_on_platform": "cleanshirtuk2",
                    "expiration": "2099-01-01T00:00:00Z",
                    "remember_me_ticket": "rm-1",
                })
                provider._save_auth({
                    "signedIn": True,
                    "username": "cleanshirtuk2",
                    "userId": "u1",
                    "xboxLinked": False,
                    "xboxGamertag": "LostBass3165",
                    "checkedAt": time.time(),
                })
                profiles_resp = {
                    "profiles": [
                        {"platformType": "uplay", "nameOnPlatform": "cleanshirtuk2"},
                        {"platformType": "xbl", "nameOnPlatform": "LostBass3165"},
                    ]
                }
                with (
                    patch("mudosd.providers.ubisoft._http_get_profiles", return_value=(200, profiles_resp)) as prof_mock,
                    patch("mudosd.providers.ubisoft._http_check_gamepass_ownership", return_value=(200, False)),
                ):
                    await provider.complete_xbox_link(json.dumps({"text": "Loading..."}))
                    await provider.complete_xbox_link(json.dumps({"text": "Still loading..."}))
                    self.assertEqual(prof_mock.call_count, 1)

                # DOM completion bypasses throttle immediately.
                with (
                    patch("mudosd.providers.ubisoft._http_get_profiles", return_value=(200, profiles_resp)) as prof_mock,
                    patch("mudosd.providers.ubisoft._http_check_gamepass_ownership", return_value=(429, None)),
                    patch.object(provider, "_run_optima") as optima_mock,
                ):
                    await provider.complete_xbox_link(json.dumps({"text": "Your access is already granted"}))
                    self.assertEqual(prof_mock.call_count, 1)
                    optima_mock.assert_not_called()
                    self.assertGreater(provider._rate_limit_until, time.monotonic())

                # During cooldown, subsequent REST checks are skipped.
                with patch("mudosd.providers.ubisoft._http_get_profiles") as prof_mock:
                    self.assertEqual(await provider._fetch_xbox_link_rest(), (None, "", ""))
                    prof_mock.assert_not_called()

        msg = _friendly_optima_error(
            'ticket exchange returned 429 Too Many Requests: {"errorCode":1100,"message":"Too many calls per profile."}',
            1,
        )
        self.assertIn("429", msg)
        self.assertIn("15 minutes", msg)

    async def test_catalogue_disk_cache_and_resolve_without_list_games(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, ctx, provider = self._make_env(td)
            self._install_fake_optima(provider)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._save_auth({"signedIn": True, "username": "UbiPlayer"})
                owned = [{"product_id": 4, "name": "Assassin's Creed 2", "installable": True}]
                provider._save_cached_catalogue(owned)

                # Fresh provider instance reads catalogue.json without calling optima-cli list-games.
                fresh = UbisoftProvider(ctx)
                self._install_fake_optima(fresh)
                with patch.object(fresh, "_run_optima") as run_mock:
                    items = await fresh._list_owned_games()
                    self.assertEqual(items, owned)
                    run_mock.assert_not_called()

                    pid, title = await fresh._resolve_product({
                        "provider": "xodus",
                        "key": "9NN1M88HL5M6",
                        "title": "Assassin's Creed 2",
                        "extra": {"partnerLauncher": "ubisoft"},
                    })
                    self.assertEqual((pid, title), (4, "Assassin's Creed 2"))
                    run_mock.assert_not_called()

                # Static UBISOFT_GAME_IDS map also resolves without list-games when cache is empty.
                await fresh.sign_out()
                self.assertFalse(fresh.catalogue_file.exists())
                with patch.object(fresh, "_run_optima") as run_mock:
                    pid, _ = await fresh._resolve_product({
                        "provider": "xodus",
                        "key": "9NN1M88HL5M6",
                        "title": "Assassin's Creed 2",
                        "extra": {"partnerLauncher": "ubisoft"},
                    })
                    self.assertEqual(pid, 4)
                    run_mock.assert_not_called()

                # During active 429 cooldown, install() fails fast without spawning optima-cli.
                fresh._save_auth({"signedIn": True, "username": "UbiPlayer"})
                fresh._rate_limit_until = time.monotonic() + 120.0
                from mudosd.providers.base import ProviderError
                with (
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft.asyncio.create_subprocess_exec") as exec_mock,
                ):
                    with self.assertRaises(ProviderError) as cm:
                        await fresh.install({"provider": "xodus", "key": "9NN1M88HL5M6", "title": "Assassin's Creed 2"}, None)
                    self.assertIn("429", str(cm.exception))
                    exec_mock.assert_not_called()

    def test_demux_codenames_get_store_titles(self) -> None:
        # The eight codenames seen in a real catalogue.json (dev.16 console).
        seen = {
            46: "Far Cry 03", 273: "Assassin's Creed 07", 420: "Far Cry 05", 1651: "Assassin's Creed 12",
            1847: "Assassin's Creed 13", 1848: "Assassin's Creed 14", 1875: "Assassin's Creed 15",
            3353: "watch_dogs03",
        }
        titles = {pid: ubisoft_display_title(pid, name) for pid, name in seen.items()}
        self.assertEqual(titles[46], "Far Cry 3")
        self.assertEqual(titles[420], "Far Cry 4")
        self.assertEqual(titles[1875], "Assassin's Creed Syndicate")
        self.assertEqual(titles[3353], "Watch Dogs: Legion")
        for pid, title in titles.items():
            self.assertNotRegex(title, r"\d{2}$", f"{pid} still a codename: {title}")
        # Proper names are kept, even for a mapped ID; unknown codenames are left alone.
        self.assertEqual(ubisoft_display_title(1875, "Assassin's Creed® Syndicate Gold"), "Assassin's Creed® Syndicate Gold")
        self.assertEqual(ubisoft_display_title(5059, "Assassin's Creed® Odyssey"), "Assassin's Creed® Odyssey")
        self.assertEqual(ubisoft_display_title(99999, "Some Game 04"), "Some Game 04")
        self.assertEqual(ubisoft_display_title("x", "Far Cry 03"), "Far Cry 03")
        self.assertEqual(ubisoft_display_title(273, ""), "Assassin's Creed IV Black Flag")

    async def test_catalogue_and_resolve_use_store_titles_for_codenames(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _ctx, provider = self._make_env(td)
            self._install_fake_optima(provider)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._save_auth({"signedIn": True, "username": "UbiPlayer"})
                provider._save_cached_catalogue([
                    {"product_id": 1875, "name": "Assassin's Creed 15", "installable": True},
                    {"product_id": 3353, "name": "watch_dogs03", "installable": True},
                    {"product_id": 2688, "name": "WATCH_DOGS® 2", "installable": True},
                ])
                with patch.object(provider, "_run_optima") as run_mock:
                    titles = sorted(e["title"] for e in await provider.catalogue())
                    self.assertEqual(titles, ["Assassin's Creed Syndicate", "WATCH_DOGS® 2", "Watch Dogs: Legion"])
                    # A Game Pass title named properly matches the codenamed product.
                    pid, title = await provider._resolve_product(
                        {"provider": "xodus", "key": "9P4D0K92BM7V", "title": "Watch Dogs: Legion"})
                    self.assertEqual((pid, title), (3353, "Watch Dogs: Legion"))
                    run_mock.assert_not_called()

    async def test_drive_launch_keeps_gamepad_when_game_runs_and_restores_after_signin(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            _, _ctx, provider = self._make_env(td)

            class FakeHandle:
                def __init__(self) -> None:
                    self.revealed: list[tuple[str, ...]] = []
                    self.restored = 0
                    self.stages: list[tuple[str, str]] = []

                def is_running(self) -> bool:
                    return True

                def set_stage(self, stage: str, detail: str = "") -> None:
                    self.stages.append((stage, detail))

                def reveal_launcher(self, patterns: tuple[str, ...] = ()) -> None:
                    self.revealed.append(patterns)

                def restore_gamepad(self) -> None:
                    self.restored += 1

            # Game already running: never reveals launcher / switches to KB/M even if unsigned.
            handle = FakeHandle()
            with (patch.object(provider, "_game_process_running", return_value=True),
                  patch.object(provider, "client_signed_in", return_value=False)):
                await provider._drive_launch(handle, td, "Riders Republic", {"ridersrepublic.exe"})
            self.assertEqual(handle.revealed, [])
            self.assertEqual(handle.restored, 0)

            # Unsigned first -> reveals launcher; once game starts -> restores gamepad mode.
            handle2 = FakeHandle()
            running_seq = iter([False, True])
            with (patch.object(provider, "_game_process_running", side_effect=lambda *_: next(running_seq)),
                  patch.object(provider, "client_signed_in", return_value=False),
                  patch("mudosd.providers.ubisoft.asyncio.sleep", return_value=None)):
                await provider._drive_launch(handle2, td, "Riders Republic", {"ridersrepublic.exe"})
            self.assertEqual(len(handle2.revealed), 1)
            self.assertEqual(handle2.restored, 1)


def _field(number: int, value: bytes | int) -> bytes:
    def varint(n: int) -> bytes:
        out = b""
        while n > 0x7F:
            out += bytes([n & 0x7F | 0x80])
            n >>= 7
        return out + bytes([n])
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    return varint(number << 3 | 2) + varint(len(value)) + value


def connect_login(**entries: bytes) -> bytes:
    """A ConnectSecureStorage.dat laid out as Connect 175 writes it."""
    body = b"".join(_field(1, _field(1, name.encode()) + _field(2, _field(1, 1) + _field(3, value)))
                    for name, value in entries.items())
    return _field(1, _field(1, _field(1, b"c" * 36) + _field(2, body)))


class UbisoftConnectTicketTests(unittest.IsolatedAsyncioTestCase):
    """B36: a login Ubisoft refused keeps its file, without the ticket."""

    LIVE = connect_login(SessionInfo=b"s" * 5248, RememberMeTicket=b"t" * 1112)
    DEAD = connect_login(SessionInfo=b"s" * 5248)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        self.provider = UbisoftProvider(Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket)))
        exe = self.provider.connect_prefix / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        self.storage = (self.provider.connect_prefix
                        / "drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher/ConnectSecureStorage.dat")
        self.storage.parent.mkdir(parents=True)

    def signed_in(self, data: bytes) -> bool:
        self.storage.write_bytes(data)
        return self.provider.client_signed_in()

    def test_the_fixtures_match_the_sizes_on_the_deck(self):
        self.assertEqual((len(self.LIVE), len(self.DEAD)), (6460, 5319))

    def test_signed_in_means_a_ticket(self):
        self.assertTrue(self.signed_in(self.LIVE))
        self.assertTrue(self.signed_in(connect_login(RememberMeTicket=b"t", SessionInfo=b"s")))
        self.assertFalse(self.signed_in(self.DEAD))
        self.assertFalse(self.signed_in(connect_login(SessionInfo=b"s", RememberMeTicket=b"")))
        self.assertFalse(self.signed_in(b""))

    def test_a_file_not_understood_still_counts(self):
        for data in (b"token-bytes", self.DEAD[:-9], b"\x00" * 40, b"\xff" * 40, connect_login(Other=b"x"),
                     _field(1, 7), _field(1, _field(1, _field(2, 7)))):
            self.assertTrue(self.signed_in(data), data[:20])
        self.storage.write_bytes(self.DEAD)
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            self.assertTrue(self.provider.client_signed_in())

    async def test_signing_in_again_moves_a_dead_login_aside(self):
        self.storage.write_bytes(self.DEAD)
        self.provider._optima = lambda: "/usr/bin/optima-cli"
        self.provider.available = AsyncMock(return_value=(True, ""))
        spec = await self.provider.client_sign_in()
        self.assertFalse(self.storage.exists())
        self.assertIsNotNone(spec.background_task)

    async def _stages(self, before: bytes, during: bytes | None, clock) -> list[str]:
        self.storage.write_bytes(before)
        signed_in = self.provider.client_signed_in()
        if during is None:
            self.storage.unlink()
        else:
            self.storage.write_bytes(during)
        stages: list[str] = []
        ticks = iter([True] * (len(clock) - 1) + [False])
        handle = Mock(is_running=lambda: next(ticks), set_stage=lambda stage, _detail="": stages.append(stage))
        with (patch.object(self.provider, "_game_process_running", return_value=False),
              patch("mudosd.providers.ubisoft.time.monotonic", side_effect=clock),
              patch("mudosd.providers.ubisoft.asyncio.sleep", AsyncMock())):
            await self.provider._drive_launch(handle, "/g", "Riders Republic", set(), signed_in)
        return stages

    async def test_a_dead_login_shows_the_sign_in_at_once(self):
        self.assertEqual(await self._stages(self.DEAD, self.DEAD, [0, 1]), ["Sign in to Ubisoft Connect…"])

    async def test_a_ticket_being_replaced_as_connect_starts_is_not_a_sign_out(self):
        self.assertEqual(await self._stages(self.LIVE, self.DEAD, [0, 1, 44]), [])

    async def test_a_login_removed_during_the_launch_shows_the_sign_in(self):
        self.assertEqual(await self._stages(self.LIVE, None, [0, 1]), ["Sign in to Ubisoft Connect…"])

    async def test_a_signed_in_connect_that_starts_nothing_is_shown_after_45_s(self):
        self.assertEqual(await self._stages(self.LIVE, self.LIVE, [0, 44, 46]), ["Waiting for Riders Republic…"])


class UbisoftStaleConnectLoginTests(unittest.IsolatedAsyncioTestCase):
    """A saved Connect login that no longer works (single-use token) is set
    aside when the player signs the runtime in again, and comes back if no
    new login is saved."""

    def setUp(self):
        import tempfile
        self.td = tempfile.mkdtemp()
        root = Path(self.td)
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.provider = UbisoftProvider(self.ctx)
        exe = self.provider.connect_prefix / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        self.storage = (self.provider.connect_prefix
                        / "drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher/ConnectSecureStorage.dat")
        self.storage.parent.mkdir(parents=True)
        self.storage.write_bytes(b"old-token" * 10)
        self.provider._optima = lambda: "/usr/bin/optima-cli"
        self.provider.available = AsyncMock(return_value=(True, ""))

    async def _sign_in(self, seeded=False):
        from mudosd import seed_accounts
        with patch.object(seed_accounts, "apply_seeded_runtime", AsyncMock(return_value=seeded)):
            return await self.provider.client_sign_in()

    async def test_signing_in_again_sets_the_saved_login_aside(self):
        self.assertTrue(self.provider.client_signed_in())
        spec = await self._sign_in()
        self.assertEqual(spec.argv[1:], ["connect", "signin"])
        # `connect signin` now opens Connect's login instead of doing nothing.
        self.assertFalse(self.storage.exists())
        self.assertFalse(self.provider.client_signed_in())
        self.assertIsNotNone(spec.after_exit)
        # A new login saved: the old one is gone for good.
        self.storage.write_bytes(b"new-token" * 10)
        await spec.after_exit()
        self.assertEqual(self.storage.read_bytes(), b"new-token" * 10)
        self.assertEqual(list(self.storage.parent.glob("*.mudos-stale")), [])

    async def test_closing_without_signing_in_restores_the_old_login(self):
        spec = await self._sign_in()
        await spec.after_exit()
        self.assertEqual(self.storage.read_bytes(), b"old-token" * 10)

    async def test_a_seeded_login_is_left_alone(self):
        spec = await self._sign_in(seeded=True)
        self.assertTrue(self.storage.exists())
        self.assertIsNone(spec.after_exit)

    async def test_client_offers_signing_in_again(self):
        self.provider.account = AsyncMock(return_value={"name": "player"})
        client = await self.provider.client()
        self.assertTrue(client["signedIn"])
        self.assertTrue(client["canSignInAgain"])

class UbisoftLoginFormFocusTests(unittest.IsolatedAsyncioTestCase):
    """Connect's login form takes keys only after a click: once its main
    window shows, the email field is clicked and the shell opens the keyboard."""

    async def test_clicks_the_email_field_of_the_main_window_then_asks_for_the_keyboard(self):
        from types import SimpleNamespace

        from mudosd.providers import ubisoft
        provider = UbisoftProvider.__new__(UbisoftProvider)
        notes = []
        provider.ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda m, p: notes.append((m, p))))
        provider._connect_storage = list
        handle = SimpleNamespace(is_running=lambda: True, session_env={"DISPLAY": ":0"},
                                 game_id="system:ubisoft-client")
        calls = []

        async def run(argv, env=None, timeout=None):
            calls.append(argv)
            if argv[1] == "search":
                return "11\n12\n"
            if argv[1] == "getwindowgeometry":
                return "WINDOW=11\nWIDTH=534\nHEIGHT=314\n" if argv[-1] == "11" else "WINDOW=12\nWIDTH=1280\nHEIGHT=720\n"
            return ""
        with patch.object(ubisoft.shutil, "which", return_value="/usr/bin/xdotool"), \
             patch.object(ubisoft.procutil, "run", side_effect=run), \
             patch.object(ubisoft.asyncio, "sleep", AsyncMock()):
            await provider._focus_login_form(handle)
        click = [c for c in calls if c[1] == "mousemove"]
        self.assertEqual(click, [["xdotool", "mousemove", "--window", "12", "640", "220", "click", "1"]])
        self.assertEqual(notes, [("launcher.keyboard", {"gameId": "system:ubisoft-client"})])

    async def test_tab_clicks_the_next_login_field(self):
        from types import SimpleNamespace

        from mudosd.providers import ubisoft
        provider = UbisoftProvider.__new__(UbisoftProvider)
        provider._connect_storage = list
        handle = SimpleNamespace(is_running=lambda: True)
        provider._login_form = ({"DISPLAY": ":0"}, "12", 1280, 720, 0, handle)
        run = AsyncMock(return_value="")
        with patch.object(ubisoft.procutil, "run", run):
            self.assertTrue(await provider.client_next_field())             # email -> password
            self.assertTrue(await provider.client_next_field())             # password -> email
            self.assertTrue(await provider.client_next_field(backwards=True))
        clicks = [c.args[0][4:6] for c in run.await_args_list]
        self.assertEqual(clicks, [["640", "324"], ["640", "220"], ["640", "324"]])

    async def test_tab_without_a_login_form_is_a_real_tab(self):
        from types import SimpleNamespace

        from mudosd.providers import ubisoft
        provider = UbisoftProvider.__new__(UbisoftProvider)
        provider._connect_storage = list
        run = AsyncMock(side_effect=AssertionError("clicked"))
        with patch.object(ubisoft.procutil, "run", run):
            self.assertFalse(await provider.client_next_field())            # never clicked
            provider._login_form = ({}, "12", 1280, 720, 0, SimpleNamespace(is_running=lambda: False))
            self.assertFalse(await provider.client_next_field())            # Connect closed
            self.assertIsNone(provider._login_form)
            provider._login_form = ({}, "12", 1280, 720, 0, SimpleNamespace(is_running=lambda: True))
            provider._connect_storage = lambda: [Path("x")]                 # signed in meanwhile
            self.assertFalse(await provider.client_next_field())

    async def test_signed_in_meanwhile_clicks_nothing(self):
        from types import SimpleNamespace

        from mudosd.providers import ubisoft
        provider = UbisoftProvider.__new__(UbisoftProvider)
        provider.ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda m, p: self.fail("notified")))
        provider._connect_storage = lambda: [Path("x")]
        handle = SimpleNamespace(is_running=lambda: True, session_env={}, game_id="g")
        with patch.object(ubisoft.shutil, "which", return_value="/usr/bin/xdotool"), \
             patch.object(ubisoft, "_connect_login_window", AsyncMock(return_value=("12", 1280, 720))), \
             patch.object(ubisoft.procutil, "run", AsyncMock(side_effect=AssertionError("clicked"))), \
             patch.object(ubisoft.asyncio, "sleep", AsyncMock()):
            await provider._focus_login_form(handle)

    async def test_only_a_fresh_sign_in_gets_the_helper(self):
        import tempfile as _tf
        root = Path(_tf.mkdtemp())
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        provider = UbisoftProvider(Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket)))
        exe = provider.connect_prefix / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        provider._optima = lambda: "/usr/bin/optima-cli"
        provider.available = AsyncMock(return_value=(True, ""))
        from mudosd import seed_accounts
        with patch.object(seed_accounts, "apply_seeded_runtime", AsyncMock(return_value=False)):
            self.assertIsNotNone((await provider.client_sign_in()).background_task)
        with patch.object(seed_accounts, "apply_seeded_runtime", AsyncMock(return_value=True)):
            self.assertIsNone((await provider.client_sign_in()).background_task)


class UbisoftDownloadRetryTests(unittest.IsolatedAsyncioTestCase):
    """P18: a download that met a passing network fault tries again."""
    _make_env = UbisoftProviderTests._make_env
    _install_fake_optima = UbisoftProviderTests._install_fake_optima

    async def _install(self, first_failure: bytes) -> tuple[list[str], Exception | None]:
        from mudosd import netretry
        from mudosd.jobs import Job
        with tempfile.TemporaryDirectory() as td:
            _, _ctx, provider = self._make_env(td)
            self._install_fake_optima(provider)
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(td) / "xdg")}):
                provider._write_optima_auth({"ticket": "ok", "session_id": "s", "profile_id": "p", "user_id": "u",
                                             "name_on_platform": "UbiPlayer", "expiration": "",
                                             "remember_me_ticket": "rm"})
                provider._save_auth({"signedIn": True, "username": "UbiPlayer", "userId": "u",
                                     "xboxLinked": True, "xboxGamertag": "XB", "checkedAt": time.time()})
                tries: list[str] = []
                stages: list[str] = []

                async def fake_exec(*args, **kwargs):
                    if "install" in args:
                        tries.append("install")
                        if len(tries) == 1:
                            return _FakeProc(stdout_lines=[first_failure], returncode=1)
                        dest = Path(args[args.index("--path") + 1])
                        dest.mkdir(parents=True, exist_ok=True)
                        return _FakeProc(stdout_lines=[b"Installed Far Cry 5\n"], returncode=0)
                    return _FakeProc(returncode=0)
                job = Job(kind="install", game_id="ubisoft:1803", title="Far Cry 5")
                real_update = job.update
                job.update = lambda **kw: (stages.append(str(kw.get("stage") or "")), real_update(**kw))[1]
                err = None
                with (
                    patch.object(netretry, "PAUSES", (0.0, 0.0)),
                    patch("mudosd.providers.ubisoft.umu_run", return_value="/usr/bin/umu-run"),
                    patch("mudosd.providers.ubisoft.asyncio.create_subprocess_exec", side_effect=fake_exec),
                    patch.object(provider, "_resolve_product", AsyncMock(return_value=(1803, "Far Cry 5"))),
                ):
                    try:
                        await provider.install({"id": "ubisoft:1803", "title": "Far Cry 5"}, job,
                                               install_root=Path(td) / "games")
                    except Exception as e:  # noqa: BLE001
                        err = e
                self.retry_stages = [st for st in stages if st.startswith("Connection problem")]
                return tries, err

    async def test_a_demux_timeout_is_tried_again(self):
        tries, err = await self._install(b"Error: timed out waiting for a Demux response\n")
        self.assertIsNone(err)
        self.assertEqual(len(tries), 2)
        self.assertEqual(len(self.retry_stages), 1)

    async def test_an_error_that_is_not_the_network_is_not(self):
        tries, err = await self._install(b"Error: not enough free space\n")
        self.assertIsNotNone(err)
        self.assertEqual(len(tries), 1)

if __name__ == "__main__":
    unittest.main()
