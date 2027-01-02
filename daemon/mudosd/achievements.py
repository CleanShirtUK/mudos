"""Achievements from every source, in one shape.

  Steam             Aurelia's session (``aurelia achievements <app>``) or the
                    public Steam catalogue when player stats are unavailable.
  Epic              Epic's store GraphQL: the game's achievements (by its
                    sandbox, legendary's "namespace") and the player's, with
                    legendary's session.
  GOG               GOG's gameplay service, with a token for the game's own
                    client (its id and secret are in the build's manifest;
                    gogdl makes the token from the player's session). Games
                    earn them through Comet (see comet.py).
  RetroAchievements The player's RetroAchievements account (their user name
                    and web API key): the game found by the ROM's hash, as
                    the emulators find it.

Every source gives the same fields (see ``_item``). What was fetched is kept
(the achievements table) so a game page shows it at once; a running game is
asked again every so often, and what it unlocked is shown over the game.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import procutil
from .providers.base import ProviderError
from .rpc import RpcError
from .seed_accounts import write_private

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.achievements")

FRESH = 15 * 60           # a game page asks again after this long
WATCH_EVERY = 75          # seconds between looks while a game runs
WATCH_TICK = 5            # how soon a game starting (or ending) is noticed
# RetroArch's log line as it awards one (needs frontend_log_level 1: info).
RA_AWARD = re.compile(r"\[RCHEEVOS\] Awarding achievement (\d+): (.*)")
AGENT = "mudos/1.0 (games console)"

EPIC_GRAPHQL = "https://store.epicgames.com/graphql"
EPIC_DEFINITIONS = """query($sandboxId: String!, $locale: String!) { Achievement {
  productAchievementsRecordBySandbox(sandboxId: $sandboxId, locale: $locale) {
    totalAchievements achievements { achievement { name hidden unlockedDisplayName lockedDisplayName
      unlockedDescription lockedDescription unlockedIconLink lockedIconLink XP rarity { percent } } } } } }"""
EPIC_PLAYER = """query($epicAccountId: String!, $sandboxId: String!) { PlayerAchievement {
  playerAchievementGameRecordsBySandbox(epicAccountId: $epicAccountId, sandboxId: $sandboxId) {
    records { playerAchievements { playerAchievement { achievementName unlocked unlockDate progress } } } } } }"""

GOG_BUILDS = "https://content-system.gog.com/products/{}/os/{}/builds?generation=2"
GOG_ACHIEVEMENTS = "https://gameplay.gog.com/clients/{}/users/{}/achievements"

RA_API = "https://retroachievements.org/API/"
RA_CONNECT = "https://retroachievements.org/dorequest.php"
RA_BADGE = "https://media.retroachievements.org/Badge/{}.png"


def ra_login(config_dir: Path) -> dict:
    """The console's RetroAchievements sign-in for the emulators: {username,
    token}, or {} when not signed in (see Achievements.rpc_retro_sign_in)."""
    try:
        data = json.loads((config_dir / "retroachievements.json").read_text())
    except (OSError, ValueError):
        return {}
    return {"username": data["username"], "token": data["token"]} if data.get("username") and data.get("token") else {}


class SourceError(Exception):
    """A source could not answer; the message is for the player."""


def _item(id: str, name: str, description: str = "", icon: str = "", icon_locked: str = "",
          unlocked: bool = False, unlocked_at: float = 0.0, rarity: float = -1.0, hidden: bool = False,
          points: int = 0) -> dict:
    return {"id": id, "name": name, "description": description, "icon": icon, "iconLocked": icon_locked or icon,
            "unlocked": bool(unlocked), "unlockedAt": float(unlocked_at or 0), "rarity": float(rarity),
            "hidden": bool(hidden), "points": int(points or 0)}


def _when(value: Any) -> float:
    """Seconds since the epoch from a unix time or an ISO / RA date."""
    if not value:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text.isdigit():
        return float(text)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T", 1)).timestamp()
    except ValueError:
        return 0.0


def _http(url: str, data: Any = None, headers: dict | None = None, timeout: float = 20, raw: bool = False) -> Any:
    body = None
    head = {"User-Agent": AGENT, **(headers or {})}
    if data is not None:
        body = json.dumps(data).encode()
        head["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=head), timeout=timeout) as r:
        content = r.read()
    return content if raw else json.loads(content)


# Only verified cross-store matches. Public definitions carry no Xbox unlocks.
XBOX_STEAM_APPS = {"9NMS4SFNBGBH": "381210"}  # Dead by Daylight Windows


def _steam_app(game: dict) -> str:
    extra = game.get("extra") or {}
    if game.get("provider") == "xodus":
        pid = str(extra.get("productId") or game.get("key")).upper()
        return str(extra.get("steamAppId") or XBOX_STEAM_APPS.get(pid, ""))
    return str(extra.get("appId") or game["key"])


def _steam_catalogue(app_id: str) -> list[dict]:
    """Steam's public definitions include games the player has never run."""
    if not app_id.isdecimal():
        raise SourceError("This game has no Steam app ID.")
    url = f"https://api.steampowered.com/IPlayerService/GetGameAchievements/v1/?appid={app_id}&language=english"
    payload = _http(url)
    response = payload.get("response") if isinstance(payload, dict) else None
    rows = response.get("achievements") if isinstance(response, dict) else None
    if not isinstance(rows, list):
        raise SourceError("Steam could not load this game's achievement list.")
    cdn = f"https://shared.steamstatic.com/community_assets/images/apps/{app_id}/"
    items = []
    for row in rows:
        if not isinstance(row, dict) or row.get("archived") or not row.get("internal_name"):
            continue
        icon = cdn + row["icon"] if row.get("icon") else ""
        locked = cdn + row["icon_gray"] if row.get("icon_gray") else ""
        items.append(_item(row["internal_name"], row.get("localized_name") or row["internal_name"],
                           row.get("localized_desc") or "", icon, locked, hidden=row.get("hidden", False),
                           rarity=row.get("player_percent_unlocked", -1)))
    return items


