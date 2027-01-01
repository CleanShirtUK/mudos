"""Compatibility badges: ProtonDB, Steam Deck Verified, UMU-Database & Emulator DBs.

Caches lookups locally in SQLite (``compat.db``) with a 7-day TTL and offline
fallback so rendering game grids never blocks on the network. Background worker
enriches newly discovered games and notifies the UI as badges arrive.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .db import damaged, set_aside

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.compat")

PROTONDB_URL = "https://www.protondb.com/api/v1/reports/summaries/{app_id}.json"
DECK_URL = "https://store.steampowered.com/saleaction/ajaxgetdeckappcompatibilityreport?nAppID={app_id}"
UMU_URL = "https://umu.openwinecomponents.org/umu_api.php?store={store}&codename={codename}"
RPCS3_COMPAT_URL = "https://rpcs3.net/compatibility?api=v1&c={query}"

CACHE_TTL = 7 * 86400.0
MISS_TTL = 86400.0

TIER_META: dict[str, tuple[str, str, int]] = {
    "native": ("Native", "good", 100),
    "platinum": ("Platinum", "good", 95),
    "gold": ("Gold", "good", 80),
    "verified_core": ("Verified Core", "good", 90),
    "playable": ("Playable", "good", 75),
    "silver": ("Silver", "accent", 60),
    "ingame": ("In-Game", "warn", 50),
    "bronze": ("Bronze", "warn", 40),
    "intro": ("Intro", "warn", 25),
    "loadable": ("Loadable", "bad", 15),
    "borked": ("Borked", "bad", 5),
    "nothing": ("Unsupported", "bad", 0),
    "unsupported": ("Unsupported", "bad", 0),
}

DECK_MAP = {
    3: ("verified", "Deck Verified"),
    2: ("playable", "Deck Playable"),
    1: ("unsupported", "Deck Unsupported"),
    0: ("unknown", ""),
}

# Cycle-accurate / mature RetroArch cores with near-100% compatibility
VERIFIED_RETRO_SYSTEMS = {
    "nes", "snes", "gb", "gbc", "gba", "megadrive", "genesis", "sms", "gg",
    "pce", "ps1", "psx", "n64", "nds", "dreamcast", "arcade", "neogeo",
    "atari2600", "lynx", "ngp", "wonderswan", "saturn", "psp", "gc", "wii", "ps2",
}

STORE_UMU_MAP = {
    "battlenet": "battlenet",
    "ea": "ea",
    "ubisoft": "ubisoft",
    "epic": "egs",
    "gog": "gog",
    "xodus": "xbox",
}


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").casefold()).strip()


def _http_json(url: str, timeout: float = 8.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "mudos"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


class CompatibilityService:
    """SQLite-cached compatibility badge resolver for PC and emulated games."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self._db_path = ctx.paths.data / "compat.db"
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._open(self._db_path)
        except (OSError, sqlite3.Error) as err:     # only a cache: a full or read-only disk
            log.warning("the compatibility cache can't be written: %s", err)
            self._open(Path(":memory:"))
        self._mem: dict[str, dict[str, Any]] = {}
        self._load_cache()
        self._task: asyncio.Task | None = None

    def _open(self, path: Path) -> None:
        self._conn = sqlite3.connect(path, isolation_level=None)
        if damaged(self._conn):      # only a cache: looked up again
            self._conn.close()
            set_aside(path)
            self._conn = sqlite3.connect(path, isolation_level=None)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS compat ("
            "  game_id TEXT PRIMARY KEY,"
            "  fetched REAL NOT NULL,"
            "  data TEXT NOT NULL"
            ")"
        )

    def _load_cache(self) -> None:
        for gid, data in self._conn.execute("SELECT game_id, data FROM compat"):
            try:
                self._mem[gid] = json.loads(data)
            except ValueError:
                pass

    def close(self) -> None:
        if self._task:
            self._task.cancel()
        try:
            self._conn.close()
        except Exception:
            log.debug("Could not close compatibility database", exc_info=True)

    def cached_for(self, game: dict) -> dict[str, Any]:
        """Instant non-blocking badge lookup for public_game()."""
        gid = game["id"]
        if game.get("extra", {}).get("partnerLauncher"):
            return {}   # compatibility is determined on the publisher game
        if gid in self._mem:
            return plain(self._mem[gid])
        return plain(self._instant_badge(game))

    def _instant_badge(self, game: dict) -> dict[str, Any]:
        """Deterministic offline baseline badge when no online lookup is cached yet."""
        extra = game.get("extra") or {}
        if extra.get("unsupported"):
            return _badge("unsupported", "anticheat", detail=str(extra["unsupported"]))
        provider = game.get("provider", "")
        platform = (game.get("platform") or "").lower()
        if provider in ("flatpak", "ports"):
            return _badge("native", "native")
        if provider == "kyty_ps5":
            return _badge("playable", "kyty", label="BC-250 Native")
        if provider == "steam" and platform == "linux":
            return _badge("native", "steam")
        if provider == "gog" and platform == "linux":
            return _badge("native", "gog")
        if provider in ("emulation", "romm"):
            sys_id = (extra.get("system") or platform or "").lower()
            if sys_id in VERIFIED_RETRO_SYSTEMS:
                return _badge("verified_core", "emulator", detail=f"{sys_id.upper()} core")
            if sys_id == "ps3":
                return {}  # fetched from RPCS3 DB asynchronously
            return _badge("playable", "emulator", label="Emulator")
        return {}

    def _save(self, game_id: str, data: dict[str, Any]) -> None:
        now = time.time()
        self._mem[game_id] = data
        self._conn.execute(
            "INSERT INTO compat (game_id, fetched, data) VALUES (?, ?, ?) "
            "ON CONFLICT(game_id) DO UPDATE SET fetched = excluded.fetched, data = excluded.data",
            (game_id, now, json.dumps(data)),
        )

    def _is_fresh(self, game_id: str) -> bool:
        row = self._conn.execute("SELECT fetched, data FROM compat WHERE game_id = ?", (game_id,)).fetchone()
        if not row:
            return False
        fetched, raw = row
        ttl = CACHE_TTL if raw and raw != "{}" else MISS_TTL
        return (time.time() - float(fetched)) < ttl

    # ---- lookup pipeline ---------------------------------------------------
    async def lookup(self, game: dict, force: bool = False) -> dict[str, Any]:
        gid = game["id"]
        if game.get("extra", {}).get("partnerLauncher"):
            return {}
        if not force and self._is_fresh(gid) and gid in self._mem:
            return self._mem[gid]

        extra = game.get("extra") or {}
        if extra.get("unsupported"):
            badge = _badge("unsupported", "anticheat", detail=str(extra["unsupported"]))
            self._save(gid, badge)
            return badge

        provider = game.get("provider", "")
        platform = (game.get("platform") or "").lower()
        if provider in ("flatpak", "ports") or (provider in ("steam", "gog") and platform == "linux"):
            badge = _badge("native", provider)
            self._save(gid, badge)
            return badge
        if provider == "kyty_ps5":
            badge = _badge("playable", "kyty", label="BC-250 Native")
            self._save(gid, badge)
            return badge
        if provider in ("emulation", "romm"):
            sys_id = (extra.get("system") or platform or "").lower()
            if sys_id == "ps3":
                badge = await asyncio.to_thread(self._lookup_rpcs3, game.get("title", ""))
                if badge:
                    self._save(gid, badge)
                    return badge
            badge = self._instant_badge(game)
            self._save(gid, badge)
            return badge

        # PC / Proton storefronts (Steam, Epic, GOG, Xodus)
        steam_app_id = await self._resolve_steam_appid(game)
        if not steam_app_id:
            if provider == "xodus":
                badge = _badge("playable", "xodus", label="GDK / Proton-XO")
                self._save(gid, badge)
                return badge
            self._save(gid, {})
            return {}

        badge = await asyncio.to_thread(self._lookup_protondb_and_deck, steam_app_id)
        if badge:
            badge["steamAppId"] = steam_app_id
            self._save(gid, badge)
        else:
            self._save(gid, {})
        return badge

    async def _resolve_steam_appid(self, game: dict) -> str:
        provider = game.get("provider", "")
        extra = game.get("extra") or {}
        if provider == "steam":
            return str(extra.get("appId") or game.get("key") or "")
        store = STORE_UMU_MAP.get(provider)
        if not store:
            return ""
        codename = str(extra.get("appName") or extra.get("gogId") or game.get("key") or "")
        if not codename:
            return ""
        url = UMU_URL.format(store=urllib.parse.quote(store), codename=urllib.parse.quote(codename))
        try:
            rows = await asyncio.to_thread(_http_json, url, 6.0)
        except Exception:  # noqa: BLE001
            return ""
        if isinstance(rows, list):
            for row in rows:
                umu_id = str((row or {}).get("umu_id") or "")
                if umu_id.startswith("umu-") and umu_id[4:].isdigit():
                    return umu_id[4:]
        return ""

    def _lookup_protondb_and_deck(self, app_id: str) -> dict[str, Any]:
        tier = ""
        score = 0.0
        total = 0
        try:
            pdb = _http_json(PROTONDB_URL.format(app_id=urllib.parse.quote(app_id)), 6.0)
            if isinstance(pdb, dict):
                tier = str(pdb.get("tier") or pdb.get("bestReportedTier") or "").lower()
                score = float(pdb.get("score") or 0.0)
                total = int(pdb.get("total") or 0)
        except Exception as err:  # noqa: BLE001
            log.debug("protondb %s: %s", app_id, err)

        deck_status = "unknown"
        deck_label = ""
        try:
            dk = _http_json(DECK_URL.format(app_id=urllib.parse.quote(app_id)), 6.0)
            cat = int(((dk or {}).get("results") or {}).get("resolved_category") or 0)
            deck_status, deck_label = DECK_MAP.get(cat, ("unknown", ""))
        except Exception as err:  # noqa: BLE001
            log.debug("deck compat %s: %s", app_id, err)

        source = "protondb"
        if tier not in TIER_META:
            source = "deck"     # no ProtonDB rating: the tier stands in for Valve's
            if deck_status == "verified":
                tier = "platinum"
            elif deck_status == "playable":
                tier = "gold"
            elif deck_status == "unsupported":
                tier = "unsupported"
            else:
                return {}

        badge = _badge(tier, source, score=score, reports=total)
        if deck_status != "unknown":
            badge["deckStatus"] = deck_status
            badge["deckLabel"] = deck_label
        return badge

    def _lookup_rpcs3(self, title: str) -> dict[str, Any]:
        if not title:
            return {}
        try:
            data = _http_json(RPCS3_COMPAT_URL.format(query=urllib.parse.quote(title[:48])), 8.0)
        except Exception:  # noqa: BLE001
            return {}
        results = (data or {}).get("results") if isinstance(data, dict) else None
        if not isinstance(results, dict) or not results:
            return {}
        want = _norm_title(title)
        best = None
        for entry in results.values():
            if not isinstance(entry, dict):
                continue
            if _norm_title(entry.get("title", "")) == want:
                best = entry
                break
            if best is None:
                best = entry
        if not best:
            return {}
        status = str(best.get("status") or "").lower()
        tier_map = {
            "playable": "playable",
            "ingame": "ingame",
            "intro": "intro",
            "loadable": "loadable",
            "nothing": "nothing",
        }
        tier = tier_map.get(status, "")
        return _badge(tier, "rpcs3", detail=f"RPCS3: {best.get('status')}") if tier else {}

    # ---- background enrichment ---------------------------------------------
    def schedule(self) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        if getattr(getattr(self.ctx, "library", None), "held", False):
            return          # first setup: build() runs it after the stores
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._enrich_loop())

    async def wait(self) -> None:
        if self._task and not self._task.done():
            await asyncio.shield(self._task)

    async def _enrich_loop(self) -> None:
        try:
            await asyncio.sleep(3)
            games = self.ctx.db.games()
            # Prioritize installed PC games first, then available Steam/Epic/GOG/PS3
            todo = [g for g in games if not self._is_fresh(g["id"])]
            todo.sort(key=lambda g: (not g.get("installed"), g.get("provider") != "steam"))
            sem = asyncio.Semaphore(4)

            async def one(g: dict) -> None:
                async with sem:
                    before = self._mem.get(g["id"])
                    after = await self.lookup(g)
                    if after and after != before:
                        self.ctx.library.touch(g["id"], enrichment=True)

            # Enrich in bounded batches so we never hammer ProtonDB/Steam
            for i in range(0, min(len(todo), 160), 16):
                await asyncio.gather(*(one(g) for g in todo[i:i + 16]))
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            log.debug("compat enrich loop ended: %s", err)

    # ---- RPC surface -------------------------------------------------------
    async def rpc_for_game(self, game_id: str, force: bool = False) -> dict[str, Any]:
        game = self.ctx.library.game(game_id)
        badge = await self.lookup(game, force=force)
        if badge:
            self.ctx.library.touch(game_id)
        return plain(badge)

    def rpc_refresh(self) -> None:
        self.schedule()


