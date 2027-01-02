import asyncio
import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

from mudosd.jobs import Job, JobQueue
from mudosd.providers import itchio
from mudosd.providers.base import ProviderError
from mudosd.providers.butlerd import Butler
from mudosd.providers.itchio import ItchioProvider


class FakeServer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch("asyncio.open_connection", self.connect))
        self.process = Mock(returncode=None, stdout=asyncio.StreamReader(), wait=AsyncMock())
        self.process.stdout.feed_data(b'boot\n{}\n' + json.dumps({
            "type": "butlerd/listen-notification", "secret": "private",
            "tcp": {"address": "127.0.0.1:4321"}}).encode() + b"\n")
        self.process.stdout.feed_eof()
        self.spawn = AsyncMock(return_value=self.process)
        self.enterContext(patch("asyncio.create_subprocess_exec", self.spawn))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = Butler(Path("fake"), self.root / "test.db", True)
        self.addAsyncCleanup(self.client.close)
        self.calls = []
        self.replies = {}
        self.answers = []
        self.closed = asyncio.Event()

    async def connect(self, host, port, **kwargs):
        self.assertEqual((host, port), ("127.0.0.1", 4321))
        client, server = asyncio.StreamReader(), asyncio.StreamReader()

        def pipe(destination):
            return Mock(write=destination.feed_data, close=destination.feed_eof,
                        drain=AsyncMock(), wait_closed=AsyncMock())

        task = asyncio.create_task(self.serve(server, pipe(client)))
        self.addAsyncCleanup(self.finish, task)
        return client, pipe(server)

    async def finish(self, task):
        await task

    async def serve(self, reader, writer):
        async def send(**message):
            writer.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
            await writer.drain()

        try:
            auth = json.loads(await reader.readline())
            if auth["method"] != "Meta.Authenticate" or auth["params"] != {"secret": "private"}:
                return
            await send(id=auth["id"], result={"ok": True})
            call = json.loads(await reader.readline())
            method = call["method"]
            self.calls.append((method, call["params"]))
            reply = self.replies.get(method, {})
            if callable(reply):
                reply = await reply(send, reader)
            if reply is None:
                return
            if "error" in reply:
                await send(id=call["id"], error=reply["error"])
            else:
                await send(id=call["id"], result=reply)
            await reader.read()
        finally:
            writer.close()
            self.closed.set()


class Transport(FakeServer):
    async def test_conversations(self):
        async def exchange(send, reader):
            await send(method="Progress", params={"progress": .5})
            for method in ["Choose", "Unknown"]:
                await send(method=method, id="server")
                self.answers.append(json.loads(await reader.readline()))
            return {"done": True}

        async def choose(method, params):
            if method == "Choose":
                return {"index": 0}

        self.replies["Perform"] = exchange
        note = Mock()
        result, _ = await asyncio.gather(self.client.call("Perform", notify=note, request=choose),
                                         self.client.call("Other"))
        self.assertTrue(result["done"])
        note.assert_called_once_with("Progress", {"progress": .5})
        self.assertEqual(self.answers[0]["result"], {"index": 0})
        self.assertEqual(self.answers[1]["error"]["code"], -32601)
        self.spawn.assert_awaited_once()
        self.assertIn("--low-power", self.spawn.call_args.args)
        await self.client.close()
        self.process.terminate.assert_called_once()
        self.process.wait.assert_awaited_once()

    async def test_reject_remote_address(self):
        self.process.stdout = asyncio.StreamReader()
        self.process.stdout.feed_data(json.dumps({
            "type": "butlerd/listen-notification", "secret": "private",
            "tcp": {"address": "192.0.2.1:1234"}}).encode() + b"\n")
        self.process.stdout.feed_eof()
        with self.assertRaises(ProviderError):
            await self.client.call("Version.Get")
        self.assertFalse(self.calls)
        self.process.terminate.assert_called_once()

    async def test_failure_and_disconnect(self):
        self.replies = {"Fail": {"error": {"code": 404, "message": "private"}}, "Drop": None}
        for method in self.replies:
            with self.assertRaises(ProviderError) as caught:
                await self.client.call(method)
            self.assertNotIn("private", str(caught.exception))