# ---- RetroAchievements' ROM hashes ---------------------------------------------
# As rcheevos hashes cartridges: the whole file, less any copier header, N64
# in big-endian order. Discs and the DS hash parts of the game (not done here:
# those games are found once played, from the player's recent games).
CARTRIDGE = {"gb", "gbc", "gba", "genesis", "mastersystem", "gamegear", "atari2600", "pcengine"}


def ra_hash(system: str, path: Path) -> str:
    if system not in CARTRIDGE | {"nes", "snes", "n64"} or not path.is_file():
        return ""
    data = _rom_bytes(path)
    if data is None:
        return ""
    if system == "nes" and data[:4] == b"NES\x1a":
        data = data[16:]
    elif system == "snes" and len(data) % 1024 == 512:
        data = data[512:]
    elif system == "pcengine" and len(data) % 131072 == 512:
        data = data[512:]
    elif system == "n64":
        if data[:4] == b"\x37\x80\x40\x12":       # .v64: bytes swapped in pairs
            swapped = bytearray(data)
            swapped[0::2], swapped[1::2] = data[1::2], data[0::2]
            data = bytes(swapped)
        elif data[:4] == b"\x40\x12\x37\x80":     # .n64: little-endian words
            words = bytearray(len(data))
            for i in range(4):
                words[i::4] = data[3 - i::4]
            data = bytes(words)
    return hashlib.md5(data).hexdigest()


# RetroAchievements' console ids, for the systems it has achievements for.
RA_CONSOLES = {"genesis": 1, "n64": 2, "snes": 3, "gb": 4, "gba": 5, "gbc": 6, "nes": 7, "pcengine": 8,
               "segacd": 9, "mastersystem": 11, "psx": 12, "gamegear": 15, "gamecube": 16, "nds": 18,
               "ps2": 21, "atari2600": 25, "arcade": 27, "saturn": 39, "dreamcast": 40, "psp": 41}


