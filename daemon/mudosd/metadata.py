"""Game information and artwork from IGDB and SteamGridDB.

Both need the player's own keys (IGDB: a Twitch client id + secret;
SteamGridDB: an API key), entered once from a phone on the companion page or
on the console, and kept in ``~/.config/mudos/metadata.json`` (mode 600).

What a store already says about a game wins for facts; for artwork
SteamGridDB comes first, then the store's, then IGDB's (see
``library.merged_info`` / ``merged_art``). The player's own pick beats all. A background pass looks up every
game not looked up yet, matching exactly where a store id allows (Steam app
id, GOG id, RomM's own IGDB / SteamGridDB ids) and by title on the game's
platform otherwise. Misses are remembered and retried after a while.
"""

from __future__ import annotations

import asyncio
import difflib
import functools
import concurrent.futures
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import steam_art
from .rpc import RpcError
from .seed_accounts import write_private

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.metadata")

TWITCH_TOKEN = "https://id.twitch.tv/oauth2/token"
IGDB = "https://api.igdb.com/v4/"
IGDB_IMAGE = "https://images.igdb.com/igdb/image/upload/{size}/{id}.jpg"
SGDB = "https://www.steamgriddb.com/api/v2"
USER_AGENT = "mudos"
RETRY_MISS = 14 * 86400          # a game nothing matched is looked up again after this
SGDB_GAP = 0.1                   # SteamGridDB: 10 calls a second, slower if it asks (see Http)
MAX_GAP = 1.0
SGDB_THREADS = 4
BATCH_PUSH = 20                  # games per library.changed notification while running

# IGDB platform ids for the console's systems (and PC for store games).
IGDB_PLATFORMS: dict[str, tuple[int, ...]] = {
    "windows": (6,), "linux": (6, 3),
    "3ds": (37, 137), "arcade": (52,), "atari2600": (59,), "dreamcast": (23,), "gamecube": (21,),
    "gamegear": (35,), "gba": (24,), "gbc": (22,), "gb": (33,), "genesis": (29,),
    "mastersystem": (64,), "n64": (4,), "nds": (20,), "nes": (18, 99), "pcecd": (150,),
    "pcengine": (86, 150), "ps2": (8,), "ps3": (9,), "ps4": (48,), "ps5": (167,), "psp": (38,),
    "psvita": (46,), "psx": (7,), "saturn": (32,), "sega32x": (30,), "segacd": (78,),
    "snes": (19, 58), "supergrafx": (128,), "switch": (130,), "switch2": (508,), "wii": (5,),
    "wiiu": (41,), "xbox": (11,), "xbox360": (12,),
}
# IGDB external_game_source ids for store ids that map one to one.
EXTERNAL_SOURCES = {"steam": (1, "appId"), "gog": (5, "gogId")}
ART_KINDS = ("cover", "hero", "logo", "icon")
SGDB_PATHS = {"cover": "grids", "hero": "heroes", "logo": "logos", "icon": "icons"}
SGDB_QUERY = {"cover": "dimensions=600x900,342x482,660x930&types=static",
              "hero": "types=static", "logo": "types=static", "icon": "types=static&mimes=image/png"}


class LookupError_(Exception):
    """A key was refused or a service is unreachable (stops the pass)."""


def _lookup(game: dict) -> str:
    """The title to search artwork under: a recipe may name the original game."""
    return game["extra"].get("lookup") or game["title"]


# The title normalisers are pure and called for every candidate of every
# match (the Store's ports shelf matches each port against every RomM ROM):
# remembered, a title is worked out once.
_DUMP_TAG = re.compile(
    r"(?:[\s._-]+(?:decrypted|encrypted|trimmed|untrimmed|nkit|rev\s*[a-z0-9]+|v\d+\.\d+(?:\.\d+)*|"
    r"pc|win32|win64|repack|portable))+$",
    re.IGNORECASE,
)


@functools.lru_cache(maxsize=16384)
def clean_title(title: str) -> str:
    """'Legend of Zelda, The (USA) [!]' -> 'The Legend of Zelda'."""
    t = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", "", title)
    t = re.sub(r"\s*[™®©]", "", t).strip(" -_.")
    t = _DUMP_TAG.sub("", t).strip(" -_.")
    # A demo is listed under its game.
    t = re.sub(r"[\s:-]+(demo|free demo|playable teaser)$", "", t, flags=re.I).strip(" -_.")
    if m := re.match(r"^(.*), (The|A|An)$", t, re.I):
        t = f"{m.group(2)} {m.group(1)}"
    return t.strip()


@functools.lru_cache(maxsize=16384)
def norm(title: str) -> str:
    t = unicodedata.normalize("NFKD", clean_title(title)).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(the|a|an)\b", " ", t)
    t = t.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", t)


