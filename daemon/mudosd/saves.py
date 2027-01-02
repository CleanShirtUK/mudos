"""Cloud saves: each game's own store cloud, RomM for emulated games.

  Steam   Steam Cloud, synced by Aurelia (or Valve's client) around every
          play. Nothing to do here but say what is in the cloud.
  Epic    legendary's sync-saves, on the game's cloud save folder (its
          Windows path, found inside the game's Wine prefix).
  GOG     gogdl's save-sync, on each location the game's GOG configuration
          names (only games with GOG cloud saves turned on).
  RomM    RetroArch's save files, through RomM's device sync (5.4+): the
          console is a device; saves pair on (game, slot) with the player's
          other devices, the "autosave" slot as theirs do.
  Home    Epic and GOG games with no cloud saves in their store: Ludusavi
          backs them up to the player's own server, when they have set one
          up (homesaves.py).

Before a game starts its saves come down; after it ends they go up. Before
anything comes down the save folder is copied aside (the last few are kept):
a sync can delete and overwrite, and a save is never worth losing to one.
A conflict (changed here and in the cloud since the last sync) is not
settled by guessing: the player picks a side (rpc_resolve).
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
import zlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import emulator_settings, procutil, profile_sync
from .homesaves import HomeSaves
from .jobs import CANT_SAVE
from .providers import windows
from .providers.base import ProviderError
from .providers.steam_desktop import STEAM_CANDIDATES, parse_vdf
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.saves")

KEEP_SNAPSHOTS = 5
GOG_BUILDS = "https://content-system.gog.com/products/{}/os/{}/builds?generation=2"
GOG_REMOTE_CONFIG = "https://remote-config.gog.com/components/galaxy_client/clients/{}?component_version=2.0.45"
RETRO_SAVES = {".srm", ".sav", ".mcr", ".eep", ".fla", ".sra", ".mpk", ".rtc", ".dsv"}
# Flycast's per-game memory cards: <game>.A1.bin (port A–D, slot 1–2).
VMU_SUFFIX = re.compile(r"\.[A-Da-d][12]\.bin")
MAIN_SAVES = (".srm", ".sav", ".mcr", ".dsv")


# Stores whose Windows games have a prefix each, Games/prefixes/<store>-<key>.
PREFIXED = ("epic", "gog", "local", "xodus")


def _retro_slot(suffix: str) -> str | None:
    """The RomM slot for a save file by what follows the game's name, or
    None if it isn't a save. The main save is "autosave"."""
    if VMU_SUFFIX.fullmatch(suffix):
        return "autosave" + suffix          # its case kept: Flycast looks for .A1.bin
    low = suffix.lower()
    if low not in RETRO_SAVES:
        return None
    return "autosave" if low in MAIN_SAVES else "autosave" + low


LAUNCHER_CLOUDS = {"steam": "Steam Cloud", "xodus": "Xbox Cloud", "xbox": "Xbox Cloud",
                   "ea": "EA", "ubisoft": "Ubisoft Connect", "battlenet": "Battle.net"}
SERVICE_NAMES = {**LAUNCHER_CLOUDS, "epic": "Epic Games", "gog": "GOG", "romm": "RomM",
                 "home": "your home server"}


def _steam_cache(root: Path, app: str) -> dict:
    """Read the current player's cache for display only. Prefix cleanup needs remote proof."""
    if not app.isdecimal():
        return {}

    def read(path: Path) -> dict:
        return parse_vdf(path.read_text(errors="replace"))

    userdata = root / "userdata"
    if not userdata.is_dir():
        return {}
    login = root / "config/loginusers.vdf"
    users = read(login).get("users", {}) if login.is_file() else {}
    user = next((sid for sid, info in users.items() if info.get("MostRecent") == "1"), "")
    if user.isdecimal():
        account = userdata / str(int(user) & 0xffffffff)
    else:
        accounts = [p for p in userdata.iterdir() if p.name.isdecimal()]
        if len(accounts) != 1:
            return {}
        account = accounts[0]

    config = account / "config/localconfig.vdf"
    if config.is_file():
        settings = read(config)
        for key in ("userlocalconfigstore", "software", "valve", "steam"):
            settings = {k.lower(): v for k, v in settings.items()}.get(key, {})
        apps = settings.get("apps", settings.get("Apps", {}))
        options = {k.lower(): v for k, v in apps.get(app, {}).items()}
        if options.get("cloudenabled") == "0" or options.get("clouddisabled") == "1":
            return {"state": "off", "at": 0}

    cache = account / app / "remotecache.vdf"
    if not cache.is_file():
        return {}
    entries = read(cache).get(app, {})
    files = [{k.lower(): v for k, v in entry.items()} for entry in entries.values() if isinstance(entry, dict)]
    if not files:
        return {"state": "empty", "at": 0, "files": 0, "message": ""}
    newest = 0
    status = "synced"
    for file in files:
        remote = int(file.get("remotetime") or 0)
        local = int(file.get("localtime") or 0)
        sync = file.get("syncstate", "").lower()
        if file.get("conflict") == "1" or sync == "conflict":
            status = "conflict"
        elif status != "conflict":
            pending = file.get("dirty") == "1" or sync not in ("", "1", "synced")
            if pending or ("remotetime" in file and local > remote):
                status = "unsynced"
        newest = max(newest, remote or int(file.get("time") or 0))
    return {"state": status, "at": newest, "files": len(files), "message": ""}


class UnknownDevice(ProviderError):
    """RomM does not know this console: installed anew, or another server."""


class NoCloud(ProviderError):
    """The game has no cloud saves with its store: nothing to sync, nothing to say."""


class NotKnown(ProviderError):
    """Ludusavi does not know where the game keeps its saves."""


class SyncConflict(Exception):
    """Saves changed both here and in the cloud since the last sync."""


def _set_stream_timeout(resp: Any, timeout_s: float) -> None:
    """Bound the socket timeout on ``resp`` so chunk headers cannot block past a deadline."""
    raw_sock = None
    for candidate in (
        resp,
        getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None),
        getattr(getattr(getattr(resp, "raw", None), "_connection", None), "sock", None),
        getattr(resp, "raw", None),
    ):
        setter = getattr(candidate, "settimeout", None)
        if callable(setter):
            raw_sock = setter
            break
    if raw_sock is not None:
        with contextlib.suppress(OSError, AttributeError, ValueError, TypeError):
            raw_sock(timeout_s)


def _http(url: str, data: bytes | None = None, headers: dict | None = None, method: str | None = None,
          raw: bool = False, timeout: float = 60) -> Any:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": "mudos", **(headers or {})},
                                     method=method)
    with urllib.request.urlopen(request, timeout=timeout) as r:
        body = r.read()
    return body if raw else (json.loads(body) if body else None)


_DEFAULT_HTTP = _http
_ROMM_DOWNLOAD_CHUNK = 65536
_ROMM_READ_TIMEOUT = 15.0
_ROMM_DOWNLOAD_DEADLINE = 120.0


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _size(paths: list[Path]) -> int:
    return sum(p.lstat().st_size for path in paths for p in (path, *path.rglob("*")))


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).isoformat()


def _when(text: str | None) -> float:
    if not text:
        return 0.0
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


def windows_dirs(drive_c: Path) -> dict[str, Path]:
    """The Windows folders saves live in, inside a prefix's drive C."""
    user = drive_c / "users" / "steamuser"
    return {"user": user, "documents": user / "Documents", "saved_games": user / "Saved Games",
            "roaming": user / "AppData" / "Roaming", "local": user / "AppData" / "Local",
            "locallow": user / "AppData" / "LocalLow", "public": drive_c / "users" / "Public",
            "programdata": drive_c / "ProgramData"}


def _save_suffix(filename: str, name: str) -> str | None:
    """The ``.<ext>`` tail when ``filename`` is ``<name>.<ext>``, ignoring case."""
    if len(filename) > len(name) and filename[len(name)] == "." and filename[:len(name)].lower() == name.lower():
        return filename[len(name):]
    return None


def _canonical_save_path(where: Path, name: str, suffix: str) -> Path:
    """Expected RetroArch filename for ``<name><suffix>`` (VMU suffix case kept)."""
    is_vmu = bool(VMU_SUFFIX.fullmatch(suffix))
    return where / (name + (suffix if is_vmu else suffix.lower()))


def _same_file(a: Path, b: Path) -> bool | None:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return None


def _can_safely_unlink_alias(alias: Path, kept: Path) -> bool:
    """True only when ``alias`` and ``kept`` are proven distinct files."""
    return alias.name != kept.name and alias.exists() and _same_file(alias, kept) is False


def _normalize_case_variants(paths: list[Path], canonical: Path) -> Path:
    """Rename or consolidate identical case variants of ``canonical`` safely.

    Callers must verify all ``paths`` share identical contents before calling.
    Only files whose lowercased name equals ``canonical.name.lower()`` are touched.
    """
    matching = [p for p in paths if p.name.lower() == canonical.name.lower()]
    if not matching:
        return paths[0]
    exact = next((p for p in matching if p.name == canonical.name), None)
    if exact is None:
        source = max(matching, key=lambda p: p.stat().st_mtime)
        if canonical.exists():
            # Case-insensitive filesystem: rename through a temp name so spelling updates.
            tmp = canonical.with_name(f".{canonical.name}.{uuid.uuid4().hex}.tmp")
            source.replace(tmp)
            tmp.replace(canonical)
        else:
            source.replace(canonical)
        exact = canonical
        matching = [p for p in matching if p != source]
    for extra in matching:
        if _can_safely_unlink_alias(extra, exact):
            extra.unlink()
    return exact