def _plain(title: str) -> str:
    """A title to compare across sources: no region tags, articles or punctuation."""
    title = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", "", title).casefold()
    title = re.sub(r"^the\s+|,\s*the\b", "", title)
    return re.sub(r"[^a-z0-9]+", "", title)


ROM_SUFFIXES = {".nes", ".sfc", ".smc", ".z64", ".n64", ".v64", ".gb", ".gbc", ".gba", ".md", ".gen", ".bin",
                ".sms", ".gg", ".a26", ".pce", ".nds"}


def _rom_file(path: Path) -> Path | None:
    """The ROM in a game's file or folder: the biggest ROM-like file, a zip
    of one counting (RomM's downloads stay zipped)."""
    if path.is_file():
        return path
    if path.is_dir():
        files = [p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in ROM_SUFFIXES | {".zip"}]
        return max(files, key=lambda p: p.stat().st_size, default=None)
    return None


def _rom_bytes(path: Path) -> bytes | None:
    """A ROM's bytes; from a zip, its biggest ROM inside."""
    if not zipfile.is_zipfile(path):
        return path.read_bytes()
    try:
        with zipfile.ZipFile(path) as z:
            members = [i for i in z.infolist() if not i.is_dir() and Path(i.filename).suffix.lower() in ROM_SUFFIXES]
            if not members:
                return None
            return z.read(max(members, key=lambda i: i.file_size))
    except (zipfile.BadZipFile, OSError):
        return None


