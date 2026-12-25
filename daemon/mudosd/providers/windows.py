"""Running Windows games: every store uses umu-launcher (Proton outside Steam).

One prefix per game under ``~/Games/prefixes/<provider>-<key>``. umu identifies
the game through its database (store + store id → UMU id) so protonfixes apply;
unknown games run with ``umu-default``.

The Proton used is GE-Proton, not umu's default UMU-Proton: Valve's build
replaces any video it cannot transcode (cutscenes, intros) with a test
pattern, a step done by Steam's own servers that games from other stores
never get. GE-Proton plays them with its own codecs and carries the same
fixes otherwise. umu downloads it the first time it is needed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

from .. import procutil, web_links

log = logging.getLogger("mudosd.windows")

UMU_API = "https://umu.openwinecomponents.org/umu_api.php?store={store}&codename={codename}"
_umu_ids: dict[tuple[str, str], str] = {}
_fetching = asyncio.Lock()     # one Proton download at a time: a launch waits for Downloads' own


def umu_run() -> str:
    return shutil.which("umu-run") or ""


PROTON = "GE-Proton"   # umu's name for "the newest GE-Proton"


def proton_dir(home: Path) -> Path | None:
    """The newest GE-Proton umu has downloaded (shared by every store)."""
    tools = home / ".local/share/Steam/compatibilitytools.d"
    found = sorted(tools.glob("GE-Proton*"), key=lambda p: p.stat().st_mtime) if tools.is_dir() else []
    return found[-1] if found else None


def proton_path(home: Path) -> str:
    """PROTONPATH for umu: the installed GE-Proton, so a launch never waits on
    a release check; umu's keyword (download it) only if there is none yet."""
    found = proton_dir(home)
    return str(found) if found else PROTON


async def ensure_proton(home: Path, games_root: Path) -> Path | None:
    """Make umu fetch GE-Proton and its runtime if it never has (first boot)."""
    async with _fetching:
        return await _fetch_proton(home, games_root)


async def _kill_and_wait(proc: asyncio.subprocess.Process, wait_task: asyncio.Task[int]) -> bool:
    """Kill ``proc`` if still running and wait for ``wait_task`` across repeated cancellations."""
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
    cancelled = False
    while not wait_task.done():
        try:
            await asyncio.shield(wait_task)
        except asyncio.CancelledError:
            cancelled = True
    wait_task.result()
    return cancelled


async def _fetch_proton(home: Path, games_root: Path) -> Path | None:
    if (found := proton_dir(home)) or not umu_run():
        return found
    log.info("bootstrapping GE-Proton")
    prefix = prefix_for(games_root, "umu", "bootstrap")
    proc = await asyncio.create_subprocess_exec(
        umu_run(), "wineboot", "-u",
        env={**os.environ, "WINEPREFIX": str(prefix), "GAMEID": "umu-default",
             "PROTONPATH": PROTON, "PROTON_VERB": "run"},
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    wait_task = asyncio.create_task(proc.wait())
    try:
        await asyncio.wait_for(asyncio.shield(wait_task), 1800)
    except TimeoutError:
        if await _kill_and_wait(proc, wait_task):
            raise asyncio.CancelledError from None
    except BaseException:
        await _kill_and_wait(proc, wait_task)
        raise
    return proton_dir(home)


def prefix_path(games_root: Path, provider: str, key: str) -> Path:
    """Where a game's Wine prefix is, without making it."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)
    return games_root / "prefixes" / f"{provider}-{safe}"


def prefix_for(games_root: Path, provider: str, key: str) -> Path:
    path = prefix_path(games_root, provider, key)
    path.mkdir(parents=True, exist_ok=True)
    return path


async def umu_env(store: str, codename: str, prefix: Path) -> dict[str, str]:
    """Environment for umu-run: prefix, game identity for protonfixes."""
    return {
        "WINEPREFIX": str(prefix),
        "GAMEID": await umu_id(store, codename),
        "STORE": store,
        "PROTONPATH": proton_path(Path.home()),
        # Keep Proton's own logs out of the journal unless asked for.
        "PROTON_LOG": "0",
    }


async def umu_id(store: str, codename: str) -> str:
    key = (store, codename)
    if key not in _umu_ids:
        _umu_ids[key] = await asyncio.to_thread(_lookup, store, codename) or "umu-default"
    return _umu_ids[key]


def _lookup_local_csv(store: str, codename: str) -> str:
    """Check GE-Proton's bundled umu-database.csv first (instant, works offline)."""
    import csv
    pdir = proton_dir(Path.home())
    if not pdir:
        return ""
    csv_path = pdir / "protonfixes" / "umu-database.csv"
    if not csv_path.is_file():
        return ""
    want_store = store.lower()
    want_code = codename.lower()
    try:
        with csv_path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh):
                if (row.get("STORE") or "").strip().lower() == want_store and (row.get("CODENAME") or "").strip().lower() == want_code:
                    uid = (row.get("UMU_ID") or "").strip()
                    if uid:
                        return uid
    except OSError:
        pass
    return ""


