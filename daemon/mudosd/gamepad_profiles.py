"""Gamepad Mode profiles and per-game controller remapping.

Built-in profiles:
  - "gamepad": Standard native controller passthrough (default).
  - "kbm":     Steam-inspired generic Keyboard & Mouse emulation
               (Left Stick = WASD, Right Stick = Mouse, RT/LT = LMB/RMB,
               A = Space, B = Ctrl, X = R, Y = E, LB = Shift, RB = Tab,
               L3 = Shift, R3 = Middle Click, Start = Esc, Select = M,
               D-Pad = Arrow Keys).

Users can create additional custom profiles under System › Controllers,
assign any profile as a game's default under Game Options, or create a
per-game Custom remap.
"""

from __future__ import annotations

import copy
import re
import secrets
from typing import TYPE_CHECKING

from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

BUILTIN_GAMEPAD: dict = {
    "id": "gamepad",
    "name": "Gamepad",
    "mode": "gamepad",
    "builtin": True,
    "description": "Standard controller input passed directly to the game.",
    "leftStick": "none",
    "rightStick": "none",
    "relativeMouse": False,
    "mouseSpeed": 1200,
    "bindings": {},
}

BUILTIN_KBM: dict = {
    "id": "kbm",
    "name": "KB/M Emulation",
    "mode": "kbm",
    "builtin": True,
    "description": "Standard WASD + Mouse scheme (LS move, RS look/cursor, RT/LT click, A Space, Y E, X R, B Ctrl, Start Esc).",
    "leftStick": "wasd",
    "rightStick": "mouse",
    "relativeMouse": True,
    "mouseSpeed": 1200,
    "bindings": {
        "a": "key:space",
        "b": "key:Control_L",
        "x": "key:r",
        "y": "key:e",
        "lb": "key:Shift_L",
        "rb": "key:Tab",
        "lt": "mouse:3",
        "rt": "mouse:1",
        "l3": "key:Shift_L",
        "r3": "mouse:2",
        "start": "key:Escape",
        "select": "key:m",
        "up": "key:Up",
        "down": "key:Down",
        "left": "key:Left",
        "right": "key:Right",
    },
}

# The interactive publisher/Steam setup window needs a desktop-style cursor.
# This is a session profile, independent of saved per-game Controls choices.
SETUP_POINTER = {
    **BUILTIN_KBM,
    "id": "setup-pointer",
    "name": "Setup Pointer",
    "description": "Pointer, scrolling and keyboard navigation for launcher windows.",
    "leftStick": "mouse",
    "rightStick": "scroll",
    "relativeMouse": False,
    "bindings": {
        "a": "mouse:1", "b": "mouse:3", "rt": "mouse:1", "lt": "mouse:3",
        "x": "key:Escape", "y": "key:BackSpace", "start": "key:Return",
        "rb": "key:Tab", "lb": "key:Shift_L",
        "up": "key:Up", "down": "key:Down", "left": "key:Left", "right": "key:Right",
    },
}


def _preset(profile_id: str, name: str, bindings: dict) -> dict:
    return {**BUILTIN_KBM, "id": profile_id, "name": name,
            "description": "Keyboard and mouse bindings for this game's default controls.",
            "bindings": {**BUILTIN_KBM["bindings"], **bindings}}


# Original bindings for keyboard/mouse defaults. Match Steam app IDs so a
# port, remaster or unrelated game with the same title keeps its own input.
SOURCE = _preset("source-fps", "Source keyboard & mouse",
                 {"b": "key:Control_L", "rb": "key:f", "select": "key:Tab",
                  "up": "key:1", "down": "key:2", "left": "key:3", "right": "key:q"})
AMNESIA = _preset("amnesia-kbm", "Amnesia keyboard & mouse",
                   {"rb": "key:f", "select": "key:Tab", "y": "key:j"})
