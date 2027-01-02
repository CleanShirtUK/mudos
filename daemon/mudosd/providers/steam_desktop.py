"""Native Desktop Steam provider (used by `mudosd --mode desktop`).

Unlike the console SteamProvider (which uses Aurelia + a hidden Steam client),
the Desktop app assumes standard desktop Steam is installed on the Linux host:

  - Installed games are discovered immediately from Steam's local
    `steamapps/libraryfolders.vdf` and `appmanifest_<appid>.acf` files across
    every Steam library folder (zero credentials needed).
  - Owned (uninstalled) games are optionally discovered via the Steam Web API
    (`IPlayerService/GetOwnedGames/v1`), auto-detecting the local user's
    SteamID64 from `config/loginusers.vdf` so only a free Steam Web API key is
    needed (with manual SteamID64 override supported too).
  - Launching, installing, and uninstalling delegate cleanly to the running
    desktop Steam client via `steam://` URIs (no hidden Steam window).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import struct
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..rpc import RpcError
from .base import LaunchSpec, Provider, ProviderError, SignIn

if TYPE_CHECKING:
    from ..context import Context

log = logging.getLogger("mudosd.steam_desktop")

STEAM_CANDIDATES = (
    Path(".local/share/Steam"),
    Path(".steam/steam"),
    Path(".steam/root"),
    Path(".var/app/com.valvesoftware.Steam/.local/share/Steam"),
)

# Standard Steam CDN artwork URLs (no API key required)
STEAM_COVER = "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{appid}/library_600x900_2x.jpg"
STEAM_HERO = "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{appid}/library_hero.jpg"
STEAM_HEADER = "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{appid}/header.jpg"
STEAM_LOGO = "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{appid}/logo.png"

OWNED_GAMES_API = (
    "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
    "?key={key}&steamid={steamid}&include_appinfo=1&include_played_free_games=1&format=json"
)
PLAYER_ACHIEVEMENTS_API = (
    "https://api.steampowered.com/ISteamUserStats/GetPlayerAchievements/v1/"
    "?key={key}&steamid={steamid}&appid={appid}&l=english"
)
GAME_SCHEMA_API = (
    "https://api.steampowered.com/ISteamUserStats/GetSchemaForGame/v2/"
    "?key={key}&appid={appid}&l=english"
)
STEAM_ICON_CDN = "https://shared.steamstatic.com/community_assets/images/apps/{appid}/{icon}"
STEAMID64_OFFSET = 76561197960265728

# Steam runtime / Proton / Redistributable app IDs that are tools, not games
IGNORED_APP_IDS = {
    "228980",   # Steamworks Common Redistributables
    "1070560",  # Steam Linux Runtime 1.0 (scout)
    "1391110",  # Steam Linux Runtime 2.0 (soldier)
    "1628350",  # Steam Linux Runtime 3.0 (sniper)
    "1493710",  # Proton Experimental
    "1887720",  # Proton 7.0
    "2348590",  # Proton 8.0
    "2805730",  # Proton 9.0
    "3658110",  # Proton 10.0
    "2180100",  # Proton Hotfix
    "1113280",  # Proton 4.11
    "1245040",  # Proton 5.0
    "1420170",  # Proton 5.13
    "1580130",  # Proton 6.3
    "250820",   # SteamVR
}


def parse_vdf(text: str) -> dict[str, Any]:
    """Minimal, resilient Valve KeyValues (VDF/ACF) parser."""
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|\{|\}', text)
    pos = 0

    def unquote(tok: str) -> str:
        return tok[1:-1].replace('\\"', '"').replace("\\\\", "\\")

    def parse_block() -> dict[str, Any]:
        nonlocal pos
        out: dict[str, Any] = {}
        while pos < len(tokens):
            tok = tokens[pos]
            if tok == "}":
                pos += 1
                return out
            if tok == "{":
                pos += 1
                parse_block()
                continue
            key = unquote(tok)
            pos += 1
            if pos >= len(tokens):
                break
            nxt = tokens[pos]
            if nxt == "{":
                pos += 1
                out[key] = parse_block()
            elif nxt == "}":
                break
            else:
                out[key] = unquote(nxt)
                pos += 1
        return out

    return parse_block()


STEAM_START_WAIT = 120  # seconds to wait for a cold-starting Steam client
STEAM_SETTLE = 8          # then this long before it reliably handles steam:// URLs
WORKSHOP_CATEGORY = 30    # Steam store category "Steam Workshop"


def steam_running(home: Path) -> bool:
    """A live Steam client: its steam.pid (native or Flatpak) names a running process."""
    for pid_file in (home / ".steam/steam.pid", home / ".var/app/com.valvesoftware.Steam/.steam/steam.pid"):
        try:
            pid = int(pid_file.read_text().strip())
        except (OSError, ValueError):
            continue
        if pid > 0 and Path(f"/proc/{pid}").exists():
            return True
    return False


def _store_has_workshop(app_id: str) -> bool | None:
    """The store's answer for one app, or None when it cannot be had."""
    url = f"https://store.steampowered.com/api/appdetails?appids={app_id}&filters=categories"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "mudos"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            entry = (json.load(resp) or {}).get(app_id) or {}
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    if not entry.get("success"):
        return None
    data = entry.get("data")
    cats = data.get("categories") if isinstance(data, dict) else None
    if not isinstance(cats, list):
        return False  # no categories at all: no Workshop
    return any(isinstance(c, dict) and c.get("id") == WORKSHOP_CATEGORY for c in cats)