def _lift_core_sorted(where: Path, name: str) -> None:
    """Saves RetroArch put in a core's folder (saves/<content>/<core>/<game>.srm:
    its sort-by-core setting, on by default in 1.22, before the console turned
    it off) move up to saves/<content>/, where they are synced from and where
    RetroArch now reads them. Identical copies keep the newer; a newer copy that
    differs from the top-level save raises a conflict without deleting either."""
    if not where.is_dir():
        return
    for sub in (d for d in where.iterdir() if d.is_dir()):
        for path in sub.iterdir():
            suffix = _save_suffix(path.name, name)
            if suffix is None:
                continue
            if path.suffix.lower() not in RETRO_SAVES or not path.is_file():
                continue
            dest = _canonical_save_path(where, name, suffix)
            variants = [p for p in where.iterdir() if p.is_file() and p.name.lower() == dest.name.lower()]
            if not variants:
                path.replace(dest)
                log.info("save moved out of RetroArch's core folder: %s", dest)
                continue
            if len(variants) > 1:
                continue
            existing = variants[0]
            if existing.stat().st_mtime >= path.stat().st_mtime:
                continue
            if _md5(existing) != _md5(path):
                raise ProviderError(
                    f"This game has two different saves here, {existing.name} and {sub.name}/{path.name}. "
                    "Rename or delete the one you don't use, then sync again."
                )
            path.replace(dest)
            if _can_safely_unlink_alias(existing, dest):
                existing.unlink()
            log.info("save moved out of RetroArch's core folder: %s", dest)


def epic_save_path(folder: str, drive_c: Path, install: str, account: str) -> Path | None:
    """An Epic cloud save folder ({AppData}/../LocalLow/Maker/Game) in a prefix."""
    d = windows_dirs(drive_c)
    values = {"{appdata}": d["roaming"], "{localappdata}": d["local"], "{userdir}": d["documents"],
              "{userprofile}": d["user"], "{usersavedgames}": d["saved_games"], "{installdir}": Path(install),
              "{epicid}": account}
    path = folder.replace("\\", "/")
    for key, real in values.items():
        path = re.sub(re.escape(key), str(real).replace("\\", "\\\\"), path, flags=re.IGNORECASE)
    if "{" in path or not path.startswith("/"):
        return None
    return Path(os.path.normpath(path))


def gog_save_path(location: str, drive_c: Path, install: str) -> Path | None:
    """A GOG cloud save location (<?APPLICATION_DATA_LOCAL_LOW?>/Maker/Game)."""
    d = windows_dirs(drive_c)
    values = {"INSTALL": Path(install), "DOCUMENTS": d["documents"], "SAVED_GAMES": d["saved_games"],
              "APPLICATION_DATA_ROAMING": d["roaming"], "APPLICATION_DATA_LOCAL": d["local"],
              "APPLICATION_DATA_LOCAL_LOW": d["locallow"], "USER": d["user"]}
    path = re.sub(r"<\?(\w+)\?>", lambda m: str(values.get(m.group(1), m.group(0))), location.replace("\\", "/"))
    if "<?" in path or not path.startswith("/"):
        return None
    return Path(os.path.normpath(path))


def _drive_c(prefix: Path) -> Path:
    return (prefix / "pfx" if (prefix / "pfx").is_dir() else prefix) / "drive_c"


def _fingerprint(paths: list[Path]) -> str:
    """What these files and folders hold, "" for nothing. By content, not by
    date: a file can change and keep its date. OSError if one can't be read."""
    held = []
    for n, path in enumerate(paths):
        for f in sorted(path.rglob("*")) if path.is_dir() else [path] if path.is_file() else []:
            if f.is_file():
                held.append((n, str(f.relative_to(path)), _md5(f)))
    return hashlib.md5(json.dumps(held).encode()).hexdigest() if held else ""


