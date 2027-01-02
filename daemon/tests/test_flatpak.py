"""The Flatpak provider's recipes, utility apps, the order of systems, and moving
old "ports" rows to it."""
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import recipes
from mudosd.db import Database
from mudosd.library import _platforms
from mudosd.providers.base import ProviderError
from mudosd.providers.emulation import load_systems
from mudosd.providers.flatpak import FlatpakProvider
from mudosd.rpc import RpcError

FAKE_FLATPAK = r"""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with Path(__file__).with_name("calls").open("a") as log:
    print(json.dumps(args), file=log)
state_file = Path(__file__).with_name("state.json")
state = json.loads(state_file.read_text()) if state_file.exists() else {}

if args[:2] == ["list", "--app"]:
    for aid, info in state.items():
        print(f"{aid}\t{info['name']}\t{info['installation']}")
elif args[:3] == ["list", "--user", "--app"]:
    for aid, info in state.items():
        if info["installation"] == "user":
            print(aid)
elif args[:1] == ["install"]:
    aid = args[-1]
    state[aid] = {"name": aid.rsplit(".", 1)[-1], "installation": "user"}
    state_file.write_text(json.dumps(state))
elif args[:1] == ["uninstall"]:
    aid = args[-1]
    state.pop(aid, None)
    state_file.write_text(json.dumps(state))
elif args[:1] == ["run"]:
    pass
sys.exit(int(os.environ.get("FLATPAK_EXIT", "0")))
"""


class RecipesTest(unittest.TestCase):
    def test_flatpak_recipes(self):
        found = recipes.load_flatpaks()
        self.assertEqual(found["supertux"].flatpak, "org.supertuxproject.SuperTux")
        self.assertEqual(found["supertux"].args, ["--fullscreen"])
        self.assertIn("supertuxkart", found)

    def test_every_system_has_a_launch_date(self):
        for system in load_systems().values():
            self.assertRegex(system.released, r"^\d{4}-\d{2}-\d{2}$", system.id)


class SystemOrderTest(unittest.TestCase):
    def test_newest_first(self):
        games = [{"platform": p, "installed": False} for p in ("ps2", "snes", "switch", "gba")]
        self.assertEqual([p["id"] for p in _platforms(games)], ["switch", "gba", "ps2", "snes"])


