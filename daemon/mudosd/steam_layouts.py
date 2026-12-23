"""Steam Input layouts (controller_mappings VDF) as Mudos gamepad profiles.

Steam keeps a player's own layouts under
userdata/<account>/241100/remote/controller_config/<appid>/*.vdf, and the
community layouts it has downloaded as Workshop items of app 241100
(steamapps/workshop/content/241100/<item>/*.vdf). A layout is read into the
profile. A layout of keys and mouse only becomes the keyboard-and-mouse
profile the per-game editor makes (the shell plays it). Anything more (pad
outputs, back paddles, trackpads, gyro, long and double presses, turbo,
action layers) becomes a gamepad-mode profile whose `layout` the input engine
plays (input_layouts.py, inputd/src/layout.rs); `unsupported` lists what was
left out (radial and touch menus, mode shifts, action sets).

Community layouts are found with PublishedFile.QueryFiles for file type 15
(controller bindings) tagged with the game's app id, through Mudos's patched
Aurelia (builds/common/aurelia).
"""

from __future__ import annotations

import re
import urllib.parse
import urllib.request
from pathlib import Path

from . import input_layouts

CONFIG_APP = "241100"   # Steam's app id for controller configurations
MAX_LAYOUT_BYTES = 512 * 1024

_TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"|(\{)|(\})|//[^\n]*|([^\s{}"]+)')

# Steam key names -> X keysym names (the shell's key: actions).
_KEYS = {
    "SPACE": "space", "RETURN": "Return", "ENTER": "Return", "ESCAPE": "Escape", "TAB": "Tab",
    "BACKSPACE": "BackSpace", "DELETE": "Delete", "INSERT": "Insert", "HOME": "Home", "END": "End",
    "PAGE_UP": "Prior", "PAGE_DOWN": "Next", "CAPSLOCK": "Caps_Lock",
    "LEFT_CONTROL": "Control_L", "RIGHT_CONTROL": "Control_R", "LEFT_SHIFT": "Shift_L",
    "RIGHT_SHIFT": "Shift_R", "LEFT_ALT": "Alt_L", "RIGHT_ALT": "Alt_R",
    "UP_ARROW": "Up", "DOWN_ARROW": "Down", "LEFT_ARROW": "Left", "RIGHT_ARROW": "Right",
    "PERIOD": "period", "COMMA": "comma", "MINUS": "minus", "EQUALS": "equal", "SEMICOLON": "semicolon",
    "SINGLE_QUOTE": "apostrophe", "FORWARD_SLASH": "slash", "BACK_SLASH": "backslash",
    "BACKSLASH": "backslash", "LEFT_BRACKET": "bracketleft", "RIGHT_BRACKET": "bracketright",
    "BACKTICK": "grave", "TILDE": "grave",
}
_MOUSE = {"LEFT": "mouse:1", "MIDDLE": "mouse:2", "RIGHT": "mouse:3"}
_WHEEL = {"SCROLL_UP": "mouse:4", "SCROLL_DOWN": "mouse:5"}

# Steam group source -> (input name -> Mudos button).
_BUTTONS = {
    "button_diamond": {"button_a": "a", "button_b": "b", "button_x": "x", "button_y": "y"},
    "dpad": {"dpad_north": "up", "dpad_south": "down", "dpad_west": "left", "dpad_east": "right"},
    "switch": {"left_bumper": "lb", "right_bumper": "rb", "button_escape": "start", "button_menu": "select"},
    "left_trigger": {"click": "lt", "edge": "lt"},
    "right_trigger": {"click": "rt", "edge": "rt"},
    "joystick": {"click": "l3"},
    "right_joystick": {"click": "r3"},
}
_STICKS = {"joystick": "leftStick", "right_joystick": "rightStick"}
_MOUSE_MODES = {"joystick_mouse", "absolute_mouse", "mouse_joystick", "mouse_region", "flickstick"}
_DIRECTIONS = ("dpad_north", "dpad_south", "dpad_west", "dpad_east")