# What a card says: four plain answers to "will it run?". The exact upstream
# rating (ProtonDB: Gold, Steam Deck: Verified...) stays on the game's page.
VERDICTS = {
    "great": ("Should run great", "good"),
    "well": ("Should run well", "good"),
    "problems": ("May have problems", "warn"),
    "wont": ("Won't run", "bad"),
}
SOURCE_NAMES = {"protondb": "ProtonDB", "emulator": "Emulator", "kyty": "PS5 emulator",
                "xodus": "Xbox", "steam": "Steam", "gog": "GOG", "flatpak": "Flathub",
                "ports": "Native version", "native": "Native"}


def verdict(badge: dict[str, Any]) -> str:
    tier, deck = badge.get("tier", ""), badge.get("deckStatus", "")
    if badge.get("source") == "deck" and tier == "unsupported":
        return "problems"      # Valve has not made it fit a Deck; it may still run
    if badge.get("source") == "anticheat" or tier in ("borked", "nothing", "unsupported", "loadable", "intro"):
        return "wont"
    if tier in ("native", "platinum", "verified_core") or deck == "verified":
        return "great"
    if tier in ("gold", "playable") or deck == "playable":
        return "well"
    if tier in ("silver", "bronze", "ingame") or deck == "unsupported":
        return "problems"
    return ""