def find_steam_root(home: Path) -> Path | None:
    """Locate the user's native desktop Steam installation directory."""
    for rel in STEAM_CANDIDATES:
        candidate = home / rel
        if (candidate / "steamapps").is_dir():
            return candidate.resolve()
    return None


def steam_library_folders(home: Path) -> list[Path]:
    """All Steam library roots declared in `libraryfolders.vdf` (plus the main root)."""
    root = find_steam_root(home)
    if not root:
        return []
    seen: set[Path] = {root}
    out: list[Path] = [root]
    vdf_path = root / "steamapps" / "libraryfolders.vdf"
    if vdf_path.is_file():
        try:
            data = parse_vdf(vdf_path.read_text(encoding="utf-8", errors="replace"))
            folders = data.get("libraryfolders") or data.get("LibraryFolders") or {}
            if isinstance(folders, dict):
                for val in folders.values():
                    raw = val.get("path") if isinstance(val, dict) else (val if isinstance(val, str) else "")
                    if not raw:
                        continue
                    p = Path(raw).expanduser()
                    if (p / "steamapps").is_dir():
                        rp = p.resolve()
                        if rp not in seen:
                            seen.add(rp)
                            out.append(rp)
        except OSError as err:
            log.warning("steam_desktop: failed reading %s: %s", vdf_path, err)
    return out


def detect_steam_user(home: Path) -> dict[str, str]:
    """Auto-detect the most recently signed-in Steam user from `config/loginusers.vdf`."""
    root = find_steam_root(home)
    if not root:
        return {}
    path = root / "config" / "loginusers.vdf"
    if not path.is_file():
        return {}
    try:
        data = parse_vdf(path.read_text(encoding="utf-8", errors="replace"))
        users = data.get("users") or {}
        if not isinstance(users, dict):
            return {}
        best: dict[str, str] = {}
        for sid, info in users.items():
            if not isinstance(info, dict):
                continue
            cand = {
                "steamId": str(sid),
                "accountName": str(info.get("AccountName") or ""),
                "personaName": str(info.get("PersonaName") or info.get("AccountName") or sid),
            }
            if str(info.get("MostRecent") or "") == "1":
                return cand
            if not best:
                best = cand
        return best
    except OSError:
        return {}


def _steam_art(appid: str) -> dict[str, str]:
    return {
        "cover": STEAM_COVER.format(appid=appid),
        "hero": STEAM_HERO.format(appid=appid),
        "landscape": STEAM_HEADER.format(appid=appid),
        "logo": STEAM_LOGO.format(appid=appid),
    }


def _is_tool_name(name: str) -> bool:
    low = name.lower()
    return any(tok in low for tok in (
        "proton ", "steam linux runtime", "steamworks common", "dedicated server",
        "soundtrack", "sdk", "redistributable", "wallpaper engine",
    ))