GAME_DEFAULTS = {
    "steam:220": SOURCE,       # Half-Life 2
    "steam:400": SOURCE,       # Portal
    "steam:57300": AMNESIA,     # Amnesia: The Dark Descent
}
BUILTINS = [BUILTIN_GAMEPAD, BUILTIN_KBM, SOURCE, AMNESIA]
BUILTIN_IDS = {p["id"] for p in BUILTINS}
VALID_STICKS = {"none", "mouse", "wasd", "arrows", "scroll"}
VALID_BUTTONS = {
    "a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3",
    "start", "select", "up", "down", "left", "right",
}


def _sanitize_profile(raw: dict, *, profile_id: str = "", default_name: str = "Custom") -> dict:
    name = (str(raw.get("name") or default_name)).strip()[:40] or default_name
    pid = profile_id or str(raw.get("id") or "").strip()
    if not pid or pid in BUILTIN_IDS:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "profile"
        pid = f"custom-{slug}-{secrets.token_hex(3)}"
    mode = "gamepad" if raw.get("mode") == "gamepad" else "kbm"
    left_stick = str(raw.get("leftStick") or "wasd")
    right_stick = str(raw.get("rightStick") or "mouse")
    if left_stick not in VALID_STICKS:
        left_stick = "wasd"
    if right_stick not in VALID_STICKS:
        right_stick = "mouse"
    try:
        speed = max(300, min(3000, int(raw.get("mouseSpeed", 1200))))
    except (TypeError, ValueError):
        speed = 1200
    raw_binds = raw.get("bindings") or {}
    bindings = {}
    for btn in VALID_BUTTONS:
        val = str(raw_binds.get(btn, "") or "").strip()
        if not val or val.startswith(("key:", "mouse:")):
            bindings[btn] = val
    return {
        "id": pid,
        "name": name,
        "mode": mode,
        "builtin": False,
        "description": str(raw.get("description") or "").strip()[:140],
        "leftStick": left_stick,
        "rightStick": right_stick,
        "relativeMouse": bool(raw.get("relativeMouse", True)),
        "mouseSpeed": speed,
        "bindings": bindings,
    }