def parse_vdf_pairs(text: str) -> list[tuple[str, object]]:
    """KeyValues as ordered (key, value) pairs: a layout repeats "group",
    "binding" and friends, which a dict would collapse."""
    tokens: list[tuple[str, str]] = []
    for m in _TOKEN.finditer(text):
        if m.group(1) is not None:
            tokens.append(("s", m.group(1).replace('\\"', '"').replace("\\\\", "\\")))
        elif m.group(2):
            tokens.append(("{", ""))
        elif m.group(3):
            tokens.append(("}", ""))
        elif m.group(4) is not None:
            tokens.append(("s", m.group(4)))
    pos = 0

    def block() -> list[tuple[str, object]]:
        nonlocal pos
        out: list[tuple[str, object]] = []
        while pos < len(tokens):
            kind, value = tokens[pos]
            pos += 1
            if kind == "}":
                return out
            if kind == "{":
                block()     # a block without a key: skip it
                continue
            if pos >= len(tokens):
                break
            nxt, nval = tokens[pos]
            if nxt == "{":
                pos += 1
                out.append((value, block()))
            elif nxt == "s":
                pos += 1
                out.append((value, nval))
        return out

    return block()


def _get(pairs: object, key: str) -> object:
    if isinstance(pairs, list):
        for k, v in pairs:
            if k.lower() == key:
                return v
    return None


def _all(pairs: object, key: str) -> list:
    return [v for k, v in pairs if k.lower() == key] if isinstance(pairs, list) else []


def _action(binding: str) -> str:
    """One Steam binding ("key_press SPACE", "mouse_button LEFT", ...) as a
    shell action, or "" for one Mudos cannot send."""
    parts = binding.replace(",", " ").split()
    if len(parts) < 2:
        return ""
    kind, name = parts[0].lower(), parts[1].upper()
    if kind == "key_press":
        if name in _KEYS:
            return f"key:{_KEYS[name]}"
        if re.fullmatch(r"[A-Z0-9]", name):
            return f"key:{name.lower()}"
        if re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])", name):
            return f"key:{name}"
        if m := re.fullmatch(r"KEYPAD_([0-9])", name):
            return f"key:KP_{m[1]}"
        return ""
    if kind == "mouse_button":
        return _MOUSE.get(name, "")
    if kind == "mouse_wheel":
        return _WHEEL.get(name, "")
    return ""


def _input_action(node: object) -> str:
    """The Full_Press (else first) activator's bindings; several keys press
    together."""
    activators = _get(node, "activators")
    if not isinstance(activators, list) or not activators:
        return ""
    chosen = _get(activators, "full_press") or activators[0][1]
    actions = [a for b in _all(_get(chosen, "bindings"), "binding") if isinstance(b, str) and (a := _action(b))]
    if not actions:
        return ""
    keys = [a[4:] for a in actions if a.startswith("key:")]
    if len(keys) == len(actions):
        return "key:" + "+".join(dict.fromkeys(keys))
    return actions[0]


def _stick_mode(group: object) -> str:
    mode = str(_get(group, "mode") or "").lower()
    if mode in _MOUSE_MODES:
        return "mouse"
    if mode == "scrollwheel":
        return "scroll"
    if mode == "dpad":
        inputs = _get(group, "inputs")
        keys = tuple(_input_action(_get(inputs, d)) for d in _DIRECTIONS)
        if keys == ("key:w", "key:s", "key:a", "key:d"):
            return "wasd"
        if keys == ("key:Up", "key:Down", "key:Left", "key:Right"):
            return "arrows"
    return "none"


# --- the full layout, for the input engine -----------------------------------

_XINPUT = {
    "A": "a", "B": "b", "X": "x", "Y": "y", "SHOULDER_LEFT": "lb", "SHOULDER_RIGHT": "rb",
    "TRIGGER_LEFT": "lt", "TRIGGER_RIGHT": "rt", "JOYSTICK_LEFT": "l3", "JOYSTICK_RIGHT": "r3",
    "START": "start", "SELECT": "select", "BACK": "select",
    "DPAD_UP": "up", "DPAD_DOWN": "down", "DPAD_LEFT": "left", "DPAD_RIGHT": "right",
    # A stick pushed all the way (Descenders' tricks: a bumper with a stick).
    "LSTICK_UP": "ls_up", "LSTICK_DOWN": "ls_down", "LSTICK_LEFT": "ls_left", "LSTICK_RIGHT": "ls_right",
    "RSTICK_UP": "rs_up", "RSTICK_DOWN": "rs_down", "RSTICK_LEFT": "rs_left", "RSTICK_RIGHT": "rs_right",
}
# Steam's input names in each group mode -> the engine's button names.
_SWITCHES = {
    "button_escape": "start", "button_menu": "select", "left_bumper": "lb", "right_bumper": "rb",
    "button_back_left": "l4", "button_back_right": "r4",
    "button_back_left_upper": "l5", "button_back_right_upper": "r5",
}
_FACE = {"button_a": "a", "button_b": "b", "button_x": "x", "button_y": "y"}
_DPAD = {"dpad_north": "up", "dpad_south": "down", "dpad_west": "left", "dpad_east": "right"}
_STICK_SOURCES = {"joystick": ("leftStick", "l3", "left"), "left_joystick": ("leftStick", "l3", "left"),
                  "right_joystick": ("rightStick", "r3", "right")}