class Achievements:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self._busy: dict[str, asyncio.Task] = {}
        self._gog_clients: dict[str, tuple[str, str]] = {}
        self._watching: asyncio.Task | None = None

    # ---- where a game's achievements come from --------------------------------
    def source(self, game: dict) -> str:
        provider = game["provider"]
        if provider in ("steam", "epic", "gog"):
            return provider
        if provider == "xodus" and _steam_app(game).isdecimal():
            return "steam"
        if provider in ("romm", "emulation") and game["extra"].get("system") in RA_CONSOLES:
            return "retroachievements"
        return ""

    SOURCE_NAMES = {"steam": "Steam", "epic": "Epic Games", "gog": "GOG", "retroachievements": "RetroAchievements"}

    # ---- RPC -------------------------------------------------------------------
    async def rpc_for_game(self, game_id: str, refresh: bool = False) -> dict:
        """A game's achievements: {supported, source, sourceName, total,
        unlocked, points, items, fetched, error, signIn}. Kept ones at once
        (and fetched again behind, when old), unless ``refresh``."""
        game = self.ctx.db.game(game_id)
        if not game:
            raise RpcError(f"unknown game {game_id}", code=404)
        source = self.source(game)
        base = {"gameId": game_id, "supported": bool(source), "source": source,
                "sourceName": self.SOURCE_NAMES.get(source, ""), "items": [], "total": 0, "unlocked": 0,
                "points": 0, "fetched": 0.0, "error": "", "signIn": ""}
        if not source:
            return base
        if source == "retroachievements" and not self._ra_account():
            return {**base, "signIn": "Sign in to RetroAchievements in System › Accounts to see this game's."}
        kept = self.ctx.db.achievements(game_id)
        if kept and not refresh and (source != "steam" or kept.get("items")):
            if time.time() - kept["fetched"] > FRESH:
                self._refresh_behind(game_id)
            return {**base, **kept}
        try:
            return {**base, **await self._fetch(game_id)}
        except SourceError as err:
            return {**base, **(kept or {}), "error": str(err)}

    def rpc_summary(self) -> dict:
        """Across every game fetched: totals and the latest unlocks."""
        rows = self.ctx.db.all_achievements()
        recent = []
        total = unlocked = points = 0
        games = []
        for game_id, data in rows.items():
            if not data.get("total"):
                continue
            total += data["total"]
            unlocked += data["unlocked"]
            points += data.get("points", 0)
            games.append({"gameId": game_id, "total": data["total"], "unlocked": data["unlocked"]})
            recent += [{"gameId": game_id, **i} for i in data["items"] if i["unlocked"]]
        recent.sort(key=lambda i: -i["unlockedAt"])
        return {"total": total, "unlocked": unlocked, "points": points, "games": games, "recent": recent[:20]}

    # ---- fetching ----------------------------------------------------------------
    def _refresh_behind(self, game_id: str) -> None:
        if game_id in self._busy:
            return

        async def run() -> None:
            try:
                fresh = await self._fetch(game_id)
                self.ctx.rpc.notify("achievements.changed", {"gameId": game_id, **fresh})
            except SourceError as err:
                log.info("achievements for %s: %s", game_id, err)
            finally:
                self._busy.pop(game_id, None)
        self._busy[game_id] = asyncio.get_running_loop().create_task(run())

    async def _fetch(self, game_id: str) -> dict:
        game = self.ctx.db.game(game_id)
        source = self.source(game) if game else ""
        fetch = {"steam": self._steam, "epic": self._epic, "gog": self._gog,
                 "retroachievements": self._retro}.get(source)
        if not fetch:
            raise SourceError("This game has no achievements here.")
        try:
            items = await fetch(game)
            catalogue = source == "steam" and not items
            if catalogue:
                # Never replace the player's unlocks with public definitions.
                previous = self.ctx.db.achievements(game_id)
                if previous and previous.get("items") and game["provider"] == "steam":
                    raise SourceError("Steam could not refresh your progress. Showing the last saved achievements.")
                items = await asyncio.to_thread(_steam_catalogue, _steam_app(game))
        except SourceError:
            raise
        except (ProviderError, procutil.CommandError) as err:
            raise SourceError(str(err)) from err
        except (OSError, ValueError, KeyError, TypeError) as err:
            log.warning("achievements for %s from %s failed: %r", game_id, source, err)
            raise SourceError(f"{self.SOURCE_NAMES[source]} did not answer.") from err
        # Unlocked first (newest first), then the rest as the game lists them.
        items.sort(key=lambda i: (not i["unlocked"], -i["unlockedAt"]))
        data = {"items": items, "total": len(items), "unlocked": sum(i["unlocked"] for i in items),
                "points": sum(i["points"] for i in items if i["unlocked"]), "fetched": time.time()}
        if catalogue:
            data["sourceName"] = "Steam (achievement list only)"
            if not items:
                return data
        self.ctx.db.set_achievements(game_id, data)
        return data

    async def _steam(self, game: dict) -> list[dict]:
        if game.get("provider") == "xodus":
            return []
        steam = self.ctx.library.providers.get("steam")
        if not steam:
            return []
        app_id = _steam_app(game)
        try:
            if hasattr(steam, "achievements"):
                out = await steam.achievements(app_id)
            elif hasattr(steam, "_json"):
                out = await steam._json("achievements", app_id, timeout=60)
            else:
                return []
        except (ProviderError, procutil.CommandError, OSError, AttributeError) as err:
            log.info("Steam progress for %s unavailable: %s", game["key"], err)
            return []
        rows = out.get("achievements") if isinstance(out, dict) else out
        if not isinstance(rows, list):
            return []
        items = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            ach_id = r.get("achievement_key") or r.get("achievement_id") or r.get("id") or r.get("name")
            if not ach_id:
                continue
            hidden = bool(r.get("hidden")) if "hidden" in r else not r.get("visible", True)
            unlocked_at = _when(r.get("unlock_time") or r.get("date_unlocked") or r.get("unlockedAt"))
            icon = r.get("image_url_unlocked") or r.get("icon") or ""
            icon_locked = r.get("image_url_locked") or r.get("iconLocked") or ""
            rarity = r.get("rarity") if r.get("rarity") is not None else -1
            points = r.get("points") or 0
            items.append(_item(str(ach_id), str(r.get("name") or ach_id),
                               str(r.get("description") or ""), str(icon), str(icon_locked),
                               bool(r.get("unlocked")), unlocked_at, float(rarity), hidden, int(points)))
        return items

    async def _epic(self, game: dict) -> list[dict]:
        sandbox = game["extra"].get("namespace") or ""
        if not sandbox:
            raise SourceError("Epic did not say which game this is.")
        session = await self.ctx.library.providers["epic"].session()
        me, token = session.get("account_id"), session.get("access_token")
        if not me or not token:
            raise SourceError("Sign in to Epic Games to see this game's.")
        auth = {"Authorization": f"bearer {token}"}

        def ask() -> tuple[dict, dict]:
            defs = _http(EPIC_GRAPHQL, {"query": EPIC_DEFINITIONS,
                                        "variables": {"sandboxId": sandbox, "locale": "en-US"}}, auth)
            mine = _http(EPIC_GRAPHQL, {"query": EPIC_PLAYER,
                                        "variables": {"epicAccountId": me, "sandboxId": sandbox}}, auth)
            return defs, mine
        try:
            defs, mine = await asyncio.to_thread(ask)
        except urllib.error.HTTPError as err:
            raise SourceError(f"Epic would not say ({err.code}).") from err
        for answer in (defs, mine):
            if answer.get("errors"):
                log.warning("Epic achievements: %s", [e.get("message", "")[:200] for e in answer["errors"]])
        if mine.get("errors") and not (mine.get("data") or {}).get("PlayerAchievement"):
            raise SourceError("Epic would not say which you have unlocked.")
        record = ((defs.get("data") or {}).get("Achievement") or {}).get("productAchievementsRecordBySandbox") or {}
        unlocked: dict[str, dict] = {}
        for rec in (((mine.get("data") or {}).get("PlayerAchievement") or {})
                    .get("playerAchievementGameRecordsBySandbox") or {}).get("records") or []:
            for pa in rec.get("playerAchievements") or []:
                a = pa.get("playerAchievement") or {}
                unlocked[a.get("achievementName", "")] = a
        out = []
        for row in record.get("achievements") or []:
            a = row.get("achievement") or {}
            got = unlocked.get(a.get("name", ""), {})
            done = bool(got.get("unlocked"))
            out.append(_item(a.get("name", ""), a.get("unlockedDisplayName") or a.get("lockedDisplayName") or "",
                             a.get("unlockedDescription") if done or not a.get("hidden") else a.get("lockedDescription") or "",
                             a.get("unlockedIconLink") or "", a.get("lockedIconLink") or "", done,
                             _when(got.get("unlockDate")), (a.get("rarity") or {}).get("percent", -1),
                             bool(a.get("hidden")), a.get("XP") or 0))
        return out

    async def _gog_client(self, game: dict) -> tuple[str, str]:
        """The game's own GOG client id and secret, from its build manifest."""
        gid = str(game["extra"]["gogId"])
        if gid in self._gog_clients:
            return self._gog_clients[gid]

        def read() -> tuple[str, str]:
            for platform in (game["extra"].get("platform") or "windows", "windows", "osx"):
                builds = _http(GOG_BUILDS.format(gid, platform))
                for build in builds.get("items") or []:
                    meta = json.loads(zlib.decompress(_http(build["link"], raw=True)))
                    if meta.get("clientId") and meta.get("clientSecret"):
                        return meta["clientId"], meta["clientSecret"]
            return "", ""
        client = await asyncio.to_thread(read)
        if not client[0]:
            raise SourceError("This GOG game has no achievements.")
        self._gog_clients[gid] = client
        return client

    async def _gog(self, game: dict) -> list[dict]:
        client_id, secret = await self._gog_client(game)
        gog = self.ctx.library.providers["gog"]
        creds = json.loads(await procutil.run(gog._cli("auth", "--client-id", client_id, "--client-secret", secret),
                                              timeout=60))
        if not isinstance(creds, dict) or not creds.get("access_token"):
            raise SourceError("Sign in to GOG to see this game's.")
        user = creds.get("user_id") or gog.user_id()
        data = await asyncio.to_thread(_http, GOG_ACHIEVEMENTS.format(client_id, user),
                                       None, {"Authorization": f"Bearer {creds['access_token']}"})
        return [_item(r.get("achievement_key") or str(r.get("achievement_id")), r.get("name") or "",
                      r.get("description") or "", r.get("image_url_unlocked") or "", r.get("image_url_locked") or "",
                      bool(r.get("date_unlocked")), _when(r.get("date_unlocked")),
                      r.get("rarity") if r.get("rarity") is not None else -1, not r.get("visible", True))
                for r in data.get("items") or []]

    # ---- RetroAchievements -----------------------------------------------------------
    def _ra_file(self) -> Path:
        return self.ctx.paths.config / "retroachievements.json"

    def _ra_account(self) -> dict:
        try:
            data = json.loads(self._ra_file().read_text())
        except (OSError, ValueError):
            return {}
        return data if data.get("username") and data.get("apiKey") else {}

    def rpc_retro_status(self) -> dict:
        try:
            data = json.loads(self._ra_file().read_text())
        except (OSError, ValueError):
            data = {}
        return {"username": data.get("username", ""), "apiKey": bool(data.get("apiKey")),
                "emulators": bool(data.get("token")), "signedIn": bool(data.get("username") and data.get("apiKey"))}

    async def rpc_retro_sign_in(self, username: str, password: str = "", api_key: str = "") -> dict:
        """The player's RetroAchievements account. The password is only
        swapped for RetroAchievements' token (what the emulators sign in
        with) and never kept; the web API key reads their progress. Either may
        come later: what is already saved stays."""
        username = username.strip()
        if not username:
            raise RpcError("Enter your RetroAchievements user name.")
        try:
            data = json.loads(self._ra_file().read_text())
        except (OSError, ValueError):
            data = {}
        if data.get("username", "").casefold() != username.casefold():
            data = {}
        data["username"] = username

        def login() -> dict:
            body = urllib.parse.urlencode({"r": "login2", "u": username, "p": password}).encode()
            request = urllib.request.Request(RA_CONNECT, data=body, headers={"User-Agent": AGENT})
            try:
                with urllib.request.urlopen(request, timeout=20) as r:
                    return json.load(r)
            except urllib.error.HTTPError as err:      # a wrong password is a 401 with a JSON reason
                try:
                    return json.load(err)
                except ValueError:
                    return {"Success": False, "Error": f"RetroAchievements said no ({err.code})."}

        if password:
            answer = await asyncio.to_thread(login)
            if not answer.get("Success") or not answer.get("Token"):
                raise RpcError(answer.get("Error") or "RetroAchievements did not accept that password.")
            data["username"] = answer.get("User") or username
            data["token"] = answer["Token"]
        if api_key.strip():
            query = urllib.parse.urlencode({"u": data["username"], "y": api_key.strip()})
            try:
                profile = await asyncio.to_thread(_http, RA_API + "API_GetUserProfile.php?" + query)
            except (urllib.error.URLError, ValueError) as err:
                raise RpcError("RetroAchievements did not accept that web API key.") from err
            if not isinstance(profile, dict) or not profile.get("User"):
                raise RpcError("RetroAchievements did not accept that web API key.")
            data["apiKey"] = api_key.strip()
        if not data.get("token") and not data.get("apiKey"):
            raise RpcError("Enter your password, your web API key, or both.")
        write_private(self._ra_file(), json.dumps(data).encode())
        self.ctx.rpc.notify("achievements.retroChanged", self.rpc_retro_status())
        return self.rpc_retro_status()

    def rpc_retro_sign_out(self) -> dict:
        try:
            self._ra_file().unlink()
        except FileNotFoundError:
            pass
        self.ctx.rpc.notify("achievements.retroChanged", self.rpc_retro_status())
        return self.rpc_retro_status()

    async def _ra_game_id(self, game: dict) -> int:
        extra = game["extra"]
        if extra.get("raId"):
            return int(extra["raId"])
        ra_id = 0
        path = None
        if game["provider"] == "emulation":
            path = self.ctx.paths.roms / extra["system"] / extra["rom"]
        elif game["install_path"]:
            path = Path(game["install_path"])
        if path and extra["system"] in CARTRIDGE | {"nes", "snes", "n64"}:
            rom = await asyncio.to_thread(_rom_file, path)
            digest = await asyncio.to_thread(ra_hash, extra["system"], rom) if rom else ""
            if digest:
                answer = await asyncio.to_thread(
                    _http, RA_CONNECT + "?" + urllib.parse.urlencode({"r": "gameid", "m": digest}))
                ra_id = int(answer.get("GameID") or 0)
        if not ra_id:
            # Discs (and anything not found by its hash): the emulator knows
            # it once played, and the game is then in the player's recent ones.
            account = self._ra_account()
            query = urllib.parse.urlencode({"u": account["username"], "y": account["apiKey"], "c": 50})
            recent = await asyncio.to_thread(_http, RA_API + "API_GetUserRecentlyPlayedGames.php?" + query)
            want, console = _plain(game["title"]), RA_CONSOLES[extra["system"]]
            ra_id = next((int(r["GameID"]) for r in recent or []
                          if int(r.get("ConsoleID") or 0) == console and _plain(r.get("Title") or "") == want), 0)
        if not ra_id:
            raise SourceError("Play it once to see its RetroAchievements here.")
        self.ctx.db.update_game(game["id"], extra={**extra, "raId": ra_id})
        return ra_id

    async def _retro(self, game: dict) -> list[dict]:
        account = self._ra_account()
        if not account:
            raise SourceError("Sign in to RetroAchievements to see this game's.")
        ra_id = await self._ra_game_id(game)
        query = urllib.parse.urlencode({"g": ra_id, "u": account["username"], "y": account["apiKey"]})
        data = await asyncio.to_thread(_http, RA_API + "API_GetGameInfoAndUserProgress.php?" + query)
        if not isinstance(data, dict):
            return []
        players = max(int(data.get("NumDistinctPlayers") or 0), 1)
        achs = data.get("Achievements")
        out = []
        for a in (achs.values() if isinstance(achs, dict) else ()):
            earned = a.get("DateEarnedHardcore") or a.get("DateEarned")
            badge = str(a.get("BadgeName") or "")
            out.append(_item(str(a.get("ID")), a.get("Title") or "", a.get("Description") or "",
                             RA_BADGE.format(badge) if badge else "", RA_BADGE.format(badge + "_lock") if badge else "",
                             bool(earned), _when(earned), 100.0 * int(a.get("NumAwarded") or 0) / players,
                             False, a.get("Points") or 0))
        return out

    # ---- while a game runs -------------------------------------------------------------
    def start(self) -> None:
        self._watching = asyncio.get_running_loop().create_task(self._watch())

    async def _watch(self) -> None:
        """Look at the running game's achievements every so often; what is
        new since the last look is shown over the game. A RetroArch game's
        own log says the moment it awards one (see _follow): that is shown
        at once, and the looks are the fallback (and all Steam, Epic and GOG
        have)."""
        last_game, seen = "", set()
        follower: asyncio.Task | None = None
        next_look = 0.0
        try:
            while True:
                await asyncio.sleep(WATCH_TICK)
                state = self.ctx.launcher.state() or {}
                game_id = state.get("gameId") or ""
                if game_id != last_game and follower:
                    follower.cancel()
                    follower = None
                if not game_id or game_id.startswith("system:"):
                    if last_game:   # once more after it ends: what came in at the end
                        await self._look(last_game, seen)
                    last_game, seen = "", set()
                    continue
                game = self.ctx.db.game(game_id)
                if not game or game["provider"] == "xodus" or not self.source(game) or (self.source(game) == "retroachievements"
                                                        and not self._ra_account()):
                    continue
                if game_id != last_game:
                    kept = self.ctx.db.achievements(game_id)
                    if not kept:     # never looked: what is already unlocked is not news
                        try:
                            kept = await self._fetch(game_id)
                        except SourceError:
                            continue
                    last_game, seen = game_id, {i["id"] for i in kept["items"] if i["unlocked"]}
                    next_look = time.monotonic() + WATCH_EVERY
                    if self.source(game) == "retroachievements" and state.get("unit"):
                        follower = asyncio.create_task(self._follow(game_id, state["unit"], seen))
                    continue
                if time.monotonic() >= next_look:
                    next_look = time.monotonic() + WATCH_EVERY
                    await self._look(game_id, seen)
        finally:
            if follower:
                follower.cancel()

    async def _follow(self, game_id: str, unit: str, seen: set[str]) -> None:
        """Read the running RetroArch game's log as it is written; an award
        line ("[RCHEEVOS] Awarding achievement 12345: Title") is shown over
        the game straight away, then the source is asked for the rest (the
        count, and the time the server gives it)."""
        try:
            proc = await asyncio.create_subprocess_exec(
                "journalctl", "--user", "--follow", "--lines=0", "--output=cat", "--unit", unit + ".scope",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError as err:
            log.info("cannot follow %s's log for achievements: %s", game_id, err)
            return
        try:
            assert proc.stdout is not None
            while line := await proc.stdout.readline():
                if not (m := RA_AWARD.search(line.decode(errors="replace"))):
                    continue
                ach_id, name = m.group(1), m.group(2).strip()
                if ach_id in seen:
                    continue
                seen.add(ach_id)
                kept = self.ctx.db.achievements(game_id) or {"items": []}
                item = next((i for i in kept["items"] if i["id"] == ach_id), None) \
                    or _item(ach_id, name, "", "", "", True, 0, -1, False, 0)
                item = {**item, "unlocked": True, "unlockedAt": time.time()}
                game = self.ctx.db.game(game_id) or {"title": ""}
                log.info("achievement unlocked in %s: %r (shown 0 s after it was earned, from the game's log)",
                         game_id, item["name"])
                self.ctx.rpc.notify("achievements.unlocked", {"gameId": game_id, "title": game["title"], **item})
                # The server has it a moment later: the count and the rest.
                asyncio.get_running_loop().call_later(
                    5, lambda: asyncio.ensure_future(self._look(game_id, seen)))
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()

    async def _look(self, game_id: str, seen: set[str]) -> None:
        try:
            data = await self._fetch(game_id)
        except SourceError as err:
            log.info("achievements for %s: %s", game_id, err)
            return
        game = self.ctx.db.game(game_id) or {"title": ""}
        for item in data["items"]:
            if item["unlocked"] and item["id"] not in seen:
                seen.add(item["id"])
                lag = time.time() - item["unlockedAt"] if item["unlockedAt"] else 0
                log.info("achievement unlocked in %s: %r (shown %.0f s after it was earned)",
                         game_id, item["name"], lag)
                self.ctx.rpc.notify("achievements.unlocked", {"gameId": game_id, "title": game["title"], **item})
        self.ctx.rpc.notify("achievements.changed", {"gameId": game_id, **data})
