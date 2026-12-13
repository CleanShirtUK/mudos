"""Discord out of the box: Mudos's application by default, and not offered
at all by a build without the helper."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mudosd import discord, social
from mudosd.paths import Paths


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


class DiscordOfferedTests(unittest.TestCase):
    def test_not_offered_without_helper(self):
        net = social.DiscordNetwork.__new__(social.DiscordNetwork)
        with patch.object(discord, "find_helper", return_value=""), \
             patch.object(social.Network, "__init__", lambda self, s: None):
            with self.assertRaises(social.NetworkMissing):
                social.DiscordNetwork.__init__(net, SimpleNamespace(ctx=SimpleNamespace(paths=None)))


if __name__ == "__main__":
    unittest.main()
