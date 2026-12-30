"""Layouts for the input engine: what is stored, and Steam's translated."""
import json
import tempfile
import unittest
from pathlib import Path

from mudosd import input_layouts
from mudosd.gamepad_profiles import _sanitize_profile
from mudosd.steam_layouts import parse_layout

DECK = '''"controller_mappings"
{
	"version"	"3"
	"title"	"Gyro shooter"
	"controller_type"	"controller_neptune"
	"group"	{ "id" "0" "mode" "four_buttons" "inputs" {
		"button_a" { "activators" { "Full_Press" { "bindings" { "binding" "xinput_button A" } } } }
		"button_y" { "activators" {
			"Full_Press" { "bindings" { "binding" "xinput_button Y" } }
			"Long_Press" { "bindings" { "binding" "key_press TAB" } "settings" { "long_press_time" "500" } } } } } }
	"group"	{ "id" "1" "mode" "switches" "inputs" {
		"button_back_left" { "activators" { "Full_Press" { "bindings" { "binding" "xinput_button A" } } } }
		"button_back_right" { "activators" { "Full_Press" { "bindings" { "binding" "key_press R" } } } }
		"button_back_left_upper" { "activators" { "Full_Press" { "bindings" { "binding" "controller_action hold_layer 2 0 0" } } } }
		"button_escape" { "activators" { "Full_Press" { "bindings" { "binding" "xinput_button START" } } } } } }
	"group"	{ "id" "2" "mode" "joystick_move" }
	"group"	{ "id" "3" "mode" "joystick_camera" }
	"group"	{ "id" "4" "mode" "absolute_mouse" "inputs" {
		"click" { "activators" { "Full_Press" { "bindings" { "binding" "mouse_button LEFT" } } } } } }
	"group"	{ "id" "5" "mode" "dpad" "inputs" {
		"dpad_north" { "activators" { "Full_Press" { "bindings" { "binding" "key_press 1" } } } }
		"dpad_south" { "activators" { "Full_Press" { "bindings" { "binding" "key_press 2" } } } } }
		"settings" { "requires_click" "0" } }
	"group"	{ "id" "6" "mode" "mouse_joystick" "settings" { "gyro_button" "17" } }
	"group"	{ "id" "7" "mode" "radial_menu" }
	"group"	{ "id" "8" "mode" "four_buttons" "inputs" {
		"button_a" { "activators" { "Full_Press" { "bindings" { "binding" "key_press E" } } } } } }
	"preset" { "id" "0" "name" "Default" "group_source_bindings" {
		"0" "button_diamond active" "1" "switch active" "2" "joystick active" "3" "right_joystick active"
		"4" "right_trackpad active" "5" "left_trackpad active" "6" "gyro active" "7" "dpad active" } }
	"preset" { "id" "1" "name" "Alt" "group_source_bindings" { "8" "button_diamond active" } }
}'''


class TranslateTest(unittest.TestCase):
    def test_paddles_trackpads_gyro_long_presses_and_layers(self):
        profile = parse_layout(DECK)
        self.assertEqual(profile["mode"], "gamepad")
        layout = profile["layout"]
        buttons = layout["buttons"]
        self.assertEqual(buttons["l4"], "pad:a")
        self.assertEqual(buttons["r4"], "key:r")
        self.assertEqual(buttons["l5"], "layer:layer2")
        self.assertEqual(buttons["y"], {"press": "pad:y", "long": "key:Tab", "longMs": 500})
        self.assertNotIn("a", buttons)        # A to A: plays as itself
        self.assertEqual(buttons["b"], [])    # unbound in Steam: nothing
        self.assertEqual(buttons["rpad_click"], "mouse:1")
        self.assertEqual(layout["rightPad"], {"mode": "mouse"})
        self.assertEqual((layout["leftPad"]["mode"], layout["leftPad"]["on"], layout["leftPad"]["up"]),
                         ("dpad", "touch", "key:1"))
        self.assertEqual(layout["gyro"], {"mode": "joystick", "target": "right", "enable": "touch:r3"})
        self.assertNotIn("leftStick", layout)  # its own stick: as itself
        self.assertEqual(layout["layers"]["layer2"]["buttons"], {"a": "key:e"})
        self.assertIn("radial menu", " ".join(profile["unsupported"]))

    def test_a_layout_with_nothing_but_the_pad_is_no_layout(self):
        plain = ('"controller_mappings" { "group" { "id" "0" "mode" "four_buttons" "inputs" { "button_a" '
                 '{ "activators" { "Full_Press" { "bindings" { "binding" "xinput_button A" } } } } } } '
                 '"group" { "id" "1" "mode" "joystick_move" } "preset" { "id" "0" "group_source_bindings" '
                 '{ "0" "button_diamond active" "1" "joystick active" } } }')
        profile = parse_layout(plain)
        self.assertNotIn("layout", profile)


