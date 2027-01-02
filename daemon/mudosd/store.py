"""One store over all of them: Steam, GOG and Epic in a single catalogue.

Everything here is public storefront data; no store account is used. Steam's
storefront API (search, featured lists, app details), GOG's catalogue API and
Epic's free-games list. The same game on several stores is one entry with an
offer per store (price, discount, link); on a game's own page the other stores
are looked up by title, and Epic through IGDB's cross-store ids when the
player's IGDB keys are set (Epic's own catalogue search sits behind a bot
check). Buying happens on the player's phone: the console shows the store's
link as a QR code.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import hashlib
import json
import logging
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import procutil, recipes, steam_art
from .metadata import IGDB_IMAGE, USER_AGENT, Http, Igdb, best_match, norm_loose
from .providers.flatpak import FLATHUB_ICON, UTILITY_APPS
from .rpc import RpcError

log = logging.getLogger(__name__)

STEAM = "https://store.steampowered.com/api/"
STEAM_PAGE = "https://store.steampowered.com/app/{}/"
GOG_CATALOG = "https://catalog.gog.com/v1/catalog"
# GOG's tag for its adults-only games ("mature" and "nudity" are on ordinary ones too).
GOG_ADULT = "nsfw"
GOG_PRODUCT = "https://api.gog.com/products/{}?expand=description,screenshots&locale=en-GB"
EPIC_FREE = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=en-GB&country={c}&allowCountries={c}"
EPIC_PAGE = "https://store.epicgames.com/en-GB/p/{}"
EPIC_FREE_PAGE = "https://store.epicgames.com/en-GB/free-games"
FLATHUB_POPULAR = "https://flathub.org/api/v2/collection/popular?page=1&per_page=24"
FLATHUB_SEARCH = "https://flathub.org/api/v2/search"
FDROID_SEARCH = "https://search.f-droid.org/api/search_apps?q={}"
FDROID_API_PACKAGE = "https://f-droid.org/api/v1/packages/{}"
FDROID_REPO = "https://f-droid.org/repo/{}"
FDROID_PAGE = "https://f-droid.org/en/packages/{}"
MAX_APK_BYTES = 500 * 1024 * 1024
_BLOCKED_TRAILER_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")
_FDROID_PKG_RE = re.compile(r"https?://f-droid\.org/(?:[a-z]{2}(?:-[A-Z]{2})?/)?packages/([A-Za-z0-9._-]+)")
_ANDROID_PKG_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+")

# Curated open-source, TV / controller-friendly Android APKs available from
# official F-Droid repositories. F-Droid package URLs resolve to the latest
# suggested APK via f-droid.org's package API at install time.
CURATED_APKS: tuple[dict[str, str], ...] = (
    {
        "packageName": "org.jellyfin.androidtv",
        "title": "Jellyfin for Android TV",
        "summary": "Controller-friendly client for your Jellyfin media server.",
        "category": "Media",
        "icon": "https://f-droid.org/repo/org.jellyfin.androidtv/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/org.jellyfin.androidtv",
    },
    {
        "packageName": "org.videolan.vlc",
        "title": "VLC for Android",
        "summary": "Open-source media player for local and network video and audio.",
        "category": "Media",
        "icon": "https://f-droid.org/repo/org.videolan.vlc/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/org.videolan.vlc",
    },
    {
        "packageName": "org.xbmc.kodi",
        "title": "Kodi",
        "summary": "Home theatre media centre designed for big screens and controllers.",
        "category": "Media",
        "icon": "https://f-droid.org/repo/org.xbmc.kodi/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/org.xbmc.kodi",
    },
    {
        "packageName": "com.limelight",
        "title": "Moonlight",
        "summary": "Stream PC games from Sunshine or GeForce Experience over your network.",
        "category": "Streaming",
        "icon": "https://f-droid.org/repo/com.limelight/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/com.limelight",
    },
    {
        "packageName": "org.schabi.newpipe",
        "title": "NewPipe",
        "summary": "Lightweight, ad-free video and audio streaming client.",
        "category": "Media",
        "icon": "https://f-droid.org/repo/org.schabi.newpipe/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/org.schabi.newpipe",
    },
    {
        "packageName": "org.fdroid.fdroid",
        "title": "F-Droid",
        "summary": "Open-source Android app catalogue for discovering and updating APKs.",
        "category": "Tools",
        "icon": "https://f-droid.org/repo/org.fdroid.fdroid/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/F-Droid.apk",
    },
    {
        "packageName": "de.danoeh.antennapod",
        "title": "AntennaPod",
        "summary": "Open-source podcast manager and player with offline support.",
        "category": "Media",
        "icon": "https://f-droid.org/repo/de.danoeh.antennapod/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/de.danoeh.antennapod",
    },
    {
        "packageName": "com.termux",
        "title": "Termux",
        "summary": "Terminal emulator and Linux environment for Android.",
        "category": "Tools",
        "icon": "https://f-droid.org/repo/com.termux/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/com.termux",
    },
    {
        "packageName": "com.github.catfriend1.syncthingandroid",
        "title": "Syncthing-Fork",
        "summary": "Continuous peer-to-peer file and save synchronization.",
        "category": "Tools",
        "icon": "https://f-droid.org/repo/com.github.catfriend1.syncthingandroid/en-US/icon.png",
        "downloadUrl": "https://f-droid.org/en/packages/com.github.catfriend1.syncthingandroid",
    },
)
EPIC_SOURCE = 26          # IGDB external_game_source: Epic Games Store
IGDB_SOURCES = {"steam": 1, "gog": 5}
SYMBOLS = {"GBP": "£", "EUR": "€", "USD": "$", "JPY": "¥", "CAD": "CA$", "AUD": "A$"}
STORES = ("steam", "epic", "gog")
CURRENCIES = {"GB": "GBP", "US": "USD", "CA": "CAD", "AU": "AUD", "JP": "JPY", "CH": "CHF", "NO": "NOK",
              "SE": "SEK", "DK": "DKK", "PL": "PLN", "BR": "BRL", "NZ": "NZD"}
# Not games: soundtracks, artbooks and the like that Steam lists as apps.
EXTRAS = re.compile(r"\b(soundtrack|ost|artbook|art book|wallpapers?|season pass|dlc)\b"
                    r"|^(steam (machine|deck|controller|frame|link)|valve index)\b", re.IGNORECASE)
TTL = {"home": 1800.0, "search": 600.0, "game": 900.0, "media": 86400.0}
EPIC_WATCH_TICK = 60.0
EPIC_FALLBACK_REFRESH = 1800.0
EPIC_POST_ROLLOVER_RETRIES = (120.0, 300.0)
EPIC_ERROR_BACKOFF = 300.0


def _parse_utc(value: Any) -> dt.datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def _fmt_utc(ts: dt.datetime) -> str:
    return ts.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_expired(until: Any, now: dt.datetime | None = None) -> bool:
    parsed = _parse_utc(until)
    if parsed is None:
        return False
    return parsed <= (now or dt.datetime.now(dt.UTC))


def _epic_next_boundary(now_list: list[dict], soon_list: list[dict], now: float | None = None) -> float | None:
    current = time.time() if now is None else now
    bounds: list[float] = []
    for it in now_list:
        for o in it.get("offers") or []:
            if o.get("freeToKeep") and (ts := _parse_utc(o.get("until"))) is not None:
                epoch = ts.timestamp()
                if epoch > current:
                    bounds.append(epoch)
    for it in soon_list:
        if (ts := _parse_utc(it.get("freeFrom"))) is not None:
            epoch = ts.timestamp()
            if epoch > current:
                bounds.append(epoch)
    return min(bounds) if bounds else None


def _prune_expired_epic(now_list: list[dict], now: dt.datetime | None = None) -> list[dict]:
    current = now or dt.datetime.now(dt.UTC)
    return [
        it for it in now_list
        if not any(o.get("freeToKeep") and _is_expired(o.get("until"), current) for o in it.get("offers") or [])
    ]


def _epic_signature(now_list: list[dict], soon_list: list[dict]) -> tuple:
    now_sig = tuple(
        (
            it.get("key"),
            tuple((o.get("id"), o.get("until"), bool(o.get("freeToKeep"))) for o in it.get("offers") or []),
        )
        for it in now_list
    )
    soon_sig = tuple((it.get("key"), it.get("freeFrom", "")) for it in soon_list)
    return (now_sig, soon_sig)


def money(cents: int, currency: str) -> str:
    sym = SYMBOLS.get(currency, currency + " ")
    return f"{sym}{cents / 100:.2f}"


def offer(store: str, sid: Any, url: str, *, cents: int | None, original: int | None, currency: str,
          until: str = "", free_now: bool = False) -> dict:
    """One store's price for a game. cents None: price not known here."""
    o = {"store": store, "id": str(sid), "url": url, "currency": currency, "until": until}
    if cents is None:
        o.update(price="", original="", cents=-1, discount=0, free=False)
        return o
    original = original if original and original > cents else cents
    o.update(cents=cents, price="Free" if cents == 0 else money(cents, currency),
             original=money(original, currency) if original > cents else "",
             discount=round(100 - cents * 100 / original) if original > cents else 0,
             free=cents == 0, freeToKeep=free_now)
    return o


