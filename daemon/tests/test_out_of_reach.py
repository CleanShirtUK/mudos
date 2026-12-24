"""Out of reach is not signed out: "signed out" and "expired" need the store's
own refusal. Steam (Valve's client, Aurelia), GOG and Epic; EA's are in test_ea."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd import procutil
from mudosd.context import Context
from mudosd.db import Database
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers import epic, gog, steam
from mudosd.providers.base import ProviderError
from mudosd.rpc import RpcServer

# The client's own log, as on the Steam Deck without a network (2026-12-23) ...
NO_NETWORK = """[2026-12-23 23:39:46] [Connecting, 4, 0] [U:1:1] PingWebSocketCM() (cmp2-fra1.steamserver.net:27020) failed talking to cm (timeout/neterror - Invalid)
[2026-12-23 23:39:46] [Connecting, 4, 0] [U:1:1] ConnectFailed('Connection Failed':0) (0.0.0.0:0, WebSocket)
[2026-12-23 23:39:46] [Logged Off, 4, 0] [U:1:1] StartAutoReconnect() will start in 65.0 seconds (attempt 4)
"""
SIGNED_IN = """[2026-12-23 23:50:31] [Logging On, 4, 3] [U:1:1] RecvMsgClientLogOnResponse() : [U:1:1] 'OK'
[2026-12-23 23:50:31] [Logged On, 4, 3] [U:1:1] RecvMsgClientLogOnResponse() : processing complete
"""
ENDED = "[2026-12-23 23:40:27] [Logged Off, 4, 0] [U:1:1] Log session ended\n"


def answer(word: str) -> str:
    return (f"[2026-12-23 23:50:31] [Logging On, 4, 3] [U:1:1] RecvMsgClientLogOnResponse() : [U:1:1] '{word}'\n"
            "[2026-12-23 23:50:31] [Logged Off, 4, 3] [U:1:1] LogOff()\n")


def patch_all(test: unittest.TestCase, module, **values) -> None:
    for name, value in values.items():
        pt = mock.patch.object(module, name, value)
        pt.start()
        test.addCleanup(pt.stop)


class SteamClientOutOfReach(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.net, self.running, self.saved, self.log = True, True, True, ""
        self.on_start = SIGNED_IN
        self.starts = 0
        p = self.p = steam.SteamProvider.__new__(steam.SteamProvider)
        p.ctx = SimpleNamespace(rpc=mock.Mock(), launcher=SimpleNamespace(current=None))
        p._connection_log = lambda: self.log
        p._client_signed_in = lambda: self.saved

        async def close() -> None:
            self.running = False

        async def start(**_kw) -> None:
            self.running = True
            self.starts += 1
            self.log += ENDED + (self.on_start if self.net else NO_NETWORK)

        p.client_close, p._start_client = mock.AsyncMock(side_effect=close), mock.AsyncMock(side_effect=start)
        patch_all(self, steam, _steam_running=lambda: self.running, _steam_reachable=lambda: self.net,
                  CLIENT_WATCH_POLL=0.005, CLIENT_ONLINE_GRACE=0.03)

    def notices(self) -> list[str]:
        return [c.args[1]["title"] for c in self.p.ctx.rpc.notify.call_args_list]

    async def watch(self, during=None) -> None:
        task = asyncio.create_task(self.p._watch_client_sign_in(0))
        if during:
            await asyncio.sleep(0.1)
            self.assertFalse(task.done(), "it gave up without a network")
            self.assertEqual(self.notices(), [])
            during()
        await asyncio.wait_for(task, 3)

    async def test_offline_says_nothing_and_leaves_the_client_to_reconnect(self) -> None:
        self.net, self.log = False, NO_NETWORK

        def back() -> None:
            self.net = True
            self.log += SIGNED_IN
        await self.watch(back)
        self.p.client_close.assert_not_awaited()
        self.assertEqual((self.notices(), self.starts), ([], 0))

    async def test_a_client_that_quit_offline_is_started_when_steam_is_back(self) -> None:
        self.net, self.log = False, NO_NETWORK

        def back() -> None:
            self.running, self.net = False, True
        await self.watch(back)
        self.assertEqual((self.running, self.starts, self.notices()), (True, 1, []))

    async def test_one_that_does_not_reconnect_is_started_again(self) -> None:
        self.net, self.log = False, NO_NETWORK
        await self.watch(lambda: setattr(self, "net", True))
        self.assertEqual((self.running, self.starts, self.notices()), (True, 1, []))

    async def test_never_restarted_under_a_game(self) -> None:
        self.log = NO_NETWORK
        self.p.ctx.launcher.current = {"gameId": "steam:1"}
        await self.watch(lambda: self.assertEqual(self.starts, 0) or setattr(self.p.ctx.launcher, "current", None))
        self.assertEqual(self.starts, 1)

    async def test_a_refusal_is_a_sign_out(self) -> None:
        for how in ("log", "file"):
            with self.subTest(how):
                self.running, self.saved = True, how != "file"
                self.log = answer("Invalid Password") if how == "log" else NO_NETWORK
                self.p.ctx.rpc.notify.reset_mock()
                await self.watch()
                self.assertEqual(self.notices(), ["Valve's Steam client is signed out"])
                self.assertFalse(self.running)

    async def test_no_sign_in_and_no_refusal_is_not_called_signed_out(self) -> None:
        self.log = self.on_start = NO_NETWORK       # Steam in reach, the client stuck
        await self.watch()
        self.assertEqual(self.notices(), ["Valve's Steam client did not sign in"])
        self.assertEqual(self.starts, 1)

    def test_only_a_refusing_answer_counts(self) -> None:
        for word in ("Invalid Password", "Access Denied", "Expired", "Revoked"):
            self.assertTrue(steam._refused_in(answer(word)), word)
        for word in ("OK", "No Connection", "Try another CM", "Service Unavailable", "Rate Limit Exceeded"):
            self.assertFalse(steam._refused_in(answer(word)), word)
        self.assertFalse(steam._refused_in(NO_NETWORK))
        self.assertFalse(steam._refused_in(answer("Expired") + ENDED + NO_NETWORK), "an earlier session's")

    async def test_an_offline_launch_does_not_wait_for_a_sign_in(self) -> None:
        self.p.wait_client_signed_in = mock.AsyncMock(return_value=False)
        for self.net, wait in ((False, steam.CLIENT_OFFLINE_WAIT), (True, steam.CLIENT_SIGN_IN_WAIT)):
            await self.p._wait_client()
            self.p.wait_client_signed_in.assert_awaited_with(wait)


class SteamRejected(unittest.IsolatedAsyncioTestCase):
    def test_only_steams_answer_to_a_logon(self) -> None:
        restore = "could not restore the stored session: refresh token login failed: Login failed: "
        for text in (restore + "invalid credentials", restore + "rate limited", restore + "unknown error AccessDenied",
                     "QR login failed: Login failed: unknown error Expired"):
            self.assertTrue(steam._refused(text), text)
        for text in (
                "refresh token login failed: Network error: IO error: Network is unreachable (os error 101)",
                "refresh token login failed: Network error: invalid peer certificate: certificate expired",
                "refresh token login failed: Login failed: unknown error TryAnotherCM",
                "error sending request: invalid peer certificate: Expired",
                "Access denied while attempting to start the game. Check file permissions.",
                "access_denied the app is not available to this account",
                "api.github.com is rate-limiting requests (HTTP 403); wait before retrying",
                "Remote returned an error code: RateLimitExceeded",
                "QR login failed: QR code was scanned but not approved before it expired",
                "login_expired QR code was scanned but not approved before it expired"):
            self.assertFalse(steam._refused(text), text)

    def test_a_token_past_its_date_needs_a_clock_that_is_right(self) -> None:
        text = "refresh token login failed: Login failed: Access token error: refresh token is expired"
        with tempfile.TemporaryDirectory() as td:
            patch_all(self, steam, CLOCK_SYNCED=Path(td) / "synchronized")
            self.assertFalse(steam._refused(text))
            steam.CLOCK_SYNCED.touch()
            self.assertTrue(steam._refused(text))

    async def test_what_is_saved(self) -> None:
        for message, saved in (("refresh token login failed: Network error: invalid peer certificate: certificate expired", False),
                               ("refresh token login failed: Login failed: invalid credentials", True)):
            with self.subTest(message), tempfile.TemporaryDirectory() as td:
                paths = Paths(home=Path(td) / "home", runtime=Path(td) / "run")
                paths.ensure()
                p = steam.SteamProvider(SimpleNamespace(paths=paths))
                p._ensure_ready = mock.AsyncMock()
                out = json.dumps({"error": message, "type": "unknown"})
                failed = procutil.CommandError(["aurelia"], 77, out)
                run = mock.AsyncMock(side_effect=lambda argv, failed=failed, **_kw: self._fail(argv, failed))
                with mock.patch.object(steam.procutil, "run", run), self.assertRaises(ProviderError):
                    await p._json("list")
                self.assertEqual(p.rejected() is not None, saved)

    def _fail(self, argv, failed):
        if argv[0] == "systemctl":
            return ""
        raise failed


# gogdl 1.4.1's "auth": null when the token cannot be renewed, whatever the
# reason, and exit 0.
GOGDL = """#!{python}
import json
from pathlib import Path
state = Path({state!r})
with open(state / "calls", "a") as fh:
    fh.write("x")