_PAD_SOURCES = {"left_trackpad": ("leftPad", "lpad_click"), "right_trackpad": ("rightPad", "rpad_click"),
                "center_trackpad": ("centerPad", "cpad_click")}
_TRIGGER_SOURCES = {"left_trigger": ("leftTrigger", "left"), "right_trigger": ("rightTrigger", "right")}
# Steam's gyro_button (what turns gyro on), as far as its layouts show it.
_GYRO_BUTTON = {"0": "always", "1": "touch:rpad", "2": "touch:lpad", "3": "hold:rpad_click",
                "4": "hold:lpad_click", "5": "hold:rb", "6": "hold:lb", "7": "hold:rt", "8": "hold:lt",
                "9": "hold:a", "10": "hold:b", "11": "hold:x", "12": "hold:y", "13": "hold:r4", "14": "hold:l4",
                "15": "hold:r5", "16": "hold:l5", "17": "touch:r3", "18": "touch:l3"}


class _Refs:
    """What a layout's bindings refer to, translated in turn (action layers,
    action sets, mode shifts), and what of it the engine does not play."""

    def __init__(self, groups: dict, base_number: str):
        self.groups = groups
        self.base = base_number          # the base preset's number (Steam's, from 1)
        self.layers: dict[str, str] = {}  # preset number -> layer name
        self.sets: dict[str, str] = {}    # preset number -> set name
        self.shifts: dict[str, str] = {}  # group id -> the source it shifts
        self.report: set[str] = set()

    def group(self, gid: object) -> object:
        """A group, through any references ("reference" groups name another)."""
        group = self.groups.get(str(gid))
        for _ in range(4):
            if str(_get(group, "mode") or "").lower() != "reference":
                break
            group = self.groups.get(str(_get(_get(group, "settings"), "referenced_mode") or ""))
        return group


def _output(binding: str, refs: _Refs) -> str:
    """One Steam binding as an engine output, or ""."""
    parts = binding.split(",")[0].split()
    if len(parts) < 2:
        return ""
    kind = parts[0].lower()
    if kind == "xinput_button":
        return f"pad:{_XINPUT[parts[1].upper()]}" if parts[1].upper() in _XINPUT else ""
    if kind == "game_action":
        # A game made for Steam Input names its own actions (and changes its
        # own action sets): only Steam can play those.
        refs.report.add("the game's own actions")
        return ""
    if kind == "mode_shift" and len(parts) >= 3 and parts[2].isdecimal():
        # While held, the source plays another group.
        refs.shifts[parts[2]] = parts[1].lower()
        return f"layer:shift{parts[2]}"
    if kind == "controller_action" and len(parts) >= 3 and parts[2].isdecimal():
        verb, number = parts[1].lower(), str(int(parts[2]))
        if verb == "change_preset":
            if number == refs.base:
                return "set:"
            refs.sets[number] = f"set{number}"
            return f"set:set{number}"
        name = f"layer{number}"
        if verb in ("hold_layer", "add_layer", "remove_layer"):
            refs.layers[number] = name
            return {"hold_layer": "layer", "add_layer": "on", "remove_layer": "off"}[verb] + f":{name}"
        if verb in ("empty_binding", "dots_per_360_calibration_spin"):
            return ""   # nothing, and a tool for setting gyro sensitivity up
        refs.report.add(f"{verb.replace('_', ' ').lower()} actions")
        return ""
    return _action(binding)


def _label(binding: str) -> str:
    """The name a layout gives a binding ("xinput_button SHOULDER_LEFT,
    Superman, , " is Superman): what the game does with it."""
    parts = [p.strip() for p in binding.split(",")]
    label = parts[1] if len(parts) > 1 else ""
    return "" if label.startswith("#") else label[:40]