class Store(FakeServer):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        root = self.root
        paths = SimpleNamespace(data=root, provider_config=lambda _: root, install_root=lambda _: root)
        self.settings = {"itchio.profile": 73}
        self.ctx = SimpleNamespace(paths=paths, profile="pc", rpc=Mock(),
                                   db=SimpleNamespace(setting=self.settings.get, unsaved=False,
                                                      set_setting=self.settings.__setitem__,
                                                      games=lambda _: []))
        self.provider = ItchioProvider(self.ctx)
        self.provider.butler = self.client
        self.enterContext(patch.object(self.provider, "ensure_butler", AsyncMock(return_value=self.client.exe)))
        self.ctx.web = Mock()
        self.job = Job("itchio:9", "Test", "install")
        self.game = {"id": 9, "title": "Test", "platforms": {"linux": "amd64"}}
        self.cave = {"game": self.game, "id": "abc", "stats": {"installedAt": "today"},
                     "installInfo": {"installFolder": "/games/test", "installedSize": 123}}
        self.native = {"type": "default", "platforms": {"linux": "amd64"}, "id": 5}
        self.replies = {
            "Fetch.ProfileOwnedKeys": {"items": [{"game": self.game, "key": "private"}]},
            "Fetch.Caves": {"items": []},
            "Fetch.GameOwnership": {"owned": True, "downloadKeyId": 22},
            "Fetch.GameUploads": {"uploads": [{"type": "soundtrack"}, self.native]},
            "Install.Locations.List": {"installLocations": []},
            "Install.Locations.Add": {"installLocation": {"id": "internal"}},
            "Install.Queue": {"id": "task", "stagingFolder": "partial"},
            "Install.Cancel": {"didCancel": True},
        }