def _fetch_owned_games(api_key: str, steam_id: str) -> list[dict]:
    url = OWNED_GAMES_API.format(
        key=urllib.parse.quote(api_key.strip()),
        steamid=urllib.parse.quote(steam_id.strip()),
    )
    req = urllib.request.Request(url, headers={"User-Agent": "mudos-desktop/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    return (payload.get("response") or {}).get("games") or []


def _find_aurelia() -> str:
    """Locate the Aurelia CLI binary if installed on this desktop."""
    if found := shutil.which("aurelia"):
        return found
    candidates: list[Path] = []
    if env := os.environ.get("MUDOS_LIBEXEC"):
        candidates.append(Path(env) / "bin" / "aurelia")
    candidates.append(Path.home() / ".local" / "lib" / "mudos" / "bin" / "aurelia")
    candidates.append(Path("/usr/lib/mudos/bin/aurelia"))
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return ""


def parse_binary_vdf(data: bytes) -> dict[str, Any]:
    """Parse Valve's binary KeyValues (VDF) format used by local Steam stats/schema files.

    Type tags: 0x00 dict, 0x01 string, 0x02 uint32, 0x03 float32, 0x04 ptr,
    0x05 wstring, 0x06 color, 0x07 uint64, 0x08 end of dict, 0x0a int64.
    """
    n = len(data)
    pos = 0

    def read_cstr() -> str:
        nonlocal pos
        end = data.find(b"\x00", pos)
        if end == -1:
            raise ValueError("truncated binary VDF string")
        raw = data[pos:end]
        pos = end + 1
        return raw.decode("utf-8", errors="replace")

    def read_wstr() -> str:
        nonlocal pos
        start = pos
        while pos + 1 < n:
            if data[pos] == 0 and data[pos + 1] == 0:
                raw = data[start:pos]
                pos += 2
                return raw.decode("utf-16le", errors="replace")
            pos += 2
        raise ValueError("truncated binary VDF wstring")

    def parse_dict(depth: int = 0) -> dict[str, Any]:
        nonlocal pos
        if depth > 32:
            raise ValueError("binary VDF nesting too deep")
        out: dict[str, Any] = {}
        while pos < n:
            tag = data[pos]
            pos += 1
            if tag == 0x08:
                return out
            key = read_cstr()
            if tag == 0x00:
                out[key] = parse_dict(depth + 1)
            elif tag == 0x01:
                out[key] = read_cstr()
            elif tag == 0x02:
                if pos + 4 > n:
                    raise ValueError("truncated binary VDF uint32")
                out[key] = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            elif tag == 0x03:
                if pos + 4 > n:
                    raise ValueError("truncated binary VDF float32")
                out[key] = struct.unpack_from("<f", data, pos)[0]
                pos += 4
            elif tag in (0x04, 0x06):
                if pos + 4 > n:
                    raise ValueError("truncated binary VDF 32-bit field")
                out[key] = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            elif tag == 0x05:
                out[key] = read_wstr()
            elif tag == 0x07:
                if pos + 8 > n:
                    raise ValueError("truncated binary VDF uint64")
                out[key] = struct.unpack_from("<Q", data, pos)[0]
                pos += 8
            elif tag == 0x0A:
                if pos + 8 > n:
                    raise ValueError("truncated binary VDF int64")
                out[key] = struct.unpack_from("<q", data, pos)[0]
                pos += 8
            else:
                raise ValueError(f"unknown binary VDF tag 0x{tag:02x}")
        return out

    return parse_dict()


def _localized_text(val: Any) -> str:
    if isinstance(val, str):
        return val
    if isinstance(val, dict):
        return str(val.get("english") or next((v for v in val.values() if isinstance(v, str) and v), "") or "")
    return ""


def _candidate_account32s(root: Path, steam_id: str = "") -> list[str]:
    out: list[str] = []
    if steam_id.isdecimal():
        sid_int = int(steam_id)
        if sid_int >= STEAMID64_OFFSET:
            out.append(str(sid_int - STEAMID64_OFFSET))
        elif sid_int > 0:
            out.append(str(sid_int))
    userdata = root / "userdata"
    if userdata.is_dir():
        for entry in sorted(userdata.iterdir()):
            if entry.is_dir() and entry.name.isdecimal() and entry.name not in out:
                out.append(entry.name)
    return out


def read_local_steam_achievements(home: Path, app_id: str, steam_id: str = "") -> list[dict]:
    """Read unlocked achievement flags & timestamps from Steam's local binary VDF stats files.

    Combines `UserGameStats_<account32>_<app_id>.bin` (player bitfields and
    `AchievementTimes`) with `UserGameStatsSchema_<app_id>.bin` (definitions).
    Returns [] when files are missing or unreadable so callers can fall back to
    the public Steam achievement catalogue.
    """
    if not app_id.isdecimal():
        return []
    root = find_steam_root(home)
    if not root:
        return []
    accounts = _candidate_account32s(root, steam_id)
    if not accounts:
        return []

    stats_data: dict[str, Any] | None = None
    chosen_acct = ""
    for acct in accounts:
        for rel in (
            Path("userdata") / acct / "config" / "stats" / f"UserGameStats_{acct}_{app_id}.bin",
            Path("appcache") / "stats" / f"UserGameStats_{acct}_{app_id}.bin",
        ):
            p = root / rel
            if p.is_file():
                try:
                    stats_data = parse_binary_vdf(p.read_bytes())
                    chosen_acct = acct
                    break
                except (OSError, ValueError) as err:
                    log.debug("steam_desktop: failed parsing %s: %s", p, err)
        if stats_data is not None:
            break
    if not stats_data:
        return []

    schema_data: dict[str, Any] | None = None
    schema_paths = [
        root / "appcache" / "stats" / f"UserGameStatsSchema_{app_id}.bin",
        root / "userdata" / chosen_acct / "config" / "stats" / f"UserGameStatsSchema_{app_id}.bin",
    ]
    for p in schema_paths:
        if p.is_file():
            try:
                schema_data = parse_binary_vdf(p.read_bytes())
                break
            except (OSError, ValueError) as err:
                log.debug("steam_desktop: failed parsing %s: %s", p, err)
    if not schema_data:
        return []

    schema_root = schema_data.get(app_id) if isinstance(schema_data.get(app_id), dict) else schema_data
    schema_stats = schema_root.get("stats") if isinstance(schema_root, dict) else None
    if not isinstance(schema_stats, dict):
        return []

    player_root = stats_data.get(app_id) if isinstance(stats_data.get(app_id), dict) else stats_data
    if isinstance(player_root, dict) and isinstance(player_root.get("cache"), dict):
        player_root = player_root["cache"]
    if not isinstance(player_root, dict):
        player_root = {}

    items: list[dict] = []
    for stat_id, stat_def in schema_stats.items():
        if not isinstance(stat_def, dict):
            continue
        stat_type = str(stat_def.get("type") or stat_def.get("type_int") or "")
        bits = stat_def.get("bits")
        if stat_type != "4" and not isinstance(bits, dict):
            continue
        if not isinstance(bits, dict):
            continue
        pstat = player_root.get(stat_id)
        if not isinstance(pstat, dict):
            pstat = {}
        try:
            bitfield = int(pstat.get("data") or 0)
        except (TypeError, ValueError):
            bitfield = 0
        times = pstat.get("AchievementTimes") if isinstance(pstat.get("AchievementTimes"), dict) else {}
        for bit_key, bit_def in bits.items():
            if not isinstance(bit_def, dict) or not str(bit_key).isdecimal():
                continue
            bit_idx = int(bit_key)
            ach_key = str(bit_def.get("name") or "").strip()
            if not ach_key:
                continue
            disp = bit_def.get("display") if isinstance(bit_def.get("display"), dict) else {}
            name = _localized_text(disp.get("name")) or ach_key
            desc = _localized_text(disp.get("desc"))
            hidden_raw = disp.get("hidden", bit_def.get("hidden", 0))
            visible = not (str(hidden_raw) in ("1", "true", "True"))
            icon = str(bit_def.get("icon") or "")
            icon_gray = str(bit_def.get("icon_gray") or "")
            unlocked = bool(bitfield & (1 << bit_idx))
            unlock_time = 0
            if unlocked and str(bit_idx) in times:
                try:
                    unlock_time = int(times[str(bit_idx)])
                except (TypeError, ValueError):
                    unlock_time = 0
            items.append({
                "achievement_key": ach_key,
                "name": name,
                "description": desc,
                "unlocked": unlocked,
                "unlock_time": unlock_time,
                "image_url_unlocked": STEAM_ICON_CDN.format(appid=app_id, icon=icon) if icon else "",
                "image_url_locked": STEAM_ICON_CDN.format(appid=app_id, icon=icon_gray) if icon_gray else "",
                "visible": visible,
            })
    return items


def _fetch_web_api_achievements(api_key: str, steam_id: str, app_id: str) -> list[dict]:
    """Fetch player achievement progress + schema from the Steam Web API."""
    key_q = urllib.parse.quote(api_key.strip())
    sid_q = urllib.parse.quote(steam_id.strip())
    app_q = urllib.parse.quote(app_id.strip())
    req_player = urllib.request.Request(
        PLAYER_ACHIEVEMENTS_API.format(key=key_q, steamid=sid_q, appid=app_q),
        headers={"User-Agent": "mudos-desktop/1.0"},
    )
    with urllib.request.urlopen(req_player, timeout=20) as resp:
        player_payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    ps = player_payload.get("playerstats") if isinstance(player_payload, dict) else None
    if not isinstance(ps, dict) or not ps.get("success"):
        return []
    player_rows = ps.get("achievements") or []
    if not isinstance(player_rows, list) or not player_rows:
        return []

    schema_map: dict[str, dict] = {}
    try:
        req_schema = urllib.request.Request(
            GAME_SCHEMA_API.format(key=key_q, appid=app_q),
            headers={"User-Agent": "mudos-desktop/1.0"},
        )
        with urllib.request.urlopen(req_schema, timeout=20) as resp:
            schema_payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        defs = (((schema_payload.get("game") or {}).get("availableGameStats") or {}).get("achievements")) or []
        for d in defs:
            if isinstance(d, dict) and d.get("name"):
                schema_map[str(d["name"])] = d
    except (urllib.error.URLError, OSError, ValueError) as err:
        log.debug("steam_desktop: GetSchemaForGame failed for %s: %s", app_id, err)

    out: list[dict] = []
    for row in player_rows:
        if not isinstance(row, dict) or not row.get("apiname"):
            continue
        key = str(row["apiname"])
        meta = schema_map.get(key) or {}
        unlocked = bool(row.get("achieved"))
        out.append({
            "achievement_key": key,
            "name": str(meta.get("displayName") or row.get("name") or key),
            "description": str(meta.get("description") or row.get("description") or ""),
            "unlocked": unlocked,
            "unlock_time": int(row.get("unlocktime") or 0) if unlocked else 0,
            "image_url_unlocked": str(meta.get("icon") or ""),
            "image_url_locked": str(meta.get("icongray") or ""),
            "visible": not bool(meta.get("hidden")),
        })
    return out


class DesktopSteamProvider(Provider):
    """Desktop Steam provider using native Steam's local VDF/ACF manifests and steam:// URIs."""

    id = "steam"
    name = "Steam"
    kind = "store"
    needs_account = False

    def __init__(self, ctx: Context) -> None:
        super().__init__(ctx)
        self._aurelia = None

    def _get_aurelia(self):
        exe = _find_aurelia()
        if not exe:
            self._aurelia = None
            return None
        paths = getattr(self.ctx, "paths", None)
        if not isinstance(getattr(paths, "data", None), (str, os.PathLike)):
            return None
        if self._aurelia is None:
            from .steam import SteamProvider
            self._aurelia = SteamProvider(self.ctx)
        self._aurelia.exe = exe
        return self._aurelia

    def aurelia_installed(self) -> bool:
        return bool(_find_aurelia())

    def aurelia_signed_in(self) -> bool:
        helper = self._get_aurelia()
        return bool(helper and helper.has_credentials())

    async def sign_in_start(self) -> SignIn:
        helper = self._get_aurelia()
        if not helper:
            raise ProviderError("Aurelia is not installed. Install aurelia-bin for QR sign-in.")
        return await helper.sign_in_start()

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        helper = self._get_aurelia()
        if not helper:
            raise ProviderError("Aurelia is not installed.")
        await helper.sign_in_complete(captured, session)

    async def sign_in_cancel(self) -> None:
        helper = self._get_aurelia()
        if helper:
            await helper.sign_in_cancel()

    async def sign_out(self) -> None:
        helper = self._get_aurelia()
        if helper and helper.has_credentials():
            await helper.sign_out()

    async def _json(self, *args: str, timeout: float = 120, player: bool = False) -> Any:
        helper = self._get_aurelia()
        if not helper or not helper.has_credentials():
            raise ProviderError("Aurelia is not signed in.")
        return await helper._json(*args, timeout=timeout, player=player)

    async def achievements(self, app_id: str) -> list[dict]:
        """Zero-config achievement progress for Desktop Steam games.

        Order: Aurelia (if installed & signed in) -> Steam Web API (if apiKey &
        steamId configured) -> local Steam binary VDF stats/schema files -> []
        (letting achievements.py fall back to the public Steam catalogue).
        """
        if not str(app_id).isdecimal():
            return []
        helper = self._get_aurelia()
        if helper and helper.has_credentials():
            try:
                out = await helper._json("achievements", app_id, timeout=60)
                rows = out.get("achievements") if isinstance(out, dict) else out
                if isinstance(rows, list) and rows:
                    return rows
            except (ProviderError, OSError) as err:
                log.info("steam_desktop: Aurelia achievements unavailable for %s: %s", app_id, err)

        cfg = self._config()
        if cfg["apiKey"] and cfg["steamId"]:
            try:
                rows = await asyncio.to_thread(_fetch_web_api_achievements, cfg["apiKey"], cfg["steamId"], app_id)
                if rows:
                    return rows
            except (urllib.error.URLError, OSError, ValueError) as err:
                log.info("steam_desktop: Web API achievements unavailable for %s: %s", app_id, err)

        try:
            rows = await asyncio.to_thread(read_local_steam_achievements, self.ctx.paths.home, app_id, cfg["steamId"])
            if rows:
                return rows
        except (OSError, ValueError) as err:
            log.debug("steam_desktop: local VDF achievements unavailable for %s: %s", app_id, err)
        return []

    def _steam_cmd(self) -> list[str]:
        exe = shutil.which("steam")
        if exe:
            return [exe]
        if shutil.which("flatpak"):
            r = subprocess.run(["flatpak", "info", "com.valvesoftware.Steam"], check=False, capture_output=True)
            if r.returncode == 0:
                return ["flatpak", "run", "com.valvesoftware.Steam"]
        return []

    async def available(self) -> tuple[bool, str]:
        root = find_steam_root(self.ctx.paths.home)
        if not root and not self._steam_cmd():
            return False, "Install desktop Steam to manage your Steam games."
        return True, ""

    def _config(self) -> dict[str, str]:
        saved = self.ctx.db.setting("steam_desktop", {}) or {}
        detected = detect_steam_user(self.ctx.paths.home)
        return {
            "apiKey": str(saved.get("apiKey") or ""),
            "steamId": str(saved.get("steamId") or detected.get("steamId") or ""),
            "detectedSteamId": detected.get("steamId", ""),
            "personaName": detected.get("personaName", ""),
        }

    def has_credentials(self) -> bool:
        return find_steam_root(self.ctx.paths.home) is not None

    async def account(self) -> dict | None:
        cfg = self._config()
        if not find_steam_root(self.ctx.paths.home):
            return None
        label = cfg["personaName"] or cfg["steamId"] or "Desktop Steam"
        return {"name": label, "steamId": cfg["steamId"], "hasApiKey": bool(cfg["apiKey"])}

    # ---- RPC helpers (exposed as steamDesktop.*) ---------------------------

    def _workshop_app_id(self, game_id: str) -> str:
        game = self.ctx.library.game(game_id)
        app_id = str((game.get("extra") or {}).get("appId") or "")
        if game.get("provider") != self.id or not game.get("installed") or not re.fullmatch(r"[1-9][0-9]{0,9}", app_id):
            raise RpcError("Choose an installed Steam game to open its Workshop.", code=412)
        return app_id

    async def rpc_has_workshop(self, game_id: str) -> bool:
        """Whether the game has a Steam Workshop (store category 30). Games without
        one send steamcommunity.com/app/<id>/workshop to the Workshop home page
        (UAT DSK-12), so Desktop only offers the button when this is true.
        Unknown (offline, store error) counts as yes; answers are cached."""
        app_id = self._workshop_app_id(game_id)
        cache = dict(self.ctx.db.setting("steam_workshop_apps", {}) or {})
        if app_id in cache:
            return bool(cache[app_id])
        found = await asyncio.to_thread(_store_has_workshop, app_id)
        if found is None:
            return True
        cache[app_id] = found
        self.ctx.db.set_setting("steam_workshop_apps", cache)
        return found

    async def rpc_open_workshop(self, game_id: str) -> None:
        app_id = self._workshop_app_id(game_id)
        cmd = await asyncio.to_thread(self._steam_cmd)
        if not cmd:
            raise RpcError("Install desktop Steam to open the Workshop.", code=412)
        url = f"steam://url/SteamWorkshopPage/{app_id}"
        running = await asyncio.to_thread(steam_running, self.ctx.paths.home)
        try:
            await asyncio.create_subprocess_exec(
                *cmd, url, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as err:
            raise RpcError("Could not open Steam Workshop.") from err
        if not running:
            # A cold-starting Steam drops the URL and opens its library (UAT
            # DSK-12): send it again once the client is up.
            self._workshop_retry = asyncio.get_running_loop().create_task(self._open_when_ready(cmd, url))

    async def _open_when_ready(self, cmd: list[str], url: str) -> None:
        for _ in range(STEAM_START_WAIT):
            await asyncio.sleep(1)
            if await asyncio.to_thread(steam_running, self.ctx.paths.home):
                break
        else:
            return
        await asyncio.sleep(STEAM_SETTLE)  # the pid appears before the UI takes URLs
        try:
            await asyncio.create_subprocess_exec(
                *cmd, url, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            log.warning("steam: could not resend %s", url)

    def rpc_aurelia_status(self) -> dict:
        return {
            "aureliaInstalled": self.aurelia_installed(),
            "aureliaSignedIn": self.aurelia_signed_in(),
        }

    def rpc_status(self) -> dict:
        root = find_steam_root(self.ctx.paths.home)
        cfg = self._config()
        libs = [str(p) for p in steam_library_folders(self.ctx.paths.home)]
        return {
            "installed": root is not None or bool(self._steam_cmd()),
            "steamRoot": str(root) if root else "",
            "libraries": libs,
            "steamId": cfg["steamId"],
            "detectedSteamId": cfg["detectedSteamId"],
            "personaName": cfg["personaName"],
            "hasApiKey": bool(cfg["apiKey"]),
            "aureliaInstalled": self.aurelia_installed(),
            "aureliaSignedIn": self.aurelia_signed_in(),
        }

    def rpc_configure(self, api_key: str | None = None, steam_id: str | None = None) -> dict:
        saved = dict(self.ctx.db.setting("steam_desktop", {}) or {})
        if api_key is not None:
            saved["apiKey"] = api_key.strip()
        if steam_id is not None:
            saved["steamId"] = steam_id.strip()
        self.ctx.db.set_setting("steam_desktop", saved)
        self.ctx.library.refresh("steam")
        return self.rpc_status()

    # ---- Catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        installed: dict[str, dict] = {}
        for lib in steam_library_folders(self.ctx.paths.home):
            steamapps = lib / "steamapps"
            for acf in sorted(steamapps.glob("appmanifest_*.acf")):
                try:
                    data = parse_vdf(acf.read_text(encoding="utf-8", errors="replace"))
                    app = data.get("AppState") or {}
                    if not isinstance(app, dict):
                        continue
                    appid = str(app.get("appid") or "").strip()
                    name = str(app.get("name") or "").strip()
                    if not appid or not name or appid in IGNORED_APP_IDS:
                        continue
                    if appid != "993090" and _is_tool_name(name):
                        continue
                    state_flags = int(app.get("StateFlags") or 0)
                    # Bit 4 (0x4) = StateFullyInstalled
                    is_installed = bool(state_flags & 4)
                    installdir = str(app.get("installdir") or "")
                    install_path = str(steamapps / "common" / installdir) if installdir else ""
                    size = int(app.get("SizeOnDisk") or 0)
                    installed[appid] = {
                        "key": appid,
                        "title": name,
                        "platform": "windows",
                        "installed": is_installed,
                        "install_path": install_path,
                        "install_size": size,
                        "download_size": size,
                        "art": _steam_art(appid),
                        "extra": {"appId": appid, "library": str(lib), "desktopSteam": True},
                    }
                except (OSError, ValueError) as err:
                    log.debug("steam_desktop: skipped %s: %s", acf, err)

        # Optional: merge owned games from Aurelia hybrid session if installed & signed in
        helper = self._get_aurelia()
        if helper and helper.has_credentials():
            try:
                aurelia_rows = await helper.catalogue()
                for row in aurelia_rows:
                    appid = str(row.get("key") or "").strip()
                    if not appid or appid in IGNORED_APP_IDS or appid in installed:
                        continue
                    if appid != "993090" and _is_tool_name(str(row.get("title") or "")):
                        continue
                    installed[appid] = row
            except (ProviderError, OSError, ValueError) as err:
                log.warning("steam_desktop: Aurelia catalogue lookup failed: %s", err)

        # Optional: pull full owned backlog from Steam Web API if API key + SteamID64 configured
        cfg = self._config()
        if cfg["apiKey"] and cfg["steamId"]:
            try:
                owned = await asyncio.to_thread(_fetch_owned_games, cfg["apiKey"], cfg["steamId"])
                for row in owned:
                    appid = str(row.get("appid") or "").strip()
                    name = str(row.get("name") or "").strip()
                    if not appid or not name or appid in IGNORED_APP_IDS:
                        continue
                    if appid != "993090" and _is_tool_name(name):
                        continue
                    if appid in installed:
                        # Enrich playtime if we don't have local play history yet
                        continue
                    installed[appid] = {
                        "key": appid,
                        "title": name,
                        "platform": "windows",
                        "installed": False,
                        "install_path": "",
                        "install_size": 0,
                        "download_size": 0,
                        "art": _steam_art(appid),
                        "extra": {"appId": appid, "desktopSteam": True},
                    }
            except (urllib.error.URLError, OSError, ValueError) as err:
                log.warning("steam_desktop: Steam Web API owned-games lookup failed: %s", err)

        return list(installed.values())

    # ---- Install / Uninstall / Launch --------------------------------------
    async def install(self, game: dict, job) -> None:
        appid = str((game.get("extra") or {}).get("appId") or game["key"])
        cmd = self._steam_cmd()
        if not cmd:
            raise ProviderError("Desktop Steam is not installed on this computer.")
        job.update(stage="Opening Steam install dialog…", progress=-1, force=True)
        await asyncio.create_subprocess_exec(
            *cmd, f"steam://install/{appid}",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        # Wait briefly so the UI reflects handoff cleanly; Steam handles the download itself.
        await asyncio.sleep(1.5)

    async def uninstall(self, game: dict) -> None:
        appid = str((game.get("extra") or {}).get("appId") or game["key"])
        cmd = self._steam_cmd()
        if not cmd:
            raise ProviderError("Desktop Steam is not installed on this computer.")
        await asyncio.create_subprocess_exec(
            *cmd, f"steam://uninstall/{appid}",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.sleep(1.0)

    async def launch(self, game: dict) -> LaunchSpec:
        appid = str((game.get("extra") or {}).get("appId") or game["key"])
        extra = game.get("extra") or {}
        if not extra.get("desktopSteam") and self.aurelia_signed_in():
            helper = self._get_aurelia()
            if helper is not None:
                return await helper.launch(game)
        cmd = self._steam_cmd()
        if not cmd:
            raise ProviderError("Desktop Steam is not installed on this computer.")
        return LaunchSpec(
            argv=[*cmd, "-silent", "-nofriendsui", "-nochatui", "-applaunch", appid],
            env={},
            cwd=None,
            detached=True,
        )

    async def fetch_branch(self, appid: str, branch: str, folder: str) -> Path:
        """Desktop Steam: prompt the user to install Lossless Scaling (lsfg-vk beta) via Steam."""
        cmd = self._steam_cmd()
        if not cmd:
            raise ProviderError("Install desktop Steam first, then install Lossless Scaling (lsfg-vk beta branch).")
        await asyncio.create_subprocess_exec(
            *cmd, f"steam://install/{appid}",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        raise ProviderError(
            "Opened Lossless Scaling in Steam. Right-click it in Steam › Properties › Betas "
            "and select the 'lsfg-vk' branch, then refresh here."
        )
