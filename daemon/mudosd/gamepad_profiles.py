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
per-game Custom remap, or start one from a Steam Input layout (their own or
a Steam Community one) from Guide › Controls (OBS-09).
"""

from __future__ import annotations

import asyncio
import copy
import logging
import re
import secrets
from pathlib import Path
from typing import TYPE_CHECKING

from . import input_layouts, steam_layouts
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger(__name__)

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
    "name": "Keyboard and mouse",
    "mode": "kbm",
    "builtin": True,
    "description": "Left stick is WASD, right stick is the mouse.",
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
TYPES = {"gamepad": BUILTIN_GAMEPAD, "kbm": BUILTIN_KBM}     # what a game can see
VALID_STICKS = {"none", "mouse", "wasd", "arrows", "scroll"}
VALID_BUTTONS = {
    "a", "b", "x", "y", "lb", "rb", "lt", "rt", "l3", "r3",
    "start", "select", "up", "down", "left", "right",
}


COMMUNITY_ID = re.compile(r"workshop:([1-9][0-9]{0,19})")
# Steam answers a plain Workshop query for its controller configurations
# (app 241100) with InvalidParam: they are found by file type 15 and the
# game's app tag, which only Mudos's Aurelia build can ask for (an upstream
# release, or a query that fails the same way, says so).
COMMUNITY_REFUSED = re.compile(r"InvalidParam|unexpected response|unexpected argument|--filetype", re.IGNORECASE)
COMMUNITY_UNAVAILABLE = ("Steam does not answer community layout searches from this console yet. "
                         "Layouts saved to your Steam account are listed above.")


def _steam_app(game: dict) -> str:
    """The Steam app a game is, for its Steam Input layouts."""
    extra = game.get("extra") or {}
    app_id = str(extra.get("appId") or "")
    if game.get("provider") == "steam" and app_id.isdecimal():
        return app_id
    match = re.fullmatch(r"steam:([0-9]+)", str(game.get("id") or ""))
    return match[1] if match else ""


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
    clean = {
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
    # What the input engine plays (back paddles, trackpads, gyro): gamepad mode only.
    if mode == "gamepad" and (layout := input_layouts.sanitize(raw.get("layout"))):
        clean["layout"] = layout
    return clean


class GamepadProfiles:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        # Community layouts' files, by Workshop id, from the last listing.
        self._layout_files: dict[str, str] = {}
        # Community layouts already read (a preview, then applying it).
        self._layout_cache: dict[str, dict] = {}
        self._layout_titles: dict[str, str] = {}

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

    @staticmethod
    def _entry(games: dict, game_id: str) -> tuple[str, dict[str, dict]]:
        """A game's saved choice ("default" for none) and the mappings made for
        it, one for each input type: changing the type never loses the other's."""
        entry = games.get(game_id)
        if isinstance(entry, str) and entry:
            return entry, {}
        if not isinstance(entry, dict):
            return "default", {}
        customs = {t: p for t, p in (entry.get("customs") or {}).items() if t in TYPES and isinstance(p, dict)}
        if isinstance(own := entry.get("customProfile"), dict):
            customs["gamepad" if own.get("mode") == "gamepad" else "kbm"] = own
        return str(entry.get("mode") or "default"), customs

    @staticmethod
    def _put(games: dict, game_id: str, mode: str, customs: dict[str, dict], use: str = "") -> None:
        """`use`: the type whose mapping mode "custom" means."""
        if mode == "default" and not customs:
            games.pop(game_id, None)
            return
        entry: dict = {"mode": mode}
        if customs:
            entry["customs"] = customs
            entry["customProfile"] = customs[use] if use in customs else next(iter(customs.values()))
        games[game_id] = entry

    def _by_type(self, game_id: str, customs: dict[str, dict]) -> dict[str, dict]:
        """What the game gets as a gamepad, and as a keyboard and mouse: what
        it uses now, its own mapping, its preset, or the built-in one."""
        now, preset = self.resolve_for_game(game_id), GAME_DEFAULTS.get(game_id, BUILTIN_GAMEPAD)
        out = {}
        for kind, builtin in TYPES.items():
            if now["mode"] == kind:
                out[kind] = now
            elif kind in customs:
                out[kind] = _sanitize_profile(customs[kind], profile_id=f"game:{game_id}", default_name="Custom")
            else:
                out[kind] = copy.deepcopy(preset if preset["mode"] == kind else builtin)
        return out

    def resolve_for_game(self, game_id: str) -> dict:
        games = self.ctx.db.setting("gamepad_games", {}) or {}
        entry = games.get(game_id)
        if isinstance(entry, dict):
            mode = entry.get("mode", "gamepad")
            if mode == "custom" and isinstance(entry.get("customProfile"), dict):
                # Named for what it is: a Steam layout keeps its own name.
                return _sanitize_profile(entry["customProfile"], profile_id=f"game:{game_id}", default_name="Custom")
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
        mode, customs = self._entry(games, game_id)
        entry = games.get(game_id)
        return {
            "gameId": game_id,
            "mode": mode,
            "saved": bool(entry),      # something to restore the default from
            "profile": self.resolve_for_game(game_id),
            "byType": self._by_type(game_id, customs),
            "customProfile": entry.get("customProfile") if isinstance(entry, dict) else None,
            "profiles": self.all_profiles(),
        }

    def rpc_set_game(self, game_id: str, mode: str, custom_profile: dict | None = None, keep_type: bool = False) -> dict:
        """`keep_type`: a mapping for the input type used just now is kept, and
        the game still starts as the type it was saved with."""
        games = dict(self.ctx.db.setting("gamepad_games", {}) or {})
        m = str(mode or "default").strip()
        before, customs = self._entry(games, game_id)
        if m == "default":          # its mappings go too
            games.pop(game_id, None)
        elif m == "custom":
            base = custom_profile if isinstance(custom_profile, dict) else copy.deepcopy(BUILTIN_KBM)
            clean = _sanitize_profile(base, profile_id=f"game:{game_id}", default_name="Custom")
            kind, was = clean["mode"], self.resolve_for_game(game_id)["mode"]
            if kind == "gamepad" and not clean.get("layout"):
                customs.pop(kind, None)
                m = self._plain(game_id, kind)
            else:
                customs[kind] = clean
            if keep_type and was != kind:
                self._put(games, game_id, before, customs, was)
            else:
                self._put(games, game_id, m, customs, kind)
            self.ctx.db.set_setting("gamepad_games", games)
            result = self.rpc_game(game_id)
            return {**result, "edited": result["byType"][kind]}
        else:
            if not self.by_id(m):
                raise RpcError(f"Unknown gamepad profile: {m}")
            self._put(games, game_id, m, customs)
        self.ctx.db.set_setting("gamepad_games", games)
        return self.rpc_game(game_id)

    @staticmethod
    def _plain(game_id: str, kind: str) -> str:
        """The mode that is this type with no mapping of the player's own."""
        return "default" if GAME_DEFAULTS.get(game_id, BUILTIN_GAMEPAD)["mode"] == kind else kind

    def rpc_set_game_type(self, game_id: str, type: str) -> dict:
        """The game starts as this from now on: a gamepad ("gamepad"), or a
        keyboard and mouse ("kbm"), with what was mapped for it."""
        if type not in TYPES:
            raise RpcError("type is gamepad or kbm")
        games = dict(self.ctx.db.setting("gamepad_games", {}) or {})
        _, customs = self._entry(games, game_id)
        self._put(games, game_id, "custom" if type in customs else self._plain(game_id, type), customs, type)
        self.ctx.db.set_setting("gamepad_games", games)
        return self.rpc_game(game_id)

    # ---- Steam Input layouts (OBS-09) ----------------------------------------
    def _steam(self):
        library = getattr(self.ctx, "library", None)
        return getattr(library, "providers", {}).get("steam") if library else None

    def _steam_roots(self) -> list[Path]:
        roots: list[Path] = []
        steam = self._steam()
        for attr in ("library", "client_root"):
            try:
                root = getattr(steam, attr, None)
            except (OSError, RuntimeError):
                root = None
            if isinstance(root, Path):
                roots.append(root)
        from .providers.steam_desktop import find_steam_root
        if desktop := find_steam_root(Path.home()):
            roots.append(desktop)
        return list(dict.fromkeys(roots))

    def _layout_game(self, game_id: str) -> tuple[dict, str]:
        game = self.ctx.library.game(game_id)
        app_id = _steam_app(game)
        if not app_id:
            raise RpcError("Steam Input layouts are for Steam games.", code=412)
        return game, app_id

    # Retained and unit-tested for future use, but intentionally NOT exposed
    # in GameControlsOverlay.qml: Steam rejects plain Workshop browse queries
    # for app 241100 (InvalidParam) without controller-binding filetype=15
    # support in Aurelia or an alternate fetch path outside Aurelia.
    async def rpc_layouts(self, game_id: str, query: str = "") -> dict:
        """The player's own Steam Input layouts for a game and the Steam
        Community's (searched by the game's title, or `query`)."""
        game, app_id = self._layout_game(game_id)
        own = await asyncio.to_thread(steam_layouts.own_layouts, self._steam_roots(), app_id)
        community: list[dict] = []
        error = ""
        steam = self._steam()
        layouts = getattr(steam, "workshop_layouts", None)
        browse = getattr(steam, "workshop_browse", None)
        if layouts is None and browse is None:
            error = "Sign in to Steam to see the Steam Community's layouts."
        else:
            try:
                if layouts is not None and not query:
                    items = await layouts(app_id)
                else:
                    items, _ = await browse(steam_layouts.CONFIG_APP, (query or game.get("title") or "").strip()[:80], "")
                for item in items:
                    item_id = str(item.get("id") or "")
                    if not COMMUNITY_ID.fullmatch(f"workshop:{item_id}") or not item.get("title"):
                        continue
                    if url := steam_layouts.layout_url(item.get("file_url")):
                        self._layout_files[item_id] = url
                    self._layout_titles[item_id] = str(item["title"])[:40]
                    community.append({"id": f"workshop:{item_id}", "source": "community",
                                      "name": str(item["title"])[:60],
                                      "description": str(item.get("short_description") or item.get("description") or "")[:200],
                                      "author": str(item.get("creator_name") or ""),
                                      "likes": item.get("votes_up"),
                                      "downloads": item.get("lifetime_subscriptions")})
            except Exception as err:  # noqa: BLE001 - a store error must not hide the player's own layouts
                error = str(err) or "The Steam Community did not answer."
                if COMMUNITY_REFUSED.search(error):
                    log.info("Steam Community layouts for %s: %s", app_id, error)
                    error = COMMUNITY_UNAVAILABLE
        return {"gameId": game_id, "appId": app_id, "own": [{k: v for k, v in o.items() if k != "path"} for o in own],
                "community": community, "communityError": error}

    async def rpc_apply_layout(self, game_id: str, id: str) -> dict:
        """Make a Steam Input layout this game's Custom mapping."""
        profile = await self._read_layout(game_id, id)
        result = self.rpc_set_game(game_id, "custom", profile)
        return {**result, "applied": profile["name"], "unsupported": profile.get("unsupported") or []}

    async def rpc_preview_layout(self, game_id: str, id: str) -> dict:
        """A Steam Input layout as it would play here, without applying it:
        the profile the Controls overlay draws, and what is not played."""
        profile = await self._read_layout(game_id, id)
        clean = _sanitize_profile(profile, profile_id=f"preview:{game_id}", default_name="Custom")
        return {"id": str(id), "profile": clean, "unsupported": profile.get("unsupported") or []}

    async def _read_layout(self, game_id: str, id: str) -> dict:
        _, app_id = self._layout_game(game_id)
        layout_id = str(id or "")
        roots = self._steam_roots()
        profile: dict | None = None
        if layout_id.startswith("file:"):
            own = await asyncio.to_thread(steam_layouts.own_layouts, roots, app_id)
            profile = next((o for o in own if o["id"] == layout_id), None)
        elif layout_id in self._layout_cache:   # previewed: read once
            profile = copy.deepcopy(self._layout_cache[layout_id])
        elif match := COMMUNITY_ID.fullmatch(layout_id):
            path = await asyncio.to_thread(steam_layouts.workshop_layout, roots, match[1])
            url = self._layout_files.get(match[1], "")
            if path is None and url:
                profile = await asyncio.to_thread(steam_layouts.fetch_layout, url)
            if path is None and profile is None:
                workshop = getattr(self._steam(), "workshop", None)
                if workshop is None:
                    raise RpcError("Sign in to Steam to use the Steam Community's layouts.", code=412)
                await workshop("install", "--no-recurse", match[1], timeout=300)
                path = await asyncio.to_thread(steam_layouts.workshop_layout, roots, match[1])
            if path:
                profile = await asyncio.to_thread(steam_layouts.read_layout, path)
            # Called what the Steam Community calls it, not its file's title.
            if profile is not None and (title := self._layout_titles.get(match[1])):
                profile["name"] = title
        if profile is None:
            raise RpcError("That layout could not be read.", code=404)
        if profile["mode"] != "kbm" and not profile.get("layout"):
            raise RpcError("That layout sends controller buttons; this game already gets them.", code=412)
        if layout_id.startswith("workshop:"):
            self._layout_cache[layout_id] = copy.deepcopy(profile)
            while len(self._layout_cache) > 40:
                self._layout_cache.pop(next(iter(self._layout_cache)))
        return profile