class Downloads(Store):
    async def test_owned_and_installed(self):
        async def first(send, reader):
            self.replies["Fetch.ProfileOwnedKeys"] = {"items": [{"game": self.game}]}
            return {"items": [{"game": {"id": 8, "title": "Other"}}], "nextCursor": "more"}

        self.replies["Fetch.ProfileOwnedKeys"] = first
        self.replies["Fetch.Caves"] = {"items": [self.cave, {**self.cave, "stats": {}},
            {**self.cave, "id": "xyz", "game": {"id": 10, "title": "Installed"}}]}
        games = await self.provider.catalogue()
        self.assertEqual([g["key"] for g in games], ["8", "9", "10"])
        self.assertEqual(self.calls[1][1]["cursor"], "more")
        self.assertEqual(games[1]["install_path"], "/games/test")
        self.assertFalse(games[0]["installed"])
        self.assertTrue(games[2]["installed"])
        with self.assertRaises(ProviderError):
            await self.provider.install(games[2], self.job)

    async def test_bundle_does_not_claim_or_queue(self):
        entry, = await self.provider.catalogue()
        self.replies["Fetch.GameOwnership"] = {"owned": True, "bundleId": 7}
        with self.assertRaises(ProviderError):
            await self.provider.install(entry, self.job)
        self.assertEqual(self.calls[-1][0], "Fetch.GameOwnership")
        self.assertFalse(any("Claim" in m or "Purchase" in m for m, params in self.calls))

    async def test_queue_pause_resume(self):
        reached = asyncio.Event()
        stopped = asyncio.Event()

        async def cancel(send, reader):
            stopped.set()
            return {"didCancel": True}

        self.replies["Install.Cancel"] = cancel

        async def perform(send, reader):
            await send(method="Progress", params={"progress": .25, "bps": 80})
            reached.set()
            await stopped.wait()
            return {"error": {"code": 499}}

        self.replies["Install.Perform"] = perform
        game, = await self.provider.catalogue()
        self.assertNotIn("private", str(game))
        queue = JobQueue(self.ctx)
        job = queue.submit("itchio:9", "Test", "install", lambda j: self.provider.install(game, j))
        task = asyncio.create_task(queue._execute(job, "itchio", {}))
        await asyncio.wait_for(reached.wait(), 2)
        async with asyncio.timeout(2):
            while job.progress != .25:
                await asyncio.sleep(0)
        self.assertEqual(job.rate, 80)
        queue.pause(job.id)
        await task
        self.assertEqual(job.state, "paused")
        self.assertEqual(self.calls[-1], ("Install.Cancel", {"id": "task"}))
        self.replies["Install.Perform"] = {"caveId": "abc"}
        queue.resume(job.id)
        await queue._execute(job, "itchio", {})
        self.assertEqual(job.state, "done")
        queued = [p for method, p in self.calls if method == "Install.Queue"]
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["upload"], self.native)
        self.assertEqual(self.calls[-1][1]["stagingFolder"], "partial")

    async def test_failed_install_hides_error_body_and_does_not_requeue(self):
        self.replies["Install.Perform"] = {"error": {"code": 500, "message": "private"}}
        entry, = await self.provider.catalogue()
        with self.assertRaises(ProviderError) as caught:
            await self.provider.install(entry, self.job)
        self.assertNotIn("private", str(caught.exception))
        self.assertEqual([m for m, p in self.calls].count("Install.Queue"), 1)

    async def test_update_uninstall(self):
        self.replies["Fetch.Caves"] = {"items": [self.cave]}
        self.replies["CheckUpdate"] = {"updates": [
            {"direct": False, "caveId": "other"}, {"direct": True, "caveId": "abc",
             "choices": [{"upload": self.native, "build": {"id": 6}}]}]}
        self.assertEqual(await self.provider.updates(), ["9"])
        game, = await self.provider.catalogue()
        await self.provider.update(game, self.job)
        self.assertEqual(self.calls[-2][1]["reason"], "update")
        self.assertEqual(self.calls[-2][1]["build"], {"id": 6})
        await self.provider.uninstall(game)
        self.assertEqual(self.calls[-1], ("Uninstall.Perform", {"caveId": "abc"}))


