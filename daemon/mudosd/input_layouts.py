"""Controller layouts for the input engine (mudos-inputd, inputd/src/layout.rs).

A gamepad-mode profile can carry a `layout`: what the back paddles, trackpads,
gyro and any remapped button do in a game. The daemon keeps it with the
game's profile; the shell sends it to the engine, which plays it. Anything a
layout leaves out plays as the pad itself.

`sanitize` keeps only what the engine understands, so a layout from an older
console, a hand edit or a Steam translation is always safe to store.
"""

from __future__ import annotations

import re

BUTTONS = {
    "a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3", "start", "select",
    "up", "down", "left", "right", "l4", "l5", "l6", "r4", "r5", "r6",
    "l3_touch", "r3_touch", "lpad_click", "rpad_click", "cpad_click", "lt_top", "rt_top",
}
PAD_OUTPUTS = {"a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3", "start", "select",
               "up", "down", "left", "right",
               "ls_up", "ls_down", "ls_left", "ls_right", "rs_up", "rs_down", "rs_left", "rs_right"}
MOUSE_OUTPUTS = {"1", "2", "3", "4", "5", "8", "9"}
_KEY = re.compile(r"[A-Za-z0-9_]{1,16}")
_LAYER = re.compile(r"[a-z0-9][a-z0-9_-]{0,23}")
STICK_MODES = {"none", "joystick", "dpad", "wasd", "arrows", "mouse", "scroll", "flick", "menu"}
TRIGGER_MODES = {"none", "trigger", "button"}
PAD_MODES = {"none", "mouse", "scroll", "joystick", "dpad", "buttons", "button", "menu"}
GYRO_MODES = {"off", "mouse", "joystick"}
GYRO_TOUCH = {"lpad", "rpad", "cpad", "l3", "r3"}
MAX_LAYERS = 16   # held, toggled and mode-shift layers (the engine takes 16)
MAX_SETS = 8
MAX_MENU = 16


def _output(text: object) -> str:
    """One output string, or "" if the engine would not play it."""
    if not isinstance(text, str) or ":" not in text or len(text) > 80:
        return ""
    kind, rest = text.split(":", 1)
    if kind == "pad" and rest in PAD_OUTPUTS:
        return text
    if kind == "key" and rest and all(_KEY.fullmatch(k) for k in rest.split("+")[:4]):
        return "key:" + "+".join(rest.split("+")[:4])
    if kind == "mouse" and rest in MOUSE_OUTPUTS:
        return text
    if kind in ("layer", "toggle", "on", "off") and _LAYER.fullmatch(rest):
        return text
    if kind == "set" and (rest == "" or _LAYER.fullmatch(rest)):
        return text     # the action set ("set:" the base)
    if kind == "none" and rest == "":
        return text     # an empty place (a menu's item that does nothing)
    return ""


def _outputs(value: object) -> str | list[str] | None:
    if isinstance(value, str):
        return _output(value) or None
    if isinstance(value, list):
        kept = [o for o in (_output(v) for v in value[:4]) if o]
        return kept or None
    return None


def _number(raw: dict, key: str, low: float, high: float) -> dict:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return {}
    return {key: max(low, min(high, value))}


def _activators(value: object) -> object:
    if not isinstance(value, dict):
        return _outputs(value)
    out: dict = {}
    for key in ("press", "long", "double", "release", "tap"):
        if (o := _outputs(value.get(key))) is not None:
            out[key] = o
    out |= _number(value, "longMs", 100, 3000) | _number(value, "turbo", 30, 1000)
    return out or None


def _side(raw: dict) -> dict:
    return {"target": raw["target"]} if raw.get("target") in ("left", "right") else {}


def _menu(raw: dict) -> dict:
    """A touch or radial menu's items: what each sends, and its name."""
    out: dict = {}
    if raw.get("kind") in ("grid", "radial"):
        out["kind"] = raw["kind"]
    if raw.get("fire") in ("click", "release"):
        out["fire"] = raw["fire"]
    if isinstance(raw.get("labels"), list):
        out["labels"] = [v.strip()[:40] if isinstance(v, str) else "" for v in raw["labels"][:MAX_MENU]]
    return out


def _stick(raw: object) -> dict | None:
    if not isinstance(raw, dict) or raw.get("mode") not in STICK_MODES:
        return None
    out = {"mode": raw["mode"]} | _side(raw)
    if raw["mode"] == "menu":
        if not isinstance(raw.get("outputs"), list) or not raw["outputs"]:
            return None
        return out | _menu(raw) | {"outputs": [_outputs(o) or "none:" for o in raw["outputs"][:MAX_MENU]]}
    out |= _number(raw, "deadzone", 0, 0.9) | _number(raw, "speed", 1, 10000) | _number(raw, "turn", 100, 100000)
    if isinstance(raw.get("invertY"), bool):
        out["invertY"] = raw["invertY"]
    for d in ("up", "down", "left", "right"):
        if (o := _outputs(raw.get(d))) is not None:
            out[d] = o
    return out


