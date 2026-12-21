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
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..rpc import RpcError
from .base import LaunchSpec, Provider, ProviderError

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


class DesktopSteamProvider(Provider):
    """Desktop Steam provider using native Steam's local VDF/ACF manifests and steam:// URIs."""

    id = "steam"
    name = "Steam"
    kind = "store"
    needs_account = False

    def __init__(self, ctx: "Context") -> None:
        super().__init__(ctx)

    def _steam_cmd(self) -> list[str]:
        exe = shutil.which("steam")
        if exe:
            return [exe]
        if shutil.which("flatpak"):
            r = subprocess.run(["flatpak", "info", "com.valvesoftware.Steam"], capture_output=True)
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
        cmd = self._steam_cmd()
        if not cmd:
            raise ProviderError("Desktop Steam is not installed on this computer.")
        return LaunchSpec(
            argv=[*cmd, f"steam://rungameid/{appid}"],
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