def item(title: str, offers: list[dict], art: dict, **extra: Any) -> dict:
    return {"key": norm_loose(title), "title": title, "offers": offers, "art": art, **extra}


def merge(items: list[dict]) -> list[dict]:
    """The same game from several stores becomes one entry, first-seen order."""
    out: dict[str, dict] = {}
    for it in items:
        if not it["key"]:
            continue
        have = out.get(it["key"])
        if not have:
            out[it["key"]] = {**it, "offers": list(it["offers"]), "art": dict(it["art"])}
            continue
        stores = {o["store"] for o in have["offers"]}
        have["offers"] += [o for o in it["offers"] if o["store"] not in stores]
        for k, v in it["art"].items():
            have["art"].setdefault(k, v)
        if it.get("adult"):
            have["adult"] = True
    return list(out.values())


def _is_direct_trailer(url: Any) -> bool:
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    if not host:
        return False
    return not any(host == bad or host.endswith("." + bad) for bad in _BLOCKED_TRAILER_HOSTS)


def trailer_url(movies):
    for movie in movies:
        for url in ((movie.get("mp4") or {}).get("480"), movie.get("hls_h264"),
                    (movie.get("mp4") or {}).get("max"), (movie.get("webm") or {}).get("480"),
                    movie.get("dash_h264"), (movie.get("webm") or {}).get("max")):
            if _is_direct_trailer(url):
                return url
    return ""


def _flatpak_app_item(app_id: str, title: str, summary: str, category: str, icon: str,
                      installed: bool = False) -> dict[str, Any]:
    icon_url = icon if isinstance(icon, str) and icon.startswith("https://") else FLATHUB_ICON.format(app_id)
    return {
        "appStore": True,
        "key": f"flatpak:{app_id}",
        "appKind": "flatpak",
        "id": app_id,
        "title": title or app_id.rsplit(".", 1)[-1],
        "summary": summary or "",
        "category": category or "App",
        "icon": icon_url,
        "downloadUrl": "",
        "packageName": app_id,
        "installed": bool(installed),
        "art": {"icon": icon_url, "wide": icon_url, "cover": icon_url},
        "offers": [],
    }


def _apk_app_item(package_name: str, title: str, summary: str, category: str, icon: str,
                  download_url: str, installed: bool = False) -> dict[str, Any]:
    icon_url = icon if isinstance(icon, str) and icon.startswith("https://") else ""
    return {
        "appStore": True,
        "key": f"apk:{package_name}",
        "appKind": "apk",
        "id": package_name,
        "title": title or package_name,
        "summary": summary or "",
        "category": category or "Android",
        "icon": icon_url,
        "downloadUrl": download_url if isinstance(download_url, str) and download_url.startswith("https://") else "",
        "packageName": package_name,
        "installed": bool(installed),
        "art": {"icon": icon_url, "wide": icon_url, "cover": icon_url},
        "offers": [],
    }


def _extract_fdroid_package(url: str) -> str:
    m = _FDROID_PKG_RE.match(str(url or "").strip())
    return m.group(1) if m else ""


def _curated_flatpaks(installed_ids: set[str], exclude_ids: set[str], query: str = "") -> list[dict[str, Any]]:
    needle = query.strip().casefold()
    out: list[dict[str, Any]] = []
    for entry in UTILITY_APPS:
        aid = entry["appId"]
        if aid in exclude_ids:
            continue
        title = entry["title"]
        summary = entry.get("description", "")
        category = entry.get("category", "App")
        if needle and needle not in f"{title} {summary} {category} {aid}".casefold():
            continue
        out.append(_flatpak_app_item(aid, title, summary, category, FLATHUB_ICON.format(aid), aid in installed_ids))
    return out