# Steam's activators -> the engine's. A soft press (a light pull of a stick or
# trackpad click) plays as the press; a start press is a tap as it goes down.
_ACTIVATORS = {"full_press": "press", "soft_press": "press", "start_press": "tap",
               "long_press": "long", "double_press": "double", "release": "release"}


def _activators(node: object, refs: _Refs, labels: list[str] | None = None) -> object:
    acts = _get(node, "activators")
    if not isinstance(acts, list):
        return None
    out: dict = {}
    # An input may have several activators of one kind (Descenders' Y: two
    # Full_Press, LT and L3, a checkpoint): all of them play.
    gathered: dict[str, list[str]] = {}
    skipped = False
    for kind, act in acts:
        bindings = [b for b in _all(_get(act, "bindings"), "binding") if isinstance(b, str)]
        settings = _get(act, "settings")
        key = _ACTIVATORS.get(kind.lower())
        if key is None:
            # A chord (with another button held) is an extra: the rest plays.
            refs.report.add(f"{kind.replace('_', ' ').lower()} activators")
            skipped |= kind.lower() != "chord"
            continue
        outputs = [o for b in bindings if (o := _output(b, refs))]
        if labels is not None and key in ("press", "tap"):
            labels.extend(t for b in bindings if (t := _label(b)))
        if not outputs:
            continue
        outputs = list(dict.fromkeys(gathered.get(key, []) + outputs))
        gathered[key] = outputs
        # Several keys pressed together are one key output ("key:a+b").
        keys = [o[4:] for o in outputs if o.startswith("key:")]
        out[key] = outputs[0] if len(outputs) == 1 else (
            "key:" + "+".join(dict.fromkeys(keys)) if len(keys) == len(outputs) else outputs[:4])
        if key == "long" and str(_get(settings, "long_press_time") or "").isdecimal():
            out["longMs"] = int(_get(settings, "long_press_time"))
        if key == "press" and str(_get(settings, "repeat") or "0") == "1":
            rate = str(_get(settings, "repeat_rate") or "")
            out["turbo"] = int(rate) if rate.isdecimal() else 100
    # Half of what an input does is no good: only its press plays.
    if skipped:
        return out.get("press")
    if set(out) == {"press"}:
        return out["press"]
    return out or None


def _inputs(group: object, names: dict[str, str], buttons: dict, refs: _Refs, labels: dict | None = None) -> None:
    inputs = _get(group, "inputs")
    for name, node in inputs if isinstance(inputs, list) else []:
        button = names.get(name.lower())
        said: list[str] = []
        if button and (act := _activators(node, refs, said)) is not None:
            buttons[button] = act
        if button and said and labels is not None:
            labels[button] = said[0]


def _menu(group: object, mode: str, refs: _Refs, stick: bool) -> dict:
    """A touch or radial menu: its items' outputs and names, in order."""
    settings = _get(group, "settings")
    items: dict[int, tuple[object, str]] = {}
    for name, node in _get(group, "inputs") or []:
        if m := re.fullmatch(r"touch_menu_button_(\d+)", name.lower()):
            said: list[str] = []
            act = _activators(node, refs, said)
            press = act.get("press") or act.get("tap") if isinstance(act, dict) else act
            items[int(m[1])] = (press or "none:", said[0] if said else "")
    count = str(_get(settings, "touch_menu_button_count") or "")
    first = 0 if 0 in items else 1          # numbered from 0, or from 1
    n = int(count) if count.isdecimal() else (max(items) - first + 1 if items else 0)
    n = max(1, min(16, n))
    ordered = [items.get(first + i, ("none:", "")) for i in range(n)]
    fire = str(_get(settings, "touchmenu_button_fire_type") or "0")
    return {"mode": "menu", "kind": "radial" if mode == "radial_menu" else "grid",
            "outputs": [o for o, _ in ordered], "labels": [t for _, t in ordered],
            "fire": "release" if stick or fire != "0" else "click"}