class SanitizeTest(unittest.TestCase):
    def test_keeps_only_what_the_engine_plays(self):
        raw = {
            "buttons": {"l4": "pad:a", "guide": "pad:b", "zz": "key:a", "r4": "key:Control_L+c",
                        "lb+a": "key:q", "x": {"press": "pad:x", "turbo": 5, "evil": 1}, "b": "none",
                        "r5": "rm -rf"},
            "gyro": {"mode": "mouse", "enable": "touch:r3", "sensitivity": 9999, "x": 1},
            "rightPad": {"mode": "warp"},
            "leftStick": {"mode": "flick", "turn": 2000},
            "layers": {"alt": {"buttons": {"a": "key:e"}}, "Bad Name": {"buttons": {"a": "key:e"}}},
        }
        clean = input_layouts.sanitize(raw)
        self.assertEqual(clean["buttons"], {"l4": "pad:a", "r4": "key:Control_L+c", "lb+a": "key:q",
                                            "x": {"press": "pad:x", "turbo": 30}, "b": []})
        self.assertEqual(clean["gyro"], {"mode": "mouse", "enable": "touch:r3", "sensitivity": 200})
        self.assertNotIn("rightPad", clean)
        self.assertEqual(clean["leftStick"], {"mode": "flick", "turn": 2000})
        self.assertEqual(list(clean["layers"]), ["alt"])
        self.assertIsNone(input_layouts.sanitize("nonsense"))
        self.assertIsNone(input_layouts.sanitize({}))

    def test_profiles_keep_a_layout_in_gamepad_mode_only(self):
        layout = {"buttons": {"l4": "pad:a"}}
        pad = _sanitize_profile({"mode": "gamepad", "layout": layout})
        self.assertEqual(pad["layout"], layout)
        kbm = _sanitize_profile({"mode": "kbm", "layout": layout})
        self.assertNotIn("layout", kbm)

    def test_gamepad_remaps_buttons_turbo_triggers_and_sticks(self):
        raw = {
            "buttons": {"x": "pad:b", "b": [], "y": {"press": "pad:a", "turbo": 80}},
            "leftTrigger": {"mode": "button", "soft": "pad:lb", "threshold": 0.45},
            "rightTrigger": {"mode": "trigger", "target": "left"},
            "leftStick": {"mode": "dpad"},
            "rightStick": {"mode": "joystick", "target": "right", "invertY": True},
        }
        clean = input_layouts.sanitize(raw)
        self.assertEqual(clean["buttons"], {"x": "pad:b", "b": [], "y": {"press": "pad:a", "turbo": 80}})
        self.assertEqual(clean["leftTrigger"], {"mode": "button", "soft": "pad:lb", "threshold": 0.45})
        self.assertEqual(clean["rightTrigger"], {"mode": "trigger", "target": "left"})
        self.assertEqual(clean["leftStick"], {"mode": "dpad"})
        self.assertEqual(clean["rightStick"], {"mode": "joystick", "target": "right", "invertY": True})

    def test_empty_gamepad_layout_resets_game_cleanly(self):
        from types import SimpleNamespace

        from mudosd.gamepad_profiles import BUILTIN_GAMEPAD, GamepadProfiles

        store: dict = {}

        class FakeDb:
            def setting(self, key, default=None):
                return store.get(key, default)

            def set_setting(self, key, value):
                store[key] = value

        gp = GamepadProfiles(SimpleNamespace(db=FakeDb()))
        # Emulator game: save a remap, then clear it back to default.
        saved = gp.rpc_set_game("romm:186", "custom", {
            "name": "Custom gamepad",
            "mode": "gamepad",
            "layout": {"buttons": {"x": "pad:b"}},
        })
        self.assertEqual(saved["mode"], "custom")
        self.assertEqual(gp.resolve_for_game("romm:186")["layout"], {"buttons": {"x": "pad:b"}})
        cleared = gp.rpc_set_game("romm:186", "custom", {
            "name": "Custom gamepad",
            "mode": "gamepad",
            "layout": {},
        })
        self.assertEqual(cleared["mode"], "default")
        self.assertEqual(gp.resolve_for_game("romm:186")["id"], BUILTIN_GAMEPAD["id"])

        # GAME_DEFAULTS KB/M game: clearing a gamepad layout stays plain gamepad.
        gp.rpc_set_game("steam:220", "custom", {
            "name": "Custom gamepad",
            "mode": "gamepad",
            "layout": {"buttons": {"x": "pad:b"}},
        })
        cleared_kbm_default = gp.rpc_set_game("steam:220", "custom", {
            "name": "Custom gamepad",
            "mode": "gamepad",
            "layout": {},
        })
        self.assertEqual(cleared_kbm_default["mode"], "gamepad")
        self.assertEqual(gp.resolve_for_game("steam:220")["mode"], "gamepad")
        self.assertNotIn("layout", gp.resolve_for_game("steam:220"))


