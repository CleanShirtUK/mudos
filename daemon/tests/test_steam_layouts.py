"""OBS-09: Steam Input layouts read, found and applied as per-game mappings."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.gamepad_profiles import GamepadProfiles
from mudosd.paths import Paths
from mudosd.rpc import RpcError, RpcServer
from mudosd.steam_layouts import parse_layout, parse_vdf_pairs

LAYOUT = r'''
"controller_mappings"
{
	"version"		"3"
	"revision"		"12"
	"title"		"WASD shooter"
	"description"		"Mouse aim on the right stick"
	"creator"		"76561190000000000"
	"controller_type"		"controller_xboxone"
	"group"
	{
		"id"		"0"
		"mode"		"four_buttons"
		"inputs"
		{
			"button_a" { "activators" { "Full_Press" { "bindings" { "binding" "key_press SPACE, Jump, " } } } }
			"button_b" { "activators" { "Full_Press" { "bindings" { "binding" "key_press LEFT_CONTROL" } } } }
			"button_x" { "activators" { "Full_Press" { "bindings" { "binding" "key_press R" } } } }
			"button_y" { "activators" { "Full_Press" { "bindings" { "binding" "xinput_button Y" } } } }
		}
	}
	"group"
	{
		"id"		"1"
		"mode"		"dpad"
		"inputs"
		{
			"dpad_north" { "activators" { "Full_Press" { "bindings" { "binding" "key_press W" } } } }
			"dpad_south" { "activators" { "Full_Press" { "bindings" { "binding" "key_press S" } } } }
			"dpad_west" { "activators" { "Full_Press" { "bindings" { "binding" "key_press A" } } } }
			"dpad_east" { "activators" { "Full_Press" { "bindings" { "binding" "key_press D" } } } }
			"click" { "activators" { "Full_Press" { "bindings" { "binding" "key_press LEFT_SHIFT" } } } }
		}
	}
	"group"
	{
		"id"		"2"
		"mode"		"joystick_mouse"
		"inputs"
		{
			"click" { "activators" { "Full_Press" { "bindings" { "binding" "mouse_button MIDDLE" } } } }
		}
	}
	"group"
	{
		"id"		"3"
		"mode"		"trigger"
		"inputs"
		{
			"click" { "activators" { "Full_Press" { "bindings" { "binding" "mouse_button LEFT" } } } }
		}
	}
	"group"
	{
		"id"		"4"
		"mode"		"trigger"
		"inputs"
		{
			"click" { "activators" { "Full_Press" { "bindings" { "binding" "mouse_button RIGHT" } } } }
		}
	}
	"group"
	{
		"id"		"5"
		"mode"		"switches"
		"inputs"
		{
			"button_escape" { "activators" { "Full_Press" { "bindings" { "binding" "key_press ESCAPE" } } } }
			"button_menu" { "activators" { "Full_Press" { "bindings" { "binding" "key_press TAB" } } } }
			"left_bumper" { "activators" { "Full_Press" { "bindings"
				{ "binding" "key_press LEFT_CONTROL" "binding" "key_press C" } } } }
			"right_bumper" { "activators" { "Full_Press" { "bindings" { "binding" "mouse_wheel SCROLL_UP" } } } }
		}
	}
	"group"
	{
		"id"		"6"
		"mode"		"four_buttons"
		"inputs"
		{
			"button_a" { "activators" { "Full_Press" { "bindings" { "binding" "key_press E" } } } }
		}
	}
	"group"
	{
		"id"		"7"
		"mode"		"dpad"
		"inputs"
		{
			"dpad_north" { "activators" { "Full_Press" { "bindings" { "binding" "key_press 1" } } } }
			"dpad_south" { "activators" { "Full_Press" { "bindings" { "binding" "key_press F5" } } } }
		}
	}
	"preset"
	{
		"id"		"0"
		"name"		"Default"
		"group_source_bindings"
		{
			"0"		"button_diamond active"
			"6"		"button_diamond active modeshift"
			"1"		"joystick active"
			"2"		"right_joystick active"
			"3"		"left_trigger active"
			"4"		"right_trigger active"
			"5"		"switch active"
			"7"		"dpad active"
		}
	}
	"preset"
	{
		"id"		"1"
		"name"		"Vehicle"
		"group_source_bindings" { "6" "button_diamond active" }
	}
}
'''

GAMEPAD_ONLY = '''"controller_mappings" { "title" "#Title_Gamepad" "group" { "id" "0" "mode" "four_buttons" "inputs"
{ "button_a" { "activators" { "Full_Press" { "bindings" { "binding" "xinput_button A" } } } } } }
"group" { "id" "1" "mode" "joystick_move" }
"preset" { "id" "0" "group_source_bindings" { "0" "button_diamond active" "1" "joystick active" } } }'''


class ParseTests(unittest.TestCase):
    def test_pairs_keep_repeated_keys_and_skip_comments(self):
        pairs = parse_vdf_pairs('// layout\n"a" { "g" "1" "g" "2" bare word }')
        self.assertEqual(pairs, [("a", [("g", "1"), ("g", "2"), ("bare", "word")])])

    def test_a_layout_of_keys_and_mouse_only_is_a_keyboard_and_mouse_profile(self):
        profile = parse_layout(LAYOUT.replace('"xinput_button Y"', '"key_press E"'))
        self.assertEqual(profile["mode"], "kbm")
        self.assertNotIn("layout", profile)
        self.assertEqual(profile["bindings"]["y"], "key:e")

    def test_a_layout_with_pad_outputs_is_played_by_the_input_engine(self):
        profile = parse_layout(LAYOUT)
        self.assertEqual(profile["name"], "WASD shooter")
        self.assertEqual(profile["description"], "Mouse aim on the right stick")
        self.assertEqual(profile["mode"], "gamepad")   # Y sends a pad button among the keys
        layout = profile["layout"]
        self.assertNotIn("y", layout["buttons"])               # plays as itself
        self.assertEqual(layout["buttons"]["right"], [])        # unbound in Steam: nothing
        self.assertEqual(layout["buttons"]["lb"], "key:Control_L+c")
        self.assertEqual(layout["leftStick"], {"mode": "dpad", "up": "key:w", "down": "key:s",
                                               "left": "key:a", "right": "key:d"})
        self.assertEqual(layout["rightStick"], {"mode": "mouse"})
        self.assertEqual(layout["rightTrigger"]["full"], "mouse:3")
        self.assertEqual(profile["unsupported"], [])   # its mode shift group: no button shifts to it
        self.assertEqual((profile["leftStick"], profile["rightStick"]), ("wasd", "mouse"))
        self.assertEqual(profile["bindings"], {
            "a": "key:space", "b": "key:Control_L", "x": "key:r",      # Y sends a pad button: left out
            "l3": "key:Shift_L", "r3": "mouse:2", "lt": "mouse:1", "rt": "mouse:3",
            "start": "key:Escape", "select": "key:Tab",
            "lb": "key:Control_L+c",                                    # keys together are a chord
            "rb": "mouse:4", "up": "key:1", "down": "key:F5",
        })

    def test_gamepad_layouts_localized_titles_and_junk(self):
        profile = parse_layout(GAMEPAD_ONLY)
        self.assertEqual(profile["mode"], "gamepad")
        self.assertEqual(profile["name"], "Steam layout")
        self.assertEqual(profile["bindings"], {})
        self.assertEqual(profile["leftStick"], "none")
        self.assertIsNone(parse_layout('"something_else" { "a" "b" }'))
        self.assertIsNone(parse_layout('"controller_mappings" { "title" "empty" }'))
        self.assertIsNone(parse_layout("not a vdf {{{"))


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        tmp = Path(self._td.name)
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.root = tmp / "Steam"
        own = self.root / "userdata/123/241100/remote/controller_config/220"
        own.mkdir(parents=True)
        (own / "mine.vdf").write_text(LAYOUT)
        (own / "pad.vdf").write_text(GAMEPAD_ONLY)
        other = self.root / "userdata/123/241100/remote/controller_config/400"
        other.mkdir(parents=True)
        (other / "portal.vdf").write_text(LAYOUT)
        games = {"steam:220": {"id": "steam:220", "provider": "steam", "title": "Half-Life 2",
                               "extra": {"appId": "220"}},
                 "gog:1": {"id": "gog:1", "provider": "gog", "title": "Other", "extra": {}}}

        def game(gid):
            if gid not in games:
                raise RpcError("unknown game", code=404)
            return games[gid]

        self.workshop = AsyncMock(side_effect=self._install)
        self.browse = AsyncMock(return_value=([
            {"id": "3001", "title": "Community WASD", "creator_name": "someone", "votes_up": 12},
            {"id": "bad id", "title": "Ignored"},
            {"id": "3002"},
        ], ""))
        steam = SimpleNamespace(library=self.root, client_root=tmp / "none", workshop=self.workshop,
                                workshop_browse=self.browse)
        self.ctx.library = SimpleNamespace(game=game, providers={"steam": steam})
        self.pads = GamepadProfiles(self.ctx)
        patcher = patch("mudosd.providers.steam_desktop.find_steam_root", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self._td.cleanup()

    async def _install(self, *args, timeout=30):
        folder = self.root / "steamapps/workshop/content/241100" / args[-1]
        folder.mkdir(parents=True)
        (folder / "layout.vdf").write_text(LAYOUT.replace("WASD shooter", "Community WASD"))
        return {"ok": True}

    def test_lists_own_and_community_layouts(self):
        out = asyncio.run(self.pads.rpc_layouts("steam:220"))
        self.assertEqual(out["appId"], "220")
        self.assertEqual([o["name"] for o in out["own"]], ["WASD shooter", "Steam layout"])
        self.assertTrue(all("path" not in o and o["id"].startswith("file:") for o in out["own"]))
        self.assertEqual([c["id"] for c in out["community"]], ["workshop:3001"])
        self.assertEqual(out["communityError"], "")
        self.assertEqual(self.browse.await_args.args, ("241100", "Half-Life 2", ""))
        asyncio.run(self.pads.rpc_layouts("steam:220", "hl2 wasd"))
        self.assertEqual(self.browse.await_args.args[1], "hl2 wasd")

    def test_the_games_own_community_layouts_by_file_type_and_app_tag(self):
        from mudosd.providers.steam import SteamProvider
        layouts = AsyncMock(return_value=[{"id": "4001", "title": "Gyro aim", "votes_up": 99}])
        self.ctx.library.providers["steam"].workshop_layouts = layouts
        out = asyncio.run(self.pads.rpc_layouts("steam:220"))
        self.assertEqual(layouts.await_args.args, ("220",))
        self.assertEqual([c["name"] for c in out["community"]], ["Gyro aim"])
        self.browse.assert_not_awaited()
        # What the provider asks Aurelia for.
        provider = SteamProvider.__new__(SteamProvider)
        provider.workshop = AsyncMock(return_value={"items": [{"id": "1"}]})
        asyncio.run(provider.workshop_layouts("220"))
        args = provider.workshop.await_args.args
        self.assertEqual(args[:2], ("browse", "241100"))
        self.assertIn("--filetype", args)
        self.assertEqual(args[args.index("--filetype") + 1], "15")
        self.assertIn("--kv=app=220", args)

    def test_community_layouts_are_fetched_from_their_file_url(self):
        # SteamPipe answers 404 for a controller layout (Deck, 2026-12-23):
        # its file_url on Steam's file host is what serves it.
        url = "https://cdn.steamusercontent.com/ugc/1/ABC/"
        self.ctx.library.providers["steam"].workshop_layouts = AsyncMock(
            return_value=[{"id": "4001", "title": "Gyro aim", "file_url": url}])
        asyncio.run(self.pads.rpc_layouts("steam:220"))
        workshop = AsyncMock()
        self.ctx.library.providers["steam"].workshop = workshop
        with patch("mudosd.steam_layouts.fetch_layout", return_value=parse_layout(LAYOUT)) as fetch:
            out = asyncio.run(self.pads.rpc_apply_layout("steam:220", "workshop:4001"))
        fetch.assert_called_once_with(url)
        workshop.assert_not_awaited()
        self.assertEqual(out["mode"], "custom")

    def test_a_previewed_layout_is_read_once_and_keeps_its_community_name(self):
        url = "https://cdn.steamusercontent.com/ugc/1/ABC/"
        self.ctx.library.providers["steam"].workshop_layouts = AsyncMock(
            return_value=[{"id": "4001", "title": "Decenders QoL 2", "file_url": url}])
        asyncio.run(self.pads.rpc_layouts("steam:220"))
        with patch("mudosd.steam_layouts.fetch_layout", return_value=parse_layout(LAYOUT)) as fetch:
            preview = asyncio.run(self.pads.rpc_preview_layout("steam:220", "workshop:4001"))
            self.assertEqual(preview["profile"]["name"], "Decenders QoL 2")
            self.assertIn("mode", preview["profile"])
            self.assertEqual(self.pads.rpc_game("steam:220")["mode"], "default", "a preview applies nothing")
            out = asyncio.run(self.pads.rpc_apply_layout("steam:220", "workshop:4001"))
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(out["applied"], "Decenders QoL 2")
        # The Controls overlay names the game's controls after it, not "Custom".
        self.assertEqual(self.pads.resolve_for_game("steam:220")["name"], "Decenders QoL 2")

    def test_layout_files_only_from_steams_hosts(self):
        from mudosd.steam_layouts import fetch_layout, layout_url
        self.assertTrue(layout_url("https://cdn.steamusercontent.com/ugc/1/ABC/"))
        for bad in ("http://cdn.steamusercontent.com/ugc/1/", "https://example.com/ugc/1/",
                    "https://cdn.steamusercontent.com.example.com/x", "https://u@cdn.steamusercontent.com/x",
                    "file:///etc/passwd", None, 7):
            self.assertEqual(layout_url(bad), "", bad)
        with patch("urllib.request.urlopen") as urlopen:
            self.assertIsNone(fetch_layout("https://example.com/x"))
        urlopen.assert_not_called()

    def test_community_errors_keep_own_layouts_and_non_steam_games_refused(self):
        self.browse.side_effect = RuntimeError("Steam is offline")
        out = asyncio.run(self.pads.rpc_layouts("steam:220"))
        self.assertEqual(len(out["own"]), 2)
        self.assertEqual(out["community"], [])
        self.assertEqual(out["communityError"], "Steam is offline")
        with self.assertRaises(RpcError):
            asyncio.run(self.pads.rpc_layouts("gog:1"))

    def test_steam_refusing_the_community_query_is_explained(self):
        # What a console's Aurelia returns for any app 241100 browse (2026-12-20).
        self.browse.side_effect = RuntimeError(
            "failed calling PublishedFile.QueryFiles: Remote returned an error code: InvalidParam")
        out = asyncio.run(self.pads.rpc_layouts("steam:220"))
        self.assertEqual(len(out["own"]), 2)
        self.assertIn("does not answer community layout searches", out["communityError"])
        self.assertNotIn("InvalidParam", out["communityError"])

    def test_apply_own_layout_saves_the_game_custom_mapping(self):
        own = asyncio.run(self.pads.rpc_layouts("steam:220"))["own"]
        out = asyncio.run(self.pads.rpc_apply_layout("steam:220", own[0]["id"]))
        self.assertEqual(out["applied"], "WASD shooter")
        self.assertEqual(out["mode"], "custom")
        resolved = self.pads.resolve_for_game("steam:220")
        self.assertEqual(resolved["id"], "game:steam:220")
        self.assertEqual(resolved["mode"], "gamepad")
        self.assertEqual(resolved["layout"]["buttons"]["lb"], "key:Control_L+c")
        self.assertNotIn("y", resolved["layout"]["buttons"])
        # A gamepad-only layout changes nothing, nor does a path outside the game's.
        with self.assertRaises(RpcError):
            asyncio.run(self.pads.rpc_apply_layout("steam:220", own[1]["id"]))
        portal = self.root.resolve() / "userdata/123/241100/remote/controller_config/400/portal.vdf"
        with self.assertRaises(RpcError):
            asyncio.run(self.pads.rpc_apply_layout("steam:220", f"file:{portal}"))
        with self.assertRaises(RpcError):
            asyncio.run(self.pads.rpc_apply_layout("steam:220", "file:/etc/passwd"))

    def test_apply_community_layout_downloads_it_once(self):
        out = asyncio.run(self.pads.rpc_apply_layout("steam:220", "workshop:3001"))
        self.assertEqual(out["applied"], "Community WASD")
        self.workshop.assert_awaited_once_with("install", "--no-recurse", "3001", timeout=300)
        asyncio.run(self.pads.rpc_apply_layout("steam:220", "workshop:3001"))
        self.workshop.assert_awaited_once()
        with self.assertRaises(RpcError):
            asyncio.run(self.pads.rpc_apply_layout("steam:220", "workshop:../../etc"))


# Steam Input's bigger features, as community layouts use them.
FEATURES = """"controller_mappings" { "title" "Everything"
 "actions" { "Default" { "title" "On foot" } "Preset_1000001" { "title" "Driving" } }
 "action_layers" { "Preset_1000002" { "title" "Build" "parent_set_name" "Default" } }
 "group" { "id" "0" "mode" "joystick_move" }
 "group" { "id" "1" "mode" "switches" "inputs" {
  "button_menu" { "activators" { "Full_Press" { "bindings" { "binding" "controller_action CHANGE_PRESET 2 0 0, Drive" } } } }
  "button_back_left" { "activators" { "Full_Press" { "bindings" { "binding" "controller_action add_layer 3 0 0, Build" } } } }
  "button_back_right" { "activators" { "Full_Press" { "bindings" { "binding" "controller_action remove_layer 3 0 0" } }
   "chord" { "bindings" { "binding" "key_press F1" } "settings" { "chord_button" "9" } } } }
  "left_bumper" { "activators" { "Full_Press" { "bindings" { "binding" "mode_shift right_joystick 5" } } } } } }
 "group" { "id" "2" "mode" "single_button" "inputs" {
  "click" { "activators" { "Full_Press" { "bindings" { "binding" "mouse_button LEFT" } } } }
  "touch" { "activators" { "Full_Press" { "bindings" { "binding" "key_press F" } } } } } }
 "group" { "id" "3" "mode" "touch_menu" "inputs" {
  "touch_menu_button_0" { "activators" { "Full_Press" { "bindings" { "binding" "key_press 1, Heal" } } } }
  "touch_menu_button_1" { "activators" { "Full_Press" { "bindings" { "binding" "key_press 2, Grenade" } } } } }
  "settings" { "touch_menu_button_count" "4" "touchmenu_button_fire_type" "1" } }
 "group" { "id" "4" "mode" "reference" "settings" { "referenced_mode" "0" } }
 "group" { "id" "5" "mode" "radial_menu" "inputs" {
  "touch_menu_button_1" { "activators" { "Full_Press" { "bindings" { "binding" "key_press Q, Ping" } } } }
  "touch_menu_button_2" { "activators" { "Full_Press" { "bindings" { "binding" "key_press E" } } } } } }
 "group" { "id" "6" "mode" "dpad" "inputs" {
  "dpad_north" { "activators" { "Full_Press" { "bindings" { "binding" "xinput_button DPAD_UP" } } } } } }
 "group" { "id" "7" "mode" "switches" "inputs" {
  "button_menu" { "activators" { "Start_Press" { "bindings" { "binding" "controller_action CHANGE_PRESET 1 0 0, On foot" } } } } } }
 "group" { "id" "8" "mode" "four_buttons" "inputs" {
  "button_a" { "activators" { "Full_Press" { "bindings" { "binding" "game_action Default Jump" } } } } } }
 "group" { "id" "9" "mode" "four_buttons" "inputs" {
  "button_a" { "activators" { "Full_Press" { "bindings" { "binding" "key_press B, Bulldoze" } } } } } }
 "preset" { "id" "0" "name" "Default" "group_source_bindings" {
  "0" "button_diamond active" "1" "switch active" "2" "right_trackpad active" "3" "left_trackpad active"
  "4" "joystick active" "5" "right_joystick active modeshift" } }
 "preset" { "id" "1" "name" "Preset_1000001" "group_source_bindings" {
  "6" "button_diamond active" "7" "switch active" "8" "dpad active" } }
 "preset" { "id" "2" "name" "Preset_1000002" "group_source_bindings" { "9" "button_diamond active" } } }"""


class SteamFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.profile = parse_layout(FEATURES)
        self.layout = self.profile["layout"]

    def test_the_button_diamond_can_push_a_stick(self):
        self.assertEqual({b: self.layout["buttons"][b] for b in "yaxb"},
                         {"y": "pad:ls_up", "a": "pad:ls_down", "x": "pad:ls_left", "b": "pad:ls_right"})

    def test_action_sets_layers_and_mode_shifts(self):
        buttons = self.layout["buttons"]
        self.assertEqual(buttons["select"], "set:set2")
        self.assertEqual((buttons["l4"], buttons["r4"]), ("on:layer3", "off:layer3"))
        self.assertEqual(buttons["lb"], "layer:shift5")
        self.assertEqual(self.layout["layers"]["layer3"]["buttons"], {"a": "key:b"})
        shift = self.layout["layers"]["shift5"]["rightStick"]
        self.assertEqual((shift["mode"], shift["kind"], shift["outputs"], shift["labels"], shift["fire"]),
                         ("menu", "radial", ["key:q", "key:e"], ["Ping", ""], "release"))
        drive = self.layout["sets"]["set2"]
        # A whole controller of its own: the D-pad on the diamond, the way back.
        self.assertEqual(drive["buttons"]["y"], "pad:up")
        self.assertEqual(drive["buttons"]["select"], {"tap": "set:"})
        self.assertEqual(drive["leftStick"], {"mode": "none"})
        self.assertEqual(self.layout["names"], {"set2": "Driving", "layer3": "Build"})

    def test_trackpad_buttons_menus_and_references(self):
        self.assertEqual(self.layout["rightPad"], {"mode": "button", "touch": "key:f"})
        self.assertEqual(self.layout["buttons"]["rpad_click"], "mouse:1")
        menu = self.layout["leftPad"]
        self.assertEqual((menu["kind"], menu["fire"], menu["outputs"], menu["labels"]),
                         ("grid", "release", ["key:1", "key:2", "none:", "none:"], ["Heal", "Grenade", "", ""]))
        self.assertNotIn("leftStick", self.layout, "a reference to the left stick's own: as it is")

    def test_what_is_not_played_is_said(self):
        self.assertEqual(self.profile["unsupported"], ["chord activators", "the game's own actions"])
        self.assertEqual(self.layout["buttons"]["r4"], "off:layer3", "a chord is extra: the rest plays")


if __name__ == "__main__":
    unittest.main()
