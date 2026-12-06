"""Games whose anti-cheat blocks Linux, so the console can say so instead of
downloading something that will never start.

Source: AreWeAntiCheatYet's public list (Steam app ids and Epic namespaces),
cached for a week. Its "Broken"/"Denied" status is about online play, so
those titles get a warning (single-player usually still works); only games
that are online-only are refused outright (ONLINE_ONLY, by hand).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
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
    """Store key -> (message, refused)."""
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
        for key in keys:
            if key in ONLINE_ONLY:
                table[key] = (ONLINE_ONLY[key] or _blocked(entry), True)
            elif entry.get("status") in BLOCKED:
                table[key] = (_warning(entry), False)
    for key, message in ONLINE_ONLY.items():
        if message and key not in table:
            table[key] = (message, True)
    return table


def key_for(provider: str, extra: dict) -> str:
    if provider == "steam" and extra.get("appId"):
        return f"steam:{extra['appId']}"
    if provider == "epic" and extra.get("namespace"):
        return f"epic:{extra['namespace']}"
    return ""


def annotate(provider: str, entries: list[dict], table: dict) -> None:
    """extra.unsupported for games that cannot run, extra.warning for games
    whose online play is blocked."""
    for entry in entries:
        extra = entry.setdefault("extra", {})
        found = table.get(key_for(provider, extra))
        if found:
            message, refused = found
            extra["unsupported" if refused else "warning"] = message