def _lookup(store: str, codename: str) -> str:
    if local := _lookup_local_csv(store, codename):
        return local
    url = UMU_API.format(store=urllib.parse.quote(store), codename=urllib.parse.quote(codename))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Mudos/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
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


# ---- links a game opens ------------------------------------------------------
# A Windows game that opens a web page (Epic's account portal sign-in, a store
# page, a "link your account" prompt) asks Wine's browser, and there is none
# on the console. Every prefix gets a handler instead that drops the URL in a
# spool directory; the launcher shows it on the console while the game runs,
# signed in where a store we hold a session for owns the page.
async def prepare_prefix(home: Path, prefix: Path, env: dict[str, str]) -> None:
    """Point the prefix's browser at the console link handler, once.

    Done through umu's own regedit before launch, since wineserver rewrites
    the registry files on exit. Refresh the shared handler for old prefixes.
    """
    handler = web_links.url_handler(home)
    marker = prefix / ".mudos-links"
    if not umu_run():
        return
    user_reg = prefix / "pfx/user.reg" if (prefix / "pfx").is_dir() else prefix / "user.reg"
    if marker.exists() and user_reg.exists() and str(handler) in user_reg.read_text(errors="replace"):
        return
    prefix.mkdir(parents=True, exist_ok=True)
    reg = prefix / "mudos-links.reg"
    reg.write_text("REGEDIT4\n\n[HKEY_CURRENT_USER\\Software\\Wine\\WineBrowser]\n"
                   f'"Browsers"="{handler}"\n')
    try:
        await procutil.run([umu_run(), "regedit", "Z:" + str(reg).replace("/", "\\")],
                           env={**env, "WINEPREFIX": str(prefix), "PROTON_VERB": "run"},
                           cwd=str(prefix), timeout=900)
    except (OSError, procutil.CommandError) as err:
        log.warning("could not register the browser in %s: %s", prefix, err)
    user_reg = prefix / "pfx/user.reg" if (prefix / "pfx").is_dir() else prefix / "user.reg"
    if user_reg.exists() and str(handler) in user_reg.read_text(errors="replace"):
        marker.touch()
    else:
        log.warning("could not set the link handler in %s", prefix)


GALAXY_SERVICE = Path("/usr/lib/mudos/comet/GalaxyCommunication.exe")


async def prepare_galaxy(prefix: Path, env: dict[str, str]) -> None:
    """GOG Galaxy's service, registered in the prefix as Comet's stand-in:
    some games' Galaxy library only talks to Comet once that service exists
    (as ``sc create GalaxyCommunication`` would). Once per prefix."""
    marker = prefix / ".mudos-galaxy"
    if marker.exists() or not umu_run() or not GALAXY_SERVICE.is_file():
        return
    drive = (prefix / "pfx" if (prefix / "pfx").is_dir() else prefix) / "drive_c"
    target = drive / "ProgramData/GOG.com/Galaxy/redists/GalaxyCommunication.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(GALAXY_SERVICE, target)
    reg = prefix / "mudos-galaxy.reg"
    reg.write_text("REGEDIT4\n\n[HKEY_LOCAL_MACHINE\\System\\CurrentControlSet\\Services\\GalaxyCommunication]\n"
                   '"DisplayName"="GalaxyCommunication"\n'
                   '"ImagePath"="C:\\\\ProgramData\\\\GOG.com\\\\Galaxy\\\\redists\\\\GalaxyCommunication.exe"\n'
                   '"ObjectName"="LocalSystem"\n"Type"=dword:00000010\n"Start"=dword:00000003\n"ErrorControl"=dword:00000001\n')
    proc = await asyncio.create_subprocess_exec(
        umu_run(), "regedit", "Z:" + str(reg).replace("/", "\\"),
        env={**os.environ, **env, "WINEPREFIX": str(prefix), "PROTON_VERB": "run"},
        cwd=str(prefix), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(proc.wait(), 900)
    except TimeoutError:
        proc.kill()
    system_reg = drive.parent / "system.reg"
    if system_reg.exists() and "GalaxyCommunication" in system_reg.read_text(errors="replace"):
        marker.touch()
    else:
        log.warning("could not register GOG Galaxy's service in %s", prefix)