_EDITION = re.compile(r"\b(enhanced|definitive|remastered|complete|deluxe|ultimate|anniversary|"
                      r"director'?s cut|game of the year|goty)\b(\s+edition)?|\bedition\b", re.I)


@functools.lru_cache(maxsize=16384)
def norm_loose(title: str) -> str:
    """norm() without edition words: 'Among the Sleep - Enhanced Edition' ~ 'Among the Sleep'."""
    return norm(_EDITION.sub(" ", clean_title(title)))


def best_match(title: str, candidates: list[dict], key: str = "name") -> dict | None:
    """The candidate that is this game: same normalised name, the same once
    edition words are dropped, or very close."""
    want = norm(title)
    if not want:
        return None
    for c in candidates:
        if norm(c.get(key, "")) == want:
            return c
    loose = norm_loose(title)
    for c in candidates:
        if loose and norm_loose(c.get(key, "")) == loose:
            return c
    want_nums = re.findall(r"\d+", clean_title(title))
    scored = []
    for c in candidates:
        cand_name = c.get(key, "")
        cand_nums = re.findall(r"\d+", clean_title(cand_name))
        if want_nums and cand_nums and want_nums != cand_nums:
            continue
        # The quick ratios are upper bounds of ratio(): a candidate they
        # already put under the bar is passed over without the full count.
        sm = difflib.SequenceMatcher(None, want, norm(cand_name))
        if sm.real_quick_ratio() < 0.88 or sm.quick_ratio() < 0.88:
            continue
        scored.append((sm.ratio(), c))
    scored.sort(key=lambda s: s[0], reverse=True)
    return scored[0][1] if scored and scored[0][0] >= 0.88 else None


def _collided_sgdb_ids(games: list[dict]) -> set[int]:
    """SteamGridDB IDs shared by distinct normalised titles (legacy collisions)."""
    by_sid: dict[int, set[str]] = {}
    for game in games:
        meta = game.get("meta") or {}
        try:
            sid = int(meta.get("sgdbId") or 0)
        except (TypeError, ValueError):
            continue
        if sid <= 0:
            continue
        want = norm(_lookup(game))
        if want:
            by_sid.setdefault(sid, set()).add(want)
    return {sid for sid, titles in by_sid.items() if len(titles) > 1}


def _stale_lookup(game: dict, collided_sgdb: set[int]) -> bool:
    """True when cached metadata came from a different title or collided ID."""
    meta = game.get("meta") or {}
    raw_want = _lookup(game)
    want = norm(raw_want)
    recorded = str(meta.get("lookupTitle") or "")
    if recorded:
        # Unmatched entries whose display title was cleaned (e.g. stripping "Decrypted")
        # must re-query even when norm() now folds both strings to the same value.
        if not meta.get("igdbId") and recorded.strip().casefold() != raw_want.strip().casefold():
            return True
        return bool(want) and norm(recorded) != want
    try:
        sid = int(meta.get("sgdbId") or 0)
    except (TypeError, ValueError):
        return False
    return bool(sid and sid in collided_sgdb)


SOURCES = ("igdb", "sgdb")


class Keys:
    FIELDS = ("igdbClientId", "igdbClientSecret", "sgdbKey")

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return {k: str(data.get(k) or "") for k in self.FIELDS}

    def save(self, values: dict[str, str]) -> None:
        write_private(self.path, json.dumps({k: values.get(k, "") for k in self.FIELDS}).encode())


class Http:
    """Blocking JSON over HTTP with a minimum gap between calls (run in a thread)."""

    def __init__(self, gap: float) -> None:
        self.gap = gap
        self._last = 0.0
        self._lock = threading.Lock()   # several threads share one rate; replies overlap

    def call(self, url: str, *, headers: dict, data: bytes | None = None, method: str | None = None) -> Any:
        for attempt in range(4):
            with self._lock:     # each call takes the next free start time
                start = max(time.monotonic(), self._last + self.gap)
                self._last = start
            if (wait := start - time.monotonic()) > 0:
                time.sleep(wait)
            req = urllib.request.Request(url, data=data, method=method,
                                         headers={"User-Agent": USER_AGENT, "Accept": "application/json", **headers})
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.load(resp)
            except urllib.error.HTTPError as err:
                if err.code == 429 and attempt < 3:
                    # Too fast for the service: slow down for good, not just this once.
                    self.gap = min(max(self.gap * 2, 0.1), MAX_GAP)
                    log.info("%s asked to slow down: %.2f s between calls now",
                             urllib.parse.urlparse(url).hostname, self.gap)
                    time.sleep(2 ** attempt)
                    continue
                if err.code == 404:
                    return None
                raise
        return None


