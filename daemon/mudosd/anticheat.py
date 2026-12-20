"""Games whose anti-cheat blocks Linux, so the console can say so instead of
downloading something that will never start.

Source: AreWeAntiCheatYet's public list (Steam app ids and Epic namespaces),
cached for a week. Its "Broken"/"Denied" status is about online play, so
those titles get a warning (single-player usually still works); only games
that are online-only are refused outright (ONLINE_ONLY, by hand).

EA's Javelin anti-cheat ("EA anticheat" on AreWeAntiCheatYet) is different:
a Windows kernel driver the game will not start without, single-player
included. Those titles are refused before anyone downloads tens of GB, in
every store that sells them: Steam and Epic by id, and the EA app, Game Pass
(Xodus), Steam and Epic by title, from AreWeAntiCheatYet's names and a
curated list (EA_JAVELIN) for when its list is out of reach or has no ids.
A title with a community client (community_clients: skate. via ReSkate) is
told apart later, by the library: it is not dead, only its vanilla client.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import unicodedata
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

URL = "https://raw.githubusercontent.com/AreWeAntiCheatYet/AreWeAntiCheatYet/master/games.json"
MAX_AGE = 7 * 24 * 3600
BLOCKED = {"Broken", "Denied"}

# Online-only games whose anti-cheat shuts Linux out: nothing to play here.
# Fortnite runs on Linux only with Secure Boot, TPM 2.0 and an AVX-512 CPU
# (the BC250's Zen 2 has none).
ONLINE_ONLY = {
    "epic:fn": "Fortnite's anti-cheat needs Secure Boot, a TPM and an AVX-512 processor, "
               "which this console does not have.",
    "steam:1172470": "",   # Apex Legends
    "epic:cbd5b3d310a54b12bf3fe8c41994174f": "",   # Valorant
    "steam:578080": "",    # PUBG: Battlegrounds
    "steam:359550": "",    # Rainbow Six Siege
    "steam:1085660": "",   # Destiny 2
}


# Anti-cheats that refuse Linux outright: the game does not start at all.
KERNEL_ONLY = {"eaanticheat", "eajavelin", "eajavelinanticheat", "javelin", "javelinanticheat"}
JAVELIN = ("This game uses EA Javelin Anticheat, a Windows kernel driver it will not start without, "
           "so it cannot run on this console, not even single-player.")

# EA Javelin titles, curated: (title, Steam app id or ""). AreWeAntiCheatYet
# lists all of these as "EA anticheat" / Denied; several have no store ids
# there, and the EA app and Game Pass have none it knows. Editions match too
# ("Battlefield 2042 Gold Edition"); prefixes and sequels do not.
EA_JAVELIN: tuple[tuple[str, str], ...] = (
    ("Battlefield 1", "1238840"),
    ("Battlefield V", "1238810"),
    ("Battlefield 2042", "1517290"),
    ("Battlefield 6", "2807960"),
    ("Battlefield REDSEC", ""),
    ("EA SPORTS FC 24", "2195250"),
    ("EA SPORTS FC 25", "2669320"),
    ("EA SPORTS FC 26", ""),
    ("EA SPORTS FIFA 23", "1811260"),
    ("EA SPORTS Madden NFL 24", "2140330"),
    ("EA SPORTS Madden NFL 25", "2582560"),
    ("EA SPORTS Madden NFL 26", "3230400"),
    ("F1 24", "2488620"),
    ("F1 25", ""),
    ("EA SPORTS WRC", "1849250"),
    ("EA SPORTS WRC 24", ""),
    ("Plants vs. Zombies: Battle for Neighborville", "1262240"),
    ("Plants vs. Zombies Garden Warfare 2", ""),
    ("skate.", ""),
)
# Stores whose games are matched by title as well as by id.
BY_TITLE = {"steam", "epic", "ea", "xodus"}
_EDITION = re.compile(r"^(?:[a-z0-9]*edition|bundle|pack)?$")


def title_key(title: str) -> str:
    """A title as letters and digits only, without trademark signs or EA SPORTS."""
    t = (title or "").translate(str.maketrans("", "", "™®©")).casefold()
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if c.isalnum())
    return t.removeprefix("easports")


def _cheat_key(name: str) -> str:
    return "".join(c for c in name.casefold() if c.isalnum())


def kernel_only(entry: dict) -> bool:
    return any(_cheat_key(a) in KERNEL_ONLY for a in entry.get("anticheats") or [])


def _cheats(entry: dict) -> str:
    return " and ".join(entry.get("anticheats") or []) or "Its anti-cheat"


def _verb(entry: dict) -> str:
    return "block" if len(entry.get("anticheats") or []) > 1 else "blocks"


def _warning(entry: dict) -> str:
    return f"{_cheats(entry)} {_verb(entry)} online play on Linux. Single-player may still work."


def _blocked(entry: dict) -> str:
    return f"{_cheats(entry)} {_verb(entry)} this online-only game on Linux, so it cannot run on the console."


class AntiCheat:
    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self._table: dict | None = None
        self._lock = asyncio.Lock()

    async def table(self) -> dict:
        async with self._lock:
            if self._table is None or self._stale():
                self._table = await asyncio.to_thread(self._load)
            return self._table

    def _stale(self) -> bool:
        try:
            return time.time() - self.cache.stat().st_mtime > MAX_AGE
        except OSError:
            return True

    def _load(self) -> dict:
        data = None
        if self._stale():
            try:
                req = urllib.request.Request(URL, headers={"User-Agent": "mudos"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw = resp.read()
                data = json.loads(raw)
                self.cache.parent.mkdir(parents=True, exist_ok=True)
                self.cache.write_bytes(raw)
            except (OSError, ValueError) as err:
                log.info("anti-cheat list not updated: %s", err)
        if data is None:
            try:
                data = json.loads(self.cache.read_text())
            except (OSError, ValueError):
                data = []
        return build_table(data)


def build_table(data: list) -> dict[str, tuple[str, bool]]:
    """Store key -> (message, refused). Kernel-only anti-cheat titles are also
    under "title:<title_key>", for stores matched by title."""
    table: dict[str, tuple[str, bool]] = {}
    for entry in data if isinstance(data, list) else []:
        if not isinstance(entry, dict):
            continue
        ids = entry.get("storeIds") or {}
        keys = []
        if steam := ids.get("steam"):
            keys.append(f"steam:{steam}")
        if isinstance(ids.get("epic"), dict) and ids["epic"].get("namespace"):
            keys.append(f"epic:{ids['epic']['namespace']}")
        refused = entry.get("status") in BLOCKED and kernel_only(entry)
        if refused and (name := title_key(str(entry.get("name") or ""))):
            keys.append(f"title:{name}")
        for key in keys:
            if key in ONLINE_ONLY:
                table[key] = (ONLINE_ONLY[key] or _blocked(entry), True)
            elif refused:
                table[key] = (JAVELIN, True)
            elif entry.get("status") in BLOCKED:
                table[key] = (_warning(entry), False)
    for title, appid in EA_JAVELIN:
        for key in (f"title:{title_key(title)}", f"steam:{appid}" if appid else ""):
            if key and not (key in table and table[key][1]):
                table[key] = (JAVELIN, True)   # over a warning: it does not start at all
    for key, message in ONLINE_ONLY.items():
        if message and key not in table:
            table[key] = (message, True)
    return table


def _titles(table: dict) -> list[tuple[str, tuple[str, bool]]]:
    return [(key[len("title:"):], found) for key, found in table.items()
            if key.startswith("title:") and found[1]]


def by_title(title: str, table: dict, titles: list | None = None) -> tuple[str, bool] | None:
    """A refused title, the same or an edition of it (never a sequel or a
    longer name: "Skater XL" is not "skate.")."""
    name = title_key(title)
    if not name:
        return None
    if found := table.get(f"title:{name}"):
        return found
    for base, found in titles if titles is not None else _titles(table):
        if len(base) >= 4 and name.startswith(base) and _EDITION.match(name[len(base):]):
            return found
    return None


def key_for(provider: str, extra: dict) -> str:
    if provider == "steam" and extra.get("appId"):
        return f"steam:{extra['appId']}"
    if provider == "epic" and extra.get("namespace"):
        return f"epic:{extra['namespace']}"
    return ""


def annotate(provider: str, entries: list[dict], table: dict) -> None:
    """extra.unsupported for games that cannot run, extra.warning for games
    whose online play is blocked."""
    titles = _titles(table) if provider in BY_TITLE else []
    for entry in entries:
        extra = entry.setdefault("extra", {})
        found = table.get(key_for(provider, extra))
        if provider in BY_TITLE and not (found and found[1]):
            found = by_title(str(entry.get("title") or ""), table, titles) or found
        if found:
            message, refused = found
            extra["unsupported" if refused else "warning"] = message
            if refused:
                extra.pop("warning", None)
                extra["anticheat"] = "javelin" if message == JAVELIN else "blocked"