class RetirePortsTest(unittest.TestCase):
    def test_flatpak_rows_move_and_ports_go(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.db"
            Database(path).conn.close()
            conn = sqlite3.connect(path)
            row = "INSERT INTO games (id, provider, key, title, sort_title, extra, added_at, last_played) VALUES (?,?,?,?,?,?,?,?)"
            conn.execute(row, ("ports:supertux", "ports", "supertux", "SuperTux", "supertux",
                               '{"flatpak": "org.supertuxproject.SuperTux"}', time.time(), 123.0))
            conn.execute(row, ("ports:zelda64recomp", "ports", "zelda64recomp", "Zelda", "zelda",
                               '{"flatpak": ""}', time.time(), 5.0))
            conn.execute("INSERT INTO user_game (id, favourite) VALUES ('ports:supertux', 1)")
            conn.execute("INSERT INTO user_game (id, favourite) VALUES ('ports:zelda64recomp', 1)")
            conn.execute("PRAGMA user_version=2")      # a library from before the change
            conn.commit()
            conn.close()
            db = Database(path)
            self.assertEqual(db.games("ports"), [])
            moved = db.game("flatpak:supertux")
            self.assertEqual(moved["provider"], "flatpak")
            self.assertEqual(moved["last_played"], 123.0)
            self.assertEqual([r[0] for r in db.conn.execute("SELECT id FROM user_game")], ["flatpak:supertux"])
            # Done once: the Store's PC ports, which are "ports" again, stay.
            db.conn.execute(row, ("ports:banjo", "ports", "banjo", "Banjo", "banjo", "{}", time.time(), 9.0))
            db.conn.close()
            self.assertEqual([g["id"] for g in Database(path).games("ports")], ["ports:banjo"])


class FlatpakUtilityAppsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        tool = self.root / "flatpak"
        tool.write_text(f"#!{sys.executable}\n" + FAKE_FLATPAK)
        tool.chmod(0o700)
        self.calls = self.root / "calls"
        self.calls.touch()
        self.state = self.root / "state.json"
        self.state.write_text(json.dumps({
            "com.discordapp.Discord": {"name": "Discord", "installation": "user"},
            "org.supertuxproject.SuperTux": {"name": "SuperTux", "installation": "user"},
            "org.example.NotePad": {"name": "NotePad", "installation": "user"},
            "org.videolan.VLC": {"name": "VLC", "installation": "system"},
        }))
        self.enterContext(patch.dict(os.environ, PATH=str(self.root)))
        self.ctx = Mock()
        self.ctx.launcher = Mock(session_env={"DISPLAY": ":0"})
        self.ctx.launcher.launch = AsyncMock(return_value={"gameId": "flatpak:test", "state": "running"})
        self.ctx.jobs = None
        self.ctx.rpc = Mock()
        self.provider = FlatpakProvider(self.ctx)

    def commands(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines() if line.strip()]

    async def test_list_apps_merges_installed_and_curated_excluding_games(self):
        res = await self.provider.list_apps()
        self.assertTrue(res["available"])
        apps = res["apps"]
        app_ids = [a["appId"] for a in apps]
        # Game recipe is excluded from utility apps.
        self.assertNotIn("org.supertuxproject.SuperTux", app_ids)
        # Curated installed + extra installed appear before uninstalled curated apps.
        self.assertIn("com.discordapp.Discord", app_ids)
        self.assertIn("org.example.NotePad", app_ids)
        self.assertIn("com.moonlight_stream.Moonlight", app_ids)
        self.assertTrue(all(a["isUtility"] for a in apps))
        installed_flags = [a["installed"] for a in apps]
        first_uninstalled = installed_flags.index(False)
        self.assertTrue(all(installed_flags[:first_uninstalled]))
        self.assertFalse(any(installed_flags[first_uninstalled:]))

    async def test_install_launch_and_uninstall_lifecycle(self):
        with self.assertRaises(ProviderError):
            await self.provider.launch_app("com.moonlight_stream.Moonlight")
        inst = await self.provider.install_app("com.moonlight_stream.Moonlight")
        self.assertEqual(inst, {"installed": True, "appId": "com.moonlight_stream.Moonlight"})
        launched = await self.provider.launch_app("com.moonlight_stream.Moonlight")
        self.assertEqual(launched, {
            "launched": True,
            "appId": "com.moonlight_stream.Moonlight",
            "gameId": "flatpak:com.moonlight_stream.Moonlight",
        })
        self.ctx.launcher.launch.assert_awaited_once()
        game_arg, spec_arg = self.ctx.launcher.launch.call_args.args
        self.assertEqual(game_arg["id"], "flatpak:com.moonlight_stream.Moonlight")
        self.assertEqual(game_arg["provider"], "flatpak")
        self.assertEqual(game_arg["key"], "com.moonlight_stream.Moonlight")
        self.assertEqual(game_arg["title"], "Moonlight")
        self.assertEqual(spec_arg.argv, ["flatpak", "run", "com.moonlight_stream.Moonlight"])
        uninstalled = await self.provider.uninstall_app("com.moonlight_stream.Moonlight")
        self.assertEqual(uninstalled, {"uninstalled": True, "appId": "com.moonlight_stream.Moonlight"})
        cmds = self.commands()
        self.assertIn(["install", "--user", "--noninteractive", "-y", "flathub", "com.moonlight_stream.Moonlight"], cmds)
        self.assertIn(["uninstall", "--user", "--noninteractive", "-y", "com.moonlight_stream.Moonlight"], cmds)
        self.ctx.rpc.notify.assert_any_call(
            "apps.changed", {"provider": "flatpak", "appId": "com.moonlight_stream.Moonlight"}
        )

    async def test_launch_without_recipe_uses_flatpak_id(self):
        spec = await self.provider.launch({"key": "com.discordapp.Discord", "title": "Discord"})
        self.assertEqual(spec.argv, ["flatpak", "run", "com.discordapp.Discord"])
        with self.assertRaises(ProviderError):
            await self.provider.launch({"key": "not-a-flatpak", "title": "Bad"})

    async def test_launch_app_requires_launcher(self):
        self.ctx.launcher = None
        with self.assertRaises(ProviderError):
            await self.provider.launch_app("com.discordapp.Discord")

    async def test_rpc_install_app_queues_job_when_available(self):
        self.ctx.jobs = Mock()
        self.ctx.jobs.submit.return_value = Mock(id=42)
        res = await self.provider.rpc_install_app("com.moonlight_stream.Moonlight")
        self.assertEqual(res, {
            "queued": True,
            "jobId": 42,
            "appId": "com.moonlight_stream.Moonlight",
        })
        self.ctx.jobs.submit.assert_called_once()

    async def test_rejects_invalid_ids_and_system_uninstall(self):
        for bad in ("", "invalid", "-h", "com.bad;id", "com.bad/name"):
            with self.assertRaises(RpcError):
                await self.provider.rpc_install_app(bad)
            with self.assertRaises(RpcError):
                await self.provider.rpc_launch_app(bad)
        with self.assertRaises(RpcError):
            await self.provider.rpc_uninstall_app("org.videolan.VLC")

    async def test_missing_flatpak_binary_returns_clear_unavailable(self):
        (self.root / "flatpak").unlink()
        res = await self.provider.rpc_apps()
        self.assertFalse(res["available"])
        self.assertIn("Flatpak", res["reason"])
        self.assertTrue(len(res["apps"]) > 0)
        self.assertFalse(any(a["installed"] for a in res["apps"]))


if __name__ == "__main__":
    unittest.main()