class CloudSaves:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self._locks: dict[str, asyncio.Lock] = {}
        self._gog_cache: dict[str, list[dict]] = {}
        self.home = HomeSaves(ctx)
        self._home_lock = asyncio.Lock()

    # ---- what a game's saves are -------------------------------------------------
    def service(self, game: dict) -> str:
        """Where the game's saves go: its store's cloud, RomM, or (a store
        game with no cloud saves there) the player's home server."""
        if game["provider"] == "local":
            # A game the player added: no store cloud, Home Saves if set up.
            return "home" if self.home.on else ""
        store = self._store(game)
        if store in ("epic", "gog"):
            state = self._state(game["id"])
            if state.get("nocloud") or state.get("state") == "none" and "homeName" not in state:
                return "home" if self.home.on else ""
        return store

    def _store(self, game: dict) -> str:
        provider = game["provider"]
        if provider in LAUNCHER_CLOUDS and (game.get("extra") or {}).get("hasCloudSave") is False:
            return ""
        if provider in LAUNCHER_CLOUDS or provider in ("epic", "gog"):
            return provider
        if provider == "romm" and game["extra"].get("rom_id") and self._retroarch(game):
            return "romm"
        return ""

    def _retroarch(self, game: dict) -> bool:
        emulation = self.ctx.library.providers.get("emulation")
        system = getattr(emulation, "systems", {}).get(game["extra"].get("system", ""))
        return bool(system and getattr(system, "core", "") and not getattr(system, "flatpak", ""))

    def _state(self, game_id: str) -> dict:
        return self.ctx.db.setting(f"saves:{game_id}", {}) or {}

    def _set_state(self, game_id: str, **fields: Any) -> dict:
        state = {**self._state(game_id), **fields}
        try:
            self.ctx.db.set_setting(f"saves:{game_id}", state)
        except sqlite3.OperationalError as err:     # a full disk: the game must still start and end
            log.warning("%s: its save sync could not be written down: %s", game_id, err)
        self.ctx.rpc.notify("saves.changed", {"gameId": game_id, **self._public(game_id, state)})
        return state

    def _public(self, game_id: str, state: dict | None = None) -> dict:
        game = self.ctx.db.game(game_id)
        service = self.service(game) if game else ""
        state = self._state(game_id) if state is None else state
        lock = self._locks.get(game_id)
        automatic = service in LAUNCHER_CLOUDS
        if not automatic and state.get("state") == "syncing" and not (lock and lock.locked()):
            # The console went off during it: nothing is syncing now.
            state = {**state, "state": "error", "message": "The last sync did not finish."}
        if service == "home" and state.get("homeName") == "":
            service = ""          # Ludusavi does not know the game
        elif service == "home" and state.get("state") == "none":
            state = {**state, "state": "never", "message": ""}
        elif state.get("state") in ("none", "off"):
            service = ""          # found out: this game has no cloud saves
        synced_at = state.get("at") or state.get("lastUpload") or 0.0
        status = state.get("state") or ("synced" if synced_at else "never")
        if automatic and status == "never":
            status = "automatic"
        elif status == "never":
            status = "unsynced"
        if status == "synced" and not automatic and (state.get("homePending") or state.get("uploadOwed")):
            status = "unsynced"
        return {"supported": bool(service), "service": service, "serviceName": SERVICE_NAMES.get(service, ""),
                "automatic": bool(service) and automatic, "state": status if service else "off",
                "syncedAt": synced_at,
                "message": state.get("message", ""), "files": state.get("files", 0)}

    # ---- RPC -----------------------------------------------------------------------
    async def rpc_status(self, game_id: str) -> dict:
        game = self.ctx.db.game(game_id)
        if not game:
            raise RpcError(f"unknown game {game_id}", code=404)
        service = self.service(game)
        if service == "steam":
            return await self._steam_display(game)
        if service in LAUNCHER_CLOUDS:
            return self._launcher_cloud_status(game)
        if (service == "gog" or (service == "epic" and game["installed"])) and "state" not in self._state(game_id):
            # Whether it has cloud saves at all, before the first sync says so.
            try:
                if service == "gog":
                    has = game["extra"].get("platform", "windows") == "windows" and bool(await self._gog_locations(game))
                else:
                    info = await self.ctx.library.providers["epic"]._json(
                        "info", game["extra"]["appName"], "--json", "--offline", timeout=60)
                    has = bool(((info or {}).get("game") or {}).get("cloud_save_folder"))
            except Exception as err:  # noqa: BLE001 - unknown yet: found out at the first sync
                log.info("cloud saves of %s: %r", game_id, err)
                has = True
            if not has:
                self._set_state(game_id, nocloud=True, state="none", message="")
        if self.service(game) == "home" and "homeName" not in self._state(game_id):
            try:
                await self._home_name(game)
            except Exception as err:  # noqa: BLE001 - asked again at the first sync
                log.info("ludusavi find %s: %r", game_id, err)
        state = self._state(game_id)
        if self._check_local_dirty(game, state):
            state = {**state, "state": "unsynced", "message": "Local save changes pending upload"}
        return self._public(game_id, state)

    def _launcher_cloud_status(self, game: dict) -> dict:
        game_id = game["id"]
        state = self._state(game_id)
        if state.get("state") or state.get("at"):
            return self._public(game_id, state)
        service = self.service(game)
        files = 0
        if service in ("xodus", "xbox"):
            pid = str((game.get("extra") or {}).get("productId") or game.get("key") or game_id.partition(":")[2])
            try:
                prefix = windows.prefix_for(self.ctx.paths.games, game["provider"], pid)
                pkg_dir = prefix / "pfx/drive_c/users/steamuser/AppData/Local/Packages"
                if pkg_dir.is_dir():
                    files = sum(1 for p in pkg_dir.rglob("*") if p.is_file())
            except OSError:
                files = 0
        if files > 0:
            return self._public(game_id, {**state, "state": "unsynced", "at": 0, "files": files, "message": ""})
        return self._public(game_id, {**state, "state": "empty", "at": 0, "files": 0, "message": ""})

    def _check_local_dirty(self, game: dict, state: dict) -> bool:
        """Fast mtime check to detect local save changes made after the last sync."""
        if state.get("state") != "synced":
            return False
        synced_at = float(state.get("at") or state.get("lastUpload") or 0.0)
        if synced_at <= 0:
            return False
        cutoff = synced_at + 2.0
        candidates: list[Path] = []
        for raw in (*(state.get("lastPaths") or ()), *(state.get("inGame") or ())):
            if raw:
                candidates.append(Path(raw))
        if game.get("provider") == "romm":
            install_path = game.get("install_path") or ""
            if not install_path:
                extra = game.get("extra") or {}
                if extra.get("system") and extra.get("rom_id") is not None:
                    try:
                        install_path = str(self.ctx.library.provider("romm")._folder(extra["system"], extra["rom_id"]))
                    except Exception:  # noqa: BLE001
                        install_path = ""
            if install_path:
                target = Path(install_path)
                folder = target.parent if target.is_file() else target
                where = self.ctx.paths.games / "saves" / folder.name
                if where.is_dir():
                    try:
                        for p in where.iterdir():
                            if p.is_file() and (p.suffix.lower() in RETRO_SAVES or VMU_SUFFIX.search(p.name)):
                                candidates.append(p)
                    except OSError:
                        pass
        for path in candidates:
            try:
                if path.is_file():
                    if path.stat().st_mtime > cutoff:
                        return True
                elif path.is_dir():
                    for child in path.rglob("*"):
                        try:
                            if child.is_file() and child.stat().st_mtime > cutoff:
                                return True
                        except OSError:
                            continue
            except OSError:
                continue
        return False

    async def rpc_home_status(self) -> dict:
        return self.home.status()

    async def rpc_home_set_up(
        self,
        host: str,
        user: str,
        password: str = "",
        folder: str = "mudos-saves",
        skip_pull: bool = False,
        allow_switch_confirm: bool = False,
    ) -> dict:
        """The player's home server for saves no store keeps: their password,
        once, adds the console's key there (and is not kept)."""
        async with self._home_lock:
            if skip_pull or allow_switch_confirm:
                status = await self.home.set_up(
                    host, user, password, folder,
                    skip_pull=skip_pull, allow_switch_confirm=allow_switch_confirm,
                )
            else:
                status = await self.home.set_up(host, user, password, folder)
        if not status.get("needsConfirm"):
            self.ctx.rpc.notify("saves.homeChanged", self.home.status())
        return status

    async def rpc_home_cloud_start(self, kind: str, address: str = "", user: str = "", password: str = "") -> dict:
        return await self.home.start_cloud(kind, address, user, password)

    async def rpc_home_cloud_poll(self, code: str = "", skip_pull: bool = False) -> dict:
        async with self._home_lock:
            result = await self.home.poll_cloud(code, skip_pull=skip_pull)
        if not result.get("ready"):
            return result
        self.ctx.rpc.notify("saves.homeChanged", self.home.status())
        return result

    def rpc_home_cloud_cancel(self) -> None:
        self.home.cancel_login()

    async def rpc_home_console_key(self) -> dict:
        """For Mudos Desktop's seed: a key for the console being made, already
        on the home server (B12). Asked only when a seed is written."""
        return await self.home.mint_console_key()

    async def rpc_home_turn_off(self) -> dict:
        status = self.home.turn_off()
        self.ctx.rpc.notify("saves.homeChanged", status)
        return status

    async def rpc_sync(self, game_id: str) -> dict:
        """Both ways, now (a conflict is reported, not settled)."""
        game = self.ctx.db.game(game_id)
        if not game:
            raise RpcError(f"unknown game {game_id}", code=404)
        if self.service(game) in LAUNCHER_CLOUDS:
            return await self.rpc_status(game_id)
        self._check_idle(game)
        await self.before(game_id, quiet=True)
        if self._state(game_id).get("state") not in ("error", "conflict"):
            await self.after(game_id)       # else it would say "synced" over a download that failed
        return self._public(game_id)

    async def rpc_resolve(self, game_id: str, keep: str) -> dict:
        """A conflict settled by the player: "local" sends this console's
        saves up over the cloud's, "cloud" brings the cloud's down over these
        (the console's copy is kept aside first, as always)."""
        if keep not in ("local", "cloud"):
            raise RpcError("keep is local or cloud")
        game = self.ctx.db.game(game_id)
        if not game:
            raise RpcError(f"unknown game {game_id}", code=404)
        self._check_idle(game)
        await self._run(game, "up" if keep == "local" else "down", force=True)
        return self._public(game_id)

    def _check_idle(self, game: dict) -> None:
        """A sync the player asks for never changes saves under a game that
        is running, or being removed or moved."""
        if (self.ctx.launcher.state() or {}).get("gameId") == game["id"]:
            raise RpcError("Quit the game first: its saves sync when it ends.", code=409)
        check = getattr(getattr(self.ctx, "library", None), "_check_not_changing", None)
        if check:
            check(game)

    def busy(self, game_id: str) -> bool:
        lock = self._locks.get(game_id)
        return bool(lock and lock.locked())

    # ---- around play ------------------------------------------------------------------
    async def before(self, game_id: str, quiet: bool = False) -> None:
        """The cloud's saves, down, before the game starts. A failure is told
        and the game starts with what is here."""
        game = self.ctx.db.game(game_id)
        if game and not quiet and game["provider"] in ("steam", *PREFIXED):
            # Written down before it starts: a power-off mid-game leaves no
            # play time, and its prefix then has saves (safe_elsewhere).
            # Steam's upload is Aurelia's, as the game ends (after).
            owed = {"uploadOwed": True} if game["provider"] == "steam" else {}
            if not {"launched": True, **owed}.items() <= self._state(game_id).items():
                self._set_state(game_id, launched=True, **owed)
        if game and (service := self.service(game)) and service not in LAUNCHER_CLOUDS:
            if not quiet:
                # Played from here on: an upload is owed until one is
                # confirmed (P1-8: a power-off mid-game left "synced" from
                # this download, and Uninstall then deleted the prefix).
                self._set_state(game_id, uploadOwed=True)
            await self._run(game, "down", quiet=quiet)

    def in_conflict(self, game_id: str) -> bool:
        return self._state(game_id).get("state") == "conflict"

    async def sync_profile(self, game, upload):
        if emulator_settings.system_for(game) not in emulator_settings.OPTIONS or not self.home.on:
            return
        try:
            async with self._home_lock:
                if self.home.on:
                    await profile_sync.sync(self, game, upload)
        except (OSError, ValueError, KeyError, procutil.CommandError):
            if emulator_settings.profile_path(self.ctx.paths, game["id"]).is_file():
                self.ctx.rpc.notify("gameSettings.syncFailed", {"gameId": game["id"], "title": game["title"]})

    async def after(self, game_id: str, returncode: int | None = None) -> None:
        game = self.ctx.db.game(game_id)
        if game:
            await self.sync_profile(game, upload=True)
        if not game or not (service := self.service(game)):
            return
        if service == "steam":
            await self._steam_status(game)       # Aurelia synced it as the game ended
            if self._state(game_id).get("state") in ("synced", "automatic"):
                self._set_state(game_id, uploadOwed=False)
            status = await self._steam_display(game)
            self.ctx.rpc.notify("saves.changed", {"gameId": game_id, **status})
        elif service in LAUNCHER_CLOUDS:
            if returncode is None:
                returncode = getattr(getattr(getattr(self.ctx, "launcher", None), "_proc", None), "returncode", None)
            if returncode in (None, 0):
                self._set_state(game_id, state="synced", at=time.time(), message="")
            else:
                self._set_state(game_id, state="unsynced", message="Last session did not close cleanly")
        else:
            await self._run(game, "up")

    def _in_game(self, game: dict, paths: list[Path]) -> None:
        """Remember which of a game's saves are in its own folder: uninstalling
        it would delete them (saves_in_game)."""
        folder = Path(game["install_path"]) if game.get("install_path") else None
        inside = [str(p) for p in paths if folder and folder in p.parents]
        tracked = [str(p) for p in paths]
        state = self._state(game["id"])
        updates: dict[str, Any] = {}
        if inside != state.get("inGame", []):
            updates["inGame"] = inside
        if tracked != state.get("lastPaths", []):
            updates["lastPaths"] = tracked
        if updates:
            self._set_state(game["id"], **updates)

    def saves_in_game(self, game_id: str) -> list[Path]:
        return [Path(p) for p in self._state(game_id).get("inGame", [])]

    def put_aside(self, game_id: str, saves: list[Path]) -> Path | None:
        """Before an uninstall: those saves, kept in the game's snapshots.
        RpcError when they can't be, and the game must stay, all its saves in it."""
        try:
            return self.snapshot(game_id, saves, move=True)
        except OSError as err:
            raise RpcError("Its saves could not be moved somewhere safe, so it was not uninstalled. "
                           "Free some space, then try again.") from err

    def _aside(self) -> list[tuple[Path, str]]:
        root = self.ctx.paths.games / "saves/snapshots"
        return [(mark, mark.read_text()) for mark in root.glob("*/*/uninstalling")]

    def aside_done(self, game_id: str) -> None:
        """Its uninstall ended, or its saves are back in it."""
        with contextlib.suppress(OSError):
            for mark, owner in self._aside():
                if owner == game_id:
                    mark.unlink()

    def put_back(self) -> None:
        """At the start: an uninstall cut off had moved saves out of a game
        that is still here. They go back, never over one that is there."""
        try:
            for mark, game_id in self._aside():
                game, left = self.ctx.db.game(game_id), True
                if game and game["installed"] and game["install_path"] and Path(game["install_path"]).is_dir():
                    left = False
                    for i, where in enumerate(json.loads((mark.parent / "where.json").read_text())):
                        source = mark.parent / f"{i}-{Path(where).name}"
                        for file in [source] if source.is_file() else sorted(source.rglob("*")):
                            target = Path(where) / file.relative_to(source)
                            if file.is_dir() and not file.is_symlink():
                                continue
                            if os.path.lexists(target):
                                left = True
                                continue
                            target.parent.mkdir(parents=True, exist_ok=True)
                            os.rename(file, target)
                    log.info("%s: its uninstall was cut off, its saves are back in it", game_id)
                mark.unlink()
                if not left:            # an empty copy must not push out whole ones
                    shutil.rmtree(mark.parent, ignore_errors=True)
        except (OSError, ValueError) as err:        # the mark stays: again at the next start
            log.warning("saves of an uninstall that was cut off are still aside: %s", err)

    def prefixes(self, game: dict) -> list[Path]:
        """The Wine prefixes that are this game's alone and are here: its own
        under Games/prefixes, or Steam's compatdata/<app id>. Never a link."""
        extra, provider = game.get("extra") or {}, game["provider"]
        if provider == "steam":
            # On Desktop Steam is the player's own, and so are its prefixes.
            app = str(extra.get("appId") or "")
            if not app.isdigit() or app == "0" or getattr(self.ctx, "mode", "console") != "console":
                return []
            storage = getattr(self.ctx, "storage", None)
            roots = storage.provider_roots("steam") if storage else [self.ctx.paths.games / "steam"]
            found = [root / "steamapps/compatdata" / app for root in roots]
        elif provider in PREFIXED:
            if provider in ("gog", "local") and extra.get("platform", "windows") != "windows":
                return []
            found = [windows.prefix_path(self.ctx.paths.games, provider, self._prefix_key(game))]
        else:
            return []
        return [p for p in found if p.is_dir() and not p.is_symlink()]

    def safe_elsewhere(self, game: dict) -> str:
        """Why the game's prefix can go: "synced" (its last play's saves are
        known to be on a server) or "unplayed" (it was never started, so it
        made none). "" when neither is known: it must stay."""
        state, service = self._state(game["id"]), self.service(game)
        if not state and game.get("last_played") == 0 and not game.get("playtime"):
            return "unplayed"
        played = float(game.get("last_played") or 0)
        if state.get("state") != "synced" or state.get("homePending") or state.get("uploadOwed"):
            return ""
        if service == "steam":
            # Aurelia uploads as the game ends: its newest file there must be
            # from the last play (last_played is when that began).
            return "synced" if float(state.get("at") or 0) >= played else ""
        # Safe only when the last upload came after the last play, and no
        # play since has gone unuploaded (P1-8).
        if service not in ("home", "epic", "gog") or (played > 0 and float(state.get("lastUpload") or 0) < played):
            return ""
        return "synced"

    async def clear_prefix(self, game: dict, prefix: Path) -> bool:
        """Delete a prefix whose saves are safe elsewhere (safe_elsewhere).
        Belt and braces: its user folders (AppData, Documents, Saved Games)
        are kept aside. False: they could not be, and it stays."""
        if not await asyncio.to_thread(self.keep_prefix_saves, game["id"], prefix):
            return False
        await asyncio.to_thread(shutil.rmtree, prefix, True)
        return True

    async def after_uninstall(self, game: dict) -> str:
        """A Windows game's Wine prefix (its saves are in it) and Home Saves'
        local copy go with the game once its saves are safe elsewhere: the
        last sync succeeded and nothing is still owed, or it was never
        started. The first start after a reinstall then brings them back from
        the server or the store's cloud. Otherwise both stay, as before Home
        Saves. Returns what was done, for the log."""
        prefixes = self.prefixes(game)      # on the loop: the drives come from the database
        if not prefixes:
            return ""
        why = self.safe_elsewhere(game)
        if not why and self.service(game) == "steam":
            await self._steam_status(game)      # what Steam Cloud holds now
            why = self.safe_elsewhere(game)
        state, service = self._state(game["id"]), self.service(game)
        if not why:
            log.info("%s: Wine prefix kept, its saves are not known to be safe elsewhere (%s, %s%s)",
                     game["id"], service or "no cloud", state.get("state", "never synced"),
                     ", upload owed" if state.get("uploadOwed") else "")
            return "kept"
        for prefix in prefixes:
            if not await self.clear_prefix(game, prefix):
                return "kept"
        if why == "synced" and service == "home" and (name := state.get("homeName")) and (
            local := await asyncio.to_thread(self._home_backup, name)
        ):
            await asyncio.to_thread(shutil.rmtree, local, True)
        log.info("%s: Wine prefix and local save copy removed; %s", game["id"],
                 "it was never started" if why == "unplayed" else f"its saves are on {SERVICE_NAMES.get(service, service)}")
        return "removed"

    def keep_prefix_saves(self, game_id: str, prefix: Path) -> bool:
        """The user folders of a Wine prefix about to be deleted, moved to the
        game's snapshots (so size and free space do not matter). False: they
        are not safe there, and the prefix must stay."""
        for users in (prefix / "drive_c/users", prefix / "pfx/drive_c/users"):
            if users.is_dir():
                try:
                    self.snapshot(game_id, [users], move=True)
                except OSError as err:
                    log.warning("%s: Wine prefix kept, its user folders could not be moved aside: %s", game_id, err)
                    return False
        return True

    def _home_backup(self, name: str) -> Path | None:
        """Ludusavi's local backup folder of a game: its mapping.yaml names it
        (the folder's own name has characters a file name can't hold replaced)."""
        root = self.home.local
        if not root.is_dir():
            return None
        for folder in root.iterdir():
            try:
                text = (folder / "mapping.yaml").read_text(encoding="utf-8")
            except OSError:
                continue
            for line in text.splitlines():
                if line.startswith("name:"):
                    value = line[5:].strip().strip("'\"")
                    if value == name:
                        return folder
                    break
        return None

    async def wait_pending(self, game_id: str, timeout: float = 30.0) -> None:
        """Wait for any save sync of ``game_id`` before its files are changed;
        RpcError when it does not end in time."""
        lock = self._locks.get(game_id)
        if lock is None or not lock.locked():
            return
        try:
            async def _drain() -> None:
                async with lock:
                    pass
            await asyncio.wait_for(_drain(), timeout=timeout)
        except TimeoutError:
            raise RpcError("Its saves are still syncing. Try again in a moment.", code=409) from None

    async def _run(self, game: dict, direction: str, force: bool = False, quiet: bool = False) -> None:
        if self.service(game) and getattr(getattr(self.ctx, "db", None), "unsaved", False) is True:
            # What both sides agreed on could not be written down.
            self._set_state(game["id"], state="error", message=CANT_SAVE)
            return
        lock = self._locks.setdefault(game["id"], asyncio.Lock())
        async with lock:
            # Twice at most: a store that turns out to have no cloud saves for
            # the game hands it to the home server, if there is one.
            for _ in range(2):
                service = self.service(game)
                if not service or service in LAUNCHER_CLOUDS:
                    return
                self._set_state(game["id"], state="syncing", message="")
                try:
                    run = {"epic": self._epic, "gog": self._gog, "romm": self._romm, "home": self._home}[service]
                    if service == "home":
                        async with self._home_lock:
                            files = await run(game, direction, force)
                    else:
                        files = await run(game, direction, force)
                except NotKnown as err:
                    self._set_state(game["id"], state="none", homeName="", message=str(err))
                    return
                except NoCloud as err:
                    self._set_state(game["id"], nocloud=True, state="none", message=str(err))
                    continue
                except SyncConflict as err:
                    self._set_state(game["id"], state="conflict", message=str(err))
                    # Before play, the shell asks which to keep and starts
                    # the game after; otherwise it is a notice.
                    self.ctx.rpc.notify("saves.conflict", {"gameId": game["id"], "title": game["title"],
                                                           "service": SERVICE_NAMES[service], "message": str(err),
                                                           "starting": direction == "down" and not quiet})
                    return
                except asyncio.CancelledError:      # it took too long, or the console is stopping
                    self._set_state(game["id"], state="error", message="The last sync did not finish.")
                    raise
                except Exception as err:  # noqa: BLE001 - never left "syncing"; the player is told
                    if direction == "up":
                        fresh = self.ctx.db.game(game["id"])
                        if not fresh or not fresh.get("installed"):
                            log.debug("ignoring post-exit save sync for %s (uninstalled)", game["id"])
                            self._set_state(game["id"], state="none", message="")
                            return
                    log.warning("saves of %s (%s, %s) failed: %r", game["id"], service, direction, err)
                    name = SERVICE_NAMES[service]
                    if isinstance(err, ProviderError):
                        message = str(err)
                    elif isinstance(err, OSError) and err.errno in (errno.ENOSPC, errno.EDQUOT):
                        message = "The console's storage is full."
                    else:
                        message = f"{name[:1].upper()}{name[1:]} did not answer."
                    self._set_state(game["id"], state="error", message=message)
                    if not quiet:
                        self.ctx.rpc.notify("notice", {"title": f"{game['title']}: saves did not sync",
                                                       "text": message + " The game's saves on this console are as they were."})
                    return
                done = {"uploadOwed": False, "lastUpload": time.time()} if direction == "up" else {}
                self._set_state(game["id"], state="synced", at=time.time(), message="",
                                **({"files": files} if files is not None else {}), **done)
                return

    # ---- safety -------------------------------------------------------------------------
    def snapshot(self, game_id: str, folders: list[Path], move: bool = False) -> Path | None:
        """The save folders as they are, copied aside before the cloud's come
        down; the last few kept (Games/saves/snapshots/<game>/<time>).
        ``move``, for what the caller deletes next: moved where that takes no
        space, copied from another drive. Returns the copy, None with nothing
        to copy; OSError, and everything as it was, when it could not be made."""
        present = [f for f in folders if f.exists() and (f.is_file() or any(f.rglob("*")))]
        if not present:
            return None
        held = "" if move else _fingerprint(present)
        root = self.ctx.paths.games / "saves" / "snapshots" / re.sub(r"[^A-Za-z0-9_.-]", "_", game_id)
        root.mkdir(parents=True, exist_ok=True)
        last = max(root.iterdir(), default=None)
        with contextlib.suppress(OSError):      # the same saves again would push out older ones
            if held and last and (last / "holds").read_text() == held + str(present):
                return last
        # A folder of its own, even within the same second: a second
        # snapshot never overwrites the first (P2-9).
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for n in range(100):
            dest = root / (stamp if n == 0 else f"{stamp}-{n:02d}")
            try:
                dest.mkdir()
                break
            except FileExistsError:
                continue
        else:
            raise OSError("no free snapshot folder")
        moved = []
        try:
            far = [f for f in present if move and f.stat().st_dev != root.stat().st_dev]
            if far and _size(far) > shutil.disk_usage(root).free:
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
            (dest / "where.json").write_text(json.dumps([str(f) for f in present]))
            if move and not far:
                (dest / "uninstalling").write_text(game_id)     # until aside_done; see put_back
            for i, folder in enumerate(present):
                target = dest / f"{i}-{folder.name}"
                if move:
                    try:
                        os.rename(folder, target)
                        moved.append((target, folder))
                        continue
                    except OSError as err:
                        if err.errno != errno.EXDEV:
                            raise
                if folder.is_dir():
                    shutil.copytree(folder, target, symlinks=True)
                else:
                    shutil.copy2(folder, target)
            (dest / "holds").write_text(held + str(present))        # last: this copy is whole
        except OSError:     # shutil.Error is one
            for target, folder in moved:
                os.rename(target, folder)
            shutil.rmtree(dest, ignore_errors=True)     # a full disk: half a copy must not push out whole ones
            raise
        # Never this one, even when the clock is behind and it sorts first.
        others = sorted(p for p in root.iterdir() if p != dest)
        for old in others[:-(KEEP_SNAPSHOTS - 1)]:
            shutil.rmtree(old, ignore_errors=True)
        return dest

    @staticmethod
    def _undo(copy: Path | None) -> None:
        """The saves a snapshot holds, back where they were: what replaced
        them did not finish."""
        if copy is None:
            return
        for i, where in enumerate(json.loads((copy / "where.json").read_text())):
            source, path = copy / f"{i}-{Path(where).name}", Path(where)
            if source.is_dir():
                shutil.rmtree(path, ignore_errors=True)
                shutil.copytree(source, path, symlinks=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + ".part")
                shutil.copy2(source, tmp)
                tmp.replace(path)

    # ---- Steam -------------------------------------------------------------------------------
    async def _steam_display(self, game: dict) -> dict:
        game_id = game["id"]
        steam = self.ctx.library.providers.get("steam")
        state = self._state(game_id)
        home = getattr(self.ctx.paths, "home", None)
        root = getattr(steam, "client_root", None)
        if home or root:
            roots = [Path(root)] if root else [Path(home) / path for path in STEAM_CANDIDATES]
            app = str((game.get("extra") or {}).get("appId") or game.get("key") or game_id.partition(":")[2])
            for path in roots:
                try:
                    cache = await asyncio.to_thread(_steam_cache, path, app)
                except (OSError, ValueError, AttributeError, RecursionError) as err:
                    log.debug("Steam cache of %s: %s", game_id, err)
                    continue
                if cache:
                    return self._public(game_id, {**state, **cache, "at": cache["at"] or state.get("at", 0)})
        if not state.get("state") and not state.get("at"):
            await self._steam_status(game)
            state = self._state(game_id)
        return self._public(game_id, state)

    async def _steam_status(self, game: dict) -> None:
        if not hasattr(self.ctx.library.providers.get("steam"), "_json"):
            return
        try:
            out = await self.ctx.library.providers["steam"]._json("cloud", "list", game["key"], timeout=60)
        except ProviderError as err:
            self._set_state(game["id"], state="error", message=str(err))
            return
        files = (out or {}).get("files") or []
        newest = max((float(f.get("timestamp") or 0) for f in files), default=0.0)
        if files:
            self._set_state(game["id"], state="synced", at=newest, files=len(files), message="")
        else:
            self._set_state(game["id"], state="empty", at=0, files=0, message="")

    # ---- Epic ----------------------------------------------------------------------------------
    async def _epic(self, game: dict, direction: str, force: bool) -> int | None:
        epic = self.ctx.library.providers["epic"]
        app = game["extra"]["appName"]
        info = await epic._json("info", app, "--json", "--offline", timeout=60)
        folder = ((info or {}).get("game") or {}).get("cloud_save_folder") or ""
        if not folder:
            raise NoCloud("This game has no Epic cloud saves.")
        account = (await epic.session()).get("account_id") or ""
        prefix = windows.prefix_for(self.ctx.paths.games, "epic", app)
        path = epic_save_path(folder, _drive_c(prefix), game["install_path"], account)
        if not path:
            raise ProviderError("Could not work out where this game keeps its saves.")
        self._in_game(game, [path])
        path.mkdir(parents=True, exist_ok=True)
        said: list[str] = []

        async def sync(*flags: str) -> None:
            await epic._run("-y", "sync-saves", app, "--save-path", str(path), *flags, timeout=600, said=said)

        # legendary only compares dates, and the newer one wins. What was the
        # same on both sides last time tells who changed since.
        agreed = self._state(game["id"]).get("epicAgreed") or {}
        holds = await asyncio.to_thread(_fingerprint, [path])
        here = bool(holds) and holds != agreed.get("holds")
        if force:
            action = "pull" if direction == "down" else "push"
        else:
            await sync("--skip-upload", "--skip-download")      # only says how they compare
            same = "is up to date" in "".join(said)
            cloud = re.search(r"Cloud save date: (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", "".join(said))
            there = bool(cloud) and (not holds or abs(_when(cloud[1] + "+00:00") - agreed.get("cloud", 0)) >= 60)
            if same and not agreed.get("holds"):
                here = False
            if here and there:
                raise SyncConflict("Saves changed both on this console and in Epic's cloud.")
            action = "pull" if there and direction == "down" else "push" if here and direction == "up" else ""
            if not action and (here or there):
                return None         # the other way's turn
        if action == "pull":
            copy = await asyncio.to_thread(self.snapshot, game["id"], [path])
            try:
                await sync("--skip-upload", "--force-download")
            except BaseException:       # legendary empties the folder first
                await asyncio.to_thread(self._undo, copy)
                raise
        elif action == "push":
            await sync("--skip-download", "--force-upload")
        files = [p for p in path.rglob("*") if p.is_file()]
        self._set_state(game["id"], epicAgreed={
            "holds": await asyncio.to_thread(_fingerprint, [path]),
            # The date legendary gives the cloud's copy, both ways.
            "cloud": max((f.stat().st_mtime for f in files), default=0)} if files else {})
        return len(files)

    # ---- GOG ---------------------------------------------------------------------------------------
    async def _gog_locations(self, game: dict) -> list[dict]:
        gid = str(game["extra"]["gogId"])
        if gid in self._gog_cache:
            return self._gog_cache[gid]

        def read() -> list[dict]:
            builds = _http(GOG_BUILDS.format(gid, "windows"))
            item = (builds.get("items") or [None])[0]
            if not item:
                return []
            meta = json.loads(zlib.decompress(_http(item["link"], raw=True)))
            client = meta.get("clientId")
            if not client:
                return []
            config = _http(GOG_REMOTE_CONFIG.format(client))
            storage = ((config.get("content") or {}).get("Windows") or {}).get("cloudStorage") or {}
            if not storage.get("enabled"):
                return []
            return storage.get("locations") or [{
                "name": "__default",
                "location": f"<?APPLICATION_DATA_LOCAL?>/GOG.com/Galaxy/Applications/{client}/Storage/Shared/Files"}]
        self._gog_cache[gid] = await asyncio.to_thread(read)
        return self._gog_cache[gid]

    async def _gog(self, game: dict, direction: str, force: bool) -> int | None:
        if game["extra"].get("platform", "windows") != "windows":
            raise NoCloud("Cloud saves for GOG's Linux games are not handled yet.")
        locations = await self._gog_locations(game)
        if not locations:
            raise NoCloud("This game has no GOG cloud saves.")
        gid = str(game["extra"]["gogId"])
        drive_c = _drive_c(windows.prefix_for(self.ctx.paths.games, "gog", gid))
        paths = [(loc["name"], gog_save_path(loc["location"], drive_c, game["install_path"])) for loc in locations]
        if any(p is None for _, p in paths):
            raise ProviderError("Could not work out where this game keeps its saves.")
        self._in_game(game, [p for _, p in paths])
        copy = await asyncio.to_thread(self.snapshot, game["id"], [p for _, p in paths]) if direction == "down" else None
        stamps = dict(self._state(game["id"]).get("gogTs", {}))
        gog = self.ctx.library.providers["gog"]
        files = 0
        try:
            for name, path in paths:
                path.mkdir(parents=True, exist_ok=True)
                flags = ["--skip-upload"] if direction == "down" else ["--skip-download"]
                if force:
                    flags.append("--force-download" if direction == "down" else "--force-upload")
                said: list[str] = []        # gogdl says it in its log, and ends well
                out = await procutil.run(gog._cli("save-sync", str(path), gid, "--os", "windows",
                                                  "--ts", str(stamps.get(name, 0)), "--name", name, *flags),
                                         timeout=600, said=said)
                if "in conflict" in out + said[0] and not force:
                    raise SyncConflict("Saves changed both on this console and in GOG's cloud.")
                last = out.strip().splitlines()[-1] if out.strip() else ""
                if re.fullmatch(r"\d+(\.\d+)?", last):
                    stamps[name] = last
                files += sum(1 for p in path.rglob("*") if p.is_file())
        except BaseException:
            await asyncio.to_thread(self._undo, copy)
            raise
        self._set_state(game["id"], gogTs=stamps)
        return files

    # ---- home server (Ludusavi) ------------------------------------------------------------
    async def _home_name(self, game: dict) -> str:
        """The game's name in Ludusavi's manifest ("" when it is not there)."""
        state = self._state(game["id"])
        if "homeName" in state:
            return state["homeName"]
        names: list[str] = []
        if game["provider"] == "gog" and game["extra"].get("gogId"):
            names = list((await self.home.api("find", "--gog-id", str(game["extra"]["gogId"]))).get("games") or {})
        if not names:
            names = list((await self.home.api("find", "--normalized", game["title"])).get("games") or {})
        name = names[0] if len(names) == 1 else ""
        self._set_state(game["id"], homeName=name)
        return name

    @staticmethod
    def _prefix_key(game: dict) -> str:
        """The key a game's Wine prefix is named by (prefixes/<provider>-<key>)."""
        if game["provider"] == "gog":
            return str(game["extra"]["gogId"])
        if game["provider"] == "local":
            return str(game["key"])
        if game["provider"] == "xodus":
            return str(game["extra"].get("productId") or game["key"])
        return game["extra"]["appName"]

    def _home_prefix(self, game: dict) -> list[str]:
        if game["provider"] in ("gog", "local") and game["extra"].get("platform", "windows") != "windows":
            return []           # a Linux game: its saves are in the home folder
        key = self._prefix_key(game)
        return ["--wine-prefix", str(_drive_c(windows.prefix_for(self.ctx.paths.games, game["provider"], key)).parent)]

    async def _home(self, game: dict, direction: str, force: bool) -> int | None:
        """Ludusavi's backup of the game, and its copy on the home server.

        One rule: the local backup is always the last save this console and
        the server agreed on, and a sync that does not finish puts it back
        (_agreed). So the game's saves differing from it changed here, and the
        server's differing from it changed there. Both, or no local backup to
        tell by: the player is asked, and nothing is overwritten."""
        name = await self._home_name(game)
        if not name:
            raise NotKnown("Ludusavi does not know where this game keeps its saves.")
        home = self.home

        def check(out: dict) -> dict:
            errors = out.get("errors") or {}
            if errors.get("cloudSyncFailed") or errors.get("cloudConflict") or errors.get("unknownGames") is None and errors:
                log.info("ludusavi %s: %s", name, errors)
                raise ProviderError("Your home server did not answer.")
            return out

        prefix = self._home_prefix(game)
        look = [("backup", "--preview", *prefix, name)]
        if not force:
            look.append(("cloud", "upload", "--preview", name))
        kept = await asyncio.to_thread(lambda: self._agreed_copy(name).is_dir())
        answers = None
        if kept and not force and await asyncio.to_thread(self._home_backup, name):
            # A sync killed right before _drop_agreed leaves the backup, live
            # saves, and server identical; restoring the old copy would invent
            # a conflict between them.
            raw = await home.checks(*look)
            offline = next((out for out in raw if "cloudSyncFailed" in (out.get("errors") or {})), None)
            if offline is not None:
                check(offline)
            try:
                checked = [check(out) for out in raw]
            except ProviderError:
                checked = None
            if checked is not None:
                live = checked[0].get("games", {}).get(name, {})
                if live.get("change") == "Same" and not checked[1].get("cloud"):
                    await asyncio.to_thread(self._drop_agreed, name)
                    kept = False
                    answers = checked
        if kept:
            await asyncio.to_thread(self._put_agreed_back, name)
        if answers is None:
            answers = [check(out) for out in await home.checks(*look)]
        live = answers[0].get("games", {}).get(name, {})
        files = [Path(f) for f in live.get("files") or {}]
        self._in_game(game, files)
        if force:
            action = "pull" if direction == "down" else "push"
        else:
            here = live.get("change") in ("New", "Different")
            # With nothing here any more (cut off, or its prefix deleted), the
            # server's comes back; a new game must not go up over it.
            there = bool(answers[1].get("cloud")) or not live and bool(await asyncio.to_thread(self._home_backup, name))
            # Releases before this rule left these when a sync failed: the
            # local backup may be only this console's, or only the server's.
            state = self._state(game["id"])
            pending, owed = state.get("homePending", False), state.get("homeRestoreOwed", False)
            if there and (here or pending) or owed and here:
                raise SyncConflict("Saves changed both on this console and on your home server.")
            action = "pull" if there else "push" if here else ""
            log.info("home saves of %s: changed here %s, there %s: %s",
                     game["id"], here, there, action or "nothing to do")
        if action == "pull":
            copy = await asyncio.to_thread(self.snapshot, game["id"], files)
            async with self._agreed(name):
                check(await home.api("cloud", "download", "--force", name))
                try:
                    out = check(await home.api("restore", "--force", "--no-cloud-sync", name))
                except BaseException:       # half restored, or stopped: as they were
                    await asyncio.to_thread(self._undo, copy)
                    raise
            files = [Path(f) for f in ((out.get("games") or {}).get(name) or {}).get("files") or {}] or files
        elif action == "push":
            async with self._agreed(name):
                check(await home.api("backup", "--force", *prefix, name))
                check(await home.api("cloud", "upload", "--force", name))
        self._set_state(game["id"], homePending=False, homeRestoreOwed=False)
        return len(files)

    def _agreed_copy(self, name: str) -> Path:
        local = self.home.local
        return local.with_name(f".{local.name}-agreed") / hashlib.md5(name.encode()).hexdigest()

    @contextlib.asynccontextmanager
    async def _agreed(self, name: str) -> AsyncIterator[None]:
        """While a sync replaces the local backup, the old one is kept beside
        it. Failed, stopped or cut off by a power cut (then at the next sync),
        it is put back."""
        await asyncio.to_thread(self._keep_agreed, name)
        try:
            yield
        except BaseException:
            await asyncio.to_thread(self._put_agreed_back, name)
            raise
        await asyncio.to_thread(self._drop_agreed, name)

    def _keep_agreed(self, name: str) -> None:
        kept, backup = self._agreed_copy(name), self._home_backup(name)
        tmp = kept.with_suffix(".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        if backup:
            shutil.copytree(backup, tmp / backup.name)
        tmp.rename(kept)

    def _put_agreed_back(self, name: str) -> None:
        kept = self._agreed_copy(name)
        if not kept.is_dir():
            return
        if backup := self._home_backup(name):
            shutil.rmtree(backup)
        for folder in kept.iterdir():
            shutil.rmtree(self.home.local / folder.name, ignore_errors=True)
            shutil.copytree(folder, self.home.local / folder.name)
        self._drop_agreed(name)

    def _drop_agreed(self, name: str) -> None:
        kept = self._agreed_copy(name)
        done = kept.with_suffix(".tmp")
        shutil.rmtree(done, ignore_errors=True)
        kept.rename(done)       # in one step: half deleted it must not be put back
        shutil.rmtree(done, ignore_errors=True)

    # ---- RomM ------------------------------------------------------------------------------------------
    def _romm_auth(self) -> dict:
        auth = self.ctx.library.providers["romm"]._auth()
        if not auth:
            raise ProviderError("Sign in to RomM first.")
        return auth

    @staticmethod
    def _romm_http_error(err: urllib.error.HTTPError) -> ProviderError:
        if err.code in (401, 403):
            return ProviderError("RomM's token does not allow syncing saves. In RomM, make the console a "
                                 "token with the assets and devices permissions, and sign in again.")
        with contextlib.suppress(OSError, http.client.HTTPException):
            if err.code == 404 and b'"Device with ID ' in err.read():
                return UnknownDevice("RomM does not know this console.")
        return ProviderError(f"RomM error {err.code}.")

    def _romm_call(self, method: str, path: str, body: Any = None, raw: bool = False,
                   data: bytes | None = None, headers: dict | None = None) -> Any:
        auth = self._romm_auth()
        head = {"Authorization": f"Bearer {auth['token']}", "Accept": "application/json", **(headers or {})}
        if body is not None:
            data = json.dumps(body).encode()
            head["Content-Type"] = "application/json"
        try:
            return _http(auth["url"].rstrip("/") + path, data=data, headers=head, method=method, raw=raw)
        except urllib.error.HTTPError as err:
            raise self._romm_http_error(err) from err
        except urllib.error.URLError as err:
            raise ProviderError("Could not reach the RomM server.") from err

    def _romm_download_to(self, save_id: Any, tmp: Path, stop: threading.Event | None = None,
                          expected_hash: str | None = None,
                          timeout: float = _ROMM_READ_TIMEOUT,
                          max_seconds: float = _ROMM_DOWNLOAD_DEADLINE) -> None:
        """Stream a RomM save to ``tmp`` using ``read1()`` with bounded timeouts,
        an overall deadline, Content-Length check, and optional MD5 check."""
        if stop is not None and stop.is_set():
            raise ProviderError("The last sync did not finish.")
        path = f"/api/saves/{save_id}/content"
        # Stay compatible with tests that replace _romm_call or _http directly.
        if (getattr(self._romm_call, "__func__", None) is not CloudSaves._romm_call
                or _http is not _DEFAULT_HTTP):
            content = self._romm_call("GET", path, raw=True)
            if stop is not None and stop.is_set():
                raise ProviderError("The last sync did not finish.")
            tmp.write_bytes(content)
        else:
            auth = self._romm_auth()
            head = {"Authorization": f"Bearer {auth['token']}", "Accept": "application/json", "User-Agent": "mudos"}
            request = urllib.request.Request(auth["url"].rstrip("/") + path, headers=head, method="GET")
            deadline = time.monotonic() + max_seconds
            received = 0
            expected_length: int | None = None
            try:
                with urllib.request.urlopen(request, timeout=timeout) as resp, open(tmp, "wb") as out:
                    headers = getattr(resp, "headers", None)
                    raw_length = headers.get("Content-Length") if headers is not None else None
                    if raw_length is not None:
                        with contextlib.suppress(ValueError, TypeError):
                            parsed = int(str(raw_length).strip())
                            if parsed >= 0:
                                expected_length = parsed
                    reader = getattr(resp, "read1", None) or resp.read
                    while True:
                        if stop is not None and stop.is_set():
                            raise ProviderError("The last sync did not finish.")
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise ProviderError("The RomM download took too long.")
                        _set_stream_timeout(resp, max(0.001, min(timeout, remaining)))
                        chunk = reader(_ROMM_DOWNLOAD_CHUNK)
                        if stop is not None and stop.is_set():
                            raise ProviderError("The last sync did not finish.")
                        if time.monotonic() >= deadline:
                            raise ProviderError("The RomM download took too long.")
                        if not chunk:
                            break
                        out.write(chunk)
                        received += len(chunk)
                if time.monotonic() >= deadline:
                    raise ProviderError("The RomM download took too long.")
                if expected_length is not None and received != expected_length:
                    raise ProviderError("The download from RomM was incomplete.")
            except urllib.error.HTTPError as err:
                tmp.unlink(missing_ok=True)
                raise self._romm_http_error(err) from err
            except (urllib.error.URLError, TimeoutError) as err:
                tmp.unlink(missing_ok=True)
                if time.monotonic() >= deadline:
                    raise ProviderError("The RomM download took too long.") from err
                raise ProviderError("Could not reach the RomM server.") from err
            except BaseException:
                tmp.unlink(missing_ok=True)
                raise
        if expected_hash and _md5(tmp).lower() != str(expected_hash).lower():
            tmp.unlink(missing_ok=True)
            raise ProviderError("The download from RomM did not match its checksum.")

    async def _device(self) -> str:
        """This console as a RomM device (registered once)."""
        device = self.ctx.db.setting("romm.device", "")
        if device:
            return device
        host = os.uname().nodename
        mid = _machine_id()
        device_host = f"{host}-{mid[:8]}" if (host and mid) else (mid[:12] or host)
        device_name = f"Mudos ({host})" if host else "Mudos"
        answer = await asyncio.to_thread(self._romm_call, "POST", "/api/devices", {
            "name": device_name, "platform": "linux", "client": "mudos", "client_version": "1",
            "hostname": device_host, "sync_mode": "api", "allow_existing": True})
        device = answer["device_id"]
        self.ctx.db.set_setting("romm.device", device)
        return device

    def _retro_files(self, game: dict) -> tuple[Path, dict[str, Path]]:
        """Where RetroArch keeps this game's saves, and those there are now:
        {slot: file}. The main save is the "autosave" slot (as the player's
        other devices name it); others (a clock) are "autosave.<ext>"."""
        install_path = game.get("install_path") or ""
        if not install_path and game.get("provider") == "romm":
            extra = game.get("extra") or {}
            if extra.get("system") and extra.get("rom_id") is not None:
                try:
                    install_path = str(self.ctx.library.provider("romm")._folder(extra["system"], extra["rom_id"]))
                except Exception:  # noqa: BLE001
                    install_path = ""
        target = Path(install_path) if install_path else Path()
        if target.is_file():
            folder, rom = target.parent, target
        elif target.is_dir():
            folder = target
            roms = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")]
            if not roms:
                raise ProviderError("Install it first.")
            rom = max(roms, key=lambda p: p.stat().st_size)
        else:
            raise ProviderError("Install it first.")
        name = rom.stem
        if zipfile.is_zipfile(rom):      # RetroArch names it after the game inside the zip
            with zipfile.ZipFile(rom) as z:
                inner = [i for i in z.infolist() if not i.is_dir()]
                if inner:
                    name = Path(max(inner, key=lambda i: i.file_size).filename).stem
        # RetroArch: saves/<the content's folder name>/<content name>.<ext>
        where = self.ctx.paths.games / "saves" / folder.name
        _lift_core_sorted(where, name)
        found = {}
        by_slot: dict[str, list[Path]] = {}
        for path in sorted(where.iterdir()) if where.is_dir() else []:
            suffix = _save_suffix(path.name, name)
            slot = _retro_slot(suffix) if suffix is not None else None
            if slot and path.is_file():
                by_slot.setdefault(slot, []).append(path)
        for slot, paths in by_slot.items():
            first_hash = _md5(paths[0])
            for path in paths[1:]:
                if _md5(path) != first_hash:
                    raise ProviderError(f"This game has two different saves here, {paths[0].name} and {path.name}. "
                                        "Rename or delete the one you don't use, then sync again.")
            groups: dict[str, list[Path]] = {}
            for path in paths:
                groups.setdefault(path.name.lower(), []).append(path)
            normalized: list[Path] = []
            for group in groups.values():
                suffix = _save_suffix(group[0].name, name) or ""
                canonical = _canonical_save_path(where, name, suffix)
                normalized.append(_normalize_case_variants(group, canonical))
            found[slot] = sorted(normalized, key=lambda p: p.name)[0]
        # Flycast's per-game cards are named after the disc's product code
        # (MK-51035.A1.bin), not the file: the folder is the game's own, so
        # every card in it is this game's.
        for path in sorted(where.iterdir()) if where.is_dir() else []:
            m = VMU_SUFFIX.search(path.name)
            if m and m.end() == len(path.name) and path.is_file():
                found.setdefault("autosave" + m.group(0), path)
        return where / name, found

    async def _romm(self, game: dict, direction: str, force: bool) -> int | None:
        device = await self._device()
        try:
            return await self._romm_as(device, game, direction, force)
        except UnknownDevice:
            if self.ctx.db.setting("romm.device", "") == device:
                self.ctx.db.set_setting("romm.device", "")
            # Once. Not forced: what the player chose was about other saves.
            return await self._romm_as(await self._device(), game, direction, False)

    async def _romm_as(self, device: str, game: dict, direction: str, force: bool) -> int | None:
        known = self._state(game["id"]).get("rommAgreed") or {}
        slots = known.get("slots", {}) if known.get("device") == device else {}
        stop = threading.Event()
        work = asyncio.ensure_future(asyncio.to_thread(self._romm_sync, game, device, direction, force, slots, stop))
        try:
            files, slots = await asyncio.shield(work)
        except asyncio.CancelledError:      # it must not write a save into a game that has started
            stop.set()
            await asyncio.gather(work, return_exceptions=True)
            raise
        self._set_state(game["id"], rommAgreed={"device": device, "slots": slots})
        return files

    def _romm_sync(self, game: dict, device: str, direction: str, force: bool, known: dict,
                   stop: threading.Event | None = None) -> tuple[int, dict]:
        """In a worker thread: no database here. ``known`` is what both sides
        held after the last sync, {slot: {"here": hash, "there": hash}}, and
        "untold" with the id of a download RomM has not been told of yet.
        Returns the number of files, and that again as it is now."""
        rom_id = int(game["extra"]["rom_id"])
        stem, local = self._retro_files(game)
        agreed = {slot: dict(was) for slot, was in known.items()}
        self._romm_tell(device, agreed)
        mine = [{"rom_id": rom_id, "file_name": p.name, "slot": slot, "emulator": "retroarch",
                 "content_hash": _md5(p), "updated_at": _iso(p.stat().st_mtime), "file_size_bytes": p.stat().st_size}
                for slot, p in local.items()]
        holds = {m["slot"]: m["content_hash"] for m in mine}
        # Coming down, saves only the server has are wanted too (a new
        # console, or after a reinstall): RomM lists those only if asked.
        plan = self._romm_call("POST", "/api/sync/negotiate", {"device_id": device, "saves": mine, "rom_ids": [rom_id],
                                                               "restore_unlisted": direction == "down"})
        # RomM says which side to take, but by date when another device sent
        # the save. What was the same on both sides tells who changed since.
        up, down, here, there = [], [], False, False
        taken = set(local)
        # The slots Mudos uses first, then the newest of any others.
        ops = sorted(plan["operations"], key=lambda op: op.get("server_updated_at") or "", reverse=True)
        for op in sorted(ops, key=lambda op: not (op.get("slot") or "autosave").startswith("autosave")):
            slot = op.get("slot") or "autosave"
            has, was = holds.get(slot), agreed.get(slot, {})
            if not op.get("save_id"):               # RomM has none
                if op["action"] == "upload" and has:
                    here = here or has != was.get("here")
                    up.append((slot, op))
                continue
            if "untracked" in (op.get("reason") or ""):     # the player turned it off for this console
                continue
            theirs = op.get("server_content_hash") or op["save_id"]
            if has and (has == theirs or (op["action"] == "no_op" and not op.get("server_content_hash"))):
                if was.get("here") != has or was.get("there") != theirs:
                    agreed[slot] = {"here": has, "there": theirs, "untold": op["save_id"]}
                continue
            target_ignored = was.get("ignored") == op["save_id"]
            changed = theirs != was.get("there") and not target_ignored
            if has and has != was.get("here"):
                here = True
                up.append((slot, op))
            elif has and force and direction == "up":
                up.append((slot, op))
            if changed or not has or (force and direction == "down"):
                target = self._romm_target(op, stem, local, taken)
                if target or has:
                    there = there or changed
                    down.append((slot, op, target))
        done, wanted = 0, down if direction == "down" else up
        copy, parts, placed = None, [], []
        try:
            if here and there and not force:
                raise SyncConflict("Saves changed both on this console and on RomM.")
            if direction == "down" and down:
                # Once, before the first: a snapshot per slot would rotate
                # the earlier history out (P2-9).
                copy = self.snapshot(game["id"], list(local.values()))
                for slot, op, target in down:
                    if stop is not None and stop.is_set():
                        raise ProviderError("The last sync did not finish.")
                    if not target:
                        raise ProviderError("The save on RomM is another emulator's. It can't be used here.")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    tmp = target.with_name(target.name + ".part")
                    parts.append((tmp, target, slot, op))
                    self._romm_download_to(op["save_id"], tmp, stop, expected_hash=op.get("server_content_hash"))
                if stop is not None and stop.is_set():
                    raise ProviderError("The last sync did not finish.")
                for tmp, target, slot, op in parts:     # only now that every file is here
                    tmp.replace(target)
                    placed.append(target)
                    when = _when(op.get("server_updated_at"))
                    if when:
                        os.utime(target, (when, when))
                    agreed[slot] = {"here": _md5(target), "untold": op["save_id"],
                                    "there": op.get("server_content_hash") or op["save_id"]}
                    done += 1
            elif direction == "up":
                uploaded: set[str] = set()
                for slot, op in up:
                    sent = _md5(local[slot])
                    answer = self._romm_upload(rom_id, slot, local[slot], device, plan["session_id"], force)
                    agreed[slot] = {"here": sent, "there": answer.get("content_hash") or answer.get("id")}
                    uploaded.add(slot)
                    done += 1
                if force:
                    # If the player chose to keep local over another emulator's
                    # save in this slot, remember that save_id so future syncs
                    # do not re-prompt until a new save appears on RomM.
                    for slot, op, target in down:
                        if target is None and op.get("save_id"):
                            theirs = op.get("server_content_hash") or op["save_id"]
                            if slot in uploaded:
                                if agreed[slot].get("there") is None:
                                    agreed[slot]["there"] = theirs
                                agreed[slot]["ignored"] = op["save_id"]
                            elif holds.get(slot):
                                agreed[slot] = {"here": holds[slot], "there": theirs, "ignored": op["save_id"]}
        except Exception as err:
            for tmp, *_ in parts:
                tmp.unlink(missing_ok=True)
            if placed:                  # not some files of one save and some of another
                for path in placed:
                    path.unlink(missing_ok=True)
                self._undo(copy)
            self._romm_done(plan, 0 if placed else done, 0 if isinstance(err, SyncConflict) else len(wanted) - done)
            raise
        self._romm_tell(device, agreed)
        self._romm_done(plan, done, 0)
        return len(self._retro_files(game)[1]), agreed

    @staticmethod
    def _romm_target(op: dict, stem: Path, local: dict[str, Path], taken: set[str]) -> Path | None:
        """The file a save on RomM belongs in here; None if RetroArch has no
        use for it. ``taken``: the slots that have a file, or will."""
        slot, ext = op.get("slot") or "autosave", Path(op["file_name"]).suffix.lower()
        if slot.startswith("autosave.") and VMU_SUFFIX.fullmatch(slot[len("autosave"):]):
            ext = slot[len("autosave"):]
        elif ext not in RETRO_SAVES:
            return None                 # another emulator's save (a zip of a folder)
        elif slot != "autosave" and not slot.startswith("autosave."):
            if _retro_slot(ext) in taken:
                return None             # a slot named by another app never goes over the save here
            taken.add(_retro_slot(ext))
        taken.add(slot)
        # Not with_suffix: "Dr. Mario (v1.2)" has dots of its own.
        return local.get(slot) or stem.with_name(stem.name + ext)

    def _romm_upload(self, rom_id: int, slot: str, path: Path, device: str, session: int, force: bool) -> dict:
        boundary = uuid.uuid4().hex
        quoted = path.name.replace('"', "%22").replace("\r", "%0D").replace("\n", "%0A")
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"saveFile\"; "
                f"filename=\"{quoted}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode() \
            + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        query = {"rom_id": rom_id, "emulator": "retroarch", "slot": slot, "device_id": device,
                 "content_hash": _md5(path), "session_id": session,
                 # RomM keeps the last few of each slot: history there too.
                 "autocleanup": "true", "autocleanup_limit": KEEP_SNAPSHOTS}
        if force:       # only when the player chose: without it RomM refuses to replace a save this console never saw
            query["overwrite"] = "true"
        try:
            return self._romm_call("POST", f"/api/saves?{urllib.parse.urlencode(query)}", data=body,
                                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}) or {}
        except ProviderError as err:
            if getattr(err.__cause__, "code", 0) == 409:
                raise SyncConflict("Saves changed both on this console and on RomM.") from err
            raise

    def _romm_tell(self, device: str, agreed: dict) -> None:
        """Tell RomM which of its saves this console holds. The saves are in
        place whatever it answers, so what fails is told at the next sync."""
        for was in agreed.values():
            if "untold" not in was:
                continue
            try:
                # In the body: RomM answers 422 to a device_id in the address.
                self._romm_call("POST", f"/api/saves/{was['untold']}/downloaded",
                                {"device_id": device, "content_hash": was["here"]})
            except (ProviderError, OSError, http.client.HTTPException) as err:
                if getattr(err.__cause__, "code", 0) != 404:        # 404: that version is gone
                    log.info("RomM was not told of a download, it will be at the next sync: %s", err)
                    continue
            del was["untold"]

    def _romm_done(self, plan: dict, done: int, failed: int) -> None:
        """Close RomM's record of this sync: for its own list, nothing depends on it."""
        with contextlib.suppress(ProviderError, OSError, http.client.HTTPException):
            self._romm_call("POST", f"/api/sync/sessions/{plan['session_id']}/complete",
                            {"operations_completed": done, "operations_failed": failed})


_MACHINE_ID_PATHS = (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id"))
_MACHINE_ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


def _machine_id(paths: tuple[Path, ...] | None = None) -> str:
    for path in paths if paths is not None else _MACHINE_ID_PATHS:
        try:
            val = path.read_text(encoding="ascii", errors="ignore").strip()
        except OSError:
            continue
        if _MACHINE_ID_RE.fullmatch(val):
            return val
    return ""
