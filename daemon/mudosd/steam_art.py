"""Where Steam really keeps a game's pictures.

Older games have theirs at addresses anyone can guess (apps/<id>/library_600x900.jpg).
Newer ones have them in folders named after the picture's hash, which only
Steam can say: IStoreBrowseService/GetItems, many games a request, no key and
no sign-in. A game it does not answer for keeps the guess."""

from __future__ import annotations

import json
import logging
import time
import urllib.parse
from collections.abc import Iterable
from pathlib import Path
from typing import Any

log = logging.getLogger("mudosd.steam_art")

BASE = "https://shared.steamstatic.com/store_item_assets/"
GUESS = BASE + "steam/apps/{}/{}"
API = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/?input_json="
CHUNK = 100
ADULTS_ONLY = 3         # Steam's content descriptor "Adult Only Sexual Content"
FRESH = 30 * 86400          # a picture may be replaced: asked again after this
# Ours: Steam's names for it, the best first.
KINDS = {"cover": ("library_capsule_2x", "library_capsule"), "hero": ("library_hero",),
         "wide": ("header_2x", "header")}


def guess(app: Any) -> dict[str, str]:
    """The addresses of a game's pictures where nearly every older one has them."""
    return {"cover": GUESS.format(app, "library_600x900.jpg"), "hero": GUESS.format(app, "library_hero.jpg"),
            "wide": GUESS.format(app, "header.jpg")}


def from_assets(assets: Any) -> dict[str, str]:
    """{cover, hero, wide} from a store item's "assets"; what it lacks is left out."""
    form = assets.get("asset_url_format") if isinstance(assets, dict) else None
    if not isinstance(form, str) or "${FILENAME}" not in form:
        return {}
    out = {}
    for kind, names in KINDS.items():
        name = next((assets[n] for n in names if isinstance(assets.get(n), str) and assets[n]), "")
        if name:
            out[kind] = BASE + form.replace("${FILENAME}", name)
    return out


def ask(http: Any, apps: Iterable[Any], adult: set[str] | None = None) -> dict[str, dict[str, str]]:
    """Blocking: {app: art} for the games Steam has pictures of. `http` is a
    metadata.Http; what it raises is the caller's. The adults-only ones go in `adult`."""
    wanted = list(dict.fromkeys(str(a) for a in apps if str(a).isdecimal()))
    found: dict[str, dict[str, str]] = {}
    for i in range(0, len(wanted), CHUNK):
        query = {"ids": [{"appid": int(a)} for a in wanted[i:i + CHUNK]],
                 "context": {"language": "english", "country_code": "US"}, "data_request": {"include_assets": True}}
        reply = http.call(API + urllib.parse.quote(json.dumps(query, separators=(",", ":"))), headers={}) or {}
        for row in (reply.get("response") or {}).get("store_items") or []:
            if not isinstance(row, dict):
                continue
            if adult is not None and ADULTS_ONLY in (row.get("content_descriptorids") or []):
                adult.add(str(row.get("appid")))
            if art := from_assets(row.get("assets")):
                found[str(row.get("appid"))] = art
    return found


class SteamArt:
    """The answers, kept in steam-art.json: {app: {art, t}}."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            known = json.loads(path.read_text())
        except (OSError, ValueError):
            known = {}
        self.known: dict[str, dict] = known if isinstance(known, dict) else {}

    def of(self, app: Any) -> dict[str, str]:
        return (self.known.get(str(app)) or {}).get("art") or {}

    def unknown(self, apps: Iterable[Any]) -> list[str]:
        now = time.time()
        return [a for a in map(str, apps) if now - (self.known.get(a) or {}).get("t", 0) > FRESH]

    def learn(self, http: Any, apps: list[str]) -> bool:
        """Blocking: ask for these and keep the answers (none, too: not asked
        again till later). True when any address is new."""
        changed = False
        for i in range(0, len(apps), CHUNK):
            part = apps[i:i + CHUNK]
            found = ask(http, part)
            for app in part:
                art = found.get(app) or self.of(app)
                changed |= art != self.of(app)
                self.known[app] = {"art": art, "t": time.time()}
        try:
            self.path.write_text(json.dumps(self.known))
        except OSError as err:
            log.warning("could not keep Steam's artwork addresses: %s", err)
        return changed