def _trigger(raw: object) -> dict | None:
    if not isinstance(raw, dict) or raw.get("mode") not in TRIGGER_MODES:
        return None
    out = {"mode": raw["mode"]} | _side(raw) | _number(raw, "deadzone", 0, 0.9) | _number(raw, "threshold", 0.05, 0.95)
    for key in ("soft", "full"):
        if (o := _outputs(raw.get(key))) is not None:
            out[key] = o
    return out


def _trackpad(raw: object) -> dict | None:
    if not isinstance(raw, dict) or raw.get("mode") not in PAD_MODES:
        return None
    out = {"mode": raw["mode"]} | _side(raw)
    out |= _number(raw, "speed", 50, 20000) | _number(raw, "step", 0.01, 0.5) | _number(raw, "deadzone", 0, 0.9)
    out |= _number(raw, "rows", 1, 4) | _number(raw, "cols", 1, 4)
    if raw.get("on") in ("touch", "click"):
        out["on"] = raw["on"]
    if isinstance(raw.get("haptics"), bool):
        out["haptics"] = raw["haptics"]
    for d in ("up", "down", "left", "right"):
        if (o := _outputs(raw.get(d))) is not None:
            out[d] = o
    if isinstance(raw.get("outputs"), list):
        out["outputs"] = [_outputs(o) or "none:" for o in raw["outputs"][:MAX_MENU]]
    if (o := _outputs(raw.get("touch"))) is not None:
        out["touch"] = o
    if raw["mode"] == "menu":
        if not out.get("outputs"):
            return None
        out |= _menu(raw)
    return out


def _gyro(raw: object) -> dict | None:
    if not isinstance(raw, dict) or raw.get("mode") not in GYRO_MODES:
        return None
    out = {"mode": raw["mode"]} | _side(raw) | _number(raw, "sensitivity", 0.5, 200) | _number(raw, "fullDps", 20, 2000)
    enable = raw.get("enable")
    if enable == "always":
        out["enable"] = enable
    elif isinstance(enable, str) and ":" in enable:
        kind, what = enable.split(":", 1)
        if (kind == "touch" and what in GYRO_TOUCH) or (kind in ("hold", "off", "toggle") and what in BUTTONS):
            out["enable"] = enable
    for key in ("invertX", "invertY"):
        if isinstance(raw.get(key), bool):
            out[key] = raw[key]
    if raw.get("yaw") in ("yaw", "roll"):
        out["yaw"] = raw["yaw"]
    return out


def _bindings(raw: dict) -> dict:
    out: dict = {}
    buttons: dict = {}
    for name, value in list((raw.get("buttons") or {}).items())[:64] if isinstance(raw.get("buttons"), dict) else []:
        parts = str(name).split("+")
        if len(parts) > 2 or not all(p in BUTTONS for p in parts):
            continue
        if (act := _activators(value)) is not None:
            buttons["+".join(parts)] = act
        elif value in ("", "none", None, []):
            buttons["+".join(parts)] = []     # does nothing (a pad button turned off)
    if buttons:
        out["buttons"] = buttons
    # What the layout calls a button's binding ("Superman"): shown, not played.
    if isinstance(raw.get("labels"), dict):
        labels = {str(n): v.strip()[:40] for n, v in list(raw["labels"].items())[:64]
                  if str(n) in BUTTONS and isinstance(v, str) and v.strip()}
        if labels:
            out["labels"] = labels
    for key, clean in (("leftStick", _stick), ("rightStick", _stick), ("leftTrigger", _trigger),
                       ("rightTrigger", _trigger), ("leftPad", _trackpad), ("rightPad", _trackpad),
                       ("centerPad", _trackpad), ("gyro", _gyro)):
        if (v := clean(raw.get(key))) is not None:
            out[key] = v
    return out


def sanitize(raw: object) -> dict | None:
    """A layout the engine can play, or None for none (the pad itself)."""
    if not isinstance(raw, dict):
        return None
    out = _bindings(raw)
    layers = raw.get("layers")
    if isinstance(layers, dict):
        kept = {str(n): _bindings(l) for n, l in list(layers.items())[:MAX_LAYERS]
                if _LAYER.fullmatch(str(n)) and isinstance(l, dict)}
        if kept:
            out["layers"] = kept
    # What the layout calls its layers and sets ("Driving"): shown, not played.
    if isinstance(raw.get("names"), dict):
        names = {str(n): v.strip()[:40] for n, v in list(raw["names"].items())[:MAX_LAYERS + MAX_SETS]
                 if _LAYER.fullmatch(str(n)) and isinstance(v, str) and v.strip()}
        if names:
            out["names"] = names
    sets = raw.get("sets")
    if isinstance(sets, dict):
        kept = {str(n): _bindings(l) for n, l in list(sets.items())[:MAX_SETS]
                if _LAYER.fullmatch(str(n)) and isinstance(l, dict)}
        if kept:
            out["sets"] = kept
    return out or None


# Built-in layouts the Controls overlay offers.
GYRO_AIM = {"gyro": {"mode": "joystick", "target": "right", "enable": "touch:r3", "fullDps": 240}}
GYRO_MOUSE = {"gyro": {"mode": "mouse", "enable": "touch:r3", "sensitivity": 16}}
TRACKPAD_MOUSE = {"rightPad": {"mode": "mouse", "speed": 1600}, "buttons": {"rpad_click": "mouse:1"}}
