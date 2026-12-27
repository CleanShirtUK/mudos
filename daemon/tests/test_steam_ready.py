"""Aurelia is configured (and its daemon restarted) once, however many Steam
requests arrive together at start-up."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.providers import steam as steam_mod
from mudosd.providers.steam import SteamProvider


class ReadyOnceTest(unittest.TestCase):
    def test_parallel_requests_configure_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "aurelia").mkdir()
            (root / "aurelia/config.json").write_text(json.dumps({"steam_library_path": "/old"}))
            p = SteamProvider.__new__(SteamProvider)
            p.exe = "/usr/bin/aurelia"
            p._configured = False
            p.ctx = SimpleNamespace(paths=SimpleNamespace(home=root, games=root / "Games",
                                                          install_root=lambda pid: root / "Games" / pid))
            runs = []

            async def run(argv, **kw):
                runs.append(argv)
                await asyncio.sleep(0.01)
                return ""

            async def proton(home, games):
                await asyncio.sleep(0.01)       # where the old race happened

            async def go():
                await asyncio.gather(*(p._ensure_ready() for _ in range(5)))

            ensure = mock.AsyncMock(side_effect=AssertionError("ensure_proton must not run during _ensure_ready"))
            with mock.patch.object(steam_mod, "_aurelia_config_dir", lambda: root / "aurelia"), \
                    mock.patch.object(steam_mod.windows, "ensure_proton", ensure), \
                    mock.patch.object(steam_mod.windows, "proton_dir", lambda home: None), \
                    mock.patch.object(steam_mod.procutil, "run", run):
                asyncio.run(go())
            self.assertEqual([a[2] for a in runs if a[0] == "systemctl"], ["restart"])
            self.assertTrue(p._configured)
            ensure.assert_not_awaited()

    def test_account_never_fetches_proton_and_windows_launch_picks_up_new_proton(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "aurelia" / "config.json"
            cfg.parent.mkdir()
            cfg.write_text(json.dumps({"steam_library_path": str(root / "Games/steam")}))
            p = SteamProvider.__new__(SteamProvider)
            p.exe = "/usr/bin/aurelia"
            p._account = (steam_mod.NEVER, None)
            p._configured = False
            p._configured_proton = ""
            p.rejected = lambda: None
            p._client_signed_in = lambda: False
            p.ctx = SimpleNamespace(
                paths=SimpleNamespace(home=root, games=root / "Games",
                                      install_root=lambda pid: root / "Games" / pid,
                                      game_wrapper=root / "wrapper"),
                launcher=SimpleNamespace(set_stage=lambda *a, **k: None),
            )
            ensure = mock.AsyncMock(side_effect=AssertionError("ensure_proton must not run"))
            proton = [None]
            runs = []

            async def run(argv, **kw):
                runs.append(argv)
                if "login" in argv:
                    return json.dumps({"logged_in": False})
                return ""

            async def go():
                await p.account()
                self.assertTrue(p._configured)
                self.assertNotIn("proton_version", json.loads(cfg.read_text()))
                # GE-Proton appears later before a Windows launch.
                proton[0] = root / "GE-Proton9-99"
                await p.launch({"id": "steam:1", "platform": "windows", "extra": {"appId": "1"}})

            with mock.patch.object(steam_mod, "_aurelia_config_dir", lambda: cfg.parent), \
                    mock.patch.object(steam_mod.windows, "ensure_proton", ensure), \
                    mock.patch.object(steam_mod.windows, "proton_dir", lambda home: proton[0]), \
                    mock.patch.object(steam_mod.procutil, "run", run), \
                    mock.patch.object(p, "_fix_case", mock.AsyncMock()), \
                    mock.patch.object(p, "_first_run", mock.AsyncMock()):
                asyncio.run(go())
            ensure.assert_not_awaited()
            self.assertEqual(json.loads(cfg.read_text()).get("proton_version"), "GE-Proton9-99")
            self.assertEqual(p._configured_proton, "GE-Proton9-99")
            self.assertEqual([a[2] for a in runs if a[0] == "systemctl"], ["restart", "restart"])

    def test_restart_failure_keeps_pending_flag_and_does_not_commit_proton(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "aurelia" / "config.json"
            cfg.parent.mkdir()
            cfg.write_text(json.dumps({"steam_library_path": str(root / "Games/steam")}))
            p = SteamProvider.__new__(SteamProvider)
            p.exe = "/usr/bin/aurelia"
            p._configured = False
            p._configured_proton = ""
            p._restart_pending = False
            p.ctx = SimpleNamespace(
                paths=SimpleNamespace(home=root, games=root / "Games",
                                      install_root=lambda pid: root / "Games" / pid,
                                      game_wrapper=root / "wrapper"),
                launcher=SimpleNamespace(set_stage=lambda *a, **k: None),
            )
            proton = [None]
            verbs = []
            fail_restart = [False]

            async def run(argv, **kw):
                if argv[0] == "systemctl":
                    verbs.append(argv[2])
                    if fail_restart[0]:
                        raise steam_mod.procutil.CommandError(argv, -1, "timed out")
                return ""

            async def go():
                await p._ensure_ready()
                self.assertTrue(p._configured)
                self.assertEqual(p._configured_proton, "")
                self.assertFalse(p._restart_pending)

                # GE-Proton appears later; daemon restart times out after writing config.
                proton[0] = root / "GE-Proton10-1"
                fail_restart[0] = True
                p._configured = False
                await p._ensure_ready()
                self.assertFalse(p._configured)
                self.assertEqual(p._configured_proton, "")
                self.assertTrue(p._restart_pending)
                self.assertEqual(json.loads(cfg.read_text()).get("proton_version"), "GE-Proton10-1")

                # Next attempt sees already-written config but MUST retry with restart.
                fail_restart[0] = False
                await p._ensure_ready()
                self.assertTrue(p._configured)
                self.assertEqual(p._configured_proton, "GE-Proton10-1")
                self.assertFalse(p._restart_pending)

            with mock.patch.object(steam_mod, "_aurelia_config_dir", lambda: cfg.parent), \
                    mock.patch.object(steam_mod.windows, "proton_dir", lambda home: proton[0]), \
                    mock.patch.object(steam_mod.procutil, "run", run):
                asyncio.run(go())
            self.assertEqual(verbs, ["restart", "restart", "restart"])

    def test_unreadable_config_does_not_commit_configured_or_proton(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "aurelia" / "config.json"
            cfg.parent.mkdir()
            cfg.write_text("{not valid json")
            p = SteamProvider.__new__(SteamProvider)
            p.exe = "/usr/bin/aurelia"
            p._configured = False
            p._configured_proton = ""
            p._restart_pending = False
            p.ctx = SimpleNamespace(
                paths=SimpleNamespace(home=root, games=root / "Games",
                                      install_root=lambda pid: root / "Games" / pid,
                                      game_wrapper=root / "wrapper"),
                launcher=SimpleNamespace(set_stage=lambda *a, **k: None),
            )
            verbs = []

            async def run(argv, **kw):
                if argv[0] == "systemctl":
                    verbs.append(argv[2])
                return ""

            async def go():
                await p._ensure_ready()
                self.assertFalse(p._configured)
                self.assertEqual(p._configured_proton, "")

                # Once config becomes readable, next call configures and commits.
                cfg.write_text(json.dumps({"steam_library_path": str(root / "Games/steam")}))
                await p._ensure_ready()
                self.assertTrue(p._configured)
                self.assertEqual(p._configured_proton, "GE-Proton10-2")
                self.assertFalse(p._restart_pending)

            with mock.patch.object(steam_mod, "_aurelia_config_dir", lambda: cfg.parent), \
                    mock.patch.object(steam_mod.windows, "proton_dir", lambda home: root / "GE-Proton10-2"), \
                    mock.patch.object(steam_mod.procutil, "run", run):
                asyncio.run(go())
            self.assertEqual(verbs, ["start", "restart"])


if __name__ == "__main__":
    unittest.main()


class WorkshopErrorTest(unittest.TestCase):
    """Aurelia reports a failed Workshop call as {"error": ...} with a clean
    exit: it must reach the caller as an error, not as a result."""

    def _provider(self, value):
        p = SteamProvider.__new__(SteamProvider)
        p._json = mock.AsyncMock(return_value=value)
        return p

    def test_error_payload_raises_with_steams_reason(self):
        p = self._provider({"error": "failed calling PublishedFile.QueryFiles: Remote returned an error code: InvalidParam",
                            "type": "unknown"})
        with self.assertRaisesRegex(steam_mod.ProviderError, "InvalidParam"):
            asyncio.run(p.workshop_browse("241100", "Portal 2", ""))
        with self.assertRaises(steam_mod.ProviderError):
            asyncio.run(p.workshop("install", "--no-recurse", "3001"))

    def test_results_pass_through(self):
        p = self._provider({"app_id": 620, "items": [{"id": 1, "title": "Map"}]})
        items, cursor = asyncio.run(p.workshop_browse("620", "", ""))
        self.assertEqual(items, [{"id": 1, "title": "Map"}])
        self.assertEqual(cursor, "")


class AureliaSocketIsolationTest(unittest.TestCase):
    def test_systemd_units_declare_per_machine_socket(self):
        root = Path(__file__).resolve().parents[2]
        expected = "Environment=AURELIA_DAEMON_SOCKET=%t/aurelia-%U-%m.sock"
        for rel in ("system/systemd/user/mudos-aurelia.service", "system/systemd/user/mudosd.service"):
            text = (root / rel).read_text(encoding="utf-8")
            self.assertIn(expected, text, rel)

    def test_aurelia_socket_resolution_and_env(self):
        with mock.patch.dict(steam_mod.os.environ, {"AURELIA_DAEMON_SOCKET": "/tmp/custom.sock"}, clear=False):
            self.assertEqual(steam_mod._aurelia_socket(), Path("/tmp/custom.sock"))

        with tempfile.TemporaryDirectory() as tmp:
            mid = Path(tmp) / "machine-id"
            mid.write_text("abc123def456\n", encoding="ascii")
            with mock.patch.dict(steam_mod.os.environ, {"XDG_RUNTIME_DIR": "/run/user/1234"}, clear=False):
                steam_mod.os.environ.pop("AURELIA_DAEMON_SOCKET", None)
                with mock.patch.object(steam_mod, "MACHINE_ID_PATHS", (mid,)), \
                        mock.patch.object(steam_mod.os, "getuid", return_value=1234):
                    expected = Path("/run/user/1234/aurelia-1234-abc123def456.sock")
                    self.assertEqual(steam_mod._aurelia_socket(), expected)
                    p = SteamProvider.__new__(SteamProvider)
                    self.assertEqual(
                        p._env(),
                        {"AURELIA_NO_SPAWN": "1", "AURELIA_DAEMON_SOCKET": str(expected)},
                    )

            with mock.patch.dict(steam_mod.os.environ, {}, clear=False):
                steam_mod.os.environ.pop("AURELIA_DAEMON_SOCKET", None)
                with mock.patch.object(steam_mod, "MACHINE_ID_PATHS", (Path(tmp) / "missing",)):
                    self.assertIsNone(steam_mod._aurelia_socket())
                    p = SteamProvider.__new__(SteamProvider)
                    self.assertEqual(p._env(), {"AURELIA_NO_SPAWN": "1"})

    def test_configure_restarts_once_when_migrating_from_legacy_socket(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / "run"
            runtime.mkdir()
            legacy = runtime / "aurelia-1000.sock"
            legacy.write_text("", encoding="utf-8")
            new_sock = runtime / "aurelia-1000-machine1.sock"
            cfg = root / "aurelia" / "config.json"
            cfg.parent.mkdir()
            cfg.write_text(json.dumps({
                "steam_library_path": str(root / "Games/steam"),
                "umu_enabled": False,
                "steam_wine_policy": "Disabled",
                "chat_presence": "online",
            }))
            p = SteamProvider.__new__(SteamProvider)
            p.exe = "/usr/bin/aurelia"
            p._configured = False
            p._configured_proton = ""
            p._restart_pending = False
            p.ctx = SimpleNamespace(paths=SimpleNamespace(home=root, games=root / "Games",
                                                          install_root=lambda pid: root / "Games" / pid))
            verbs = []

            async def run(argv, **kw):
                if argv[0] == "systemctl":
                    verbs.append(argv[2])
                    if argv[2] == "restart":
                        new_sock.write_text("", encoding="utf-8")
                return ""

            async def go():
                await p._ensure_ready()
                # Once migrated socket exists, a fresh configure uses start.
                p._configured = False
                await p._ensure_ready()

            with mock.patch.object(steam_mod, "_aurelia_config_dir", lambda: cfg.parent), \
                    mock.patch.object(steam_mod, "_aurelia_socket", lambda: new_sock), \
                    mock.patch.object(steam_mod.os, "getuid", return_value=1000), \
                    mock.patch.object(steam_mod.windows, "proton_dir", lambda home: None), \
                    mock.patch.object(steam_mod.procutil, "run", run):
                asyncio.run(go())
            self.assertEqual(verbs, ["restart", "start"])


class Depot401RetryTest(unittest.TestCase):
    def _provider(self):
        p = SteamProvider.__new__(SteamProvider)
        p.exe = "/usr/bin/aurelia"
        p._env = lambda: {"AURELIA_NO_SPAWN": "1", "AURELIA_DAEMON_SOCKET": "/run/user/1000/a.sock"}
        p._reject = mock.AsyncMock()
        return p

    def test_retries_once_after_reconnect_on_depot_401(self):
        p = self._provider()
        job = SimpleNamespace(update=mock.Mock())
        err401 = steam_mod.ProviderError(
            "operation failed: Failed to download depot 1755584 from all available servers "
            "(last: http status - 401 Unauthorized)"
        )
        p._install_once = mock.AsyncMock(side_effect=[err401, None])
        run = mock.AsyncMock(return_value=json.dumps({"logged_in": True}))
        with mock.patch.object(steam_mod.procutil, "run", run):
            asyncio.run(p._install("1755580", job, "--platform", "linux"))
        self.assertEqual(p._install_once.await_count, 2)
        run.assert_awaited_once_with(
            ["/usr/bin/aurelia", "--json", "login", "--reconnect"],
            env=p._env(),
            timeout=60,
        )
        p._reject.assert_not_awaited()

    def test_retry_stops_after_one_attempt_if_401_persists(self):
        p = self._provider()
        job = SimpleNamespace(update=mock.Mock())
        err401 = steam_mod.ProviderError(
            "Failed to download depot 1755584: http status - 401 Unauthorized"
        )
        p._install_once = mock.AsyncMock(side_effect=[err401, err401])
        run = mock.AsyncMock(return_value=json.dumps({"logged_in": True}))
        with mock.patch.object(steam_mod.procutil, "run", run), \
                self.assertRaises(steam_mod.ProviderError):
            asyncio.run(p._install("1755580", job))
        self.assertEqual(p._install_once.await_count, 2)
        run.assert_awaited_once()

    def test_does_not_retry_non_401_or_refused_errors(self):
        for msg in (
            "Failed to download depot 1755584: No space left on device",
            "login failed: invalid credentials",
            "HTTP 401 while calling something else",
        ):
            p = self._provider()
            job = SimpleNamespace(update=mock.Mock())
            p._install_once = mock.AsyncMock(side_effect=steam_mod.ProviderError(msg))
            run = mock.AsyncMock()
            with mock.patch.object(steam_mod.procutil, "run", run), \
                    self.assertRaises(steam_mod.ProviderError):
                asyncio.run(p._install("1755580", job))
            self.assertEqual(p._install_once.await_count, 1)
            run.assert_not_awaited()

    def test_reconnect_refusal_records_rejection_and_does_not_retry(self):
        p = self._provider()
        job = SimpleNamespace(update=mock.Mock())
        err401 = steam_mod.ProviderError(
            "Failed to download depot 1755584: http status - 401 Unauthorized"
        )
        p._install_once = mock.AsyncMock(side_effect=[err401])
        run = mock.AsyncMock(side_effect=steam_mod.procutil.CommandError(
            ["aurelia"], 1, json.dumps({"error": "login failed: invalid credentials"})
        ))
        with mock.patch.object(steam_mod.procutil, "run", run), \
                self.assertRaises(steam_mod.ProviderError):
            asyncio.run(p._install("1755580", job))
        self.assertEqual(p._install_once.await_count, 1)
        p._reject.assert_awaited_once_with("login failed: invalid credentials")

    def test_reconnect_logged_out_refusal_records_rejection_and_does_not_retry(self):
        p = self._provider()
        job = SimpleNamespace(update=mock.Mock())
        err401 = steam_mod.ProviderError(
            "Failed to download depot 1755584: http status - 401 Unauthorized"
        )
        p._install_once = mock.AsyncMock(side_effect=[err401])
        run = mock.AsyncMock(return_value=json.dumps({
            "logged_in": False,
            "error": "login failed: rate limited",
        }))
        with mock.patch.object(steam_mod.procutil, "run", run), \
                self.assertRaises(steam_mod.ProviderError):
            asyncio.run(p._install("1755580", job))
        self.assertEqual(p._install_once.await_count, 1)
        p._reject.assert_awaited_once_with("login failed: rate limited")