if (state / "broken").exists():
    raise SystemExit("Traceback")
print("null" if (state / "down").exists() or (state / "refused").exists() else json.dumps({{"access_token": "T", "expires_in": 3600}}))
"""


class GogOutOfReach(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        paths = Paths(home=self.state / "home", runtime=self.state / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.p = gog.GogProvider(self.ctx)
        self.p.exe = str(self.state / "gogdl")
        Path(self.p.exe).write_text(GOGDL.format(python=sys.executable, state=str(self.state)))
        Path(self.p.exe).chmod(0o755)
        self.p.auth_file.write_text("{}")
        patch_all(self, gog, _gog_answers=lambda: not (self.state / "down").exists())

    async def says(self) -> str:
        with self.assertRaises(ProviderError) as err:
            await self.p._token()
        return str(err.exception)

    async def test_offline_then_back(self) -> None:
        (self.state / "down").touch()
        said = await self.says()
        self.assertIn("Can't reach GOG", said)
        self.assertNotIn("expired", said)
        self.assertTrue(self.p.has_credentials())
        (self.state / "down").unlink()
        self.assertEqual(await self.p._token(), "T")

    async def test_the_network_back_just_after_is_tried_again(self) -> None:
        (self.state / "down").touch()

        def answers() -> bool:
            (self.state / "down").unlink(missing_ok=True)
            return True
        patch_all(self, gog, _gog_answers=answers)
        self.assertEqual(await self.p._token(), "T")

    async def test_refused_twice_is_expired(self) -> None:
        (self.state / "refused").touch()
        self.assertIn("expired", await self.says())
        self.assertEqual((self.state / "calls").read_text(), "xx")

    async def test_gogdl_failing_is_not_expired(self) -> None:
        (self.state / "broken").touch()
        self.assertEqual(await self.says(), gog.UNCHECKED)
        (self.state / "down").touch()
        self.assertEqual(await self.says(), gog.UNREACHABLE)

    async def test_the_library_keeps_its_games_offline(self) -> None:
        library = Library(self.ctx, [self.p])
        self.ctx.db.sync_provider("gog", [{"key": "1", "title": "Game", "platform": "linux"}])
        (self.state / "down").touch()
        await library.refresh_now("gog")
        self.assertEqual([g["title"] for g in self.ctx.db.games("gog")], ["Game"])


    async def test_a_refusal_is_what_the_library_says(self) -> None:
        library = Library(self.ctx, [self.p])
        (self.state / "refused").touch()
        for _ in range(3):
            await library.refresh_now("gog")
        self.assertIn("expired", (await library.provider_state(self.p))["error"])


# legendary 0.21.1: its own words, checked against the shipped binary without a
# network; a refusal deletes user.json (LockedJSONData.clear).
LEGENDARY = r"""#!{python}
import json, sys
from pathlib import Path
state = Path({state!r})
user = state / "home/.config/mudos/epic/user.json"
say = lambda t: print(t, file=sys.stderr)
if "--offline" in sys.argv:
    print(json.dumps({{"account": "me" if user.exists() else "<not logged in>"}}))
    raise SystemExit
