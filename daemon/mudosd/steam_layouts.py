"""Steam Input layouts (controller_mappings VDF) as Mudos gamepad profiles.

Steam keeps a player's own layouts under
userdata/<account>/241100/remote/controller_config/<appid>/*.vdf, and the
community layouts it has downloaded as Workshop items of app 241100
(steamapps/workshop/content/241100/<item>/*.vdf). A layout is read into the
same keyboard-and-mouse profile the per-game editor makes: the buttons of the
default action set's active groups, the sticks as mouse, WASD, arrows or
scroll, and anything Mudos cannot do (gyro, trackpads, mode shifts, gamepad
outputs) left out.

NOTE: This module (and gamepad.layouts / gamepad.applyLayout) is intentionally
retained and unit-tested for future use, but is NOT currently surfaced in
GameControlsOverlay.qml because Steam rejects plain Workshop browse queries
for app 241100 (InvalidParam) without controller-binding filetype=15 support
in Aurelia or an alternate fetch path.
"""

from __future__ import annotations

import re
from pathlib import Path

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
    title = str(_get(root, "title") or "").strip()
    if title.startswith("#"):           # a localization token, not a name
        title = ""
    return {
        "name": (title or "Steam layout")[:40],
        "description": str(_get(root, "description") or "").strip()[:140],
        "mode": "kbm" if kbm else "gamepad",
        "leftStick": sticks["leftStick"],
        "rightStick": sticks["rightStick"],
        "relativeMouse": True,
        "mouseSpeed": 1200,
        "bindings": bindings,
    }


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


def workshop_layout(roots: list[Path], item_id: str) -> Path | None:
    """The .vdf of a downloaded community layout."""
    for root in roots:
        folder = root / "steamapps/workshop/content" / CONFIG_APP / item_id
        found = sorted(folder.glob("*.vdf")) if folder.is_dir() else []
        if found:
            return found[0]
    return None
