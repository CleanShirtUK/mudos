"""Running Windows games: every store uses umu-launcher (Proton outside Steam).

One prefix per game under ``~/Games/prefixes/<provider>-<key>``. umu identifies
the game through its database (store + store id → UMU id) so protonfixes apply;
unknown games run with ``umu-default``. umu downloads UMU-Proton itself the
first time it is needed.
"""

from __future__ import annotations

import asyncio
import os
import json
import logging
import re
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger("mudosd.windows")

UMU_API = "https://umu.openwinecomponents.org/umu_api.php?store={store}&codename={codename}"
_umu_ids: dict[tuple[str, str], str] = {}


def umu_run() -> str:
    return shutil.which("umu-run") or ""


def proton_dir(home: Path) -> Path | None:
    """The newest UMU-Proton umu has downloaded (shared by every store)."""
    tools = home / ".local/share/Steam/compatibilitytools.d"
    found = sorted(tools.glob("UMU-Proton-*"), key=lambda p: p.stat().st_mtime) if tools.is_dir() else []
    return found[-1] if found else None


async def ensure_proton(home: Path, games_root: Path) -> Path | None:
    """Make umu fetch UMU-Proton and its runtime if it never has (first boot)."""
    if (found := proton_dir(home)) or not umu_run():
        return found
    log.info("bootstrapping UMU-Proton")
    prefix = prefix_for(games_root, "umu", "bootstrap")
    proc = await asyncio.create_subprocess_exec(
        umu_run(), "wineboot", "-u",
        env={**os.environ, "WINEPREFIX": str(prefix), "GAMEID": "umu-default",
             "PROTON_VERB": "run"},
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(proc.wait(), 1800)
    except asyncio.TimeoutError:
        proc.kill()
    return proton_dir(home)


def prefix_for(games_root: Path, provider: str, key: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)
    path = games_root / "prefixes" / f"{provider}-{safe}"
    path.mkdir(parents=True, exist_ok=True)
    return path


async def umu_env(store: str, codename: str, prefix: Path) -> dict[str, str]:
    """Environment for umu-run: prefix, game identity for protonfixes."""
    return {
        "WINEPREFIX": str(prefix),
        "GAMEID": await umu_id(store, codename),
        "STORE": store,
        # Keep Proton's own logs out of the journal unless asked for.
        "PROTON_LOG": "0",
    }


async def umu_id(store: str, codename: str) -> str:
    key = (store, codename)
    if key not in _umu_ids:
        _umu_ids[key] = await asyncio.to_thread(_lookup, store, codename) or "umu-default"
    return _umu_ids[key]


def _lookup(store: str, codename: str) -> str:
    url = UMU_API.format(store=urllib.parse.quote(store), codename=urllib.parse.quote(codename))
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "mudos"}),
                                    timeout=5) as resp:
            rows = json.load(resp)
    except Exception as err:  # noqa: BLE001 - offline or API down: run without fixes
        log.info("umu lookup for %s/%s failed: %s", store, codename, err)
        return ""
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        return str(rows[0].get("umu_id") or "")
    return ""


# ---- download progress shared by legendary and gogdl -------------------------
# legendary: "= Progress: 12.34% (12/345), Running for 00:00:05, ETA: 00:01:00"
# gogdl:     "= Progress: 12.34 1234/56789, Running for: 00:00:05, ETA: 00:01:00"
_PROGRESS = re.compile(r"=\s*Progress:\s*([\d.]+)")
_DOWNLOADED = re.compile(r"=\s*Downloaded:\s*([\d.]+)\s*MiB")
_SPEED = re.compile(r"\+\s*Download\s*-\s*([\d.]+)\s*MiB/s")


def parse_progress(line: str) -> dict:
    """Pull job fields out of a legendary/gogdl progress line ({} if none)."""
    if m := _PROGRESS.search(line):
        return {"progress": min(1.0, float(m.group(1)) / 100), "stage": "Downloading"}
    if m := _DOWNLOADED.search(line):
        return {"downloaded": int(float(m.group(1)) * 1024 * 1024)}
    if m := _SPEED.search(line):
        return {"rate": float(m.group(1)) * 1024 * 1024}
    return {}