class PadTypeTest(unittest.TestCase):
    def test_a_games_prompts_follow_the_first_players_real_pad(self):
        from mudosd.launcher import pad_type_env
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "pads.json"
            self.assertEqual(pad_type_env(path), {})          # no engine
            path.write_text(json.dumps({"pads": [{"player": 0, "sdlType": "PS5"}, {"player": 1, "sdlType": None}]}))
            self.assertEqual(pad_type_env(path), {"SDL_GAMECONTROLLERTYPE": "0x045E/0x028E=PS5"})
            path.write_text(json.dumps({"pads": [{"player": 0, "sdlType": None}]}))
            self.assertEqual(pad_type_env(path), {})          # an Xbox-style pad: as it is
            path.write_text(json.dumps({"pads": [{"player": 0, "sdlType": "$(evil)"}]}))
            self.assertEqual(pad_type_env(path), {})
            path.write_text("junk")
            self.assertEqual(pad_type_env(path), {})


# The parts of "Decenders QoL 2" (Steam Community, Descenders) that came
# across wrong on the Deck (2026-12-23).
TRICKS = """"controller_mappings" { "title" "Decenders QoL 2"
 "group" { "id" "0" "mode" "four_buttons" "inputs" {
  "button_a" { "activators" {
   "start_press" { "bindings" { "binding" "xinput_button RSTICK_DOWN, Jump/Select, , " } }
   "release" { "bindings" { "binding" "xinput_button RSTICK_UP, , " } }
   "Full_Press" { "bindings" { "binding" "xinput_button A, , " } } } }
  "button_y" { "activators" {
   "Full_Press" { "bindings" { "binding" "xinput_button TRIGGER_LEFT, Place checkpoint, , " } }
   "Full_Press" { "bindings" { "binding" "xinput_button JOYSTICK_LEFT, , " } } } } } }
 "group" { "id" "7" "mode" "switches" "inputs" {
  "right_bumper" { "activators" {
   "Full_Press" { "bindings" { "binding" "xinput_button SHOULDER_LEFT, Superman, , " } }
   "Full_Press" { "bindings" { "binding" "xinput_button RSTICK_DOWN, , " } } } } } }
 "preset" { "id" "0" "name" "Default" "group_source_bindings" {
  "0" "button_diamond active" "7" "switch active" } } }"""


class SteamTricksTest(unittest.TestCase):
    def test_every_activator_of_a_kind_plays_and_keeps_its_name(self):
        profile = parse_layout(TRICKS)
        buttons, labels = profile["layout"]["buttons"], profile["layout"]["labels"]
        self.assertEqual(buttons["y"], ["pad:lt", "pad:l3"], "both Full_Press activators")
        self.assertEqual(buttons["rb"], ["pad:lb", "pad:rs_down"], "a stick pushed")
        self.assertEqual(labels, {"a": "Jump/Select", "y": "Place checkpoint", "rb": "Superman"})

    def test_a_start_press_and_release_play_as_taps(self):
        profile = parse_layout(TRICKS)
        # Descenders' A: the stick flicked down as it goes down, up as it
        # comes up (a bunny hop), with A itself held between.
        self.assertEqual(profile["layout"]["buttons"]["a"],
                         {"press": "pad:a", "tap": "pad:rs_down", "release": "pad:rs_up"})
        self.assertEqual(profile["layout"]["labels"]["a"], "Jump/Select")
        self.assertEqual(profile["unsupported"], [])

    def test_labels_and_stick_outputs_survive_sanitizing(self):
        clean = input_layouts.sanitize({"buttons": {"rb": ["pad:lb", "pad:rs_down"]},
                                        "labels": {"rb": "Superman", "nope": "x", "lb": 7}})
        self.assertEqual(clean["buttons"]["rb"], ["pad:lb", "pad:rs_down"])
        self.assertEqual(clean["labels"], {"rb": "Superman"})


if __name__ == "__main__":
    unittest.main()