class Launch(Store):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.replies["Fetch.Caves"] = {"items": [self.cave]}
        self.replies["Launch.Inspect"] = {"actions": [{"action": {"name": "play", "path": "game"},
            "matches": [{"relativePath": "game", "candidate": {"flavor": "linux"}}]}]}
        self.replies["Launch.External"] = self.external
        self.entry, = await self.provider.catalogue()

    async def external(self, send, reader):
        await send(method="ExternalLaunch", id=7, params={"installFolder": "/games/test",
            "target": {"relativePath": "game", "fullTargetPath": "/games/test/game"},
            "workingDirectory": "/games/test/sub", "env": {"ITCHIO_API_KEY": "private"}, "args": ["--play"]})
        self.answers.append(json.loads(await reader.readline())["result"])
        if self.answers[-1]["started"]:
            await send(method="ExternalLaunch.Wait", id=8)
            self.answers.append(json.loads(await reader.readline())["result"])
        return {}

    async def test_external(self):
        spec = await self.provider.launch(self.entry)
        self.assertEqual(spec.argv, ["/games/test/game", "--play"])
        self.assertEqual(spec.cwd, "/games/test/sub")
        self.assertNotIn("private", repr(spec))
        self.assertEqual(spec.session.private_env["ITCHIO_API_KEY"], "private")
        self.assertEqual(self.calls[-1][1]["target"]["actionName"], "play")
        self.assertFalse(self.answers)
        spec.session.started.set_result(True)
        spec.session.crashed.set_result(False)
        await asyncio.wait_for(spec.session.conversation, 1)
        self.assertEqual(self.answers, [{"started": True}, {"crashed": False}])

    async def test_launcher_scope(self):
        from mudosd import launcher

        self.ctx.mode = "desktop"
        self.ctx.framegen = self.ctx.library = Mock()
        player = launcher.Launcher(self.ctx)
        for method in ("_end_leftovers", "_discover_units", "_watch_launch_progress", "_any_active"):
            setattr(player, method, AsyncMock(return_value=False))
        player._write_game_file = Mock()
        self.enterContext(patch.object(launcher, "_end_unit", AsyncMock()))
        self.enterContext(patch.object(launcher, "_unit_log", AsyncMock(return_value=[])))
        self.enterContext(patch.object(launcher, "pad_type_env", return_value={}))
        spawn = AsyncMock(return_value=SimpleNamespace(wait=AsyncMock(return_value=1)))
        self.enterContext(patch("asyncio.create_subprocess_exec", spawn))
        spec = await self.provider.launch(self.entry)
        await player.launch({"id": "itchio:9", "title": "Test"}, spec)
        self.assertEqual(spawn.call_args.kwargs["env"]["ITCHIO_API_KEY"], "private")
        self.assertNotIn("private", str(player._write_game_file.call_args_list))
        await asyncio.wait_for(spec.session.conversation, 2)
        self.assertEqual(self.answers, [{"started": True}, {"crashed": True}])

    async def test_abort(self):
        spec = await self.provider.launch(self.entry)
        await spec.session.abort()
        self.assertEqual(self.answers, [{"started": False}])

    async def test_windows_uses_the_mudos_runner(self):
        self.ctx.paths.games = self.root
        self.replies["Launch.Inspect"] = {"candidates": [{"path": "game", "flavor": "windows"}]}
        self.enterContext(patch.object(itchio.windows, "umu_run", return_value="/fake/umu-run"))
        self.enterContext(patch.object(itchio.windows, "prefix_for", return_value=self.root))
        env = self.enterContext(patch.object(itchio.windows, "umu_env", AsyncMock(return_value={"STORE": "itchio"})))
        spec = await self.provider.launch(self.entry)
        self.assertEqual(spec.argv[:2], ["/fake/umu-run", "/games/test/game"])
        env.assert_awaited_once_with("itchio", "9", self.root)
        await spec.session.abort()

    async def test_old_butler(self):
        async def run(send, reader):
            await send(method="LaunchRunning", params={"pid": 123})
            return {}

        self.replies["Launch.External"] = {"error": {"code": -32601}}
        self.replies["Launch"] = run
        spec = await self.provider.launch(self.entry)
        await spec.handoff()
        self.assertEqual(self.calls[-1][0], "Launch")
        self.assertEqual(self.calls[-1][1]["caveId"], "abc")
        self.replies["Launch.External"] = {"error": {"code": 5001}}
        with self.assertRaises(ProviderError):
            await self.provider.launch(self.entry)
        self.assertEqual(self.calls[-1][0], "Launch.External")