class Igdb:
    def __init__(self, client_id: str, secret: str) -> None:
        self.client_id, self.secret = client_id, secret
        self._token = ""
        self._expires = 0.0
        self.http = Http(0.26)                  # IGDB allows 4 requests a second
        self._source_field = "external_game_source"

    def _auth(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        query = urllib.parse.urlencode({"client_id": self.client_id, "client_secret": self.secret,
                                        "grant_type": "client_credentials"})
        try:
            data = self.http.call(f"{TWITCH_TOKEN}?{query}", headers={}, data=b"", method="POST")
        except urllib.error.HTTPError as err:
            raise LookupError_("IGDB refused the client id or secret") from err
        if not data or "access_token" not in data:
            raise LookupError_("IGDB refused the client id or secret")
        self._token, self._expires = data["access_token"], time.time() + float(data.get("expires_in", 3600))
        return self._token

    def query(self, endpoint: str, body: str) -> list[dict]:
        headers = {"Client-ID": self.client_id, "Authorization": f"Bearer {self._auth()}"}
        try:
            return self.http.call(IGDB + endpoint, headers=headers, data=body.encode(), method="POST") or []
        except urllib.error.HTTPError as err:
            if err.code in (401, 403):
                self._token = ""
                raise LookupError_("IGDB refused the client id or secret") from err
            raise

    def check(self) -> None:
        self.query("platforms", "fields id; limit 1;")

    def by_external(self, source: int, uids: list[str]) -> dict[str, int]:
        """Store id -> IGDB game id, for up to a few hundred ids at a time."""
        found: dict[str, int] = {}
        for i in range(0, len(uids), 200):
            chunk = ",".join(json.dumps(u) for u in uids[i:i + 200])
            body = f"fields game,uid; where {self._source_field} = {source} & uid = ({chunk}); limit 500;"
            try:
                rows = self.query("external_games", body)
            except urllib.error.HTTPError as err:
                if err.code != 400 or self._source_field == "category":
                    raise
                self._source_field = "category"   # older field name
                return self.by_external(source, uids)
            for row in rows:
                if row.get("game") and row.get("uid"):
                    found.setdefault(str(row["uid"]), int(row["game"]))
        return found

    def search(self, title: str, platforms: tuple[int, ...]) -> int:
        name = clean_title(title).replace('"', "")
        if not name:
            return 0
        where = f" where platforms = ({','.join(map(str, platforms))});" if platforms else ""
        rows = self.query("games", f'search "{name}"; fields id,name,alternative_names.name;{where} limit 10;')
        return self._pick(title, rows)

    @staticmethod
    def _pick(title: str, rows: list[dict]) -> int:
        match = best_match(title, rows)
        if not match:   # a regional or subtitle variant
            for row in rows:
                if best_match(title, row.get("alternative_names") or []):
                    match = row
                    break
        return int(match["id"]) if match else 0

    def search_many(self, wanted: list[tuple[str, tuple[int, ...]]]) -> list[int]:
        """search() for several titles, ten to a request (IGDB's multiquery):
        a big library's searches take a tenth of the calls.

        IGDB's /v4/multiquery silently returns [] when a sub-query uses
        ``search``, so batch exact case-insensitive ``name ~`` matches there
        and fall back to ``search()`` on /v4/games for any misses.
        """
        out = [0] * len(wanted)
        for i in range(0, len(wanted), 10):
            chunk = wanted[i:i + 10]
            if len(chunk) == 1:
                out[i] = self.search(chunk[0][0], chunk[0][1])
                continue
            parts = []
            for n, (title, platforms) in enumerate(chunk):
                name = clean_title(title).replace("\\", "").replace('"', "")
                if not name or "*" in name:
                    continue
                cond = f'name ~ "{name}"'
                if platforms:
                    cond += f" & platforms = ({','.join(map(str, platforms))})"
                parts.append(f'query games "{n}" {{ fields id,name,alternative_names.name; where {cond}; limit 10; }};')
            if parts:
                for answer in self.query("multiquery", "\n".join(parts)):
                    n = int(answer.get("name", -1))
                    if 0 <= n < len(chunk):
                        out[i + n] = self._pick(chunk[n][0], answer.get("result") or [])
            for n, (title, platforms) in enumerate(chunk):
                if out[i + n] == 0 and clean_title(title):
                    out[i + n] = self.search(title, platforms)
        return out

    def details(self, ids: list[int]) -> dict[int, dict]:
        out: dict[int, dict] = {}
        fields = ("name,summary,first_release_date,genres.name,total_rating,cover.image_id,"
                  "artworks.image_id,screenshots.image_id,involved_companies.developer,"
                  "involved_companies.publisher,involved_companies.company.name,"
                  "franchise.name,franchises.name,collections.name,game_modes.name")
        for i in range(0, len(ids), 400):
            chunk = ",".join(map(str, ids[i:i + 400]))
            for row in self.query("games", f"fields {fields}; where id = ({chunk}); limit 500;"):
                out[int(row["id"])] = row
        return out


# IGDB's game modes, as the console names them.
MODES = {"Single player": "Single player", "Multiplayer": "Multiplayer", "Co-operative": "Co-op",
         "Split screen": "Split screen", "Massively Multiplayer Online (MMO)": "Online (MMO)",
         "Battle Royale": "Battle royale"}

def igdb_data(row: dict) -> dict:
    companies = row.get("involved_companies") or []
    pick = lambda role: next((c["company"]["name"] for c in companies  # noqa: E731
                              if c.get(role) and isinstance(c.get("company"), dict)), "")
    released = row.get("first_release_date")
    art = {}
    if (cover := row.get("cover")) and cover.get("image_id"):
        art["cover"] = IGDB_IMAGE.format(size="t_cover_big_2x", id=cover["image_id"])
    wide = (row.get("artworks") or []) + (row.get("screenshots") or [])
    if wide and wide[0].get("image_id"):
        art["hero"] = IGDB_IMAGE.format(size="t_1080p", id=wide[0]["image_id"])
    names = lambda key: [x["name"] for x in row.get(key) or [] if isinstance(x, dict) and x.get("name")]  # noqa: E731
    # Series: IGDB's main franchise, else its first franchise or collection.
    main = row.get("franchise")
    series = (main.get("name") if isinstance(main, dict) else "") or next(iter(names("franchises") + names("collections")), "")
    return {"igdbId": row["id"], "summary": row.get("summary", ""),
            "genres": [g["name"] for g in row.get("genres") or [] if isinstance(g, dict)][:6],
            "series": series, "modes": [MODES.get(m, m) for m in names("game_modes")],
            "year": time.gmtime(released).tm_year if released else 0,
            "developer": pick("developer"), "publisher": pick("publisher"),
            "rating": round(row.get("total_rating") or 0), "art": art}


class SteamGridDb:
    def __init__(self, key: str) -> None:
        self.key = key
        self.http = Http(SGDB_GAP)

    def get(self, path: str) -> Any:
        try:
            data = self.http.call(SGDB + path, headers={"Authorization": f"Bearer {self.key}"})
        except urllib.error.HTTPError as err:
            if err.code in (401, 403):
                raise LookupError_("SteamGridDB refused the API key") from err
            raise
        return (data or {}).get("data") if isinstance(data, dict) else None

    def check(self) -> None:
        self.get("/search/autocomplete/portal")

    def game_id(self, title: str, steam_app: str = "", known: int = 0, loose: bool = False) -> int:
        if known:
            return known
        if steam_app and (found := self.get(f"/games/steam/{steam_app}")):
            return int(found["id"])
        name = clean_title(title)
        if not name:
            return 0
        rows = self.get("/search/autocomplete/" + urllib.parse.quote(name, safe="")) or []
        match = best_match(title, rows) or (rows[0] if loose and rows else None)
        return int(match["id"]) if match else 0

    def assets(self, game: int, kind: str) -> list[dict]:
        rows = self.get(f"/{SGDB_PATHS[kind]}/game/{game}?{SGDB_QUERY[kind]}") or []
        return [{"url": r["url"], "thumb": r.get("thumb") or r["url"],
                 "width": r.get("width", 0), "height": r.get("height", 0)}
                for r in rows if r.get("url") and not r.get("nsfw")]


STEAM_SEARCH = "https://store.steampowered.com/api/storesearch/?term={}&l=english&cc=US"
STEAM_CDN = "https://shared.steamstatic.com/store_item_assets/steam/apps/{}/{}"
# Games whose store gives art of its own kinds; a Steam search is for the rest.
FREE_ART_PROVIDERS = ("steam", "epic", "gog", "xodus", "battlenet", "ubisoft", "ea", "ports", "flatpak", "kyty_ps5")


def steam_cdn_art(app: str | int) -> dict:
    """Steam's public artwork for an app: no key, no sign-in."""
    return {"cover": STEAM_CDN.format(app, "library_600x900.jpg"),
            "hero": STEAM_CDN.format(app, "library_hero.jpg"),
            "logo": STEAM_CDN.format(app, "logo.png"),
            "wide": STEAM_CDN.format(app, "header.jpg")}


class FreeArt:
    """Artwork with no keys at all: for a game whose own store gave it no
    cover, Steam's public store search finds the same game, and Steam's CDN
    has its art. Kept in store-art.json ({game id: {art, t}}); a miss is
    tried again after RETRY_MISS. The layer sits under the store's own art
    (library.merged_art), so it only ever fills gaps."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            self.known: dict[str, dict] = json.loads(path.read_text())
        except (OSError, ValueError):
            self.known = {}
        from . import library
        library.FREE_ART.update({k: v.get("art") or {} for k, v in self.known.items()})

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.known))
        except OSError as err:
            log.warning("could not keep free artwork: %s", err)

    def wanted(self, games: list[dict]) -> list[dict]:
        from .library import merged_art
        now = time.time()
        out = []
        for g in games:
            if g["provider"] not in FREE_ART_PROVIDERS or merged_art(g).get("cover"):
                continue
            k = self.known.get(g["id"])
            if k and (k.get("art") or now - k.get("t", 0) < RETRY_MISS):
                continue
            out.append(g)
        return out

    @staticmethod
    def find(game: dict, http: "Http") -> dict:
        """Blocking: the art for one game, {} if Steam has no such game."""
        app = _steam_app(game)
        if not app:
            rows = http.call(STEAM_SEARCH.format(urllib.parse.quote(_lookup(game))), headers={}) or {}
            match = best_match(_lookup(game), (rows or {}).get("items") or [])
            app = str(match["id"]) if match else ""
        return {**steam_cdn_art(app), **steam_art.ask(http, [app]).get(app, {})} if app else {}

    def remember(self, game_id: str, art: dict) -> None:
        from . import library
        self.known[game_id] = {"art": art, "t": time.time()}
        library.FREE_ART[game_id] = art


class Metadata:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self.keys = Keys(ctx.paths.config / "metadata.json")
        self.free = FreeArt(ctx.paths.data / "store-art.json")
        self._free_task: asyncio.Task | None = None
        self._task: asyncio.Task | None = None
        self._again = False
        self._stale_ids: set[str] = set()
        self.progress = {"running": False, "done": 0, "total": 0, "matched": 0, "error": ""}

    # ---- clients ---------------------------------------------------------------
    def uses(self, source: str) -> bool:
        """Its keys are here, and the player has not turned it off."""
        k = self.keys.load()
        keyed = k.get("sgdbKey") if source == "sgdb" else k.get("igdbClientId") and k.get("igdbClientSecret")
        return bool(keyed) and source not in self._off()

    def _off(self) -> list[str]:
        off = self.ctx.db.setting("metadata.off", []) or []
        return [s for s in off if s in SOURCES] if isinstance(off, list) else []

    def _clients(self) -> tuple[Igdb | None, SteamGridDb | None]:
        k = self.keys.load()
        igdb = Igdb(k["igdbClientId"], k["igdbClientSecret"]) if self.uses("igdb") else None
        sgdb = SteamGridDb(k["sgdbKey"]) if self.uses("sgdb") else None
        return igdb, sgdb

    # ---- RPC ---------------------------------------------------------------------
    def rpc_status(self) -> dict:
        """igdb, sgdb: its keys are saved; igdbOn, sgdbOn: and it is used."""
        k = self.keys.load()
        return {"igdb": bool(k.get("igdbClientId") and k.get("igdbClientSecret")),
                "sgdb": bool(k.get("sgdbKey")),
                "igdbOn": self.uses("igdb"), "sgdbOn": self.uses("sgdb"), **self.progress}

    def rpc_set_source(self, source: str, on: bool) -> dict:
        """Use a source or not. Its keys stay either way."""
        if source not in SOURCES:
            raise RpcError(f"unknown source: {source}")
        self.ctx.db.set_setting("metadata.off", [s for s in self._off() if s != source] + ([] if on else [source]))
        self._push()
        if on:
            self.schedule()
        return self.rpc_status()

    async def rpc_set_keys(self, igdb_client_id: str | None = None, igdb_client_secret: str | None = None,
                           sgdb_key: str | None = None) -> dict:
        """Check and keep the keys given (an empty string removes one)."""
        current = self.keys.load()
        new = dict(current)
        for name, value in (("igdbClientId", igdb_client_id), ("igdbClientSecret", igdb_client_secret),
                            ("sgdbKey", sgdb_key)):
            if value is not None:
                new[name] = value.strip()
        try:
            if new.get("igdbClientId") and new.get("igdbClientSecret") and (
                    new["igdbClientId"], new["igdbClientSecret"]) != (current.get("igdbClientId"), current.get("igdbClientSecret")):
                await asyncio.to_thread(Igdb(new["igdbClientId"], new["igdbClientSecret"]).check)
            if new.get("sgdbKey") and new["sgdbKey"] != current.get("sgdbKey"):
                await asyncio.to_thread(SteamGridDb(new["sgdbKey"]).check)
        except LookupError_ as err:
            raise RpcError(str(err)) from err
        except (urllib.error.URLError, OSError) as err:
            raise RpcError(f"Could not reach the service: {getattr(err, 'reason', err)}") from err
        self.keys.save(new)
        log.info("metadata keys updated (igdb=%s, sgdb=%s)", bool(new.get("igdbClientId")), bool(new.get("sgdbKey")))
        # A new key: games that service missed (or never saw) get another go.
        if (new.get("igdbClientId"), new.get("igdbClientSecret")) != (current.get("igdbClientId"), current.get("igdbClientSecret")):
            self.ctx.db.conn.execute("UPDATE metadata SET fetched = 0 WHERE json_extract(data, '$.igdbId') IS NULL")
        if new.get("sgdbKey") != current.get("sgdbKey"):
            self.ctx.db.conn.execute("UPDATE metadata SET data = json_remove(data, '$.sgdbArt')"
                                     " WHERE json_extract(data, '$.sgdbId') IS NULL")
        self._push()
        self.schedule()
        return self.rpc_status()

    def rpc_refresh(self, game_id: str | None = None) -> None:
        """Look a game (or everything) up again."""
        igdb, sgdb = self._clients()
        if not igdb and not sgdb:
            # No keys: look the free artwork up again.
            for gid in ([game_id] if game_id else list(self.free.known)):
                self.free.known.pop(gid, None)
            self.schedule()
            return
        if game_id:
            self.ctx.db.clear_metadata(game_id)
        else:
            self.ctx.db.conn.execute("UPDATE metadata SET fetched = 0")
        self.schedule()

    async def rpc_art_options(self, game_id: str, kind: str) -> list[dict]:
        """Artwork to choose from for one game: SteamGridDB's, then IGDB's."""
        if kind not in ART_KINDS:
            raise RpcError(f"unknown art kind: {kind}")
        game = self.ctx.library.game(game_id)
        igdb, sgdb = self._clients()
        if not igdb and not sgdb:
            raise RpcError("Add a SteamGridDB or IGDB key first (System › Advanced › Artwork and game details)")
        meta = dict(game.get("meta") or {})

        def work() -> list[dict]:
            options: list[dict] = []
            if sgdb:
                # The player picks by eye here, so SteamGridDB's best guess will do.
                sid = meta.get("sgdbId") or sgdb.game_id(_lookup(game), _steam_app(game),
                                                         (game["extra"].get("info") or {}).get("sgdbId") or 0,
                                                         loose=True)
                if sid:
                    meta["sgdbId"] = sid
                    options += sgdb.assets(sid, kind)[:48]
            if igdb and kind in ("cover", "hero"):
                gid = meta.get("igdbId") or (game["extra"].get("info") or {}).get("igdbId") or 0
                if gid:
                    rows = igdb.query("games", f"fields cover.image_id,artworks.image_id,screenshots.image_id; where id = {int(gid)};")
                    row = rows[0] if rows else {}
                    if kind == "cover" and (c := row.get("cover")):
                        options.append({"url": IGDB_IMAGE.format(size="t_cover_big_2x", id=c["image_id"]),
                                        "thumb": IGDB_IMAGE.format(size="t_cover_big", id=c["image_id"])})
                    if kind == "hero":
                        for a in (row.get("artworks") or []) + (row.get("screenshots") or []):
                            options.append({"url": IGDB_IMAGE.format(size="t_1080p", id=a["image_id"]),
                                            "thumb": IGDB_IMAGE.format(size="t_screenshot_med", id=a["image_id"])})
            return options
        try:
            return await asyncio.to_thread(work)
        except LookupError_ as err:
            raise RpcError(str(err)) from err
        except (urllib.error.URLError, OSError) as err:
            raise RpcError(f"Could not reach the artwork service: {getattr(err, 'reason', err)}") from err

    # ---- the background pass ------------------------------------------------------
    def busy(self) -> bool:
        return any(t is not None and not t.done() for t in (self._free_task, self._task))

    def schedule(self) -> None:
        if getattr(getattr(self.ctx, "library", None), "held", False):
            return          # first setup: build() schedules it once every store is read
        # Free artwork first, keys or no keys.
        if not self._free_task or self._free_task.done():
            self._free_task = asyncio.create_task(self._free_pass())
        igdb, sgdb = self._clients()
        if not igdb and not sgdb:
            return
        if self._task and not self._task.done():
            self._again = True
            return
        self._task = asyncio.create_task(self._run())

    async def _free_pass(self) -> None:
        """Fill missing covers from Steam's public store (no keys)."""
        try:
            games = self.free.wanted(self.ctx.db.games())
            if not games:
                return
            log.info("free artwork: looking for %d games without a cover", len(games))
            http = Http(0.4)       # gently: Steam's store search is public
            found = 0
            for i in range(0, len(games), BATCH_PUSH):
                batch = games[i:i + BATCH_PUSH]
                for g in batch:
                    try:
                        art = await asyncio.to_thread(self.free.find, g, http)
                    except (urllib.error.URLError, OSError, ValueError, LookupError_) as err:
                        log.info("free artwork: %s", getattr(err, "reason", err))
                        self.free.save()
                        return
                    self.free.remember(g["id"], art)
                    found += bool(art)
                self.free.save()
                self._notify([g["id"] for g in batch if self.free.known[g["id"]]["art"]])
            log.info("free artwork: %d of %d found", found, len(games))
        except Exception:  # noqa: BLE001 - never take the daemon down
            log.exception("free artwork pass failed")

    def _push(self) -> None:
        self.ctx.rpc.notify("metadata.changed", self.rpc_status())

    def _pending(self) -> list[dict]:
        """Games to look up: never looked up, a miss old enough to retry,
        stale/collided titles, or (with a SteamGridDB key) no SteamGridDB pass yet."""
        has_sgdb, has_igdb = self.uses("sgdb"), self.uses("igdb")
        all_games = self.ctx.db.games()
        collided = _collided_sgdb_ids(all_games)
        self._stale_ids = {g["id"] for g in all_games if _stale_lookup(g, collided)}
        # What is on the console first: those are the ones on screen.
        return [g for g in sorted(all_games, key=lambda g: not g.get("installed"))
                if g["id"] in self._stale_ids or (has_igdb or not g.get("meta_fetched")) and self._needs_igdb(g) or (has_sgdb and ("sgdbArt" not in (g.get("meta") or {}) or self._needs_icon(g)))]

    @staticmethod
    def _needs_icon(game: dict) -> bool:
        """SteamGridDB was done before square icons were asked for."""
        meta = game.get("meta") or {}
        return bool(meta.get("sgdbId")) and "sgdbArt" in meta and not meta.get("iconAsked")

    @staticmethod
    def _needs_igdb(game: dict) -> bool:
        fetched = game.get("meta_fetched") or 0
        meta = game.get("meta") or {}
        if not fetched or (not meta.get("igdbId") and time.time() - fetched > RETRY_MISS):
            return True
        # Matched before series and player modes were asked for: fetch the facts again.
        return bool(meta.get("igdbId")) and "modes" not in meta

    async def _run(self) -> None:
        try:
            while True:
                self._again = False
                await self._pass()
                if not self._again:
                    break
        except Exception as err:  # noqa: BLE001 - never take the daemon down
            log.exception("metadata pass failed")
            self.progress["error"] = str(err)
        finally:
            self.progress["running"] = False
            self._push()

    async def _pass(self) -> None:
        igdb, sgdb = self._clients()
        games = self._pending()
        self.progress = {"running": bool(games), "done": 0, "total": len(games), "matched": 0, "error": ""}
        self._push()
        if not games:
            return
        log.info("looking up %d games", len(games))
        # Exact matches through store ids, in bulk.
        igdb_ids: dict[str, int] = {}
        if igdb:
            for provider, (source, field) in EXTERNAL_SOURCES.items():
                wanted = {str(g["extra"].get(field)): g["id"] for g in games
                          if g["provider"] == provider and g["extra"].get(field)}
                if wanted:
                    try:
                        found = await asyncio.to_thread(igdb.by_external, source, sorted(wanted))
                    except LookupError_ as err:
                        self.progress["error"] = str(err)
                        igdb = None
                        break
                    for uid, gid in found.items():
                        igdb_ids[wanted[uid]] = gid
        changed: list[str] = []
        for i in range(0, len(games), BATCH_PUSH):
            batch = games[i:i + BATCH_PUSH]
            try:
                results = await asyncio.to_thread(self._lookup_batch, batch, igdb, sgdb, igdb_ids)
            except LookupError_ as err:
                self.progress["error"] = str(err)
                log.warning("metadata: %s", err)
                break
            except (urllib.error.URLError, OSError) as err:
                self.progress["error"] = f"Could not reach the service: {getattr(err, 'reason', err)}"
                log.warning("metadata: %s", self.progress["error"])
                break
            for game_id, data in results.items():
                self.ctx.db.set_metadata(game_id, data)
                changed.append(game_id)
                if data.get("igdbId") or data.get("sgdbId"):
                    self.progress["matched"] += 1
            self.progress["done"] += len(batch)
            self._push()
            self._notify(changed)
            changed = []
        log.info("metadata: %d of %d matched", self.progress["matched"], self.progress["total"])

    def _notify(self, ids: list[str]) -> None:
        from .library import public_game
        if getattr(getattr(self.ctx, "library", None), "quiet", False):
            return          # first setup: one library.reset at the end instead
        games = [public_game(g) for g in map(self.ctx.db.game, ids) if g]
        if games:
            self.ctx.rpc.notify("library.changed", {"games": games, "removed": []})

    def _lookup_batch(self, batch: list[dict], igdb: Igdb | None, sgdb: SteamGridDb | None,
                      igdb_ids: dict[str, int]) -> dict[str, dict]:
        """Blocking: IGDB facts (one details call for the batch) where not
        looked up yet, then SteamGridDB's art for every game."""
        # IGDB and SteamGridDB are separate services with their own limits:
        # both at once.
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            sgdb_art = pool.submit(self._sgdb_batch, batch, sgdb)
            ids, details = self._igdb_batch(batch, igdb, igdb_ids)
            art = sgdb_art.result()
        out: dict[str, dict] = {}
        for game in batch:
            old = game.get("meta") or {}
            stale = game["id"] in self._stale_ids
            if stale or self._needs_igdb(game):
                data: dict = {"art": {}}
                if (gid := ids.get(game["id"])) and gid in details:
                    data = igdb_data(details[gid])
                elif not stale and old.get("igdbId"):   # a top-up that failed: keep what was known
                    data = {k: v for k, v in old.items()}
                    data.setdefault("modes", [])
                if not stale and "sgdbArt" in old:      # SteamGridDB already done: keep it
                    data["sgdbArt"] = old["sgdbArt"]
                    if old.get("sgdbId"):
                        data["sgdbId"] = old["sgdbId"]
                    if game["id"] in art:               # only its icon was missing
                        data["sgdbArt"] = art[game["id"]][1]
                        data["iconAsked"] = True
                    elif old.get("iconAsked"):
                        data["iconAsked"] = True
                    data["lookupTitle"] = _lookup(game)
                    out[game["id"]] = data
                    continue
            else:   # IGDB already done: keep it, add SteamGridDB
                data = {k: v for k, v in (game.get("meta") or {}).items() if k not in ("sgdbArt", "sgdbId")}
                data.setdefault("art", {})
            if game["id"] in art:
                # SteamGridDB's art comes first for every game (see library.merged_art).
                sid, data["sgdbArt"] = art[game["id"]]
                data["iconAsked"] = True
                if sid:
                    data["sgdbId"] = sid
            data["lookupTitle"] = _lookup(game)
            out[game["id"]] = data
        return out

    def _igdb_batch(self, batch: list[dict], igdb: Igdb | None,
                    igdb_ids: dict[str, int]) -> tuple[dict[str, int], dict[int, dict]]:
        """IGDB ids (searched ten at a time where not known) and their facts."""
        ids: dict[str, int] = {}
        search: list[dict] = []
        for game in batch:
            stale = game["id"] in self._stale_ids
            if not stale and not self._needs_igdb(game):
                continue
            own = game["extra"].get("info") or {}
            gid = igdb_ids.get(game["id"]) or own.get("igdbId") or (0 if stale else (game.get("meta") or {}).get("igdbId") or 0)
            if gid:
                ids[game["id"]] = int(gid)
            elif igdb:
                search.append(game)
        if search and igdb:
            found = igdb.search_many([(g["title"], IGDB_PLATFORMS.get(g["platform"], ())) for g in search])
            ids.update({g["id"]: gid for g, gid in zip(search, found) if gid})
        details = igdb.details(sorted(set(ids.values()))) if igdb and ids else {}
        return ids, details

    def _sgdb_batch(self, batch: list[dict], sgdb: SteamGridDb | None) -> dict[str, tuple[int, dict]]:
        """SteamGridDB's game id and art for each game still without it."""
        if not sgdb:
            return {}

        def one(game: dict) -> tuple[int, dict]:
            own = game["extra"].get("info") or {}
            if game["id"] not in self._stale_ids and self._needs_icon(game):
                meta = game["meta"]
                found = sgdb.assets(meta["sgdbId"], "icon")
                return meta["sgdbId"], {**(meta["sgdbArt"] or {}), **({"icon": found[0]["url"]} if found else {})}
            sid = sgdb.game_id(_lookup(game), _steam_app(game), own.get("sgdbId") or 0)
            art = {}
            if sid:
                for kind in ART_KINDS:
                    if found := sgdb.assets(sid, kind):
                        art[kind] = found[0]["url"]
            return sid, art
        todo = [g for g in batch   # done already: kept as it is (unless stale/collided)
                if g["id"] in self._stale_ids or self._needs_icon(g) or not (self._needs_igdb(g) and "sgdbArt" in (g.get("meta") or {}))]
        # A few games at once: the waits for replies overlap, the rate stays
        # the same (Http hands out start times).
        with concurrent.futures.ThreadPoolExecutor(SGDB_THREADS) as pool:
            return dict(zip((g["id"] for g in todo), pool.map(one, todo)))


def _steam_app(game: dict) -> str:
    return str(game["extra"].get("appId") or "") if game["provider"] == "steam" else ""