def _stick_layout(group: object, own: str, refs: _Refs) -> dict:
    mode = str(_get(group, "mode") or "").lower()
    settings = _get(group, "settings")
    if mode in ("joystick_move", "joystick_camera"):
        # Its own stick, unless the group outputs the other (0 left, 1 right).
        output = str(_get(settings, "output_joystick") or "")
        target = {"0": "left", "1": "right"}.get(output, own)
        return {"mode": "joystick", "target": target}
    if mode in ("joystick_mouse", "mouse_joystick", "absolute_mouse"):
        return {"mode": "mouse"}
    if mode == "flickstick":
        return {"mode": "flick"}
    if mode == "scrollwheel":
        return {"mode": "scroll"}
    if mode == "disabled":
        return {"mode": "none"}
    if mode == "dpad":
        dirs: dict = {}
        _inputs(group, _DPAD, dirs, refs)
        return {"mode": "dpad", **{d: dirs.get(d) or [] for d in ("up", "down", "left", "right")}}
    if mode in ("radial_menu", "touch_menu"):
        return _menu(group, "radial_menu", refs, stick=True)
    if mode:
        refs.report.add(f"{mode.replace('_', ' ')} sticks")
    return {}


def _pad_layout(group: object, refs: _Refs) -> dict:
    mode = str(_get(group, "mode") or "").lower()
    if mode in ("absolute_mouse", "mouse_joystick", "joystick_mouse"):
        return {"mode": "mouse"}
    if mode == "scrollwheel":
        return {"mode": "scroll"}
    if mode in ("joystick_move", "joystick_camera"):
        return {"mode": "joystick", "target": "left" if mode == "joystick_move" else "right"}
    if mode in ("dpad", "four_buttons"):
        dirs: dict = {}
        names = _DPAD if mode == "dpad" else {"button_y": "up", "button_a": "down", "button_x": "left", "button_b": "right"}
        _inputs(group, names, dirs, refs)
        click = str(_get(_get(group, "settings"), "requires_click") or "1") != "0"
        return {"mode": "dpad", "on": "click" if click else "touch", **{d: dirs.get(d) or [] for d in ("up", "down", "left", "right")}}
    if mode == "single_button":
        # Its click is the pad's click (the "click" input); a touch, its own.
        touch: dict = {}
        _inputs(group, {"touch": "touch"}, touch, refs)
        return {"mode": "button", "touch": touch["touch"]} if touch.get("touch") else {"mode": "none"}
    if mode in ("radial_menu", "touch_menu"):
        return _menu(group, mode, refs, stick=False)
    if mode == "disabled":
        return {"mode": "none"}
    if mode:
        refs.report.add(f"{mode.replace('_', ' ')} trackpads")
    return {}


def _gyro_layout(group: object, refs: _Refs) -> dict:
    mode = str(_get(group, "mode") or "").lower()
    settings = _get(group, "settings")
    if mode in ("absolute_mouse", "gyro_to_mouse", "mouse_region"):
        out = {"mode": "mouse"}
    elif mode in ("joystick_camera", "mouse_joystick", "gyro_to_joystick", "joystick_move"):
        out = {"mode": "joystick", "target": "left" if mode == "joystick_move" else "right"}
    elif mode == "disabled":
        return {"mode": "off"}
    else:
        if mode:
            refs.report.add(f"{mode.replace('_', ' ')} gyro")
        return {}
    button = str(_get(settings, "gyro_button") or "0")
    enable = _GYRO_BUTTON.get(button)
    if enable is None:
        refs.report.add("that gyro button")
        enable = "always"
    if enable != "always" and str(_get(settings, "gyro_button_invert") or "0") == "1":
        enable = enable.replace("hold:", "off:") if enable.startswith("hold:") else enable
    out["enable"] = enable
    return out


# The four face buttons and the D-pad, by their place (up, down, left, right).
_DIAMOND = ("y", "a", "x", "b")
_DIRS = ("up", "down", "left", "right")
_FOUR = {"button_y": 0, "button_a": 1, "button_x": 2, "button_b": 3,
         "dpad_north": 0, "dpad_south": 1, "dpad_west": 2, "dpad_east": 3}


