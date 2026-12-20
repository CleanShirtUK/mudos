"""Tests for the 26 manual-testing fixes & features."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import db, gamepad_profiles, perfoverlay, social, system  # noqa: E402
from mudosd.providers import emulation, ports  # noqa: E402


class FakeRpc:
    def __init__(self):
        self.events = []

    def notify(self, method, params):
        self.events.append((method, params))


class FakeDb:
    def __init__(self):
        self.values = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


class PerfOverlayTest(unittest.TestCase):
    def test_levels_env_and_cycling(self):
        tmp = Path(tempfile.mkdtemp())
        rpc = FakeRpc()
        ctx = SimpleNamespace(
            paths=SimpleNamespace(home=tmp, config=tmp / "cfg"),
            db=FakeDb(),
            rpc=rpc,
            launcher=SimpleNamespace(current=None),
        )
        po = perfoverlay.PerfOverlay(ctx)
        po.installed = lambda: True

        # Default off -> still injects MANGOHUD=1 with no_display so Guide can toggle live
        env = po.env_for({"id": "steam:10"})
        self.assertEqual(env["MANGOHUD"], "1")
        self.assertIn("no_display", (tmp / "cfg" / "mangohud.conf").read_text())

        # Per-game override to Detailed (3)
        po.rpc_set_game("steam:10", 3)
        env = po.env_for({"id": "steam:10"})
        conf = (tmp / "cfg" / "mangohud.conf").read_text()
        self.assertIn("cpu_stats", conf)
        self.assertIn("gpu_stats", conf)
        self.assertNotIn("no_display", conf)

        # Cycling steps 0 -> 1 -> 2 -> 3 -> 4 -> 0
        st = asyncio.run(po.rpc_cycle())
        self.assertEqual(st["liveLevel"], 1)
        st = asyncio.run(po.rpc_cycle())
        self.assertEqual(st["liveLevel"], 2)


class GamepadProfilesTest(unittest.TestCase):
    def test_builtins_custom_and_per_game(self):
        rpc = FakeRpc()
        ctx = SimpleNamespace(db=FakeDb(), rpc=rpc)
        gp = gamepad_profiles.GamepadProfiles(ctx)

        profiles = gp.rpc_profiles()
        self.assertEqual([p["id"] for p in profiles["profiles"]], ["gamepad", "kbm"])
        self.assertEqual([p["id"] for p in profiles["builtins"]],
                         ["gamepad", "kbm", "source-fps", "amnesia-kbm"])
        self.assertEqual(gp.resolve_for_game("steam:1")["id"], "gamepad")
        self.assertEqual(gp.resolve_for_game("steam:400")["id"], "source-fps")
        gp.rpc_set_game("steam:400", "gamepad")
        self.assertEqual(gp.resolve_for_game("steam:400")["id"], "gamepad")
        gp.rpc_set_game("steam:400", "default")
        self.assertEqual(gp.resolve_for_game("steam:400")["id"], "source-fps")

        saved = gp.rpc_save_profile({
            "name": "FPS Custom",
            "leftStick": "wasd",
            "rightStick": "mouse",
            "relativeMouse": True,
            "mouseSpeed": 1800,
            "bindings": {"a": "key:space", "rt": "mouse:1"},
        })
        pid = saved["profile"]["id"]
        self.assertEqual(saved["profile"]["name"], "FPS Custom")

        gp.rpc_set_game("steam:1", pid)
        self.assertEqual(gp.resolve_for_game("steam:1")["id"], pid)

        gp.rpc_set_game("steam:2", "custom", {"bindings": {"a": "key:Return"}, "leftStick": "arrows"})
        res = gp.resolve_for_game("steam:2")
        self.assertEqual(res["id"], "game:steam:2")
        self.assertEqual(res["bindings"]["a"], "key:Return")

        # Deleting a custom profile resets games pointing at it back to default
        gp.rpc_delete_profile(pid)
        self.assertEqual(gp.resolve_for_game("steam:1")["id"], "gamepad")


class DatabaseInstalledAtTest(unittest.TestCase):
    def test_installed_at_tracking_and_migration(self):
        tmp = Path(tempfile.mkdtemp())
        database = db.Database(tmp / "library.db")
        database.sync_provider("steam", [
            {"key": "1", "title": "Alpha", "installed": False},
            {"key": "2", "title": "Beta", "installed": True},
        ])
        g1 = database.game("steam:1")
        g2 = database.game("steam:2")
        self.assertEqual(g1["installed_at"], 0.0)
        self.assertGreater(g2["installed_at"], 0.0)

        # Flipping installed 0 -> 1 sets installed_at
        database.sync_provider("steam", [
            {"key": "1", "title": "Alpha", "installed": True},
            {"key": "2", "title": "Beta", "installed": False},
        ])
        self.assertGreater(database.game("steam:1")["installed_at"], 0.0)
        self.assertEqual(database.game("steam:2")["installed_at"], 0.0)


class EdenControlsTest(unittest.TestCase):
    def test_eden_controls_ini_generation(self):
        pads = [{
            "guid": "030000005e040000130b000000007200",
            "buttons": {
                "0": {"type": "button", "index": 0}, "1": {"type": "button", "index": 1},
                "2": {"type": "button", "index": 2}, "3": {"type": "button", "index": 3},
                "4": {"type": "button", "index": 6}, "6": {"type": "button", "index": 7},
                "7": {"type": "button", "index": 9}, "8": {"type": "button", "index": 10},
                "9": {"type": "button", "index": 4}, "10": {"type": "button", "index": 5},
                "11": {"type": "hat", "hat": 0, "direction": "up"},
                "12": {"type": "hat", "hat": 0, "direction": "down"},
                "13": {"type": "hat", "hat": 0, "direction": "left"},
                "14": {"type": "hat", "hat": 0, "direction": "right"},
            },
            "axes": {
                "0": {"type": "axis", "index": 0}, "1": {"type": "axis", "index": 1},
                "2": {"type": "axis", "index": 2}, "3": {"type": "axis", "index": 3},
                "4": {"type": "axis", "index": 4}, "5": {"type": "axis", "index": 5},
            },
        }]
        with patch.object(emulation, "_probe_gamepads", return_value=pads):
            ctrl = emulation._eden_controls_ini()
        self.assertEqual(ctrl["player_0_connected"], "true")
        self.assertEqual(ctrl["player_0_connected\\default"], "false")
        self.assertIn("engine:sdl", ctrl["player_0_button_a"])
        self.assertIn("guid:030000005e040000130b000000007200", ctrl["player_0_button_a"])
        self.assertIn("axis_x:0,axis_y:1", ctrl["player_0_lstick"])
        for unused in range(1, 8):
            self.assertEqual(ctrl[f"player_{unused}_connected"], "false")
            self.assertEqual(ctrl[f"player_{unused}_connected\\default"], "false")


class PortsNamingTest(unittest.TestCase):
    def test_clean_meta_and_designations(self):
        title, des, sub = ports.PortsProvider._clean_meta({
            "slug": "zelda64recomp",
            "name": "The Legend of Zelda: Majora's Mask (Recompilation)",
            "projectName": "Zelda64Recomp",
            "consoles": ["n64"],
            "description": "Static recompilation of Majora's Mask.",
        }, "pick")
        self.assertEqual(title, "The Legend of Zelda: Majora's Mask")
        self.assertEqual(des, "Recomp")
        self.assertIn("Zelda64Recomp", sub)
        self.assertIn("Nintendo 64", sub)

        title2, des2, sub2 = ports.PortsProvider._clean_meta({
            "slug": "ship-of-harkinian",
            "name": "Ocarina of Time (PC Port)",
            "projectName": "Ship of Harkinian",
            "consoles": ["n64"],
            "description": "Native PC port.",
        }, "auto")
        self.assertEqual(title2, "Ocarina of Time")
        self.assertEqual(des2, "Native Port")
        self.assertIn("Ship of Harkinian", sub2)


class SystemChecksTest(unittest.TestCase):
    def test_controller_name_heuristics(self):
        self.assertTrue(system._looks_like_controller("Xbox Wireless Controller", "", ""))
        self.assertTrue(system._looks_like_controller("DualSense Wireless Controller", "input-gaming", ""))
        self.assertTrue(system._looks_like_controller("8BitDo Ultimate 2C", "", ""))
        self.assertFalse(system._looks_like_controller("AirPods Pro", "audio-headset", ""))

    def test_bc250_hides_suspend(self):
        with patch.object(system, "_is_bc250", return_value=True):
            self.assertFalse(system._can_suspend())


class SocialRecentsRealtimeTest(unittest.TestCase):
    def test_incoming_and_send_update_recents_and_notify(self):
        tmp = Path(tempfile.mkdtemp())
        rpc = FakeRpc()
        ctx = SimpleNamespace(
            paths=SimpleNamespace(data=tmp, home=tmp),
            rpc=rpc,
            library=SimpleNamespace(providers={}),
            launcher=SimpleNamespace(current=None),
            db=FakeDb(),
        )
        soc = social.Social(ctx)
        soc._friends["steam:123"] = social.friend("steam", "123", "Alex", state="online", can_chat=True)
        soc.incoming("steam", "123", {"mine": False, "text": "Ready to play?", "time": 1000.0})

        methods = [m for m, _ in rpc.events]
        self.assertIn("social.message", methods)
        self.assertIn("social.changed", methods)
        self.assertEqual(soc._friends["steam:123"]["lastMessageAt"], 1000.0)
        self.assertEqual(soc._friends["steam:123"]["lastMessagePreview"], "Ready to play?")
        self.assertEqual(soc._friends["steam:123"]["unread"], 1)


if __name__ == "__main__":
    unittest.main()