class GamepadProfiles:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx

    def _custom_list(self) -> list[dict]:
        saved = self.ctx.db.setting("gamepad_profiles", []) or []
        return [p for p in saved if isinstance(p, dict) and p.get("id") and p["id"] not in BUILTIN_IDS]

    def _save_custom(self, profiles: list[dict]) -> None:
        self.ctx.db.set_setting("gamepad_profiles", profiles)

    def all_profiles(self) -> list[dict]:
        return [copy.deepcopy(BUILTIN_GAMEPAD), copy.deepcopy(BUILTIN_KBM), *self._custom_list()]

    def by_id(self, profile_id: str) -> dict | None:
        for p in self.all_profiles():
            if p["id"] == profile_id:
                return p
        return None

    def resolve_for_game(self, game_id: str) -> dict:
        games = self.ctx.db.setting("gamepad_games", {}) or {}
        entry = games.get(game_id)
        if isinstance(entry, dict):
            mode = entry.get("mode", "gamepad")
            if mode == "custom" and isinstance(entry.get("customProfile"), dict):
                prof = _sanitize_profile(entry["customProfile"], profile_id=f"game:{game_id}", default_name="Custom")
                prof["name"] = "Custom"
                return prof
            found = self.by_id(str(mode))
            if found:
                return found
        elif isinstance(entry, str):
            found = self.by_id(entry)
            if found:
                return found
        return copy.deepcopy(GAME_DEFAULTS.get(game_id, BUILTIN_GAMEPAD))

    def _notify(self) -> None:
        self.ctx.rpc.notify("gamepad.changed", self.rpc_profiles())

    # ---- face buttons: by name or by position (F13) -------------------------
    def buttons(self) -> str:
        """"names": a game's A is the pad's A, whatever the pad (the default);
        "positions": a game's buttons where its own console had them (a
        Nintendo game's A is the right-hand button)."""
        mode = self.ctx.db.setting("buttons_layout", "names")
        return mode if mode in ("names", "positions") else "names"

    def rpc_buttons(self) -> dict:
        return {"mode": self.buttons()}

    def rpc_set_buttons(self, mode: str) -> dict:
        if mode not in ("names", "positions"):
            raise ValueError("mode is names or positions")
        self.ctx.db.set_setting("buttons_layout", mode)
        self.ctx.rpc.notify("gamepad.buttonsChanged", {"mode": mode})
        return self.rpc_buttons()

    # ---- RPC ---------------------------------------------------------------
    def rpc_profiles(self) -> dict:
        return {
            "profiles": self.all_profiles(),
            "builtins": copy.deepcopy(BUILTINS),
            "custom": self._custom_list(),
        }

    def rpc_save_profile(self, profile: dict) -> dict:
        if not isinstance(profile, dict):
            raise RpcError("profile must be an object")
        req_id = str(profile.get("id") or "").strip()
        if req_id in BUILTIN_IDS:
            raise RpcError("Built-in profiles cannot be modified; create a new profile instead.")
        custom = self._custom_list()
        existing = next((i for i, p in enumerate(custom) if p["id"] == req_id), -1)
        clean = _sanitize_profile(profile, profile_id=req_id if existing >= 0 else "")
        if existing >= 0:
            custom[existing] = clean
        else:
            custom.append(clean)
        self._save_custom(custom)
        self._notify()
        return {"profile": clean, **self.rpc_profiles()}

    def rpc_delete_profile(self, id: str) -> dict:
        pid = str(id or "").strip()
        if pid in BUILTIN_IDS:
            raise RpcError("Built-in profiles cannot be deleted.")
        custom = [p for p in self._custom_list() if p["id"] != pid]
        self._save_custom(custom)
        # Clear any games referencing the deleted profile.
        games = dict(self.ctx.db.setting("gamepad_games", {}) or {})
        changed = False
        for gid, entry in list(games.items()):
            if (isinstance(entry, str) and entry == pid) or (isinstance(entry, dict) and entry.get("mode") == pid):
                games.pop(gid, None)
                changed = True
        if changed:
            self.ctx.db.set_setting("gamepad_games", games)
        self._notify()
        return self.rpc_profiles()

    def rpc_game(self, game_id: str) -> dict:
        games = self.ctx.db.setting("gamepad_games", {}) or {}
        entry = games.get(game_id)
        mode = "default"
        custom_prof = None
        if isinstance(entry, dict):
            mode = str(entry.get("mode") or "default")
            if isinstance(entry.get("customProfile"), dict):
                custom_prof = entry["customProfile"]
        elif isinstance(entry, str) and entry:
            mode = entry
        return {
            "gameId": game_id,
            "mode": mode,
            "profile": self.resolve_for_game(game_id),
            "customProfile": custom_prof,
            "profiles": self.all_profiles(),
        }

    def rpc_set_game(self, game_id: str, mode: str, custom_profile: dict | None = None) -> dict:
        games = dict(self.ctx.db.setting("gamepad_games", {}) or {})
        m = str(mode or "default").strip()
        if m == "default":
            games.pop(game_id, None)
        elif m == "custom":
            base = custom_profile if isinstance(custom_profile, dict) else copy.deepcopy(BUILTIN_KBM)
            clean = _sanitize_profile(base, profile_id=f"game:{game_id}", default_name="Custom")
            clean["name"] = "Custom"
            games[game_id] = {"mode": "custom", "customProfile": clean}
        else:
            if not self.by_id(m):
                raise RpcError(f"Unknown gamepad profile: {m}")
            prev_custom = games.get(game_id, {}).get("customProfile") if isinstance(games.get(game_id), dict) else None
            games[game_id] = {"mode": m, **({"customProfile": prev_custom} if prev_custom else {})}
        self.ctx.db.set_setting("gamepad_games", games)
        return self.rpc_game(game_id)