def _source(source: str, group: object, out: dict, buttons: dict, labels: dict, refs: _Refs) -> None:
    """What one source (the button diamond, a stick, ...) plays with this group."""
    mode = str(_get(group, "mode") or "").lower()
    if source in ("button_diamond", "dpad"):
        places = _DIAMOND if source == "button_diamond" else _DIRS
        if mode in ("four_buttons", "dpad"):
            # Either mode on either source: each input by its place.
            _inputs(group, {n: places[i] for n, i in _FOUR.items()}, buttons, refs, labels)
        elif mode in ("joystick_move", "joystick_camera"):
            # Each button pushes a stick all the way.
            stick = "ls" if mode == "joystick_move" else "rs"
            for place, d in zip(places, _DIRS):
                buttons[place] = f"pad:{stick}_{d}"
        elif mode == "disabled":
            for place in places:
                buttons[place] = []
        elif mode:
            refs.report.add(f"{mode.replace('_', ' ')} on the {source.replace('_', ' ')}")
    elif source == "switch":
        if mode == "switches":
            _inputs(group, _SWITCHES, buttons, refs, labels)
    elif source in _STICK_SOURCES:
        key, click, own = _STICK_SOURCES[source]
        if stick := _stick_layout(group, own, refs):
            out[key] = stick
        _inputs(group, {"click": click}, buttons, refs, labels)
    elif source in _PAD_SOURCES:
        key, click = _PAD_SOURCES[source]
        if pad := _pad_layout(group, refs):
            out[key] = pad
        if mode not in ("radial_menu", "touch_menu"):   # a menu's click picks its item
            _inputs(group, {"click": click}, buttons, refs, labels)
    elif source in _TRIGGER_SOURCES:
        key, own = _TRIGGER_SOURCES[source]
        full: dict = {}
        _inputs(group, {"click": "full"}, full, refs)
        trigger: dict = {"mode": "trigger", "target": own}
        if str(_get(_get(group, "settings"), "output_trigger") or "1") == "0":
            trigger = {"mode": "button"}
        if full.get("full"):
            trigger["full"] = full["full"]
        if mode == "trigger":
            out[key] = trigger
        elif mode == "disabled":
            out[key] = {"mode": "none"}
    elif source == "gyro":
        if g := _gyro_layout(group, refs):
            out["gyro"] = g
    else:
        refs.report.add(f"{source.replace('_', ' ')}")


def _preset_layout(preset: object, refs: _Refs) -> dict:
    sources = _get(preset, "group_source_bindings")
    out: dict = {}
    buttons: dict = {}
    labels: dict = {}   # what the layout calls each button's binding
    for gid, value in sources if isinstance(sources, list) else []:
        words = str(value).lower().split()
        if len(words) < 2 or words[1] != "active" or "modeshift" in words:
            continue   # a mode shift's group plays only while its button is held
        if (group := refs.group(gid)) is not None:
            _source(words[0], group, out, buttons, labels, refs)
    if buttons:
        out["buttons"] = buttons
    if labels:
        out["labels"] = labels
    return out


def _shift_layout(source: str, gid: str, refs: _Refs) -> dict:
    out: dict = {}
    buttons: dict = {}
    labels: dict = {}
    if (group := refs.group(gid)) is not None:
        _source(source, group, out, buttons, labels, refs)
    if buttons:
        out["buttons"] = buttons
    if labels:
        out["labels"] = labels
    return out


def _drop_identity(layout: dict) -> None:
    """Leave out what plays as the pad itself anyway (a button to the same
    button, a stick or trigger to its own), so a gamepad layout is empty."""
    buttons = layout.get("buttons") or {}
    for name in [n for n, act in buttons.items() if act == f"pad:{n}"]:
        del buttons[name]
    if not buttons:
        layout.pop("buttons", None)
    for key, own in (("leftStick", "left"), ("rightStick", "right")):
        if layout.get(key) == {"mode": "joystick", "target": own}:
            del layout[key]
    for key, own in (("leftTrigger", "left"), ("rightTrigger", "right")):
        if layout.get(key) == {"mode": "trigger", "target": own}:
            del layout[key]


def _fill(layout: dict) -> None:
    """In Steam an input the layout leaves unbound does nothing; in the
    engine it would play as itself."""
    buttons = layout.setdefault("buttons", {})
    for name in _STANDARD:
        buttons.setdefault(name, [])
    for key in ("leftStick", "rightStick"):
        layout.setdefault(key, {"mode": "none"})
    for key in ("leftTrigger", "rightTrigger"):
        layout.setdefault(key, {"mode": "none"})


