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
import datetime as dt
import hashlib
import logging
import re
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any

from . import procutil
from .metadata import IGDB_IMAGE, Http, Igdb, best_match, norm_loose

log = logging.getLogger(__name__)

STEAM = "https://store.steampowered.com/api/"
STEAM_ART = "https://shared.steamstatic.com/store_item_assets/steam/apps/{}/{}"
STEAM_PAGE = "https://store.steampowered.com/app/{}/"
GOG_CATALOG = "https://catalog.gog.com/v1/catalog"
GOG_PRODUCT = "https://api.gog.com/products/{}?expand=description,screenshots&locale=en-GB"
EPIC_FREE = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=en-GB&country={c}&allowCountries={c}"
EPIC_PAGE = "https://store.epicgames.com/en-GB/p/{}"
EPIC_FREE_PAGE = "https://store.epicgames.com/en-GB/free-games"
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
    return list(out.values())


def trailer_url(movies):
    for movie in movies:
        for url in ((movie.get("mp4") or {}).get("480"), movie.get("hls_h264"),
                    (movie.get("mp4") or {}).get("max"), (movie.get("webm") or {}).get("480"),
                    movie.get("dash_h264"), (movie.get("webm") or {}).get("max")):
            if isinstance(url, str) and url.startswith("https://"):
                return url
    return ""


class Store:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.steam = Http(0.35)
        self.gog = Http(0.2)
        self.epic = Http(0.5)
        self._clip_lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}
        self._igdb: Igdb | None = None
        self._igdb_keys: tuple[str, str] = ("", "")

    # ---- settings and helpers ------------------------------------------------
    @property
    def country(self) -> str:
        return str(self.ctx.db.setting("storeCountry", "GB") or "GB").upper()

    async def _cached(self, kind: str, key: str, make) -> Any:
        hit = self._cache.get(f"{kind}:{key}")
        if hit and time.time() - hit[0] < TTL[kind]:
            return hit[1]
        value = await make()
        self._cache[f"{kind}:{key}"] = (time.time(), value)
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
        if not all(keys):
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
        for g in self.ctx.db.games():
            store = g["provider"]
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
        # The un-hashed paths cover nearly every game; the API's own capsule
        # (hashed) is the fallback for the few that lack them.
        return {"cover": STEAM_ART.format(app, "library_600x900.jpg"),
                "hero": STEAM_ART.format(app, "library_hero.jpg"),
                "wide": wide or STEAM_ART.format(app, "header.jpg")}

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
        return item(p["title"], [offer("gog", p["id"], url, cents=cents, original=original, currency=cur)], art)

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
        today = dt.datetime.now(dt.UTC).isoformat()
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
            free_now = any(o["discountSetting"]["discountPercentage"] == 0 and o["startDate"] <= today <= o["endDate"] for o in cur)
            if free_now:
                end = max(o["endDate"] for o in cur)[:10]
                now_list.append(item(e["title"], [offer("epic", slug, page, cents=0, original=original,
                                                        currency=cur_code, until=end, free_now=True)], art))
            elif any(o["discountSetting"]["discountPercentage"] == 0 for o in up):
                start = min(o["startDate"] for o in up)[:10]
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
    async def rpc_home(self, request_id: str = "") -> dict:
        """Return each available shelf as its source completes, then the full view.

        Cache successful sources independently so retrying a failed source does
        not discard the shelves already available.
        """
        country = self.country
        sources = {
            "steam": ("Steam", self._steam_featured),
            "gog-deals": ("GOG", lambda: self._gog(required=True, discounted="eq:true")),
            "gog-new": ("GOG", lambda: self._gog(required=True, order="desc:releaseDate")),
            "gog-free": ("GOG", lambda: self._gog(required=True, price="between:0,0", productType="in:game")),
            "epic": ("Epic Games", self._epic_free),
            "ports": ("Native ports", self._ports),
        }
        results, unavailable = {}, set()

        async def fetch(key, name, make):
            try:
                value = await make() if key == "ports" else await self._cached("home", f"{country}:{key}", make)
                return key, value, ""
            except Exception:
                log.exception("store home %s", name)
                return key, None, name

        def snapshot():
            steam = results.get("steam", {})
            epic_now, epic_soon = results.get("epic", ([], []))
            deals = merge(steam.get("specials", []) + results.get("gog-deals", []))
            deals.sort(key=lambda it: -max((o["discount"] for o in it["offers"]), default=0))
            sections = [
                {"id": "free", "title": "Free to keep", "items": epic_now},
                {"id": "soon", "title": "Free soon", "items": epic_soon},
                {"id": "deals", "title": "Deals", "items": deals},
                {"id": "top", "title": "Top sellers", "items": merge(steam.get("top_sellers", []))},
                {"id": "new", "title": "New releases", "items": merge(steam.get("new_releases", []) + results.get("gog-new", []))},
                {"id": "f2p", "title": "Free to play", "items": results.get("gog-free", [])},
            ]
            for section in sections:
                section["items"] = self._mark_owned([dict(i) for i in section["items"]])
            ports = [s for s in results.get("ports", []) if s["id"] != "ports-ready"]
            return {"sections": ports + [s for s in sections if s["items"]], "unavailable": sorted(unavailable)}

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

    async def rpc_search(self, query: str) -> dict:
        query = query.strip()
        if not query:
            return {"items": []}

        async def make() -> list[dict]:
            steam, gog = await asyncio.gather(self._steam_search(query),
                                              self._gog(query=f"like:{query}", order="desc:score"))
            return merge(steam + gog)
        ports = self.ctx.library.providers.get("ports")
        port_hits, items = await asyncio.gather(ports.search(query) if ports else asyncio.sleep(0, []),
                                                self._cached("search", f"{self.country}:{query.lower()}", make),
                                                return_exceptions=True)
        port_hits = port_hits if isinstance(port_hits, list) else []
        if isinstance(items, BaseException):
            if not port_hits:
                raise items
            items = []
        return {"items": port_hits + self._mark_owned([dict(i) for i in items])}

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
        offers = list(offers or [])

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
            return {"offers": ordered, "art": extra_art, **info}
        key = f"{self.country}:{norm_loose(title)}"
        page = await self._cached("game", key, make)
        result = item(title, page["offers"], {**page["art"], **(art or {})},
                      **{k: v for k, v in page.items() if k not in ("offers", "art")})
        return self._mark_owned([result])[0]