class OAuth(Store):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.settings.clear()
        self.enterContext(patch.object(itchio, "CLIENT_ID", "example"))
        self.profile = {"id": 73, "user": {"username": "player"}}
        self.replies.update({
            "Profile.LoginWithOAuthCode": {"profile": self.profile, "cookie": {"access_token": "private"}},
            "Profile.List": {"profiles": [self.profile]},
            "Profile.UseSavedLogin": {"profile": self.profile},
            "Profile.Forget": {"success": True},
        })

    async def test_not_configured(self):
        with patch.object(itchio, "CLIENT_ID", ""), self.assertRaisesRegex(ProviderError, "not set up yet"):
            await self.provider.sign_in_start()
        self.assertFalse(self.calls)

    async def test_pkce_and_saved_login(self):
        login = await self.provider.sign_in_start()
        fields = parse_qs(urlsplit(login.url).query)
        self.assertEqual(fields["scope"], ["profile:me profile:owned game:view:uploads"])
        self.assertEqual(fields["code_challenge_method"], ["S256"])
        state, = fields["state"]
        callback = f"{itchio.REDIRECT}?code=sample&state={state}"
        self.assertRegex(callback, login.capture)
        await self.provider.sign_in_complete(callback + "\npage text", login.session)
        method, params = self.calls[-1]
        self.assertEqual(method, "Profile.LoginWithOAuthCode")
        digest = hashlib.sha256(params["codeVerifier"].encode()).digest()
        self.assertEqual(fields["code_challenge"], [base64.urlsafe_b64encode(digest).decode().rstrip("=")])
        self.assertEqual(params["redirectUri"], fields["redirect_uri"][0])
        self.assertEqual(self.settings, {"itchio.profile": 73})
        self.provider.recheck_account()
        self.assertEqual(await self.provider.account(), {"name": "player"})
        self.assertEqual(self.calls[-1], ("Profile.UseSavedLogin", {"profileId": 73}))
        with self.assertRaises(ProviderError):
            await self.provider.sign_in_complete(callback, login.session)
        await self.provider.sign_out()
        self.assertFalse(self.provider.has_credentials())
        self.assertEqual(self.calls[-1], ("Profile.Forget", {"profileId": 73}))
        self.ctx.web.forget.assert_called_once_with("itchio")

    async def test_state_redirect_cancel(self):
        for bad in ("bad", "origin", "cancel"):
            login = await self.provider.sign_in_start()
            origin = "other://callback" if bad == "origin" else itchio.REDIRECT
            state = "wrong" if bad == "bad" else login.session
            if bad == "cancel":
                await self.provider.sign_in_cancel()
            with self.assertRaises(ProviderError):
                await self.provider.sign_in_complete(f"{origin}?code=test&state={state}", login.session)
        self.assertFalse(self.calls)


class Browser(Store):
    async def test_browser_only_and_mixed(self):
        web = {"id": 16, "title": "Web", "type": "html"}
        self.game["type"] = "html"
        self.replies["Fetch.ProfileOwnedKeys"] = {"items": [{"game": web}, {"game": self.game}]}
        browser, mixed = await self.provider.catalogue()
        self.assertEqual(browser["extra"]["unsupported"], "This game only runs in a browser.")
        with self.assertRaisesRegex(ProviderError, "browser"):
            await self.provider.install(browser, self.job)
        self.assertNotIn("unsupported", mixed["extra"])
        await self.provider.install(mixed, self.job)
        self.assertEqual(self.calls[-1][0], "Install.Perform")

    async def test_source_enabled_by_default(self):
        from mudosd import __main__ as startup
        self.ctx.mode = "console"
        for name in list(vars(startup)):
            if name != "ItchioProvider" and (name.endswith("Provider") or name == "ManagedLauncher"):
                self.enterContext(patch.object(startup, name, Mock()))
        sources = startup.build_providers(self.ctx)
        self.assertEqual([p.id for p in sources if isinstance(p, ItchioProvider)], ["itchio"])
        self.spawn.assert_not_called()

    async def test_adult_tag_marked_and_butler_pin_verified(self):
        self.assertTrue(itchio.CLIENT_ID)
        self.assertEqual(len(itchio.BUTLER_SHA256), 64)
        self.assertTrue(itchio._is_adult({"hasAdultContent": True}))
        self.assertTrue(itchio._is_adult({"tags": [{"name": "NSFW"}]}))
        self.assertFalse(itchio._is_adult({"tags": [{"name": "Platformer"}]}))
        self.assertEqual(await self.provider.available(), (True, ""))
        self.game["tags"] = ["18+"]
        self.replies["Fetch.ProfileOwnedKeys"] = {"items": [{"game": self.game}]}
        (entry,) = await self.provider.catalogue()
        self.assertTrue(entry["extra"].get("adult"))