def translate(text: str) -> tuple[dict | None, list[str]]:
    """A controller_mappings layout as an engine layout (input_layouts.py),
    and what of it the engine does not play."""
    root = _get(parse_vdf_pairs(text), "controller_mappings")
    if not isinstance(root, list):
        return None, []
    groups = {str(_get(g, "id")): g for g in _all(root, "group") if isinstance(g, list)}
    presets = [p for p in _all(root, "preset") if isinstance(p, list)]
    if not groups or not presets:
        return None, []
    base_preset = next((p for p in presets if str(_get(p, "id")) == "0"), presets[0])
    # Steam numbers presets from 1 in its bindings.
    by_number = {str(int(str(_get(p, "id"))) + 1): p for p in presets if str(_get(p, "id")).isdecimal()}
    base_number = next((n for n, p in by_number.items() if p is base_preset), "1")
    refs = _Refs(groups, base_number)
    layout = _preset_layout(base_preset, refs)
    # What the bindings refer to, until nothing new is: action sets, the
    # layers they add, the groups a held button shifts to.
    sets: dict = {}
    layers: dict = {}
    for _ in range(8):
        new = False
        for number, name in list(refs.sets.items()):
            if name not in sets and (preset := by_number.get(number)) is not None:
                sets[name] = _preset_layout(preset, refs)
                new = True
        for number, name in list(refs.layers.items()):
            if name not in layers and (preset := by_number.get(number)) is not None and preset is not base_preset:
                layers[name] = _preset_layout(preset, refs)
                new = True
        for gid, source in list(refs.shifts.items()):
            if f"shift{gid}" not in layers:
                layers[f"shift{gid}"] = _shift_layout(source, gid, refs)
                new = True
        if not new:
            break
    if layers:
        layout["layers"] = dict(list(layers.items())[:input_layouts.MAX_LAYERS])
    if sets:
        layout["sets"] = dict(list(sets.items())[:input_layouts.MAX_SETS])
    # What the layout calls its sets and layers ("Driving"), for the shell.
    titles = {str(k): str(_get(v, "title") or "") for section in ("actions", "action_layers")
              for k, v in (_get(root, section) or []) if isinstance(v, list)}
    names = {}
    for number, name in list(refs.sets.items()) + list(refs.layers.items()):
        preset = by_number.get(number)
        title = titles.get(str(_get(preset, "name")), "") if preset is not None else ""
        if title and not title.startswith("#") and name in (sets | layers):
            names[name] = title[:40]
    if names:
        layout["names"] = names
    if _kind(layout) != "engine":
        return None, sorted(refs.report)
    _fill(layout)
    _drop_identity(layout)
    for s in sets.values():
        _fill(s)   # a set is the whole controller, in place of the base
    return input_layouts.sanitize(layout), sorted(refs.report)


_STANDARD = ("a", "b", "x", "y", "lb", "rb", "start", "select", "l3", "r3", "up", "down", "left", "right")


def _flat(value: object) -> list[str]:
    values = value.values() if isinstance(value, dict) else [value]
    return [o for v in values for o in (v if isinstance(v, list) else [v]) if isinstance(o, str)]


def _kind(layout: dict) -> str:
    """"engine" for a layout only the input engine can play; "kbm" for keys
    and the mouse only (the shell's keyboard-and-mouse mode plays those);
    "identity" for the pad as it is."""
    if any(k in layout for k in ("leftPad", "rightPad", "centerPad", "gyro", "layers", "sets")):
        return "engine"
    pad = other = False
    for name, act in (layout.get("buttons") or {}).items():
        if name not in _STANDARD or (isinstance(act, dict) and set(act) - {"press"}):
            return "engine"          # back paddles, long and double presses, turbo
        # A button sending other pad buttons (Y as LT and L3), or a stick.
        if any(o.startswith("pad:") for o in _flat(act)) and _flat(act) != [f"pad:{name}"]:
            return "engine"
        for o in _flat(act):
            if o.startswith(("layer:", "toggle:", "on:", "off:", "set:")):
                return "engine"
            pad |= o.startswith("pad:")
            other |= o.startswith(("key:", "mouse:"))
    for key in ("leftStick", "rightStick"):
        stick = layout.get(key) or {}
        if stick.get("mode") in ("joystick", "flick"):
            pad = True
        elif stick:
            other = True
            pad |= any(o.startswith("pad:") for d in ("up", "down", "left", "right") for o in _flat(stick.get(d)))
    for key in ("leftTrigger", "rightTrigger"):
        trigger = layout.get(key) or {}
        if trigger.get("full"):
            other |= any(o.startswith(("key:", "mouse:")) for o in _flat(trigger["full"]))
        elif trigger.get("mode") == "trigger":
            pad = True
    if pad and other:
        return "engine"
    return "kbm" if other else "identity"