def _curated_apks(installed_pkgs: set[str], query: str = "") -> list[dict[str, Any]]:
    needle = query.strip().casefold()
    out: list[dict[str, Any]] = []
    for entry in CURATED_APKS:
        pkg = entry["packageName"]
        title = entry["title"]
        summary = entry.get("summary", "")
        category = entry.get("category", "Android")
        if needle and needle not in f"{title} {summary} {category} {pkg}".casefold():
            continue
        out.append(_apk_app_item(pkg, title, summary, category, entry.get("icon", ""),
                                 entry.get("downloadUrl", ""), pkg in installed_pkgs))
    return out


class Store:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.steam = Http(0.35)
        self.gog = Http(0.2)
        self.epic = Http(0.5)
        self.flathub = Http(0.3)
        self.fdroid = Http(0.3)
        self._clip_lock = asyncio.Lock()
        self._epic_lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}
        self._igdb: Igdb | None = None
        self._igdb_keys: tuple[str, str] = ("", "")
        self._watch_task: asyncio.Task | None = None
        self._wake_event: asyncio.Event | None = None
        self._epic_sig: dict[str, tuple] = {}
        self._epic_boundary: dict[str, float] = {}
        self._epic_last_ok: dict[str, float] = {}
        self._epic_next_check: float = 0.0
        self._epic_retry_idx: int = 0
        self._epic_last_country: str = ""

    # ---- settings and helpers ------------------------------------------------
    @property
    def country(self) -> str:
        return str(self.ctx.db.setting("storeCountry", "GB") or "GB").upper()

    @property
    def hides_adult(self) -> bool:
        return self.ctx.db.setting("storeHideAdult", True) is not False

    def _suitable(self, items: list[dict]) -> list[dict]:
        """Without the adults-only games, unless the player shows them. Each
        store says which they are; Epic does not sell such games."""
        return [i for i in items if not i.get("adult")] if self.hides_adult else items

    def rpc_settings(self) -> dict:
        return {"hideAdult": self.hides_adult}

    def rpc_set_hide_adult(self, hide: bool) -> dict:
        self.ctx.db.set_setting("storeHideAdult", bool(hide))
        self.ctx.rpc.notify("store.changed", self.rpc_settings())
        return self.rpc_settings()

    async def _cached(self, kind: str, key: str, make, *, force: bool = False, expires_at_fn=None) -> Any:
        hit = self._cache.get(f"{kind}:{key}")
        if not force and hit and time.time() < hit[0]:
            return hit[1]
        value = await make()
        now = time.time()
        expires_at = now + TTL[kind]
        if expires_at_fn is not None:
            bound = expires_at_fn(value, now)
            if bound is not None:
                expires_at = min(expires_at, bound)
        self._cache[f"{kind}:{key}"] = (expires_at, value)
        return value

    async def _get(self, http: Http, url: str, *, required: bool = False) -> Any:
        try:
            return await asyncio.to_thread(http.call, url, headers={})
        except Exception as err:
            log.warning("store fetch failed: %s: %s", urllib.parse.urlsplit(url).hostname, err)
            if required:
                raise
            return None

    def _igdb_client(self) -> Igdb | None:
        k = self.ctx.metadata.keys.load()
        keys = (k.get("igdbClientId", ""), k.get("igdbClientSecret", ""))
        if not all(keys) or not self.ctx.metadata.uses("igdb"):
            return None
        if keys != self._igdb_keys:
            self._igdb, self._igdb_keys = Igdb(*keys), keys
        return self._igdb

    def _owned(self) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        """Store ids and loose titles the player already owns, per store.

        Read once while a Store home is being put together (_owned_holds):
        it reads the whole library, and every shelf of every snapshot asks."""
        if (memo := getattr(self, "_owned_memo", None)) is not None:
            return memo
        ids: dict[str, set[str]] = {s: set() for s in STORES}
        titles: dict[str, set[str]] = {}
        here = self._installed_keys = set()   # on this console: (store, id), and loose titles
        for g in self.ctx.db.games():
            store = g["provider"]
            if g.get("installed"):
                here |= {(store, str(g["key"])), norm_loose(g["title"])}
            if store in ids:
                ids[store].add(str(g["key"]))
            titles.setdefault(norm_loose(g["title"]), set()).add(store)
        if getattr(self, "_owned_holds", 0):
            self._owned_memo = (ids, titles)
        return ids, titles

    def _mark_owned(self, items: list[dict]) -> list[dict]:
        ids, titles = self._owned()
        for it in items:
            owned = {o["store"] for o in it["offers"] if o["id"] in ids.get(o["store"], set())}
            owned |= titles.get(it["key"], set()) & set(STORES)
            # RomM, Flatpak and the rest count too: the game is already here.
            it["owned"] = sorted(owned)
            it["installed"] = it["key"] in self._installed_keys or any((o["store"], o["id"]) in self._installed_keys for o in it["offers"])
            it["inLibrary"] = bool(owned) or bool(titles.get(it["key"]))
            priced = [o for o in it["offers"] if o["cents"] >= 0]
            best = min(priced, key=lambda o: o["cents"], default=None)
            it["best"] = best["store"] if best else ""
            it["free"] = any(o["free"] for o in it["offers"])
            it["discount"] = max((o["discount"] for o in it["offers"]), default=0)
        return items

    # ---- Steam -------------------------------------------------------------------
    @staticmethod
    def _steam_art(app: Any, wide: str = "") -> dict:
        # A guess, right for older games (see _real_art); the API's own
        # capsule is the fallback for the few that lack them.
        art = steam_art.guess(app)
        return {**art, "wide": wide or art["wide"]}

    async def _real_art(self, items: list[dict]) -> None:
        """Where Steam says these games' pictures are, in place of the guess:
        a new game's are at addresses of their own. No answer, no change.
        The same answer marks the adults-only ones."""
        by_app = {str(it["offers"][0]["id"]): it for it in items}
        adult: set[str] = set()
        try:
            found = await asyncio.to_thread(steam_art.ask, self.steam, by_app, adult)
        except Exception as err:  # noqa: BLE001 - the shelf is worth more than its covers
            log.warning("steam artwork addresses: %s", err)
            return
        for it in items:
            it["art"] = {**it["art"], **found.get(str(it["offers"][0]["id"]), {})}
            if str(it["offers"][0]["id"]) in adult:
                it["adult"] = True

    def _steam_item(self, app: Any, name: str, cents: int | None, original: int | None, currency: str,
                    wide: str = "") -> dict:
        return item(name, [offer("steam", app, STEAM_PAGE.format(app), cents=cents, original=original,
                                 currency=currency)], self._steam_art(app, wide))

    async def _steam_featured(self) -> dict[str, list[dict]]:
        data = await self._get(self.steam, f"{STEAM}featuredcategories/?cc={self.country}&l=english", required=True) or {}
        out: dict[str, list[dict]] = {}
        for key in ("specials", "top_sellers", "new_releases"):
            rows = (data.get(key) or {}).get("items") or []
            out[key] = [self._steam_item(r["id"], r["name"], r.get("final_price"), r.get("original_price"),
                                         r.get("currency") or "GBP",
                                         r.get("large_capsule_image") or r.get("header_image") or "")
                        for r in rows if r.get("type", 0) == 0 and r.get("name") and not EXTRAS.search(r["name"])]
        await self._real_art([it for items in out.values() for it in items])
        return out

    async def _steam_search(self, term: str) -> list[dict]:
        q = urllib.parse.urlencode({"term": term, "cc": self.country, "l": "english"})
        data = await self._get(self.steam, f"{STEAM}storesearch/?{q}") or {}
        out = []
        for r in data.get("items") or []:
            if r.get("type") != "app" or EXTRAS.search(r.get("name", "")):
                continue
            p = r.get("price")
            cents, original = (p.get("final"), p.get("initial")) if p else (0, 0)
            out.append(self._steam_item(r["id"], r["name"], cents, original, (p or {}).get("currency", "GBP")))
        if out:
            await self._real_art(out)
        return out

    async def _steam_details(self, app: str) -> dict:
        data = await self._get(self.steam, f"{STEAM}appdetails?appids={app}&cc={self.country}&l=english") or {}
        d = (data.get(str(app)) or {}).get("data") or {}
        if not d:
            return {}
        p = d.get("price_overview")
        o = offer("steam", app, STEAM_PAGE.format(app),
                  cents=0 if d.get("is_free") else (p or {}).get("final"),
                  original=(p or {}).get("initial"), currency=(p or {}).get("currency", "GBP"))
        return {"offer": o, "summary": d.get("short_description", ""),
                "developer": ", ".join(d.get("developers") or []),
                "released": (d.get("release_date") or {}).get("date", ""),
                "genres": [g["description"] for g in d.get("genres") or []][:4],
                "trailer": trailer_url(d.get("movies") or []),
                "screenshots": [s["path_full"] for s in d.get("screenshots") or []][:6]}

    # ---- GOG ---------------------------------------------------------------------
    def _gog_item(self, p: dict) -> dict:
        price = p.get("price") or {}
        final = (price.get("finalMoney") or {}).get("amount")
        base = (price.get("baseMoney") or {}).get("amount")
        cur = (price.get("finalMoney") or {}).get("currency", "GBP")
        cents = round(float(final) * 100) if final is not None else None
        original = round(float(base) * 100) if base is not None else None
        url = p.get("storeLink") or f"https://www.gog.com/en/game/{p.get('slug', '')}"
        art = {k: v for k, v in (("cover", p.get("coverVertical")), ("hero", p.get("galaxyBackgroundImage")),
                                 ("wide", p.get("coverHorizontal"))) if v}
        return item(p["title"], [offer("gog", p["id"], url, cents=cents, original=original, currency=cur)], art,
                    **({"adult": True} if any(t.get("slug") == GOG_ADULT for t in p.get("tags") or []) else {}))

    async def _gog(self, *, required: bool = False, **params: str) -> list[dict]:
        q = {"limit": "24", "countryCode": self.country, "locale": "en-GB", "productType": "in:game,pack",
             "currencyCode": CURRENCIES.get(self.country, "EUR"),
             "order": "desc:trending", **params}
        data = await self._get(self.gog, f"{GOG_CATALOG}?{urllib.parse.urlencode(q)}", required=required) or {}
        return [self._gog_item(p) for p in data.get("products") or [] if p.get("title")]

    async def _gog_details(self, gid: str) -> dict:
        d = await self._get(self.gog, GOG_PRODUCT.format(gid)) or {}
        if not d:
            return {}
        shots = []
        for s in d.get("screenshots") or []:
            fmt = next((f["image_url"] for f in s.get("formatted_images") or [] if f.get("formatter_name") == "ggvgl_2x"), "")
            if fmt:
                shots.append(fmt)
        desc = (d.get("description") or {}).get("lead") or ""
        return {"summary": re.sub(r"<[^>]+>", "", desc).strip(), "screenshots": shots[:6]}

    # ---- Epic --------------------------------------------------------------------
    async def _epic_free(self) -> tuple[list[dict], list[dict]]:
        """(free to keep now, free soon), from Epic's public promotions list."""
        data = await self._get(self.epic, EPIC_FREE.format(c=self.country), required=True) or {}
        els = (((data.get("data") or {}).get("Catalog") or {}).get("searchStore") or {}).get("elements") or []
        now_list, soon_list = [], []
        now = dt.datetime.now(dt.UTC)
        for e in els:
            slug = e.get("productSlug") or ((e.get("offerMappings") or [{}])[0] or {}).get("pageSlug") or ""
            slug = slug.removesuffix("/home")
            # A mystery game is listed before it is named, with "[]" for a page.
            page = EPIC_PAGE.format(slug) if re.fullmatch(r"[\w-]+", slug or "") else EPIC_FREE_PAGE
            if not re.fullmatch(r"[\w-]+", slug or ""):
                slug = ""
            if not page or e.get("offerType") not in (None, "BASE_GAME", "BUNDLE", "OTHERS"):
                continue
            promos = e.get("promotions") or {}
            cur = [o for g in promos.get("promotionalOffers") or [] for o in g.get("promotionalOffers") or []]
            up = [o for g in promos.get("upcomingPromotionalOffers") or [] for o in g.get("promotionalOffers") or []]
            total = (e.get("price") or {}).get("totalPrice") or {}
            cur_code = (total.get("currencyCode") or "GBP")
            images = {k["type"]: k["url"] for k in e.get("keyImages") or []}
            art = {k: v for k, v in (("cover", images.get("OfferImageTall")), ("hero", images.get("OfferImageWide")),
                                     ("wide", images.get("OfferImageWide"))) if v}
            original = total.get("originalPrice")
            active_free = []
            for o in cur:
                if (o.get("discountSetting") or {}).get("discountPercentage") != 0:
                    continue
                start_dt = _parse_utc(o.get("startDate"))
                end_dt = _parse_utc(o.get("endDate"))
                if start_dt is not None and end_dt is not None and start_dt <= now < end_dt:
                    active_free.append((start_dt, end_dt))
            upcoming_free = []
            for o in up:
                if (o.get("discountSetting") or {}).get("discountPercentage") != 0:
                    continue
                start_dt = _parse_utc(o.get("startDate"))
                if start_dt is not None and start_dt > now:
                    upcoming_free.append(start_dt)
            if active_free:
                end = _fmt_utc(max(end_dt for _, end_dt in active_free))
                now_list.append(item(e["title"], [offer("epic", slug, page, cents=0, original=original,
                                                        currency=cur_code, until=end, free_now=True)], art))
            elif upcoming_free:
                start = _fmt_utc(min(upcoming_free))
                soon_list.append(item(e["title"], [offer("epic", slug, page, cents=original,
                                                         original=original, currency=cur_code)], art, freeFrom=start))
        return now_list, soon_list

    async def _epic_link(self, offers: list[dict]) -> dict | None:
        """Epic's page for a game known on Steam or GOG, through IGDB (no price)."""
        igdb = self._igdb_client()
        if not igdb:
            return None
        for o in offers:
            source = IGDB_SOURCES.get(o["store"])
            if not source:
                continue
            try:
                found = await asyncio.to_thread(igdb.by_external, source, [o["id"]])
                game = found.get(o["id"])
                if not game:
                    continue
                rows = await asyncio.to_thread(
                    igdb.query, "external_games",
                    f"fields uid,url; where game = {game} & {igdb._source_field} = {EPIC_SOURCE}; limit 1;")
            except Exception as err:  # noqa: BLE001
                log.warning("IGDB lookup for Epic failed: %s", err)
                return None
            for r in rows:
                url = r.get("url") or ""
                slug = url.rstrip("/").rsplit("/", 1)[-1] if url else ""
                if slug:
                    return offer("epic", slug, EPIC_PAGE.format(slug), cents=None, original=None, currency="")
        return None

    def _record_epic_state(self, country: str, value: tuple[list[dict], list[dict]],
                           now: float | None = None) -> tuple[bool, bool]:
        current = time.time() if now is None else now
        sigs = getattr(self, "_epic_sig", None)
        if sigs is None:
            sigs = self._epic_sig = {}
        bounds = getattr(self, "_epic_boundary", None)
        if bounds is None:
            bounds = self._epic_boundary = {}
        last_ok = getattr(self, "_epic_last_ok", None)
        if last_ok is None:
            last_ok = self._epic_last_ok = {}
        now_list, soon_list = value
        sig = _epic_signature(now_list, soon_list)
        had_prev = country in sigs
        changed = had_prev and sigs[country] != sig
        prev_bound = bounds.get(country, 0.0)
        rolled_over = bool(prev_bound and current >= prev_bound)
        sigs[country] = sig
        last_ok[country] = current
        self._epic_last_country = country
        next_bound = _epic_next_boundary(now_list, soon_list, now=current)
        bounds[country] = next_bound or 0.0
        retry_idx = getattr(self, "_epic_retry_idx", 0)
        if rolled_over and (not changed or not now_list) and retry_idx < len(EPIC_POST_ROLLOVER_RETRIES):
            self._epic_next_check = current + EPIC_POST_ROLLOVER_RETRIES[retry_idx]
            self._epic_retry_idx = retry_idx + 1
        else:
            self._epic_retry_idx = 0
            base = current + EPIC_FALLBACK_REFRESH
            self._epic_next_check = min(base, next_bound + 5.0) if next_bound is not None else base
        return changed, rolled_over

    def start(self) -> None:
        if getattr(self, "_watch_task", None) is None or self._watch_task.done():
            self._wake_event = asyncio.Event()
            self._watch_task = asyncio.get_running_loop().create_task(self._watch_epic())

    async def close(self) -> None:
        task = getattr(self, "_watch_task", None)
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._watch_task = None

    def on_network_online(self) -> None:
        event = getattr(self, "_wake_event", None)
        if event is not None:
            event.set()

    async def _refresh_epic(self, *, force: bool = True) -> bool:
        lock = getattr(self, "_epic_lock", None)
        if lock is None:
            lock = self._epic_lock = asyncio.Lock()
        async with lock:
            country = self.country
            value = await self._cached(
                "home",
                f"{country}:epic",
                self._epic_free,
                force=force,
                expires_at_fn=lambda v, n: _epic_next_boundary(v[0], v[1], now=n),
            )
            changed, _ = self._record_epic_state(country, value)
            if changed and (rpc := getattr(self.ctx, "rpc", None)) is not None:
                rpc.notify("store.changed", {"reason": "epic", "country": country})
            return changed

    async def _watch_epic(self) -> None:
        while True:
            event = getattr(self, "_wake_event", None)
            if event is None:
                event = self._wake_event = asyncio.Event()
            woke = False
            try:
                await asyncio.wait_for(event.wait(), timeout=EPIC_WATCH_TICK)
                event.clear()
                woke = True
            except TimeoutError:
                pass
            now = time.time()
            country = self.country
            last_country = getattr(self, "_epic_last_country", "")
            last_ok = (getattr(self, "_epic_last_ok", None) or {}).get(country, 0.0)
            bound = (getattr(self, "_epic_boundary", None) or {}).get(country, 0.0)
            next_check = getattr(self, "_epic_next_check", 0.0)
            due = (
                bool(last_country and country != last_country)
                or bool(next_check and now >= next_check)
                or (woke and (last_ok == 0.0 or now - last_ok >= TTL["home"] or bool(bound and now >= bound)))
            )
            if due:
                try:
                    await self._refresh_epic(force=True)
                except Exception as err:  # noqa: BLE001 - keep watching after transient failure
                    log.warning("epic free refresh failed: %s", err)
                    self._epic_next_check = time.time() + EPIC_ERROR_BACKOFF

    async def warm(self) -> None:
        """At start (console): the Store's front and the ports matching it
        shares with Available, done before the player first goes there, so
        the first visit is as quick as any other."""
        await asyncio.sleep(1)                  # after the shell's first calls
        try:
            await self.rpc_home()
        except Exception:  # noqa: BLE001 - a warm-up that fails changes nothing
            log.exception("store warm-up")

    # ---- what the shell asks -----------------------------------------------------
    async def rpc_home(self, request_id: str = "", force: bool = False) -> dict:
        """Return each available shelf as its source completes, then the full view.

        Cache successful sources independently so retrying a failed source does
        not discard the shelves already available.
        """
        country = self.country
        results, unavailable = {}, set()

        async def fetch(key, name, make):
            try:
                if key == "ports":
                    value = await make()
                elif key == "apps":
                    value = await self._cached("home", "apps", make, force=force)
                elif key == "epic":
                    value = await self._cached(
                        "home",
                        f"{country}:{key}",
                        make,
                        force=force,
                        expires_at_fn=lambda v, n: _epic_next_boundary(v[0], v[1], now=n),
                    )
                    self._record_epic_state(country, value)
                else:
                    value = await self._cached("home", f"{country}:{key}", make, force=force)
                return key, value, ""
            except Exception:
                log.exception("store home %s", name)
                return key, None, name

        sources = {
            "steam": ("Steam", self._steam_featured),
            "gog-deals": ("GOG", lambda: self._gog(required=True, discounted="eq:true")),
            "gog-new": ("GOG", lambda: self._gog(required=True, order="desc:releaseDate")),
            "gog-free": ("GOG", lambda: self._gog(required=True, price="between:0,0", productType="in:game")),
            "epic": ("Epic Games", self._epic_free),
            "ports": ("Native ports", self._ports),
            "apps": ("Apps (Flatpak & Android)", self._apps_home),
        }

        def snapshot():
            steam = results.get("steam", {})
            epic_now, epic_soon = results.get("epic", ([], []))
            epic_now = _prune_expired_epic(epic_now)
            deals = merge(steam.get("specials", []) + results.get("gog-deals", []))
            deals.sort(key=lambda it: -max((o["discount"] for o in it["offers"]), default=0))
            sections = [
                {"id": "free", "title": "EGS Free Games", "items": epic_now},
                {"id": "soon", "title": "Free soon", "items": epic_soon},
                {"id": "deals", "title": "Deals", "items": deals},
                {"id": "top", "title": "Top sellers", "items": merge(steam.get("top_sellers", []))},
                {"id": "new", "title": "New releases", "items": merge(steam.get("new_releases", []) + results.get("gog-new", []))},
                {"id": "f2p", "title": "Free to play", "items": results.get("gog-free", [])},
            ]
            for section in sections:
                section["items"] = self._mark_owned([dict(i) for i in self._suitable(section["items"])])
            ports = [s for s in results.get("ports", []) if s["id"] != "ports-ready"]
            apps_items = results.get("apps") or []
            extra = [{"id": "apps", "title": "Apps (Flatpak & Android)", "items": apps_items}] if apps_items else []
            return {"sections": ports + [s for s in sections if s["items"]] + extra, "unavailable": sorted(unavailable)}

        # Progress carries only the shelves that changed since the last one,
        # with every shelf's id in order: the ports shelves (most of the
        # payload, about 640 KB) go once, not again with each store that
        # answers after them. The shell keeps the rest by id.
        sent: dict[str, tuple] = {}

        def progress() -> dict:
            view = snapshot()
            changed = []
            for s in view["sections"]:
                sig = (len(s["items"]), tuple(i.get("key") or i.get("id") or i.get("title") for i in s["items"]))
                if sent.get(s["id"]) != sig:
                    sent[s["id"]] = sig
                    changed.append(s)
            return {"order": [s["id"] for s in view["sections"]], "sections": changed,
                    "unavailable": view["unavailable"]}

        tasks = [asyncio.create_task(fetch(key, *source)) for key, source in sources.items()]
        self._owned_holds = getattr(self, "_owned_holds", 0) + 1
        try:
            for task in asyncio.as_completed(tasks):
                key, value, error = await task
                if error:
                    unavailable.add(error)
                else:
                    results[key] = value
                if request_id:
                    self.ctx.rpc.notify("store.homeProgress", {"requestId": request_id, **progress()})
            return snapshot()
        finally:
            self._owned_holds -= 1
            if not self._owned_holds:
                self._owned_memo = None          # read afresh next time
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _ports(self) -> list[dict]:
        ports = self.ctx.library.providers.get("ports")
        return await ports.sections() if ports else []

    async def _installed_app_state(self) -> tuple[set[str], set[str], set[str]]:
        """Return (installed_flatpak_ids, installed_android_pkgs, recipe_game_flatpak_ids)."""
        try:
            recipe_games = {r.flatpak for r in recipes.load_flatpaks().values() if r.flatpak}
        except Exception:
            recipe_games = set()
        installed_flatpaks: set[str] = set()
        installed_apks: set[str] = set()
        library = getattr(self.ctx, "library", None)
        providers = getattr(library, "providers", None) or {}
        fp = providers.get("flatpak")
        if fp is not None and hasattr(fp, "_installed_apps"):
            try:
                installed_flatpaks = set((await fp._installed_apps()).keys())
            except Exception:
                log.debug("flatpak installed lookup skipped", exc_info=True)
        db = getattr(self.ctx, "db", None)
        if db is not None and hasattr(db, "games"):
            try:
                for g in db.games():
                    if g.get("installed"):
                        if g.get("provider") == "flatpak":
                            installed_flatpaks.add(str(g.get("key") or ""))
                        elif g.get("provider") == "android":
                            installed_apks.add(str(g.get("key") or ""))
            except Exception:
                log.debug("db installed app lookup skipped", exc_info=True)
        return installed_flatpaks, installed_apks, recipe_games

    async def _flathub_popular(self, installed_ids: set[str], exclude_ids: set[str]) -> list[dict[str, Any]]:
        http = getattr(self, "flathub", None)
        data = await self._get(http, FLATHUB_POPULAR) if http is not None else None
        hits = (data.get("hits") or []) if isinstance(data, dict) else []
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for hit in hits:
            if not isinstance(hit, dict):
                continue
            aid = str(hit.get("app_id") or "").strip()
            if not aid or aid in exclude_ids or aid in seen:
                continue
            cats = hit.get("categories") or []
            if any(str(c).casefold() == "game" for c in cats if isinstance(c, str)):
                continue
            seen.add(aid)
            category = str(cats[0]) if cats and isinstance(cats[0], str) else "App"
            out.append(_flatpak_app_item(
                aid,
                str(hit.get("name") or aid.rsplit(".", 1)[-1]),
                str(hit.get("summary") or ""),
                category,
                str(hit.get("icon") or ""),
                aid in installed_ids,
            ))
        return out or _curated_flatpaks(installed_ids, exclude_ids)

    async def _flathub_search(self, query: str, installed_ids: set[str], exclude_ids: set[str]) -> list[dict[str, Any]]:
        http = getattr(self, "flathub", None)
        data = None
        if http is not None:
            payload = json.dumps({"query": query, "filters": []}).encode("utf-8")
            try:
                data = await asyncio.to_thread(
                    http.call,
                    FLATHUB_SEARCH,
                    headers={"Content-Type": "application/json"},
                    data=payload,
                    method="POST",
                )
            except Exception as err:
                log.warning("flathub search failed: %s", err)
                data = None
        hits = (data.get("hits") or []) if isinstance(data, dict) else []
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for hit in hits[:16]:
            if not isinstance(hit, dict):
                continue
            aid = str(hit.get("app_id") or "").strip()
            if not aid or aid in exclude_ids or aid in seen:
                continue
            cats = hit.get("categories") or []
            if any(str(c).casefold() == "game" for c in cats if isinstance(c, str)):
                continue
            seen.add(aid)
            category = str(cats[0]) if cats and isinstance(cats[0], str) else "App"
            out.append(_flatpak_app_item(
                aid,
                str(hit.get("name") or aid.rsplit(".", 1)[-1]),
                str(hit.get("summary") or ""),
                category,
                str(hit.get("icon") or ""),
                aid in installed_ids,
            ))
        for fallback in _curated_flatpaks(installed_ids, exclude_ids, query):
            if fallback["id"] not in seen:
                seen.add(fallback["id"])
                out.append(fallback)
        return out

    async def _fdroid_search(self, query: str, installed_pkgs: set[str]) -> list[dict[str, Any]]:
        http = getattr(self, "fdroid", None)
        data = None
        if http is not None:
            url = FDROID_SEARCH.format(urllib.parse.quote(query))
            data = await self._get(http, url)
        apps = (data.get("apps") or []) if isinstance(data, dict) else []
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item_data in apps[:12]:
            if not isinstance(item_data, dict):
                continue
            page_url = str(item_data.get("url") or "")
            pkg = _extract_fdroid_package(page_url)
            if not pkg or pkg in seen:
                continue
            seen.add(pkg)
            out.append(_apk_app_item(
                pkg,
                str(item_data.get("name") or pkg),
                str(item_data.get("summary") or ""),
                "Android",
                str(item_data.get("icon") or ""),
                FDROID_PAGE.format(pkg),
                pkg in installed_pkgs,
            ))
        for curated in _curated_apks(installed_pkgs, query):
            if curated["packageName"] not in seen:
                seen.add(curated["packageName"])
                out.append(curated)
        return out

    async def _apps_home(self) -> list[dict[str, Any]]:
        installed_flatpaks, installed_apks, recipe_games = await self._installed_app_state()
        flatpaks = await self._flathub_popular(installed_flatpaks, recipe_games)
        apks = _curated_apks(installed_apks)
        return flatpaks + apks

    async def _apps_search(self, query: str) -> list[dict[str, Any]]:
        if len(query.strip()) < 2:
            return []
        installed_flatpaks, installed_apks, recipe_games = await self._installed_app_state()
        flatpaks, apks = await asyncio.gather(
            self._flathub_search(query, installed_flatpaks, recipe_games),
            self._fdroid_search(query, installed_apks),
            return_exceptions=True,
        )
        out: list[dict[str, Any]] = []
        if isinstance(flatpaks, list):
            out.extend(flatpaks)
        if isinstance(apks, list):
            out.extend(apks)
        return out

    async def _resolve_apk_url(self, url: str, package_name: str = "") -> str:
        clean = str(url or "").strip()
        if not clean.startswith("https://"):
            raise RpcError("APK download URL must use HTTPS.")
        pkg = _extract_fdroid_package(clean) or (package_name.strip() if _ANDROID_PKG_RE.fullmatch(package_name.strip()) else "")
        if pkg and clean.startswith("https://f-droid.org/") and not clean.lower().endswith(".apk"):
            http = getattr(self, "fdroid", None)
            meta = await self._get(http, FDROID_API_PACKAGE.format(pkg)) if http is not None else None
            ver = meta.get("suggestedVersionCode") if isinstance(meta, dict) else None
            if not ver:
                raise RpcError(f"Could not resolve latest F-Droid APK for {pkg}.")
            return FDROID_REPO.format(f"{pkg}_{int(ver)}.apk")
        return clean

    async def rpc_install_apk(self, url: str, title: str = "", package_name: str = "") -> dict[str, Any]:
        """Download an official HTTPS APK and pass it to the Android provider."""
        library = getattr(self.ctx, "library", None)
        providers = getattr(library, "providers", None) or {}
        android = providers.get("android")
        if android is None:
            raise RpcError("Android support is not available.")
        download_url = await self._resolve_apk_url(url, package_name)
        if hasattr(android, "rpc_install_remote"):
            return await android.rpc_install_remote(
                url=download_url,
                title=title or package_name,
                package_name=package_name,
            )

        def _download(dest: Path) -> None:
            req = urllib.request.Request(download_url, headers={"User-Agent": USER_AGENT})
            total = 0
            try:
                with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as out:
                    first = resp.read(65536)
                    if not first.startswith(b"PK"):
                        raise RpcError("Downloaded file is not a valid APK package.")
                    total += len(first)
                    out.write(first)
                    while chunk := resp.read(65536):
                        total += len(chunk)
                        if total > MAX_APK_BYTES:
                            raise RpcError("APK file exceeds the maximum supported size.")
                        out.write(chunk)
            except RpcError:
                raise
            except (OSError, urllib.error.URLError) as err:
                raise RpcError(f"Could not download APK for {title or package_name or 'app'}: {err}") from None

        with tempfile.TemporaryDirectory(prefix="mudos-apk-") as work:
            apk_path = Path(work) / "app.apk"
            await asyncio.to_thread(_download, apk_path)
            return await android.rpc_install_apk(str(apk_path))

    async def rpc_search(self, query: str) -> dict:
        query = query.strip()
        if not query:
            return {"items": []}

        async def make() -> list[dict]:
            steam, gog = await asyncio.gather(self._steam_search(query),
                                              self._gog(query=f"like:{query}", order="desc:score"))
            return merge(steam + gog)
        ports = self.ctx.library.providers.get("ports")
        app_task = self._cached("search", f"apps:{query.lower()}", lambda: self._apps_search(query)) if len(query) >= 2 else asyncio.sleep(0, [])
        port_hits, items, app_hits = await asyncio.gather(
            ports.search(query) if ports else asyncio.sleep(0, []),
            self._cached("search", f"{self.country}:{query.lower()}", make),
            app_task,
            return_exceptions=True,
        )
        port_hits = port_hits if isinstance(port_hits, list) else []
        app_hits = app_hits if isinstance(app_hits, list) else []
        if isinstance(items, BaseException):
            if not port_hits and not app_hits:
                raise items
            items = []
        return {"items": port_hits + self._mark_owned([dict(i) for i in self._suitable(items)]) + app_hits}

    async def rpc_media(self, game_id: str) -> dict:
        """A library game's screenshots for its page (F22), fetched when the
        page opens: the store's own (Steam, GOG; public, no keys), else
        Steam's for the same title, else IGDB's (with the player's keys)."""
        game = self.ctx.db.game(game_id)
        if not game:
            return {"screenshots": []}

        async def make() -> dict:
            provider, _, own = game_id.partition(":")
            shots: list[str] = []
            trailer = ""
            if provider == "steam":
                details = await self._steam_details(own) or {}
                shots = details.get("screenshots") or []
                trailer = details.get("trailer", "")
            elif provider == "gog":
                shots = (await self._gog_details(own) or {}).get("screenshots") or []
            meta = game.get("meta") or {}
            gid = meta.get("igdbId") or (game["extra"].get("info") or {}).get("igdbId") or 0
            if not shots and gid and (igdb := self._igdb_client()):
                try:
                    rows = await asyncio.to_thread(
                        igdb.query, "screenshots", f"fields image_id; where game = {int(gid)}; limit 8;")
                    shots = [IGDB_IMAGE.format(size="t_1080p", id=r["image_id"]) for r in rows if r.get("image_id")]
                except Exception as err:  # noqa: BLE001
                    log.warning("IGDB screenshots for %s: %s", game_id, err)
            # A PC game from another store is usually on Steam too.
            if (not shots and provider not in ("steam", "romm", "flatpak")
                    and (m := best_match(game["title"], await self._steam_search(game["title"]), key="title"))):
                shots = (await self._steam_details(m["offers"][0]["id"]) or {}).get("screenshots") or []
            return {"screenshots": shots[:8], "trailer": trailer}
        return await self._cached("media", game_id, make)

    async def rpc_trailer(self, game_id: str) -> str:
        """Remux the first 30 seconds on demand. Loop locally, without
        reopening a stream, decoding audio or transcoding on the console."""
        url = (await self.rpc_media(game_id)).get("trailer") or ""
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith((".steamstatic.com", ".akamaihd.net")):
            return ""
        folder = self.ctx.paths.runtime / "mudos-trailers"
        async with self._clip_lock:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            target = folder / (hashlib.sha256(url.encode()).hexdigest() + ".mkv")
            if target.exists():
                return target.as_uri()
            try:
                with tempfile.TemporaryDirectory(dir=folder) as work:
                    temp = Path(work) / "clip.mkv"
                    await procutil.run(["ffmpeg", "-v", "error", "-nostdin", "-user_agent", "mudos",
                                        "-protocol_whitelist", "https,tls,tcp,crypto", "-i", url,
                                        "-map", "0:v:0", "-an", "-c:v", "copy", "-t", "30", "-fs", "16000000",
                                        str(temp)], timeout=40)
                    if temp.stat().st_size < 1024:
                        return ""
                    temp.replace(target)
                for old in sorted(folder.glob("*.mkv"), key=lambda p: p.stat().st_mtime)[:-3]:
                    old.unlink(missing_ok=True)
                return target.as_uri()
            except (OSError, procutil.CommandError):
                log.warning("Could not prepare a store trailer")
                return ""

    async def rpc_game(self, title: str, offers: list | None = None, art: dict | None = None) -> dict:
        """A game's page: every store that sells it, with its price, and what it is."""
        offers = [o for o in (offers or []) if not (o.get("freeToKeep") and _is_expired(o.get("until")))]

        async def make() -> dict:
            have = {o["store"]: o for o in offers}
            steam_hits, gog_hits = await asyncio.gather(
                self._steam_search(title) if "steam" not in have else asyncio.sleep(0, []),
                self._gog(query=f"like:{title}", order="desc:score") if "gog" not in have else asyncio.sleep(0, []))
            extra_art: dict = {}
            for hits in (steam_hits, gog_hits):
                m = best_match(title, hits, key="title")
                if m:
                    have.setdefault(m["offers"][0]["store"], m["offers"][0])
                    for k, v in m["art"].items():
                        extra_art.setdefault(k, v)
            info: dict = {}
            if "steam" in have:
                d = await self._steam_details(have["steam"]["id"])
                if d:
                    # Steam's own page has the current price; keep a known Epic promo as it is.
                    have["steam"] = d.pop("offer")
                    info = d
            if not info.get("summary") and "gog" in have:
                info = {**await self._gog_details(have["gog"]["id"]), **{k: v for k, v in info.items() if v}}
            if "epic" not in have and (link := await self._epic_link(list(have.values()))):
                have["epic"] = link
            ordered = sorted(have.values(), key=lambda o: (o["cents"] < 0, o["cents"], STORES.index(o["store"])))
            raw_trailer = info.get("trailer", "")
            info["trailer"] = raw_trailer if _is_direct_trailer(raw_trailer) else ""
            return {"offers": ordered, "art": extra_art, **info}

        def game_expiry(value: dict, now: float) -> float | None:
            bounds = [
                ts.timestamp()
                for o in value.get("offers") or []
                if o.get("freeToKeep") and (ts := _parse_utc(o.get("until"))) is not None and ts.timestamp() > now
            ]
            return min(bounds) if bounds else None

        key = f"{self.country}:{norm_loose(title)}"
        hit = self._cache.get(f"game:{key}")
        force = bool(
            hit and any(o.get("freeToKeep") and _is_expired(o.get("until")) for o in (hit[1] or {}).get("offers") or [])
        )
        page = await self._cached("game", key, make, force=force, expires_at_fn=game_expiry)
        result = item(title, page["offers"], {**page["art"], **(art or {})},
                      **{k: v for k, v in page.items() if k not in ("offers", "art")})
        return self._mark_owned([result])[0]