def plain(badge: dict[str, Any]) -> dict[str, Any]:
    """The badge with its plain verdict (`plain`, `plainTone`) and the exact
    upstream ratings for the game's page (`upstream`, e.g. "ProtonDB: Gold,
    Steam Deck: Verified")."""
    if not badge:
        return badge
    v = verdict(badge)
    if not v:
        return badge
    source, label = badge.get("source", ""), badge.get("label", "")
    if source == "anticheat":
        parts = [str(badge.get("detail") or "Its anti-cheat does not run on Linux")]
    elif source == "rpcs3":
        parts = [str(badge.get("detail") or label)]
    elif source == "deck":
        parts = []
    elif source == "emulator":
        parts = [f"Emulator: {badge.get('detail') or label}"]
    else:
        parts = [f"{SOURCE_NAMES.get(source, source.title())}: {label}"] if label else []
    if badge.get("deckLabel"):
        parts.append(str(badge["deckLabel"]).replace("Deck ", "Steam Deck: ", 1))
    text, tone = VERDICTS[v]
    return {**badge, "plain": text, "plainTone": tone, "upstream": ", ".join(parts)}


def _badge(tier: str, source: str, label: str = "", detail: str = "",
           score: float = 0.0, reports: int = 0) -> dict[str, Any]:
    default_label, tone, rank = TIER_META.get(tier, (tier.title(), "accent", 50))
    return {
        "tier": tier,
        "label": label or default_label,
        "tone": tone,
        "rank": rank,
        "source": source,
        "detail": detail,
        "score": round(score, 2) if score else 0.0,
        "reports": reports,
    }
