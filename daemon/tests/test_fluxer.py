"""Fluxer device handoff, Gateway mapping, and direct messages without credentials."""
import asyncio
import json
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import fluxer
from mudosd.paths import Paths
from mudosd.rpc import RpcError

TOKEN = "flx_test_session"
CODE = "ABCDEF-GHIJKL"
SECRET = "private-poll-secret"
SESSION = {"token": TOKEN, "id": "100", "name": "Player"}


def handoff():
    return {"code": CODE, "poll_secret": SECRET, "return_method": "code"}


def completed():
    return {"status": "completed", "token": TOKEN, "user_id": "100", "user": {"username": "Player"}}


def ready():
    return {"session_id": "gateway-session", "user": {"id": "100", "username": "Player"},
            "relationships": [{"id": "200", "type": 1, "user": {"id": "200", "username": "Alex", "avatar": "a_123"}},
                              {"id": "300", "type": 2, "user": {"id": "300", "username": "Blocked"}}],
            "presences": [{"user": {"id": "200"}, "status": "online"}],
            "private_channels": [{"id": "500", "type": 1, "recipients": [{"id": "200"}]},
                                 {"id": "600", "type": 3, "recipients": [{"id": "200"}, {"id": "300"}]}]}


def message(channel="500", author="200"):
    return {"channel_id": channel, "author": {"id": author}, "id": "700", "content": "Hello",
            "timestamp": "2026-12-18T12:00:00Z"}


class FluxerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.ctx = SimpleNamespace(paths=Paths(root, root), rpc=SimpleNamespace(notify=Mock()))
        self.social = SimpleNamespace(ctx=self.ctx, changed=Mock(), incoming=Mock(), forget_network=AsyncMock())
        self.net = fluxer.FluxerNetwork(self.social, connect=Mock())
        self.net._start_gateway = Mock()

    async def test_handoff_keeps_poll_secret_and_session_out_of_rpc(self):
        with (patch.object(fluxer, "POLL_SECONDS", 0),
              patch.object(fluxer, "_request", side_effect=[handoff(), completed(), None]) as request):
            result = await self.net.sign_in()
            self.assertEqual(result["code"], CODE)
            self.assertEqual(result["url"], f"https://fluxer.com/login?handoff=1&code={CODE}")
            self.assertEqual(result["manualUrl"], "https://fluxer.com/login?handoff=1")
            self.assertNotIn("secret", result)
            self.assertNotIn(SECRET, str(result))
            await self.net._handoff_task
            self.assertTrue(self.net.signed_in())
            self.assertEqual(self.net.status()["account"], "Player")
            self.assertNotIn(TOKEN, str(self.net.status()))
            self.assertEqual(stat.S_IMODE(self.net._session_path.stat().st_mode), 0o600)
            self.assertEqual(request.call_args_list[1].args,
                             ("POST", f"/auth/handoff/{CODE}/status", "", {"poll_secret": SECRET}))
            restored = fluxer.FluxerNetwork(self.social, connect=Mock())
            self.assertTrue(restored.signed_in())
            await self.net.sign_out()
            self.assertFalse(self.net.signed_in())
            self.assertFalse(self.net._session_path.exists())
            request.assert_called_with("POST", "/auth/logout", TOKEN, None)
            self.social.forget_network.assert_awaited_once_with("fluxer")

    async def test_declined_handoff_reports_retry(self):
        with (patch.object(fluxer, "POLL_SECONDS", 0),
              patch.object(fluxer, "_request", side_effect=[handoff(), {"status": "denied"}])):
            await self.net.sign_in()
            await self.net._handoff_task
        self.assertFalse(self.net.connecting())
        self.assertFalse(self.net.signed_in())
        self.assertEqual(self.ctx.rpc.notify.call_args.args[0], "signin.failed")

    async def test_transient_poll_errors_retry_until_completed(self):
        """P2-34: a dropped poll, a 429 or a 5xx does not fail the sign-in."""
        busy = [fluxer._Busy("Could not reach Fluxer."), fluxer._Busy("rate limited", code=429),
                fluxer._Busy("Fluxer returned HTTP 502.")]
        with (patch.object(fluxer, "POLL_SECONDS", 0),
              patch.object(fluxer, "_request", side_effect=[handoff(), *busy, {"status": "pending"}, completed()])):
            await self.net.sign_in()
            await self.net._handoff_task
        self.assertTrue(self.net.signed_in())
        self.ctx.rpc.notify.assert_not_called()

    async def test_transient_errors_until_expiry_report_the_last_one(self):
        def request(method, path, token="", body=None):
            if path.endswith("initiate"):
                return {**handoff(), "expires_at": None}
            raise fluxer._Busy("Could not reach Fluxer. Check the connection and try again.")
        with (patch.object(fluxer, "POLL_SECONDS", 0), patch.object(fluxer, "HANDOFF_SECONDS", 0.05),
              patch.object(fluxer, "_request", side_effect=request)):
            await self.net.sign_in()
            await self.net._handoff_task
        self.assertFalse(self.net.connecting())
        method, params = self.ctx.rpc.notify.call_args.args
        self.assertEqual(method, "signin.failed")
        self.assertIn("Could not reach Fluxer", params["message"])

    def test_request_marks_what_is_worth_retrying(self):
        import urllib.error
        for code, transient in ((429, True), (503, True), (404, False)):
            err = urllib.error.HTTPError(fluxer.API, code, "x", {}, None)
            with patch("urllib.request.OpenerDirector.open", side_effect=err), \
                 self.assertRaises(fluxer.RpcError) as caught:
                fluxer._request("GET", "/x")
            self.assertEqual(isinstance(caught.exception, fluxer._Busy), transient, code)
        with patch("urllib.request.OpenerDirector.open", side_effect=TimeoutError()), \
             self.assertRaises(fluxer._Busy):
            fluxer._request("GET", "/x")

    async def test_cancel_during_poll_revokes_late_session(self):
        polling, release = threading.Event(), threading.Event()
        def request(method, path, token="", body=None):
            if path.endswith("initiate"):
                return handoff()
            if path.endswith("status"):
                polling.set()
                if not release.wait(5):
                    raise TimeoutError("test poll not released")
                return completed()
            return None
        with (patch.object(fluxer, "POLL_SECONDS", 0), patch.object(fluxer, "_request", side_effect=request) as fetch):
            await self.net.sign_in()
            try:
                self.assertTrue(await asyncio.to_thread(polling.wait, 5))
                await self.net.cancel_sign_in()
            finally:
                release.set()
            await self.net._handoff_task
        self.assertFalse(self.net.signed_in())
        self.assertFalse(self.net._session_path.exists())
        self.assertIn(("DELETE", f"/auth/handoff/{CODE}", "", {"poll_secret": SECRET}),
                      [call.args for call in fetch.call_args_list])
        self.assertIn(("POST", "/auth/logout", TOKEN), [call.args for call in fetch.call_args_list])

    async def test_gateway_identify_presence_dm_and_resume(self):
        self.net._session = SESSION.copy()
        frames = [{"op": 10, "d": {"heartbeat_interval": 20000}},
                  {"op": 0, "s": 1, "t": "READY", "d": ready()},
                  {"op": 11},
                  {"op": 0, "s": 2, "t": "PRESENCE_UPDATE", "d": {"user": {"id": "200"}, "status": "idle"}},
                  {"op": 0, "s": 3, "t": "MESSAGE_CREATE", "d": message()},
                  {"op": 0, "s": 4, "t": "MESSAGE_CREATE", "d": message("600")},
                  {"op": 7}]
        ws = SimpleNamespace(recv=AsyncMock(side_effect=[json.dumps(frame) for frame in frames]), send=AsyncMock())
        await self.net._gateway_session(ws)
        sent = [json.loads(call.args[0]) for call in ws.send.call_args_list]
        self.assertEqual(sent[0]["op"], 2)
        self.assertEqual(sent[1], {"op": 1, "d": None})
        friends = await self.net.friends()
        self.assertEqual([(f["key"], f["state"], f["canChat"]) for f in friends], [("fluxer:200", "away", True)])
        self.assertIn("/avatars/200/a_123.png", friends[0]["avatar"])
        self.social.incoming.assert_called_once()
        self.assertEqual(self.social.incoming.call_args.args[:2], ("fluxer", "200"))
        self.assertEqual(self.social.incoming.call_args.args[2]["text"], "Hello")
        resume = SimpleNamespace(recv=AsyncMock(side_effect=[json.dumps(frames[0]), json.dumps({"op": 9, "d": False})]), send=AsyncMock())
        await self.net._gateway_session(resume)
        self.assertEqual(json.loads(resume.send.call_args_list[0].args[0]),
                         {"op": 6, "d": {"token": TOKEN, "session_id": "gateway-session", "seq": 4}})
        self.assertEqual(self.net._session_id, "")

    async def test_only_friends_direct_messages_and_history(self):
        self.net._session = SESSION.copy()
        self.net._dispatch("READY", ready())
        with patch.object(fluxer, "_request", side_effect=[[message(), message(author="100")], None, {"id": "501"}, None]) as fetch:
            history = await self.net.history("200")
            self.assertEqual([m["mine"] for m in history], [False, True])
            await self.net.send("200", "Reply")
            self.net._dispatch("RELATIONSHIP_ADD", {"id": "201", "type": 1, "user": {"username": "Second"}})
            await self.net.send("201", "Hi")
        self.assertEqual([call.args[1] for call in fetch.call_args_list], ["/channels/500/messages?limit=50",
                         "/channels/500/messages", "/users/@me/channels", "/channels/501/messages"])
        with self.assertRaises(RpcError):
            await self.net.send("300", "Blocked")
        self.net._dispatch("RELATIONSHIP_REMOVE", {"id": "200"})
        with self.assertRaises(RpcError):
            await self.net.history("200")

    async def test_older_messages_are_asked_for_a_hundred_at_a_time(self):
        self.net._session = SESSION.copy()
        self.net._dispatch("READY", ready())
        pages = [[{**message(), "id": str(1000 - n)} for n in range(100)], [{**message(), "id": str(900 - n)} for n in range(20)]]
        with patch.object(fluxer, "_request", side_effect=pages) as fetch:
            found = await self.net.history("200", 150)
        self.assertEqual((len(found), found.more), (120, False))
        self.assertEqual([call.args[1] for call in fetch.call_args_list], ["/channels/500/messages?limit=100",
                         "/channels/500/messages?limit=50&before=901"])

    async def test_rejected_token_clears_saved_session(self):
        self.net._save_session(SESSION.copy())
        self.net._dispatch("READY", ready())
        with (patch.object(fluxer, "_request", side_effect=RpcError("Expired", code=401)), self.assertRaises(RpcError)):
            await self.net.history("200")
        self.assertFalse(self.net.signed_in())
        self.assertFalse(self.net._session_path.exists())


if __name__ == "__main__":
    unittest.main()
