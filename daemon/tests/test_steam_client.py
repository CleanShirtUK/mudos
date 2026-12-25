import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mudosd.providers.base import ProviderError
from mudosd.providers.steam import SteamProvider, _vdf_set

CONFIG = '''"InstallConfigStore"
{
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"SteamController_PSSupport"\t\t"2"
\t\t\t\t"Other"
\t\t\t\t{
\t\t\t\t\t"SteamController_PSSupport"\t\t"9"
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''


class VdfSetTest(unittest.TestCase):
    def test_sets_and_adds_in_the_named_block_only(self):
        path = Path(tempfile.mkdtemp()) / "config.vdf"
        path.write_text(CONFIG)
        _vdf_set(path, "Steam", {"SteamController_PSSupport": "0", "SteamController_XBoxSupport": "0"})
        text = path.read_text()
        self.assertIn('"SteamController_PSSupport"\t\t"0"', text)
        self.assertIn('"SteamController_XBoxSupport"\t\t"0"', text)
        self.assertIn('"SteamController_PSSupport"\t\t"9"', text)   # nested block untouched
        self.assertEqual(text.count("{"), text.count("}"))

    def test_missing_file_or_block_is_left_alone(self):
        path = Path(tempfile.mkdtemp()) / "config.vdf"
        _vdf_set(path, "Steam", {"a": "1"})
        self.assertFalse(path.exists())
        path.write_text('"Other"\n{\n}\n')
        _vdf_set(path, "Steam", {"a": "1"})
        self.assertEqual(path.read_text(), '"Other"\n{\n}\n')



BRAID = '''"InstallScript"
{
\t"Run Process"
\t{
\t\t"directx"
\t\t{
\t\t\t"HasRunKey"\t\t"HKEY_LOCAL_MACHINE\\\\Software\\\\Valve\\\\Steam\\\\Apps\\\\26800"
\t\t\t"process 1"\t\t"%INSTALLDIR%\\\\DirectX_Redist\\\\DXSETUP.exe"
\t\t\t"command 1"\t\t"/silent"
\t\t}
\t\t"shared"
\t\t{
\t\t\t"process 1"\t\t"%STEAMPATH%\\\\common\\\\redist\\\\x.exe"
\t\t}
\t}
}
'''


class InstallScriptTest(unittest.TestCase):
    def test_reads_steps_inside_the_game_only(self):
        from mudosd.providers.steam import _ci, _run_steps, _vdf_parse
        root = Path(tempfile.mkdtemp())
        (root / "DirectX_Redist").mkdir()
        (root / "DirectX_Redist" / "dxsetup.exe").write_bytes(b"MZ")   # case differs
        tree = _vdf_parse(BRAID)
        steps = []
        for step in _ci(_ci(tree, "installscript"), "run process").values():
            steps += _run_steps(step, root)
        self.assertEqual(steps, [(root / "DirectX_Redist" / "dxsetup.exe", ["/silent"])])


class ClientStateTest(unittest.TestCase):
    """The Valve client is only usable once steamwebhelper is up (P1-1)."""

    def _state(self, steam_pids: str, helper: bool, age: float | None):
        from unittest import mock

        from mudosd.providers import steam

        def run(argv, **kw):
            if argv[-1] == "steam":
                return mock.Mock(returncode=0 if steam_pids else 1, stdout=steam_pids)
            return mock.Mock(returncode=0 if helper else 1, stdout="")
        with mock.patch("subprocess.run", side_effect=run), \
                mock.patch.object(steam, "_process_age", return_value=age):
            return steam._client_state()

    def test_no_client_is_down(self):
        self.assertEqual(self._state("", False, None), "down")

    def test_client_with_web_helper_is_ready(self):
        self.assertEqual(self._state("123\n", True, 900.0), "ready")

    def test_young_client_without_web_helper_is_starting(self):
        self.assertEqual(self._state("123\n", False, 20.0), "starting")

    def test_old_client_without_web_helper_is_wedged(self):
        self.assertEqual(self._state("123\n", False, 2200.0), "wedged")

    def test_unknown_age_is_not_called_wedged(self):
        self.assertEqual(self._state("123\n", False, None), "starting")

    def test_process_age_of_this_process(self):
        import os

        from mudosd.providers.steam import _process_age
        age = _process_age(str(os.getpid()))
        self.assertIsNotNone(age)
        self.assertGreaterEqual(age, 0)
        self.assertIsNone(_process_age("999999999"))


# The client's connection log as written on the BC-250 (2026-12-14): the
# account id appears at 15:45:28, sign-in completes at 15:45:47. A game
# launched in between failed its DRM check (Application load error 6).
START = """[2026-12-14 15:45:27] Client version: 1794536281
[2026-12-14 15:45:27] [Logged Off, 0, 0] [U:1:0] CCMInterface::SetSteamID( [U:1:0] )
[2026-12-14 15:45:28] [Logged Off, 0, 0] [U:1:207404166] CCMInterface::SetSteamID( [U:1:207404166] )
[2026-12-14 15:45:28] [Logged Off, 4, 0] [U:1:207404166] LogOn() called; not connected yet, scheduling connection.
"""
LOGGING_ON = """[2026-12-14 15:45:46] [Connected, 4, 7] [U:1:207404166] Logging on [U:1:207404166]
[2026-12-14 15:45:46] [Logging On, 4, 7] [U:1:207404166] Using JWT 1, persistence: 1, steamid: [U:1:207404166]
[2026-12-14 15:45:47] [Logging On, 4, 7] [U:1:207404166] RecvMsgClientLogOnResponse() : [U:1:207404166] 'OK'
"""
LOGGED_ON = """[2026-12-14 15:45:47] [Logged On, 4, 7] [U:1:207404166] RecvMsgClientLogOnResponse() : processing complete
[2026-12-14 15:45:47] CClientJobGetClientUpdateHosts: cached version not expired
"""


class LoggedOnTest(unittest.TestCase):
    """Signed in means the last connection state is Logged On, not that the
    account id has been written (it is, ~20 s before sign-in completes)."""

    def test_account_id_while_logged_off_is_not_signed_in(self):
        from mudosd.providers.steam import _logged_on_in
        self.assertFalse(_logged_on_in(START))

    def test_logging_on_is_not_signed_in(self):
        from mudosd.providers.steam import _logged_on_in
        self.assertFalse(_logged_on_in(START + LOGGING_ON))

    def test_logged_on_is_signed_in(self):
        from mudosd.providers.steam import _logged_on_in
        self.assertTrue(_logged_on_in(START + LOGGING_ON + LOGGED_ON))

    def test_a_restart_after_an_earlier_sign_in_is_not_signed_in(self):
        from mudosd.providers.steam import _logged_on_in
        self.assertFalse(_logged_on_in(START + LOGGING_ON + LOGGED_ON + "\n\n" + START))

    def test_client_version_mid_session_does_not_reset_it(self):
        from mudosd.providers.steam import _logged_on_in
        tail = START + LOGGING_ON + LOGGED_ON + "[2026-12-14 15:47:33] Client version: no bootstrapper found\n"
        self.assertTrue(_logged_on_in(tail))

    def test_signed_off_later_is_not_signed_in(self):
        from mudosd.providers.steam import _logged_on_in
        later = "[2026-12-14 16:00:00] [Logged Off, 4, 7] [U:1:207404166] LogOff()\n"
        self.assertFalse(_logged_on_in(START + LOGGING_ON + LOGGED_ON + later))

    def test_empty_log(self):
        from mudosd.providers.steam import _logged_on_in
        self.assertFalse(_logged_on_in(""))


class LaunchWaitsForSignInTest(unittest.IsolatedAsyncioTestCase):
    """A Steam game starts only once Valve's client has signed in."""

    def _provider(self, *, running: bool, usable: list[bool], start_client=None):
        from types import SimpleNamespace
        from unittest import mock

        from mudosd.providers import steam
        p = steam.SteamProvider.__new__(steam.SteamProvider)
        p.exe = "aurelia"
        stages = []
        p.ctx = SimpleNamespace(
            launcher=SimpleNamespace(set_stage=lambda stage, detail="": stages.append(stage)),
            paths=SimpleNamespace(game_wrapper=Path("/usr/lib/mudos/mudos-game-wrapper")))
        p._ensure_ready = mock.AsyncMock()
        p._env = lambda: {}
        p._client_signed_in = lambda: True
        answers = iter(usable)
        last = [usable[-1]]

        async def client_usable():
            try:
                last[0] = next(answers)
            except StopIteration:
                pass
            return last[0]
        p._client_usable = client_usable
        p._start_client = start_client or mock.AsyncMock()
        p._watch_client_sign_in = mock.AsyncMock()
        state = {"running": running}
        patches = [mock.patch.object(steam, "_client_state", return_value="ready" if running else "down"),
                   mock.patch.object(steam, "_steam_running", side_effect=lambda: state["running"]),
                   mock.patch.object(steam, "CLIENT_POLL", 0)]
        return p, stages, state, patches

    async def _launch(self, p, patches):
        game = {"id": "steam:996580", "platform": "linux", "extra": {"appId": "996580"}}
        for pt in patches:
            pt.start()
        try:
            return await p.launch(game)
        finally:
            for pt in patches:
                pt.stop()

    async def test_cold_client_is_started_and_signed_in_before_the_game(self):
        from unittest import mock
        started = mock.AsyncMock()
        p, stages, state, patches = self._provider(running=False, usable=[False, False, False, True],
                                                   start_client=started)
        started.side_effect = lambda: state.update(running=True)
        spec = await self._launch(p, patches)
        started.assert_awaited_once()
        self.assertIn("--steam", spec.argv)
        self.assertIn("Signing in to Steam…", stages)
        self.assertFalse(spec.retry_quick_exit)      # signed in: no race to retry
        self.assertIsNone(spec.prepare_retry)

    async def test_client_still_logging_on_is_waited_for(self):
        p, stages, state, patches = self._provider(running=True, usable=[False, False, True])
        spec = await self._launch(p, patches)
        p._start_client.assert_not_awaited()
        self.assertIn("Signing in to Steam…", stages)
        self.assertFalse(spec.retry_quick_exit)

    async def test_signed_in_client_starts_the_game_at_once(self):
        p, stages, state, patches = self._provider(running=True, usable=[True])
        spec = await self._launch(p, patches)
        self.assertNotIn("Signing in to Steam…", stages)
        self.assertFalse(spec.retry_quick_exit)

    async def test_giving_up_keeps_one_retry_that_waits_again(self):
        from unittest import mock

        from mudosd.providers import steam
        p, stages, state, patches = self._provider(running=True, usable=[False])
        patches.append(mock.patch.object(steam, "CLIENT_SIGN_IN_WAIT", 0))
        spec = await self._launch(p, patches)
        self.assertTrue(spec.retry_quick_exit)
        self.assertIsNotNone(spec.prepare_retry)

    async def test_wait_stops_when_the_client_quits(self):
        from unittest import mock

        from mudosd.providers import steam
        p, stages, state, patches = self._provider(running=True, usable=[False])
        patches.append(mock.patch.object(steam, "CLIENT_GONE_GRACE", 0.05))
        state["running"] = False
        for pt in patches:
            pt.start()
        try:
            self.assertFalse(await p.wait_client_signed_in(60))
        finally:
            for pt in patches:
                pt.stop()

    async def test_wait_outlasts_the_gaps_in_a_starting_client(self):
        """steam re-executes itself as it starts: no "steam" process at first."""
        p, stages, state, patches = self._provider(running=False, usable=[False, False, False, True])
        spec = await self._launch(p, patches)      # started, but never seen running
        p._start_client.assert_awaited_once()
        self.assertFalse(spec.retry_quick_exit)


class RestoreClientTest(unittest.IsolatedAsyncioTestCase):
    """A new session gets Valve's client back, once the old one is gone."""

    def _provider(self, *, outlived: bool, running: bool, left: list[bool]):
        from unittest import mock

        from mudosd.providers import steam
        p = steam.SteamProvider.__new__(steam.SteamProvider)
        p.events = []
        answers = list(left)

        def client_left():
            here = answers.pop(0) if len(answers) > 1 else answers[0]
            p.events.append("left" if here else "gone")
            return here
        p.warm_client = mock.AsyncMock(side_effect=lambda: p.events.append("start"))
        p._stop_client = mock.AsyncMock(side_effect=lambda: p.events.append("stop"))
        for name, value in {"_client_outlived_session": lambda: outlived, "_steam_running": lambda: running,
                            "_client_left": client_left, "CLIENT_POLL": 0, "CLIENT_EXIT_WAIT": 0.05}.items():
            pt = mock.patch.object(steam, name, value)
            pt.start()
            self.addCleanup(pt.stop)
        return p

    async def test_waits_for_the_old_client_to_be_gone(self):
        p = self._provider(outlived=True, running=True, left=[True, True, False, True, False, False])
        await p.restore_client()
        self.assertEqual(p.events, ["left", "left", "gone", "left", "gone", "gone", "start"])
        p._stop_client.assert_not_awaited()

    async def test_already_gone_starts_a_new_one(self):
        p = self._provider(outlived=False, running=False, left=[False])
        await p.restore_client()
        p.warm_client.assert_awaited_once()

    async def test_this_sessions_client_is_left_alone(self):
        p = self._provider(outlived=False, running=True, left=[True])
        await p.restore_client()
        p.warm_client.assert_not_awaited()
        p._stop_client.assert_not_awaited()

    async def test_one_that_will_not_go_is_stopped_and_never_doubled(self):
        p = self._provider(outlived=True, running=True, left=[True])
        await p.restore_client()
        p._stop_client.assert_awaited_once()
        p.warm_client.assert_not_awaited()

    async def test_two_starts_at_once_start_one_client(self):
        import asyncio
        from unittest import mock

        from mudosd.providers import steam
        p = steam.SteamProvider.__new__(steam.SteamProvider)
        p._clear_client_unit = mock.AsyncMock()
        run = mock.AsyncMock()
        with (mock.patch.object(steam.procutil, "run", run), mock.patch.object(steam, "_quiet_client"),
              mock.patch.object(steam.SteamProvider, "client_root", Path("/nowhere"))):
            await asyncio.gather(p._start_client(), p._start_client())
        run.assert_awaited_once()


class StartAgainTest(unittest.IsolatedAsyncioTestCase):
    """The launcher's second start waits for what the game needed first."""

    async def test_prepare_retry_runs_before_the_second_start(self):
        from types import SimpleNamespace
        from unittest import mock

        from mudosd.launcher import Launcher
        from mudosd.providers.base import LaunchSpec
        order = []

        async def ready():
            order.append("ready")
        launcher = Launcher.__new__(Launcher)
        launcher.launch = mock.AsyncMock(side_effect=lambda game, spec: order.append(("launch", spec)))
        spec = LaunchSpec(argv=["aurelia"], retry_quick_exit=True, prepare_retry=ready)
        await launcher._start_again({"id": "steam:1"}, spec)
        self.assertEqual(order[0], "ready")
        again = order[1][1]
        self.assertFalse(again.retry_quick_exit)       # only one second start
        self.assertIsNone(again.prepare_retry)

    async def test_a_failing_prepare_still_starts_it(self):
        from unittest import mock

        from mudosd.launcher import Launcher
        from mudosd.providers.base import LaunchSpec

        async def broken():
            raise RuntimeError("no client")
        launcher = Launcher.__new__(Launcher)
        launcher.launch = mock.AsyncMock()
        await launcher._start_again({"id": "steam:1"}, LaunchSpec(argv=["x"], retry_quick_exit=True, prepare_retry=broken))
        launcher.launch.assert_awaited_once()

    async def test_a_failed_second_start_is_told(self):
        """P2-28: nobody awaits the second start; its failure reaches the shell."""
        from types import SimpleNamespace
        from unittest import mock

        from mudosd.launcher import Launcher
        from mudosd.providers.base import LaunchSpec
        launcher = Launcher.__new__(Launcher)
        launcher.current = {"gameId": "steam:1", "state": "starting"}
        launcher.ctx = SimpleNamespace(rpc=mock.Mock())
        launcher._push = mock.Mock()
        launcher._stop_auth_watch = mock.Mock()
        launcher._stop_launch_helper = mock.Mock()
        launcher.launch = mock.AsyncMock(side_effect=RuntimeError("display gone"))
        await launcher._start_again({"id": "steam:1", "title": "Aurelia"}, LaunchSpec(argv=["x"]))
        self.assertIsNone(launcher.current)
        launcher._push.assert_called()
        method, params = launcher.ctx.rpc.notify.call_args.args
        self.assertEqual(method, "game.failed")
        self.assertEqual(params["gameId"], "steam:1")
        self.assertIn("display gone", params["error"])


class SignInKeepsAGoodSession(unittest.TestCase):
    """A fake Aurelia: only one that says it is signed out is signed out."""

    def test_logout_only_when_it_said_so(self):
        for answer, cleared in ((ProviderError("timed out"), False), ({"logged_in": True}, False),
                                ({"logged_in": False}, True)):
            steam = SteamProvider.__new__(SteamProvider)
            steam.exe = "fake"
            steam._account = (0, None)
            asked = []

            async def _json(*args, answer=answer, asked=asked, **_k):
                asked.append(args[0])
                if args[0] == "login" and isinstance(answer, Exception):
                    raise answer
                return answer
            steam._json = _json
            steam._accepted = lambda: None
            steam._ensure_ready = steam._cancel_login = mock.AsyncMock()
            steam.has_credentials = lambda: True
            steam._env = dict
            with mock.patch("mudosd.providers.steam.asyncio.create_subprocess_exec",
                            side_effect=RuntimeError("stop here")), self.assertRaisesRegex(RuntimeError, "stop here"):
                asyncio.run(steam.sign_in_start())
            self.assertEqual("logout" in asked, cleared)


class SteamOfflineSignInTest(unittest.IsolatedAsyncioTestCase):
    """SD-24.3: offline health checks must not flicker Steam account or client.signedIn."""

    def _make_provider(self, *, cached_account=None, creds=True, rejected=None, client_signed_in=True):
        import time
        from types import SimpleNamespace
        from mudosd.providers import steam
        from mudosd.providers.base import NEVER

        p = steam.SteamProvider.__new__(steam.SteamProvider)
        p.exe = "/usr/bin/aurelia"
        p.ctx = SimpleNamespace(
            paths=SimpleNamespace(home=Path(tempfile.mkdtemp()), games=Path(tempfile.mkdtemp())),
            db=SimpleNamespace(games=lambda pid: [], setting=lambda k, d=None: d, set_setting=lambda k, v: None),
        )
        p._account = (NEVER, None) if cached_account is None else (time.monotonic() - steam.ACCOUNT_TTL - 1, cached_account)
        p._bootstrap_task = None
        p.has_credentials = lambda: creds
        p.rejected = lambda: rejected
        p._client_signed_in = lambda: client_signed_in
        return p

    def _make_library(self, provider):
        from types import SimpleNamespace
        from mudosd.library import Library

        lib = Library.__new__(Library)
        store = {}
        lib.ctx = SimpleNamespace(
            db=SimpleNamespace(
                games=lambda pid: [],
                setting=lambda k, d=None: store.get(k, d),
                set_setting=lambda k, v: store.__setitem__(k, v),
            ),
        )
        lib.held = False
        lib._settled = set()
        lib._refreshing = {}
        lib._provider_state = {}
        lib.providers = {provider.id: provider}
        return lib

    async def test_offline_health_false_keeps_cached_account_and_client(self):
        from unittest import mock
        from mudosd.providers import steam

        p = self._make_provider(cached_account={"name": "alice"})
        lib = self._make_library(p)
        p._json = mock.AsyncMock(return_value={"logged_in": False})
        with mock.patch.object(steam, "_steam_reachable", return_value=False), \
                mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"):
            state = await lib.provider_state(p)
            self.assertEqual(state["account"], {"name": "alice"})
            self.assertTrue((state["client"] or {}).get("signedIn"))
            # Cache must not be poisoned with None for ACCOUNT_TTL.
            self.assertEqual(p._account[1], {"name": "alice"})

        # Back online: fresh check succeeds and refreshes cache.
        p._json = mock.AsyncMock(return_value={"logged_in": True, "account": "alice"})
        with mock.patch.object(steam, "_steam_reachable", return_value=True), \
                mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"):
            state = await lib.provider_state(p)
        self.assertEqual(state["account"], {"name": "alice"})
        self.assertTrue((state["client"] or {}).get("signedIn"))

    async def test_health_error_payload_keeps_cached_account_and_client(self):
        from unittest import mock
        from mudosd.providers import steam

        p = self._make_provider(cached_account={"name": "alice"})
        lib = self._make_library(p)
        p._json = mock.AsyncMock(return_value={
            "logged_in": False,
            "error": "refresh token login failed: Network error: IO error: Network is unreachable (os error 101)",
        })
        with mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"):
            state = await lib.provider_state(p)
        self.assertEqual(state["account"], {"name": "alice"})
        self.assertTrue((state["client"] or {}).get("signedIn"))
        self.assertEqual(p._account[1], {"name": "alice"})

    async def test_cold_boot_offline_keeps_client_signed_in_and_checks_once(self):
        from unittest import mock
        from mudosd.providers import steam

        p = self._make_provider(cached_account=None, creds=True)
        lib = self._make_library(p)
        p._json = mock.AsyncMock(return_value={"logged_in": False})
        with mock.patch.object(steam, "_steam_reachable", return_value=False), \
                mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"):
            state = await lib.provider_state(p)
        self.assertTrue(bool(state["account"]))
        self.assertTrue(state["account"].get("unverified"))
        self.assertTrue((state["client"] or {}).get("signedIn"))
        self.assertEqual(p._json.await_count, 1)

    async def test_no_credentials_or_rejected_stays_signed_out(self):
        from unittest import mock
        from mudosd.providers import steam

        p = self._make_provider(cached_account={"name": "alice"}, creds=False)
        p._json = mock.AsyncMock(return_value={"logged_in": False})
        with mock.patch.object(steam, "_steam_reachable", return_value=False), \
                mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"):
            self.assertIsNone(await p.account())
            self.assertIsNone(await p.client())

        p_rej = self._make_provider(cached_account={"name": "alice"}, creds=False,
                                    rejected={"reason": "rate-limited"})
        p_rej._json = mock.AsyncMock(side_effect=AssertionError("must not call aurelia when rejected"))
        with mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"):
            self.assertIsNone(await p_rej.account())
            self.assertIsNone(await p_rej.client())

    async def test_online_health_false_clears_cached_account_but_keeps_unverified_with_creds(self):
        from unittest import mock
        from mudosd.providers import steam

        p = self._make_provider(cached_account={"name": "alice"}, creds=True)
        lib = self._make_library(p)
        p._json = mock.AsyncMock(return_value={"logged_in": False})
        with mock.patch.object(steam, "_steam_reachable", return_value=True), \
                mock.patch.object(steam.shutil, "which", return_value="/usr/bin/steam"):
            state = await lib.provider_state(p)
        self.assertIsNone(p._account[1])
        self.assertTrue(state["account"].get("unverified"))
        self.assertTrue((state["client"] or {}).get("signedIn"))

    async def test_rejected_during_health_check_returns_none_not_stale_cache(self):
        from unittest import mock
        from mudosd.providers.base import ProviderError

        p = self._make_provider(cached_account={"name": "alice"}, creds=True)
        rej = None
        p.rejected = lambda: rej

        async def refuse(*_args, **_kwargs):
            nonlocal rej
            rej = {"reason": "the sign-in is no longer accepted"}
            p._forget_account()
            raise ProviderError("InvalidPassword")

        p._json = mock.AsyncMock(side_effect=refuse)
        self.assertIsNone(await p.account())

    async def test_logout_during_reachability_probe_returns_none(self):
        from unittest import mock
        from mudosd.providers import steam

        for start_account in ({"name": "alice"}, None):
            with self.subTest(start_account=start_account):
                p = self._make_provider(cached_account=start_account, creds=True)
                p._json = mock.AsyncMock(return_value={"logged_in": False})

                def probe_with_logout():
                    p._forget_account()
                    return False

                with mock.patch.object(steam, "_steam_reachable", side_effect=probe_with_logout):
                    self.assertIsNone(await p.account())


if __name__ == "__main__":
    unittest.main()


class ClientUnitTest(unittest.IsolatedAsyncioTestCase):
    """B30: a client unit left loaded made systemd-run refuse the next start."""

    def _provider(self):
        from types import SimpleNamespace

        from mudosd.providers import steam
        p = steam.SteamProvider.__new__(steam.SteamProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=Path(tempfile.mkdtemp())))
        return p

    async def test_fetch_branch_clears_the_old_unit_before_starting_one(self):
        from unittest import mock

        from mudosd import procutil
        from mudosd.providers import steam
        p = self._provider()
        p._ensure_ready = mock.AsyncMock()
        p._client_signed_in = lambda: True
        p.client_close = mock.AsyncMock()
        calls = []

        async def run(argv, timeout=None):
            calls.append(argv[:3])
            if argv[:3] == ["systemctl", "--user", "reset-failed"]:
                raise procutil.CommandError(argv, 1, "not failed")   # tolerated
            return ""
        with mock.patch.object(steam.procutil, "run", side_effect=run), \
                mock.patch.object(steam, "_steam_running", return_value=True), \
                mock.patch.object(steam, "_want_branch"), mock.patch.object(steam, "_quiet_client"):
            await p.fetch_branch("993090", "lsfg-vk", "Lossless Scaling")
        p.client_close.assert_awaited_once()
        self.assertEqual(calls, [["systemctl", "--user", "stop"], ["systemctl", "--user", "reset-failed"],
                                 ["systemd-run", "--user", "--collect"]])

    async def test_a_running_client_is_not_stopped_by_an_ordinary_start(self):
        from unittest import mock

        from mudosd.providers import steam
        p = self._provider()
        calls = []

        async def run(argv, timeout=None):
            calls.append(argv[0])
            return ""
        with mock.patch.object(steam.procutil, "run", side_effect=run), \
                mock.patch.object(steam, "_steam_running", return_value=True), \
                mock.patch.object(steam, "_quiet_client"):
            await p._start_client()
        self.assertEqual(calls, ["systemd-run"])