def parse_layout(text: str) -> dict | None:
    """A controller_mappings layout as a profile, or None if it is not one."""
    root = _get(parse_vdf_pairs(text), "controller_mappings")
    if not isinstance(root, list):
        return None
    groups = {str(_get(g, "id")): g for g in _all(root, "group") if isinstance(g, list)}
    presets = [p for p in _all(root, "preset") if isinstance(p, list)]
    if not groups or not presets:
        return None
    preset = next((p for p in presets if str(_get(p, "id")) == "0"), presets[0])
    sources = _get(preset, "group_source_bindings")
    bindings: dict[str, str] = {}
    sticks = {"leftStick": "none", "rightStick": "none"}
    for gid, value in sources if isinstance(sources, list) else []:
        words = str(value).lower().split()
        if len(words) < 2 or words[1] != "active" or "modeshift" in words or gid not in groups:
            continue
        source, group = words[0], groups[gid]
        if source in _STICKS:
            sticks[_STICKS[source]] = _stick_mode(group)
        inputs = _get(group, "inputs")
        for name, node in inputs if isinstance(inputs, list) else []:
            button = _BUTTONS.get(source, {}).get(name.lower())
            if button and not bindings.get(button):
                bindings[button] = _input_action(node)
    bindings = {b: a for b, a in bindings.items() if a}
    kbm = bool(bindings) or any(m != "none" for m in sticks.values())
    layout, unsupported = translate(text)
    engine = layout is not None
    title = str(_get(root, "title") or "").strip()
    if title.startswith("#"):           # a localization token, not a name
        title = ""
    profile = {
        "name": (title or "Steam layout")[:40],
        "description": str(_get(root, "description") or "").strip()[:140],
        "mode": "kbm" if kbm and not engine else "gamepad",
        "leftStick": sticks["leftStick"],
        "rightStick": sticks["rightStick"],
        "relativeMouse": True,
        "mouseSpeed": 1200,
        "bindings": bindings,
        "unsupported": unsupported,
    }
    if engine:
        profile["layout"] = layout
    return profile


def read_layout(path: Path) -> dict | None:
    try:
        if path.stat().st_size > MAX_LAYOUT_BYTES:
            return None
        return parse_layout(path.read_text(errors="replace"))
    except OSError:
        return None


def own_layouts(roots: list[Path], app_id: str) -> list[dict]:
    """The player's own layouts for a game, from any Steam install here."""
    out: list[dict] = []
    seen: set[Path] = set()
    for root in roots:
        for path in sorted(root.glob(f"userdata/*/{CONFIG_APP}/remote/controller_config/{app_id}/*.vdf")):
            real = path.resolve()
            if real in seen:
                continue
            seen.add(real)
            if (profile := read_layout(path)) is not None:
                out.append({"id": f"file:{real}", "source": "own", "path": str(real), **profile})
    return out


# Where Steam serves a community layout's file (a legacy Workshop file, its
# file_url: SteamPipe, which Aurelia downloads through, answers 404).
LAYOUT_HOSTS = ("cdn.steamusercontent.com", "steamusercontent-a.akamaihd.net", "ugc.steamcontent.com")


def layout_url(url: object) -> str:
    """`url` if it is a layout file on Steam's own file hosts, else ""."""
    if not isinstance(url, str):
        return ""
    parts = urllib.parse.urlsplit(url)
    return url if parts.scheme == "https" and parts.hostname in LAYOUT_HOSTS and not parts.username else ""


def fetch_layout(url: str) -> dict | None:
    """Download and read a community layout from its file_url."""
    if not layout_url(url):
        return None
    request = urllib.request.Request(url, headers={"User-Agent": "Mudos"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:   # a fixed https host
            if layout_url(response.geturl()) == "":
                return None
            data = response.read(MAX_LAYOUT_BYTES + 1)
    except (OSError, ValueError):
        return None
    if len(data) > MAX_LAYOUT_BYTES:
        return None
    return parse_layout(data.decode(errors="replace"))


def workshop_layout(roots: list[Path], item_id: str) -> Path | None:
    """The .vdf of a downloaded community layout."""
    for root in roots:
        folder = root / "steamapps/workshop/content" / CONFIG_APP / item_id
        found = sorted(folder.glob("*.vdf")) if folder.is_dir() else []
        if found:
            return found[0]
    return None