if "list-installed" in sys.argv:
    print("[]")
    raise SystemExit
say("[cli] INFO: Logging in...")
if (state / "down").exists():
    say("[Core] ERROR: HTTP request for login failed: ConnectionError(MaxRetryError(...)), please try again later.")
elif (state / "refused").exists():
    say("[EPCAPI] ERROR: Login to EGS API failed with errorCode: errors.com.epicgames.account.auth_token.invalid_refresh_token")
    say("[Core] ERROR: Stored credentials are no longer valid! Please login again.")
    user.unlink(missing_ok=True)
else:
    print("[]" if "list" in sys.argv else "")
    raise SystemExit
say("[cli] ERROR: Login failed" + ("! Cannot continue with download process." if "install" in sys.argv else ", cannot continue!"))
raise SystemExit(1)
"""


class EpicOutOfReach(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        paths = Paths(home=self.state / "home", runtime=self.state / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.p = epic.EpicProvider(self.ctx)
        self.p._env()
        user = paths.provider_config("epic") / "user.json"
        user.write_text('{"access_token": "x"}')
        self.p.exe = str(self.state / "legendary")
        text = LEGENDARY.format(python=sys.executable, state=str(self.state))
        Path(self.p.exe).write_text(text.replace("home/.config/mudos/epic", str(user.parent.relative_to(self.state))))
        Path(self.p.exe).chmod(0o755)
        self.library = Library(self.ctx, [self.p])
        self.ctx.db.sync_provider("epic", [{"key": "a", "title": "Game", "platform": "windows"}])

    async def refresh(self) -> dict:
        for _ in range(3):
            self.p.recheck_account()
            await self.library.refresh_now("epic")
        return await self.library.provider_state(self.p)

    async def test_offline_keeps_the_games_and_the_sign_in(self) -> None:
        (self.state / "down").touch()
        state = await self.refresh()
        self.assertEqual(state["error"], epic.UNREACHABLE)
        self.assertTrue(state["account"])
        self.assertEqual([g["title"] for g in self.ctx.db.games("epic")], ["Game"])
        (self.state / "down").unlink()
        self.assertEqual((await self.refresh())["error"], "")

    async def test_a_refusal_signs_out(self) -> None:
        (self.state / "refused").touch()
        with self.assertRaises(ProviderError) as err:
            await self.p.catalogue()
        self.assertEqual(str(err.exception), epic.EXPIRED)
        self.assertIsNone((await self.refresh())["account"])

    async def test_an_install(self) -> None:
        for flag, want in (("down", epic.UNREACHABLE), ("refused", epic.EXPIRED)):
            (self.state / flag).touch()
            with self.subTest(flag), self.assertRaises(ProviderError) as err:
                await self.p.install({"id": "epic:a", "extra": {"appName": "a"}}, mock.MagicMock(), self.state / "games")
            self.assertEqual(str(err.exception), want)
            (self.state / flag).unlink()

    async def test_a_launch_that_could_not_sign_in(self) -> None:
        lines = ["[cli] INFO: Logging in...", "[Core] ERROR: HTTP request for login failed: ConnectionError(...)",
                 "[cli] ERROR: Login failed, cannot continue!"]
        self.assertEqual(await self.p._explain_launch(lines), epic.UNREACHABLE)
        self.assertEqual(await self.p._explain_launch(lines[::2]), epic.UNCHECKED)
        self.assertEqual(await self.p._explain_launch(["[cli] INFO: Launching a...", "err: login failed in the game"]), "")


class GogAnswers(unittest.TestCase):
    def test_an_answer_is_one_that_is_not_a_fault(self) -> None:
        def http(code: int):
            return urllib.error.HTTPError(gog.TOKEN_SERVICE, code, "", None, None)
        for err, want in ((http(400), True), (http(401), True), (http(429), False), (http(503), False),
                          (urllib.error.URLError("Temporary failure in name resolution"), False), (TimeoutError(), False)):
            with self.subTest(err), mock.patch.object(gog.urllib.request, "urlopen", side_effect=err):
                self.assertEqual(gog._gog_answers(), want)


if __name__ == "__main__":
    unittest.main()
