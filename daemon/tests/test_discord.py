"""Discord out of the box: Mudos's application by default, and not offered
at all by a build without the helper."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mudosd import discord, social
from mudosd.paths import Paths
from mudosd.rpc import RpcError


class DiscordDefaultsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.ctx = SimpleNamespace(paths=Paths(home=self.home, runtime=self.home / "run"))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def bridge(self) -> discord.DiscordBridge:
        return discord.DiscordBridge(self.ctx, SimpleNamespace(state=""))

    def test_mudos_application_by_default(self):
        self.assertEqual(self.bridge().client_id(), "1580086076989644931")

    def test_discord_json_overrides(self):
        cfg = self.home / ".config/mudos/discord.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text(json.dumps({"clientId": "42"}))
        self.assertEqual(self.bridge().client_id(), "42")
        cfg.write_text("{broken")
        self.assertEqual(self.bridge().client_id(), discord.DEFAULT_CLIENT_ID)

    def test_configured_needs_only_the_helper(self):
        with patch.object(discord, "find_helper", return_value="/usr/bin/mudos-discord"):
            self.assertTrue(self.bridge().configured())
        with patch.object(discord, "find_helper", return_value=""):
            self.assertFalse(self.bridge().configured())

    def test_helper_found_in_home_prefix_off_path(self):
        exe = self.home / ".local/bin/mudos-discord"
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\n")
        os.chmod(exe, 0o755)
        with patch.object(discord.shutil, "which", return_value=None), \
             patch.object(discord.Path, "home", return_value=self.home):
            self.assertEqual(discord.find_helper(), str(exe))


class DiscordAttempts(unittest.IsolatedAsyncioTestCase):
    """Backed out, and opened again: only the code on the screen counts."""

    async def asyncSetUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.bridge = discord.DiscordBridge(SimpleNamespace(paths=Paths(home=home, runtime=home / "run")), None)
        self.bridge.exe = "/x/mudos-discord"
        self.polled: list[str] = []
        self.gates = [threading.Event(), threading.Event()]
        self.asked = 0
        for event in self.gates:
            self.addCleanup(event.set)

        def post(path, _form):
            mine = self.asked
            self.asked += 1
            self.gates[mine].wait(10)
            return 200, {"device_code": f"d{mine}", "user_code": f"C{mine}", "verification_uri": "https://example.org"}

        async def wait(code, _interval, _expires):
            self.polled.append(code)
            await asyncio.Event().wait()

        for p in (patch.object(discord, "_post", post), patch.object(self.bridge, "_wait_for_approval", wait)):
            p.start()
            self.addCleanup(p.stop)

    async def until(self, true):
        for _ in range(500):
            if true():
                return
            await asyncio.sleep(0.01)
        self.fail("it did not happen")

    async def test_an_older_answer_does_not_end_the_newer_one(self):
        older = asyncio.create_task(self.bridge.sign_in())
        await self.until(lambda: self.asked == 1)
        newer = asyncio.create_task(self.bridge.sign_in())
        await self.until(lambda: self.asked == 2)
        self.gates[1].set()
        self.assertEqual((await newer)["code"], "C1")
        self.gates[0].set()
        with self.assertRaises(RpcError):
            await older
        await asyncio.sleep(0)
        self.assertEqual(self.polled, ["d1"])
        self.assertFalse(self.bridge._signin.done())
        self.bridge._signin.cancel()

    async def test_a_new_start_ends_the_old_code(self):
        self.gates[0].set()
        await self.bridge.sign_in()
        old = self.bridge._signin
        again = asyncio.create_task(self.bridge.sign_in())
        await self.until(lambda: self.asked == 2)
        await asyncio.sleep(0)
        self.assertTrue(old.cancelled())
        self.gates[1].set()
        await again
        self.bridge._signin.cancel()


class DiscordOfferedTests(unittest.TestCase):
    def test_not_offered_without_helper(self):
        net = social.DiscordNetwork.__new__(social.DiscordNetwork)
        with patch.object(discord, "find_helper", return_value=""), \
             patch.object(social.Network, "__init__", lambda self, s: None):
            with self.assertRaises(social.NetworkMissing):
                social.DiscordNetwork.__init__(net, SimpleNamespace(ctx=SimpleNamespace(paths=None)))


if __name__ == "__main__":
    unittest.main()
