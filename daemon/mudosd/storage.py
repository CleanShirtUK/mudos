"""Multi-storage management: internal drive, microSD cards, USB & secondary drives.

Handles block-device discovery via lsblk, auto-mounting of Linux game drives,
one-click formatting via allow-listed mudos-helper actions, per-drive install
roots, disconnected-drive preservation, and background moving of installed games.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import procutil
from .providers.base import ProviderError
from .rpc import RpcError

NON_MOVABLE_PROVIDERS: dict[str, str] = {
    "flatpak": "Flatpak apps stay on internal storage.",
    "battlenet": "Battle.net tracks its own install folder; reinstall on the other drive instead.",
}


def move_block_reason(game: dict[str, Any], *, is_console: bool = True) -> str:
    """Return a human-readable reason why `game` cannot be moved, or '' if movable."""
    if not game.get("installed"):
        return "Not installed"
    if (game.get("extra") or {}).get("managedInstall"):
        return "Its store decides where it is kept"
    if reason := NON_MOVABLE_PROVIDERS.get(str(game.get("provider") or "")):
        return reason
    is_steam_move = game.get("provider") == "steam" and is_console
    if not is_steam_move and not str(game.get("install_path") or "").strip():
        return "No install folder on record yet"
    return ""

if TYPE_CHECKING:
    from .context import Context
    from .jobs import Job

log = logging.getLogger("mudosd.storage")

LINUX_FS = {"ext4", "btrfs", "xfs", "f2fs"}
SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/efi", "/home", "/var", "/usr", "/etc"}
DEV_RE = re.compile(r"^(mmcblk[0-9]+|sd[a-z]+|nvme[0-9]+n[0-9]+)$")
PART_RE = re.compile(r"^(mmcblk[0-9]+p[0-9]+|sd[a-z]+[0-9]+|nvme[0-9]+n[0-9]+p[0-9]+)$")
LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
IDENTITY_TOKEN_RE = re.compile(r"^[A-Za-z0-9._-]+$")
MIN_DRIVE_BYTES = 256 * 1024 * 1024  # ignore tiny <256 MiB EFI/seed partitions
# What marks a fixed disk as another operating system's (P1-9): its EFI
# system partition, Microsoft's reserved and recovery partitions, NTFS,
# BitLocker, Apple's file systems. Storage never offers to format such a disk.
OS_PARTTYPES = {
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b": "EFI system",
    "e3c9e316-0b5c-4db8-817d-f92df00215ae": "Microsoft reserved",
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac": "Windows recovery",
    "0xef": "EFI system",
    "0x27": "Windows recovery",
}
OS_FSTYPES = {"ntfs": "Windows", "bitlocker": "Windows (BitLocker)", "apfs": "macOS", "hfsplus": "macOS"}
WATCH_INTERVAL = 10
MOVING = ".mudos-moving"     # see StorageManager._staging
RUN = f"move-{uuid.uuid4().hex[:8]}"     # this run of the service's folders in it
WATCH_MAX_BACKOFF = 60


def _fmt_gb(n: int) -> str:
    if n >= 1024 ** 4:
        return f"{n / 1024 ** 4:.1f} TB"
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.0f} GB"
    return f"{max(1, n // (1024 ** 2))} MB"


def _root_disk_name() -> str:
    """Block disk name backing / (e.g. 'nvme0n1' or 'vda')."""
    try:
        out = subprocess.check_output(["findmnt", "-n", "-o", "SOURCE", "/"], text=True, timeout=5).strip()
        src = out.split("[", 1)[0]
        pk = subprocess.check_output(["lsblk", "-no", "PKNAME", src], text=True, timeout=5).strip().splitlines()
        if pk and pk[0]:
            return pk[0].strip()
        return Path(src).name
    except Exception:  # noqa: BLE001
        return ""


def _os_disk(disk: dict[str, Any]) -> str:
    """Which other operating system a disk holds ("Windows", "macOS",
    "another operating system"), or "" when it holds none."""
    nodes = [disk, *(disk.get("children") or [])]
    found = ""
    for n in nodes:
        fs = str(n.get("fstype") or "").lower()
        if fs in OS_FSTYPES:
            return OS_FSTYPES[fs]
        if str(n.get("parttype") or "").lower() in OS_PARTTYPES:
            found = found or "another operating system"
    return found


def _disk_contents(disk: dict[str, Any]) -> list[dict[str, Any]]:
    """What a format would erase, for its confirmation."""
    out = []
    for n in disk.get("children") or []:
        out.append({
            "name": str(n.get("name") or ""),
            "fstype": str(n.get("fstype") or ""),
            "label": str(n.get("label") or n.get("partlabel") or ""),
            "size": int(n.get("size") or 0),
            "kind": OS_PARTTYPES.get(str(n.get("parttype") or "").lower(), ""),
        })
    return out


def _lsblk() -> list[dict[str, Any]]:
    # The kernel gives every drive (and every card put in a reader) a number it
    # doesn't use again until a restart. Read before the rest: a drive swapped
    # in between then has the old one's number, and formatting refuses it.
    seqs = {}
    for f in Path("/sys/block").glob("*/diskseq"):
        with contextlib.suppress(OSError):
            seqs[f.parent.name] = f.read_text().strip()
    try:
        out = subprocess.check_output(
            ["lsblk", "-J", "-b", "-o",
             "NAME,PATH,SIZE,TYPE,FSTYPE,MOUNTPOINT,LABEL,PARTLABEL,PARTTYPE,UUID,PARTUUID,MODEL,RM,TRAN,HOTPLUG,PKNAME,SERIAL,WWN"],
            text=True, timeout=5)
        data = json.loads(out)
        disks = data.get("blockdevices") or []
        for disk in disks:
            disk["diskseq"] = seqs.get(str(disk.get("name")), "")
        return disks
    except Exception as err:  # noqa: BLE001
        log.debug("lsblk unavailable: %s", err)
        return []


def _statvfs(path: Path) -> tuple[int, int, int]:
    try:
        st = shutil.disk_usage(path)
        return int(st.total), int(st.used), int(st.free)
    except OSError:
        return 0, 0, 0


def _drive_kind(disk: dict[str, Any]) -> str:
    name = str(disk.get("name") or "")
    tran = str(disk.get("tran") or "").lower()
    if tran == "mmc" or name.startswith("mmcblk"):
        return "sdcard"
    if tran == "usb" or bool(disk.get("rm")):
        return "usb"
    return "drive"


def _friendly_disk_name(disk: dict[str, Any], part: dict[str, Any] | None = None) -> str:
    label = str((part or {}).get("label") or disk.get("label") or "").strip()
    if label and label not in ("MUDOS_DECK", "MUDOS_PC", "MUDOS_BC250", "ARCHISO_EFI", "MUDOS-SEED"):
        return label
    kind = _drive_kind(disk)
    size = int((part or disk).get("size") or 0)
    if kind == "sdcard":
        return f"microSD Card ({_fmt_gb(size)})" if size else "microSD Card"
    model = str(disk.get("model") or "").strip()
    if model:
        return model
    if kind == "usb":
        return f"USB Drive ({_fmt_gb(size)})" if size else "USB Drive"
    return f"Secondary Drive ({_fmt_gb(size)})" if size else "Secondary Drive"


def _dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


class StorageManager:
    """Manages internal, removable, and custom storage locations across Mudos."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self._watch_task: asyncio.Task | None = None
        self._drives_cache: list[dict[str, Any]] = []
        self._cache_ts: float = 0.0
        self._last_ids: tuple[tuple[str, bool, str], ...] = ()
        self._ejected_ids: set[str] = set()
        # Drives the helper refused, and how they looked then: not tried again
        # (mounted and unmounted every scan) until they are changed or replugged.
        self._refused: dict[str, tuple] = {}

    # ---- settings ----------------------------------------------------------
    def _cfg(self) -> dict[str, Any]:
        raw = self.ctx.db.setting("storage", {}) or {}
        return {
            "defaultId": str(raw.get("defaultId") or "internal"),
            "alwaysAsk": bool(raw.get("alwaysAsk", True)),
            "extraFolders": list(raw.get("extraFolders") or []),
            "knownDrives": dict(raw.get("knownDrives") or {}),
        }

    def _save_cfg(self, cfg: dict[str, Any]) -> None:
        self.ctx.db.set_setting("storage", cfg)

    def default_id(self) -> str:
        cfg = self._cfg()
        wanted = cfg["defaultId"]
        drives = self.drives()
        if any(d["id"] == wanted and d["ready"] for d in drives):
            return wanted
        return "internal"

    def always_ask(self) -> bool:
        return self._cfg()["alwaysAsk"]

    # ---- discovery ---------------------------------------------------------
    def drives(self, force: bool = False) -> list[dict[str, Any]]:
        """Enumerate all internal, secondary, removable, and custom storage targets."""
        if not force and self._drives_cache and (time.monotonic() - self._cache_ts) < 5.0:
            return self._drives_cache
        cfg = self._cfg()
        result, known = self._scan_drives(cfg, self._games_by_storage())
        return self._apply_scan(cfg, result, known)

    async def _refresh_drives(self) -> list[dict[str, Any]]:
        # The SQLite connection belongs to the event loop. Capture all of
        # the scan's inputs here; the worker only accesses the filesystem.
        while True:
            cfg = self._cfg()
            cache_ts = self._cache_ts
            result, known = await asyncio.to_thread(self._scan_drives, cfg, self._games_by_storage())
            # A foreground scan can finish while the worker is running.
            # Its cache is newer, or a changed setting requires another scan.
            if cache_ts != self._cache_ts:
                return self._drives_cache
            if cfg == self._cfg():
                return self._apply_scan(cfg, result, known)

    def _scan_drives(self, cfg: dict[str, Any], games_by_drive: dict[str, tuple[int, int]]
                     ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Filesystem-only discovery, safe to run in a worker thread."""
        default_id = cfg["defaultId"]
        known = dict(cfg["knownDrives"])

        internal_root = self.ctx.paths.games
        itot, iused, ifree = _statvfs(self.ctx.paths.home)
        icount, isize = games_by_drive.get("internal", (0, 0))
        result: list[dict[str, Any]] = [{
            "id": "internal",
            "name": "Internal Storage",
            "kind": "internal",
            "device": "",
            "devName": "",
            "partName": "",
            "fstype": "",
            "mountPoint": str(self.ctx.paths.home),
            "gamesRoot": str(internal_root),
            "total": itot,
            "used": iused,
            "free": ifree,
            "removable": False,
            "mounted": True,
            "ready": True,
            "needsFormat": False,
            "default": False,
            "gameCount": icount,
            "gamesSize": isize,
        }]

        root_disk = _root_disk_name()
        seen_mounts = {str(self.ctx.paths.home.resolve())}

        for disk in _lsblk():
            dtype = str(disk.get("type") or "")
            dname = str(disk.get("name") or "")
            if dtype != "disk" or not dname:
                continue
            if dname.startswith(("loop", "zram", "sr", "ram", "dm-")):
                continue
            if root_disk and dname == root_disk:
                continue
            children = disk.get("children") or []
            if any(p.get("partlabel") == "MUDOS-RECOVERY" for p in children):
                continue
            # Skip any disk carrying system mountpoints
            all_nodes = [disk, *children]
            if any(str(n.get("mountpoint") or "") in SYSTEM_MOUNTS for n in all_nodes):
                continue

            kind = _drive_kind(disk)
            removable = kind in ("sdcard", "usb") or bool(disk.get("rm")) or bool(disk.get("hotplug"))
            disk_size = int(disk.get("size") or 0)
            if disk_size < MIN_DRIVE_BYTES:
                continue

            serial = str(disk.get("serial") or "").strip()
            seq = str(disk.get("diskseq") or "")
            identity = {
                "serial": serial,
                "diskSeq": seq,
                # What the player's answer about this drive is checked against
                # (rpc_format): its serial number where it has one, and its
                # number since the start, as cheap drives share serials and a
                # card reader has the same one for every card.
                "formatId": f"{serial or str(disk.get('wwn') or '').strip() or f'disk:{dname}'}#{seq}",
            }

            # Look for ready/mountable Linux partitions on this disk
            linux_parts = [
                p for p in children
                if str(p.get("fstype") or "").lower() in LINUX_FS
                and int(p.get("size") or 0) >= MIN_DRIVE_BYTES
            ]
            # Also handle superfloppy (filesystem directly on disk without partition table)
            if not linux_parts and str(disk.get("fstype") or "").lower() in LINUX_FS:
                linux_parts = [disk]

            if linux_parts:
                for p in linux_parts:
                    uuid = str(p.get("uuid") or "").strip()
                    pname = str(p.get("name") or dname)
                    sid = f"uuid:{uuid}" if uuid else f"part:{pname}"
                    mnt = str(p.get("mountpoint") or "").strip()
                    mounted = bool(mnt and Path(mnt).is_dir())
                    games_root = str(Path(mnt) / "MudosLibrary") if mounted else ""
                    writable = False
                    if mounted:
                        seen_mounts.add(str(Path(mnt).resolve()))
                        writable = _is_writable_root(Path(mnt))
                    tot, used, free = _statvfs(Path(mnt)) if mounted else (int(p.get("size") or 0), 0, 0)
                    name = _friendly_disk_name(disk, p)
                    gcount, gsize = games_by_drive.get(sid, (0, 0))
                    if mounted or sid in known:
                        known[sid] = {"name": name, "mountPoint": mnt or known.get(sid, {}).get("mountPoint", "")}
                    result.append({
                        "id": sid,
                        "uuid": uuid,
                        "partuuid": str(p.get("partuuid") or "").strip(),
                        "partDiskSeq": str(p.get("diskseq") or "").strip(),
                        "partSize": int(p.get("size") or 0),
                        **identity,
                        "name": name,
                        "kind": kind,
                        "device": str(disk.get("path") or f"/dev/{dname}"),
                        "devName": dname,
                        "partName": pname,
                        "fstype": str(p.get("fstype") or ""),
                        "mountPoint": mnt,
                        "gamesRoot": games_root,
                        "total": tot,
                        "used": used,
                        "free": free,
                        "removable": removable,
                        "mounted": mounted,
                        "ready": mounted and writable,
                        "needsFormat": False,
                        "needsMount": not mounted or not writable,
                        "default": False,
                        "gameCount": gcount,
                        "gamesSize": gsize,
                    })
            else:
                # Disk has no Linux game partition (e.g. FAT32/exFAT/NTFS/ISO9660/blank SD card)
                sid = f"disk:{dname}"
                fstype = str(disk.get("fstype") or (children[0].get("fstype") if children else "") or "unformatted")
                name = _friendly_disk_name(disk)
                # A fixed disk with Windows (or its boot partitions) on it is
                # listed, never offered for a format (P1-9: dual boot put the
                # whole Windows install two presses away).
                os_name = "" if removable else _os_disk(disk)
                result.append({
                    "id": sid,
                    **identity,
                    "name": name,
                    "kind": kind,
                    "device": str(disk.get("path") or f"/dev/{dname}"),
                    "devName": dname,
                    "partName": "",
                    "fstype": fstype,
                    "mountPoint": "",
                    "gamesRoot": "",
                    "total": disk_size,
                    "used": 0,
                    "free": 0,
                    "removable": removable,
                    "mounted": False,
                    "ready": False,
                    "needsFormat": not os_name,
                    "osDisk": os_name,
                    "contents": _disk_contents(disk),
                    "needsMount": False,
                    "default": False,
                    "gameCount": 0,
                    "gamesSize": 0,
                })

        # User-added custom folders (especially helpful on Desktop or multi-drive PCs)
        for entry in cfg["extraFolders"]:
            fpath = Path(str(entry.get("path") or "")).expanduser()
            sid = str(entry.get("id") or "")
            if not sid or not str(fpath):
                continue
            mounted = fpath.is_dir()
            writable = mounted and os.access(fpath, os.W_OK)
            tot, used, free = _statvfs(fpath) if mounted else (0, 0, 0)
            name = str(entry.get("name") or fpath.name or str(fpath))
            gcount, gsize = games_by_drive.get(sid, (0, 0))
            if known.get(sid, {}).get("name") != name:
                known[sid] = {"name": name, "mountPoint": str(fpath)}
            result.append({
                "id": sid,
                "name": name,
                "kind": "folder",
                "device": "",
                "devName": "",
                "partName": "",
                "fstype": "folder",
                "mountPoint": str(fpath),
                "gamesRoot": str(fpath),
                "total": tot,
                "used": used,
                "free": free,
                "removable": False,
                "mounted": mounted,
                "ready": mounted and writable,
                "needsFormat": False,
                "needsMount": False,
                "custom": True,
                "default": False,
                "gameCount": gcount,
                "gamesSize": gsize,
            })

        # Mark effective default
        effective_default = default_id if any(d["id"] == default_id and d["ready"] for d in result) else "internal"
        for d in result:
            d["default"] = d["id"] == effective_default

        return result, known

    def _apply_scan(self, cfg: dict[str, Any], result: list[dict[str, Any]],
                    known: dict[str, Any]) -> list[dict[str, Any]]:
        if cfg["knownDrives"] != known:
            cfg["knownDrives"] = known
            self._save_cfg(cfg)

        self._drives_cache = result
        self._cache_ts = time.monotonic()
        return result

    def _games_by_storage(self) -> dict[str, tuple[int, int]]:
        rows = self.ctx.db.conn.execute(
            "SELECT storage_id, COUNT(*), COALESCE(SUM(install_size), 0) "
            "FROM games WHERE installed = 1 GROUP BY storage_id"
        ).fetchall()
        return {str(r[0] or "internal"): (int(r[1]), int(r[2])) for r in rows}

    def drive(self, storage_id: str) -> dict[str, Any] | None:
        return next((d for d in self.drives() if d["id"] == storage_id), None)

    def mounted_ids(self) -> set[str]:
        drives = self._drives_cache if self._drives_cache else self.drives()
        return {d["id"] for d in drives if d.get("ready") or d.get("mounted")} | {"internal"}

    def is_mounted(self, storage_id: str) -> bool:
        if not storage_id or storage_id == "internal":
            return True
        return storage_id in self.mounted_ids()

    def drive_name(self, storage_id: str) -> str:
        if not storage_id or storage_id == "internal":
            return "Internal Storage"
        for d in self._drives_cache:
            if d["id"] == storage_id:
                return d["name"]
        known = self._cfg()["knownDrives"].get(storage_id) or {}
        return str(known.get("name") or "External Drive")

    def storage_id_for_path(self, path: str | Path) -> str:
        """Map an install path on disk to its owning storage_id (uses cached mounts)."""
        if not path:
            return "internal"
        try:
            resolved = str(Path(path).resolve())
        except OSError:
            resolved = str(path)
        best_id = "internal"
        best_len = 0
        for d in self._drives_cache:
            if d["id"] == "internal":
                continue
            for root in (d.get("gamesRoot"), d.get("mountPoint")):
                if not root:
                    continue
                try:
                    r = str(Path(root).resolve())
                except OSError:
                    r = root
                if (resolved == r or resolved.startswith(r + "/")) and len(r) > best_len:
                    best_id = d["id"]
                    best_len = len(r)
        return best_id

    def install_root_for(self, provider_id: str, storage_id: str = "") -> Path:
        """Target provider directory on the requested (or default) storage drive."""
        sid = storage_id or self.default_id()
        d = self.drive(sid)
        if not d or not d.get("ready"):
            if storage_id and storage_id != "internal":
                raise RpcError(f"Storage drive '{self.drive_name(storage_id)}' is not ready.", code=412)
            base = self.ctx.paths.install_root(provider_id)
        else:
            base = Path(d["gamesRoot"]) / provider_id
        base.mkdir(parents=True, exist_ok=True)
        if provider_id == "steam":
            (base / "steamapps").mkdir(parents=True, exist_ok=True)
        return base

    def provider_roots(self, provider_id: str) -> list[Path]:
        """All mounted provider roots across internal + removable drives."""
        roots: list[Path] = []
        seen: set[str] = set()
        for d in self.drives():
            if not d.get("mounted") or not d.get("gamesRoot"):
                continue
            p = Path(d["gamesRoot"]) / provider_id
            key = str(p)
            if key not in seen and p.is_dir():
                seen.add(key)
                roots.append(p)
        default_root = self.ctx.paths.install_root(provider_id)
        if str(default_root) not in seen:
            roots.insert(0, default_root)
        return roots

    def roms_roots(self) -> list[Path]:
        """All mounted local ROM roots (internal ~/Games/roms + external MudosLibrary/roms)."""
        roots: list[Path] = []
        seen: set[str] = set()
        for d in self.drives():
            if not d.get("mounted") or not d.get("gamesRoot"):
                continue
            p = Path(d["gamesRoot"]) / "roms"
            key = str(p)
            if key not in seen and p.is_dir():
                seen.add(key)
                roots.append(p)
        if str(self.ctx.paths.roms) not in seen:
            roots.insert(0, self.ctx.paths.roms)
        return roots

    # ---- lifecycle & hotplug -----------------------------------------------
    def start(self) -> None:
        if self._watch_task is None:
            self._watch_task = asyncio.create_task(self._startup_and_watch())

    async def close(self) -> None:
        if self._watch_task:
            self._watch_task.cancel()
            try:
                await self._watch_task
            except asyncio.CancelledError:
                pass
            self._watch_task = None

    async def _startup_and_watch(self) -> None:
        backoff = 1
        cleared = False
        while True:
            try:
                await self._refresh_drives()
                await self._auto_mount_known()
                if not cleared:
                    cleared = True
                    await self._clear_staging()
                    self.recover_pending_moves()
                elif self.ctx.db.setting("storage.pendingMove", []):
                    self.recover_pending_moves()
                self._snapshot_and_notify(force=False)
                backoff = 1
                await asyncio.sleep(WATCH_INTERVAL)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("storage watcher failed; retrying in %s seconds", backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, WATCH_MAX_BACKOFF)

    async def _auto_mount_known(self) -> None:
        """Auto-mount unmounted Linux partitions labeled MUDOS-* or previously known."""
        if self.ctx.mode != "console":
            return
        known = self._cfg()["knownDrives"]
        drives = self._drives_cache or await self._refresh_drives()
        present_ids = {d["id"] for d in drives}
        self._ejected_ids &= present_ids
        looks = {d["id"]: (d.get("partName"), d.get("fstype"), d.get("total"), d.get("mountPoint")) for d in drives}
        self._refused = {i: look for i, look in self._refused.items() if looks.get(i) == look}
        for d in drives:
            if d["id"] in self._ejected_ids or d["id"] in self._refused:
                continue
            if (d.get("needsMount") and d.get("partName")
                    and (d["id"] in known or d["name"].upper().startswith("MUDOS"))):
                if not _mount_identity(d):
                    log.warning("auto-mount %s skipped: missing stable device identity", d["partName"])
                    continue
                try:
                    await self._run_helper(_mount_action(d["partName"], d))
                except (RpcError, procutil.CommandError, OSError) as err:
                    log.warning("auto-mount %s skipped: %s", d["partName"], err)
                    if "refusing" in str(err):
                        self._refused[d["id"]] = looks[d["id"]]
                    continue
                log.info("auto-mounted game drive %s (%s)", d["name"], d["partName"])
                await self._refresh_drives()

    def _snapshot_and_notify(self, force: bool = False) -> None:
        drives = self.drives(force=force)
        sig = tuple((d["id"], bool(d["ready"]), str(d.get("mountPoint") or "")) for d in drives)
        if force or (self._last_ids and sig != self._last_ids):
            self._last_ids = sig
            self.ctx.rpc.notify("storage.changed", self._list_status(drives))
            # Touch any game on a removable drive so disconnected badges update live
            for g in self.ctx.db.games():
                if g.get("installed") and g.get("storage_id") not in ("", "internal", None):
                    self.ctx.library.touch(g["id"])
            # Refresh local/multi-root providers when a drive appears (if loop is running)
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            self.ctx.library.refresh()
        elif not self._last_ids:
            self._last_ids = sig

    async def _run_helper(self, action: str) -> None:
        if os.geteuid() == 0:
            helper = Path("/usr/lib/mudos/mudos-helper")
            if helper.is_file():
                await procutil.run([str(helper), action], timeout=300)
                return
        # Console mode uses allow-listed polkit unit mudos-helper@<escaped>.service
        try:
            await procutil.run_helper(action, timeout=300)
        except procutil.CommandError as err:
            raise RpcError(f"Storage action failed: {err.output.strip() or err}") from err

    # ---- RPC surface -------------------------------------------------------
    def rpc_list(self) -> dict[str, Any]:
        return self._list_status(self.drives(force=True))

    def _list_status(self, drives: list[dict[str, Any]]) -> dict[str, Any]:
        cfg = self._cfg()
        default_id = next((d["id"] for d in drives if d.get("default")), "internal")
        return {
            "drives": drives,
            "defaultId": default_id,
            "alwaysAsk": cfg["alwaysAsk"],
        }

    def rpc_set_default(self, storage_id: str) -> dict[str, Any]:
        d = self.drive(storage_id)
        if not d or not d.get("ready"):
            raise RpcError("Selected drive is not ready for games.", code=412)
        cfg = self._cfg()
        cfg["defaultId"] = storage_id
        self._save_cfg(cfg)
        out = self.rpc_list()
        self.ctx.rpc.notify("storage.changed", out)
        return out

    def rpc_set_always_ask(self, always_ask: bool) -> dict[str, Any]:
        cfg = self._cfg()
        cfg["alwaysAsk"] = bool(always_ask)
        self._save_cfg(cfg)
        out = self.rpc_list()
        self.ctx.rpc.notify("storage.changed", out)
        return out

    def _still_there(self, storage_id: str) -> dict[str, Any]:
        """A drive the player chose, looked up again now: another may have
        taken its place, and its name (sdb), since the list was shown."""
        d = next((d for d in self.drives(force=True) if d["id"] == storage_id), None)
        if not d:
            raise RpcError("That drive was taken out or changed. Choose it again.", code=409)
        return d

    def _format_token_key(self, device: str, id: str, total: int) -> tuple[int, str, str, int]:
        from .rpc import current_peer
        peer = current_peer.get()
        return (peer.pid if peer else 0, device, id, total)

    def _validate_format_target(self, device: str, id: str, total: int) -> tuple[str, str, dict[str, Any]]:
        dev = Path(device).name if device.startswith("/dev/") else device.strip()
        if not DEV_RE.fullmatch(dev):
            raise RpcError(f"Unsupported block device: {device}")
        d = next((d for d in self.drives(force=True) if d.get("devName") == dev), None)
        if not d or not id or d["formatId"] != id or not total or d["total"] != total:
            raise RpcError("Nothing was erased: that drive was taken out or changed. Choose it again.", code=409)
        if d.get("osDisk"):
            raise RpcError(f"/dev/{dev} holds {d['osDisk']}: Mudos won't format it.", code=412)
        if not d["needsFormat"] or not d["diskSeq"]:
            raise RpcError("Nothing was erased: Mudos can't format this drive.", code=412)
        return dev, id, d

    def rpc_prepare_format(self, device: str = "", id: str = "", total: int = 0) -> dict[str, Any]:
        """Issue a single-use 60s confirmation token bound to the caller and drive."""
        import secrets
        dev, fmt_id, d = self._validate_format_target(device, id, total)
        now = time.monotonic()
        tokens = getattr(self, "_format_tokens", None)
        if tokens is None:
            tokens = self._format_tokens = {}
        for k, (exp, *_rest) in list(tokens.items()):
            if exp <= now:
                tokens.pop(k, None)
        token = secrets.token_urlsafe(24)
        tokens[token] = (now + 60.0, *self._format_token_key(dev, fmt_id, d["total"]))
        return {"confirmToken": token, "expiresIn": 60}

    async def rpc_format(self, device: str = "", id: str = "", total: int = 0,
                         label: str = "MUDOS_GAMES", confirm_token: str = "") -> dict[str, Any]:
        """Erase the drive the player was asked about: `id` and `total` are
        the formatId and total the list had for it. The helper checks its size
        and number once more, right before it erases."""
        clean_label = re.sub(r"[^A-Za-z0-9_]", "_", (label or "MUDOS_GAMES"))[:16].strip("_") or "MUDOS_GAMES"
        if not LABEL_RE.fullmatch(clean_label):
            clean_label = "MUDOS_GAMES"
        dev, fmt_id, d = self._validate_format_target(device, id, total)
        if getattr(self.ctx.rpc, "require_confirm_tokens", False):
            tokens = getattr(self, "_format_tokens", None) or {}
            entry = tokens.pop(confirm_token, None) if confirm_token else None
            now = time.monotonic()
            want = self._format_token_key(dev, fmt_id, d["total"])
            if not entry or entry[0] <= now or entry[1:] != want:
                raise RpcError("Confirmation required from the console before formatting. If Mudos just updated, restart the console session and try again.", code=403)
        log.info("formatting /dev/%s as %s for Mudos", dev, clean_label)
        await self._run_helper(f"storage_format:{dev}:{clean_label}:{d['total']}:{d['diskSeq']}")
        await asyncio.sleep(1.0)
        out = self.rpc_list()
        self._last_ids = tuple((d["id"], bool(d["ready"]), str(d.get("mountPoint") or "")) for d in out["drives"])
        self.ctx.rpc.notify("storage.changed", out)
        return out

    async def rpc_mount(self, device: str, id: str = "") -> dict[str, Any]:
        part = Path(device).name if device.startswith("/dev/") else device.strip()
        if not PART_RE.fullmatch(part):
            raise RpcError(f"Unsupported partition: {device}")
        chosen: dict[str, Any] | None = None
        if id:
            chosen = self._still_there(id)
            if chosen.get("partName") != part:
                raise RpcError("That drive was taken out or changed. Choose it again.", code=409)
        else:
            chosen = next((d for d in self.drives() if d.get("partName") == part), None)
        await self._run_helper(_mount_action(part, chosen))
        await asyncio.sleep(0.5)
        for d in self.drives():
            if d.get("partName") == part:
                self._ejected_ids.discard(d["id"])
        self._snapshot_and_notify(force=True)
        return self.rpc_list()

    async def rpc_eject(self, storage_id: str) -> dict[str, Any]:
        d = self._still_there(storage_id)
        if not d.get("removable") or not d.get("devName"):
            raise RpcError("Only removable drives can be ejected.")
        self._ejected_ids.add(storage_id)
        await self._run_helper(f"storage_eject:{d['devName']}")
        await asyncio.sleep(0.5)
        self._snapshot_and_notify(force=True)
        return self.rpc_list()

    def rpc_add_folder(self, path: str, name: str = "") -> dict[str, Any]:
        p = Path(path).expanduser().resolve()
        if not p.is_dir():
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError as err:
                raise RpcError(f"Could not create folder: {err}") from err
        if not os.access(p, os.W_OK):
            raise RpcError("Folder is not writable.")
        cfg = self._cfg()
        sid = f"folder:{p}"
        if not any(e.get("id") == sid for e in cfg["extraFolders"]):
            cfg["extraFolders"].append({"id": sid, "path": str(p), "name": (name or p.name or str(p)).strip()})
            self._save_cfg(cfg)
        self._snapshot_and_notify(force=True)
        return self.rpc_list()

    def rpc_remove_folder(self, storage_id: str) -> dict[str, Any]:
        cfg = self._cfg()
        before = len(cfg["extraFolders"])
        cfg["extraFolders"] = [e for e in cfg["extraFolders"] if e.get("id") != storage_id]
        if len(cfg["extraFolders"]) == before:
            raise RpcError("Custom folder not found.", code=404)
        if cfg["defaultId"] == storage_id:
            cfg["defaultId"] = "internal"
        self._save_cfg(cfg)
        self._snapshot_and_notify(force=True)
        return self.rpc_list()

    def _move_roots(self, provider_id: str) -> list[tuple[Path, int]]:
        """Where a provider's installed games may live, with the depth below
        that root a single game's files sit at (ROMs and RomM downloads are
        `<root>/<system>/<game>`; everything else is `<root>/<game>`)."""
        if provider_id == "emulation":
            roots = [self.ctx.paths.roms, *self.roms_roots()]
            depth = 2
        else:
            roots = list(self.provider_roots(provider_id))
            depth = 2 if provider_id == "romm" else 1
        return [(r, depth) for r in roots]

    @staticmethod
    def _staging(games_root: Path, beside: Path) -> Path:
        """A new place, out of every store's sight, for a moving game's files
        until they are all there, or while they are being deleted. On the same
        drive as `beside`: a rename from there is all or nothing."""
        try:
            same = games_root.stat().st_dev == beside.stat().st_dev
        except OSError:
            same = False
        folder = (games_root if same else beside) / MOVING
        if folder.is_symlink():
            raise RpcError(f"{folder} is a link; it can't be used to move games.", code=412)
        return folder / f"{RUN}{uuid.uuid4().hex}"

    async def _clear_staging(self) -> None:
        """What a move cut short by a power cut left behind: only folders
        _staging named, and in an earlier run of the service."""
        for d in self.drives():
            if not (d.get("ready") and d.get("gamesRoot")):
                continue
            folder = Path(d["gamesRoot"]) / MOVING
            if folder.is_symlink() or not folder.is_dir():
                continue
            for item in list(folder.iterdir()):
                if (re.fullmatch("move-[0-9a-f]{40}", item.name) and not item.name.startswith(RUN)
                        and not item.is_symlink()):
                    log.info("removing what an interrupted move left on %s", d["name"])
                    await asyncio.to_thread(shutil.rmtree, item, True)

    def _pending_moves(self) -> list[dict[str, Any]]:
        raw = self.ctx.db.setting("storage.pendingMove", [])
        if isinstance(raw, dict):
            return [raw]
        return [e for e in (raw or []) if isinstance(e, dict)]

    def _record_pending_move(self, entry: dict[str, Any]) -> None:
        entries = [e for e in self._pending_moves() if e.get("gameId") != entry.get("gameId")]
        entries.append(entry)
        self.ctx.db.set_setting("storage.pendingMove", entries)

    def _clear_pending_move(self, game_id: str) -> None:
        remaining = [e for e in self._pending_moves() if e.get("gameId") != game_id]
        self.ctx.db.set_setting("storage.pendingMove", remaining)

    def recover_pending_moves(self) -> None:
        """Clean up leftovers from moves interrupted by a power cut.

        Uses ``storage.pendingMove`` together with the game's recorded
        ``install_path`` to remove only the non-authoritative copy (abandoned
        ``dst`` when the DB still points at ``src``, or leftover ``src`` when
        the DB already moved to ``dst``), strictly inside validated move roots.
        """
        entries = self._pending_moves()
        if not entries:
            return
        keep: list[dict[str, Any]] = []
        changed = False
        for entry in entries:
            game_id = str(entry.get("gameId") or "").strip()
            src_raw = str(entry.get("src") or "").strip()
            dst_raw = str(entry.get("dst") or "").strip()
            provider_id = str(entry.get("provider") or "").strip()
            src_root = str(entry.get("srcRoot") or "").strip()
            dst_root = str(entry.get("dstRoot") or "").strip()
            target_sid = str(entry.get("targetStorageId") or "").strip()
            source_sid = str(entry.get("sourceStorageId") or "").strip()
            raw_extras = entry.get("extras") or []
            if not (game_id and src_raw and dst_raw and provider_id):
                changed = True
                continue
            game = self.ctx.db.game(game_id)
            if not game:
                changed = True
                continue
            jobs = getattr(self.ctx, "jobs", None)
            if jobs is not None and any(
                j.get("gameId") == game_id and j.get("kind") == "move"
                and j.get("state") in ("queued", "running")
                for j in jobs.active()
            ):
                keep.append(entry)
                continue
            cur_raw = str(game.get("install_path") or "").strip()
            if not cur_raw or not Path(cur_raw).is_absolute():
                changed = True
                continue
            cur_path = _resolved(Path(cur_raw))
            src_path = _resolved(Path(src_raw))
            dst_path = _resolved(Path(dst_raw))
            extras: list[tuple[str, str]] = []
            if isinstance(raw_extras, list):
                for item in raw_extras:
                    if (isinstance(item, (list, tuple)) and len(item) == 2
                            and str(item[0]).strip() and str(item[1]).strip()):
                        extras.append((str(item[0]).strip(), str(item[1]).strip()))

            def _dest_base(dst_root: str = dst_root, target_sid: str = target_sid,
                           provider_id: str = provider_id) -> Path | None:
                root: Path | None = None
                if dst_root:
                    root = Path(dst_root)
                elif target_sid:
                    drive = self.drive(target_sid)
                    if drive and drive.get("gamesRoot"):
                        root = Path(drive["gamesRoot"])
                if root is None or not root.exists():
                    return None
                return (root / "roms") if provider_id == "emulation" else (root / provider_id)

            if cur_path == src_path:
                # Move never committed to DB: src is authoritative; clean ONLY
                # staged destination objects whose lstat identity matches the journal.
                if target_sid and not self.is_mounted(target_sid):
                    keep.append(entry)
                    continue
                if dst_root and not Path(dst_root).exists():
                    keep.append(entry)
                    continue
                dest_base = _dest_base()
                if dest_base is None:
                    keep.append(entry)
                    continue
                published = entry.get("published")
                if not isinstance(published, list) or not published:
                    log.warning("skipping pending move cleanup for %s: no published object identity recorded", game_id)
                    changed = True
                    continue
                move_roots = self._move_roots(provider_id)
                protected = self._protected_roots()
                for item in published:
                    if not isinstance(item, dict):
                        continue
                    item_src_raw = str(item.get("src") or "").strip()
                    item_dst_raw = str(item.get("dst") or "").strip()
                    dev, ino, is_dir = item.get("dev"), item.get("ino"), item.get("isDir")
                    manifest = item.get("manifest")
                    if not (item_src_raw and item_dst_raw
                            and type(dev) is int and type(ino) is int and type(is_dir) is bool
                            and isinstance(manifest, list) and manifest):
                        log.warning("preserving ambiguous move target %s for %s (missing identity or manifest)", item_dst_raw, game_id)
                        continue
                    try:
                        item_src = _check_move_source(item_src_raw, move_roots, protected, game.get("title") or game_id)
                        _check_move_dest(Path(item_dst_raw), item_src, dest_base, protected)
                    except RpcError as err:
                        log.warning("skipping unsafe pending move recovery for %s: %s", game_id, err)
                        continue
                    if not item_src.exists():
                        keep.append(entry)
                        break
                    item_dst = Path(item_dst_raw)
                    try:
                        st = item_dst.lstat()
                    except FileNotFoundError:
                        continue
                    except OSError as err:
                        log.warning("preserving unreadable move target %s for %s: %s", item_dst, game_id, err)
                        continue
                    if stat.S_ISLNK(st.st_mode) or not _stat_matches(st, dev, ino, is_dir):
                        log.warning("preserving ambiguous move target %s for %s (identity mismatch)", item_dst, game_id)
                        continue
                    if not _verify_manifest(item_dst, dev, ino, is_dir, manifest):
                        log.warning("preserving modified move target %s for %s (manifest mismatch)", item_dst, game_id)
                        continue
                    log.info("removing abandoned move copy %s for %s", item_dst, game_id)
                    _remove_path_safe(item_dst)
                else:
                    changed = True
            elif cur_path == dst_path:
                # Move committed to DB: dst is authoritative; clean leftover src ONLY
                # after verifying the ENTIRE destination manifest is intact and complete.
                if source_sid and not self.is_mounted(source_sid):
                    keep.append(entry)
                    continue
                if src_root and not Path(src_root).exists():
                    keep.append(entry)
                    continue
                if target_sid and not self.is_mounted(target_sid):
                    keep.append(entry)
                    continue
                dest_base = _dest_base()
                if dest_base is None:
                    keep.append(entry)
                    continue
                published = entry.get("published")
                if not isinstance(published, list) or not published:
                    log.warning("keeping source for %s: missing destination copy manifest", game_id)
                    keep.append(entry)
                    continue
                move_roots = self._move_roots(provider_id)
                protected = self._protected_roots()
                expected_pairs = {(str(_resolved(Path(src_raw))), str(_resolved(Path(dst_raw))))}
                for esrc_raw, edst_raw in extras:
                    expected_pairs.add((str(_resolved(Path(esrc_raw))), str(_resolved(Path(edst_raw)))))
                verified_pairs: set[tuple[str, str]] = set()
                to_remove: list[Path] = []
                all_ok = True
                for item in published:
                    if not isinstance(item, dict):
                        all_ok = False
                        break
                    item_src_raw = str(item.get("src") or "").strip()
                    item_dst_raw = str(item.get("dst") or "").strip()
                    dev, ino, is_dir = item.get("dev"), item.get("ino"), item.get("isDir")
                    manifest = item.get("manifest")
                    if not (item_src_raw and item_dst_raw
                            and type(dev) is int and type(ino) is int and type(is_dir) is bool
                            and isinstance(manifest, list) and manifest):
                        all_ok = False
                        break
                    try:
                        item_src = _check_move_source(item_src_raw, move_roots, protected, game.get("title") or game_id)
                        item_dst = _check_move_source(item_dst_raw, move_roots, protected, game.get("title") or game_id)
                        _check_move_dest(item_dst, item_src, dest_base, protected)
                    except RpcError as err:
                        log.warning("skipping unsafe pending move recovery for %s: %s", game_id, err)
                        all_ok = False
                        break
                    if not _verify_manifest(Path(item_dst_raw), dev, ino, is_dir, manifest):
                        log.warning("keeping source for %s: destination copy %s is incomplete or mismatched", game_id, item_dst_raw)
                        all_ok = False
                        break
                    verified_pairs.add((str(_resolved(Path(item_src_raw))), str(_resolved(Path(item_dst_raw)))))
                    if item_src.exists() or item_src.is_symlink():
                        to_remove.append(item_src)
                if not all_ok or not expected_pairs.issubset(verified_pairs):
                    if all_ok:
                        log.warning("keeping source for %s: destination manifest missing expected members", game_id)
                    keep.append(entry)
                    continue
                if to_remove:
                    old_root = Path(src_root) if src_root and Path(src_root).is_dir() else to_remove[0].parent
                    log.info("removing leftover source copy for %s after completed move", game_id)
                    _remove_moved(to_remove, self._staging(old_root, to_remove[0].parent), threading.Event())
                changed = True
            else:
                changed = True
        if changed or len(keep) != len(entries):
            self.ctx.db.set_setting("storage.pendingMove", keep)

    def _protected_roots(self) -> list[Path]:
        """Directories a move must never treat as one game's files."""
        prot: list[Path] = [Path("/"), self.ctx.paths.home, self.ctx.paths.games, self.ctx.paths.roms]
        try:
            prot.append(Path.home())
        except RuntimeError:
            pass
        provider_ids = list(getattr(self.ctx.library, "providers", {}) or {})
        for d in self.drives():
            for key in ("mountPoint", "gamesRoot"):
                if d.get(key):
                    prot.append(Path(d[key]))
            if d.get("gamesRoot"):
                base = Path(d["gamesRoot"])
                prot.append(base / "roms")
                prot.extend(base / pid for pid in provider_ids)
        return prot

    def rpc_move_game(self, game_id: str, target_storage_id: str) -> dict[str, Any]:
        game = self.ctx.library.game(game_id)
        if block := move_block_reason(game, is_console=self.ctx.mode == "console"):
            if (game.get("extra") or {}).get("managedInstall"):
                raise RpcError("Manage this game's installation in its launcher from Accounts.", code=412)
            if not game.get("installed"):
                raise RpcError(f"{game['title']} is not installed.", code=412)
            raise RpcError(block, code=412)
        self.ctx.library.check_not_running(game)
        current_sid = game.get("storage_id") or "internal"
        if current_sid == target_storage_id:
            raise RpcError(f"{game['title']} is already on {self.drive_name(target_storage_id)}.")
        target = self.drive(target_storage_id)
        if not target or not target.get("ready"):
            raise RpcError("Target storage drive is not ready.", code=412)
        if not self.is_mounted(current_sid):
            raise RpcError(f"Reconnect {self.drive_name(current_sid)} before moving {game['title']}.", code=412)
        is_steam_move = game["provider"] == "steam" and self.ctx.mode == "console"
        src_checked: Path | None = None
        if not is_steam_move:
            src_checked = _check_move_source(game.get("install_path"), self._move_roots(game["provider"]),
                                             self._protected_roots(), game["title"])
        need = int(game.get("install_size") or 0)
        if not need and src_checked is not None and src_checked.exists():
            need = _path_size_no_follow(src_checked)
        if need and target["free"] and need > target["free"] - 128 * 1024 * 1024:
            raise RpcError(f"Not enough free space on {target['name']}.", code=412)

        async def work(job: Job) -> None:
            # Its turn may come much later, with another drive in that place.
            target = self._still_there(target_storage_id)
            if not target["ready"]:
                raise RpcError("Target storage drive is not ready.", code=412)
            provider_id = game["provider"]
            dest_provider_root = self.install_root_for(provider_id, target_storage_id)
            job.update(stage=f"Moving to {target['name']}", progress=0.0, total=need, force=True)

            if provider_id == "steam" and self.ctx.mode == "console":
                steam = self.ctx.library.provider("steam")
                if hasattr(steam, "move_game"):
                    new_path = await steam.move_game(game, dest_provider_root, job)
                    self.ctx.db.update_game(game_id, install_path=str(new_path), storage_id=target_storage_id)
                    self.ctx.library.touch(game_id)
                    self._snapshot_and_notify(force=True)
                    self.ctx.library.refresh("steam")
                    return

            src = _check_move_source(game.get("install_path"), self._move_roots(provider_id),
                                     self._protected_roots(), game["title"])
            if not src.exists():
                raise RpcError(f"Could not find installed files for {game['title']}.")
            move_need = need or await asyncio.to_thread(_path_size_no_follow, src)
            if move_need and target["free"] and move_need > target["free"] - 128 * 1024 * 1024:
                raise RpcError(f"Not enough free space on {target['name']}.", code=412)
            job.update(total=move_need)
            if provider_id == "romm":
                system_id = game["extra"].get("system", "unknown")
                rom_id = str(game["extra"].get("rom_id", game["key"]))
                dst = dest_provider_root / system_id / rom_id
            elif provider_id == "emulation":
                # Where it is under its own roms folder: two "Disc 1.chd" in
                # folders of their own stay apart.
                dst = Path(target["gamesRoot"]) / "roms" / _below(src, self._move_roots(provider_id))
            else:
                dst = dest_provider_root / src.name

            if dst.resolve() == src.resolve():
                return
            dest_base = (Path(target["gamesRoot"]) / "roms") if provider_id == "emulation" else dest_provider_root
            _check_move_dest(dst, src, dest_base, self._protected_roots())
            # A disc game's .cue/.gdi/.m3u moves with the files it names
            # (P2-10): moving it alone broke the game on both drives.
            extras = _disc_members(src, dst) if provider_id == "emulation" and src.is_file() else []
            for esrc, edst in extras:
                _check_move_dest(edst, esrc, dest_base, self._protected_roots())
            old_root = next((Path(d["gamesRoot"]) for d in self.drives() if d["id"] == current_sid
                             and d.get("gamesRoot")), src.parent)
            base_pending = {
                "gameId": game_id,
                "src": str(src),
                "dst": str(dst),
                "extras": [[str(esrc), str(edst)] for esrc, edst in extras],
                "provider": provider_id,
                "srcRoot": str(old_root),
                "dstRoot": str(target["gamesRoot"]),
                "sourceStorageId": current_sid,
                "targetStorageId": target_storage_id,
            }
            loop = asyncio.get_running_loop()

            def record_published(published: list[dict[str, Any]]) -> None:
                async def _write() -> None:
                    self._record_pending_move({**base_pending, "published": published})
                asyncio.run_coroutine_threadsafe(_write(), loop).result()

            try:
                await _to_the_end(_move_copy, src, dst, job, extras,
                                  self._staging(Path(target["gamesRoot"]), dest_base),
                                  on_published=record_published)
            except BaseException:
                self._clear_pending_move(game_id)
                raise
            # Update provider metadata where needed (e.g. legendary installed.json,
            # ubisoft/ea installed.json, ports .mudos-port.json).
            try:
                if provider_id == "epic":
                    _update_legendary_path(self.ctx.paths.provider_config("epic") / "installed.json",
                                           game["extra"].get("appName", game["key"]), str(dst))
                provider = self.ctx.library.provider(provider_id) if hasattr(self.ctx.library, "provider") else None
                if provider is not None and hasattr(provider, "after_move"):
                    result = provider.after_move(game, src, dst)
                    if inspect.isawaitable(result):
                        await result
            except (OSError, ValueError, ProviderError) as err:    # still played from where it was
                await _to_the_end(lambda _stop: _remove_path_safe(dst))
                self._clear_pending_move(game_id)
                raise RpcError(f"{game['title']} was not moved: its record could not be changed.") from err
            # The game is there from here on, whatever stops the clean-up.
            self.ctx.db.update_game(game_id, install_path=str(dst), storage_id=target_storage_id)
            self.ctx.library.touch(game_id)
            job.update(stage="Cleaning up old copy", progress=0.98, force=True)
            await _to_the_end(_remove_moved, [src, *(e for e, _ in extras)], self._staging(old_root, src.parent))
            self._clear_pending_move(game_id)
            if provider_id != "ports" and hasattr(self.ctx.library, "provider"):
                try:
                    ports = self.ctx.library.provider("ports")
                except (KeyError, RpcError):
                    ports = None
                if ports is not None and hasattr(ports, "on_base_game_moved"):
                    try:
                        res = ports.on_base_game_moved(src, dst)
                        if inspect.isawaitable(res):
                            await res
                    except Exception:
                        log.warning("could not update port links after moving %s", game_id, exc_info=True)
            self._snapshot_and_notify(force=True)
            self.ctx.library.refresh(provider_id)

        return self.ctx.jobs.submit(game_id, game["title"], "move", work).public()


    # ---- leftovers ---------------------------------------------------------
    # What games that are not installed left behind: unfinished downloads,
    # folders no store lists, and Wine prefixes whose saves are safe elsewhere.
    # Anything in doubt (a list that can't be read, a folder Mudos can't tell
    # is its own, saves only here) is left alone.
    def _busy_games(self) -> set[str]:
        """Games with something under way or still to do, a paused download
        and the installs written down for the next start among them. RpcError
        when that list can't be read: nothing is known to be left over then."""
        busy = {j.game_id for j in self.ctx.jobs.jobs if j.state in ("queued", "running", "paused")}
        busy |= {str(e.get("gameId")) for e in self._pending_moves()} | set(self.ctx.jobs._discarding)
        file = self.ctx.paths.data / "pending-installs.json"
        try:
            pending = json.loads(file.read_text())
            if not isinstance(pending, list):
                raise ValueError("not a list")
            for entry in pending:
                busy.add(entry if isinstance(entry, str) else entry["gameId"])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError) as err:
            log.warning("leftovers: %s can't be read: %s", file, err)
            raise RpcError("Mudos can't tell which downloads are still to do, so nothing was cleaned up.",
                           code=412) from err
        current = getattr(getattr(self.ctx, "launcher", None), "current", None) or {}
        return {g for g in busy | {str(current.get("gameId") or ""), str(current.get("via") or "")} if g}

    def _leftover_plan(self) -> dict[str, Any]:
        """All the scan needs from the library, read on the event loop."""
        busy = self._busy_games()
        stores = {g.split(":", 1)[0] for g in busy}
        if "ports" in stores:       # a port's job fetches its PC game from the store
            stores |= {"steam", "epic", "gog"}
        rows = [dict(r) for r in self.ctx.db.conn.execute(
            "SELECT id, provider, key, installed, install_path FROM games").fetchall()]
        prefixes: dict[Path, dict[str, Any]] = {}
        saves = getattr(self.ctx, "saves", None)
        for row in rows:
            if (saves is None or row["installed"] or row["id"] in busy
                    or row["provider"] not in ("steam", "epic", "gog", "local", "xodus")):
                continue
            game = self.ctx.db.game(row["id"])
            try:
                for prefix in saves.prefixes(game):
                    prefixes[prefix] = game
            except (KeyError, TypeError):       # a row without its store's id
                continue
        # Two entries with one prefix, one of them installed: it is in use.
        for row in rows:
            if saves is not None and (row["installed"] or row["id"] in busy) and row["provider"] in (
                    "steam", "epic", "gog", "local", "xodus"):
                with contextlib.suppress(KeyError, TypeError):
                    for prefix in saves.prefixes(self.ctx.db.game(row["id"])):
                        prefixes.pop(prefix, None)
        providers = getattr(self.ctx.library, "providers", {}) or {}
        return {
            "stores": stores,
            "installed": {r["id"].casefold() for r in rows if r["installed"]},
            "paths": [Path(r["install_path"]) for r in rows if r["installed"] and r["install_path"]],
            "prefixes": prefixes,
            "roots": {pid: self.provider_roots(pid) for pid in ("xodus", "ports", "steam") if pid in providers},
            "ports": providers.get("ports"),
            "steamClient": getattr(providers.get("steam"), "client_root", None),
        }

    async def _leftovers(self, *, ask: bool = False) -> tuple[list[dict[str, Any]], list[Path]]:
        """(what can go, the prefixes that stay because their saves may be
        only here). ``ask``: Steam is asked about games never asked about."""
        if self.ctx.mode != "console":
            return [], []       # on Desktop ~/Games and Steam are the player's own
        await self._refresh_drives()
        plan = self._leftover_plan()
        found = await asyncio.to_thread(_scan_leftovers, plan)
        saves, kept, unsure = getattr(self.ctx, "saves", None), [], []
        for prefix, game in plan["prefixes"].items():
            if saves.safe_elsewhere(game):
                found.append({"kind": "prefix", "store": game["provider"], "path": prefix, "name": game["title"],
                              "gameId": game["id"]})
            elif ask and game["provider"] == "steam" and "state" not in saves._state(game["id"]):
                unsure.append((prefix, game))
            else:
                kept.append(prefix)
        if unsure:
            limit = asyncio.Semaphore(4)

            async def status(game: dict[str, Any]) -> None:
                async with limit:
                    await saves._steam_status(game)
            tasks = [asyncio.create_task(status(g)) for _, g in unsure]
            _, late = await asyncio.wait(tasks, timeout=LEFTOVER_ASK)
            for task in late:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for prefix, game in unsure:
                if saves.safe_elsewhere(game):
                    found.append({"kind": "prefix", "store": "steam", "path": prefix, "name": game["title"],
                                  "gameId": game["id"]})
                else:
                    kept.append(prefix)
        return found, kept

    async def rpc_leftovers(self) -> dict[str, Any]:
        """What Clean up would delete: {items: [{id, kind, store, name,
        size}], size, kept: how many prefixes stay for the saves in them}."""
        found, kept = await self._leftovers(ask=True)
        sizes = await asyncio.to_thread(lambda: [_path_size_no_follow(f["path"]) for f in found])
        items = [{"id": str(f["path"]), "kind": f["kind"], "store": f["store"], "name": f["name"], "size": n}
                 for f, n in zip(found, sizes, strict=True)]
        return {"items": sorted(items, key=lambda i: -i["size"]), "size": sum(sizes), "kept": len(kept)}

    async def rpc_clean_leftovers(self, ids: list[str]) -> dict[str, Any]:
        """Delete those of rpc_leftovers' items the player was shown, each
        only if it is still left over now. {removed, freed, left}"""
        if self.ctx.mode != "console":
            raise RpcError("Leftover files are only cleaned up on the console.", code=412)
        wanted, removed, freed = set(ids), 0, 0
        found, _ = await self._leftovers()
        for store in sorted({f["store"] for f in found if str(f["path"]) in wanted}):
            if store in self.ctx.jobs._held or any(
                    j.state == "running" and self.ctx.jobs._lane(j) == store for j in self.ctx.jobs.jobs):
                continue        # downloading: what is left over there stays for another time
            # The store's own downloads wait meanwhile, and what it has is
            # looked at again once they do.
            async with self.ctx.jobs.lane(store):
                again, _ = await self._leftovers()
                for item in again:
                    path = item["path"]
                    if item["store"] != store or str(path) not in wanted:
                        continue
                    size = await asyncio.to_thread(_path_size_no_follow, path)
                    if await asyncio.to_thread(_mounted_below, path):
                        log.warning("leftovers: something is mounted in %s, so it stays", path)
                        continue
                    if item["kind"] == "prefix":
                        await self.ctx.saves.clear_prefix(self.ctx.db.game(item["gameId"]), path)
                    elif path.is_dir():
                        await asyncio.to_thread(shutil.rmtree, path, True)
                    else:
                        await asyncio.to_thread(path.unlink, True)
                    if not path.exists():
                        log.info("leftovers: removed %s (%s)", path, item["kind"])
                        removed, freed = removed + 1, freed + size
        self._snapshot_and_notify(force=True)
        return {"removed": removed, "freed": freed, "left": len(wanted) - removed}


LEFTOVER_ASK = 45       # seconds Steam may take to say what its cloud has
_PRODUCT_ID = re.compile(r"[0-9A-Za-z]{12}")        # an Xbox game's folder
# Tools Steam keeps among its games.
_STEAM_TOOLS = re.compile(r"proton|steamlinuxruntime|steamworks|steam controller", re.IGNORECASE)


def _mounted_below(path: Path) -> bool:
    """Whether a file system is mounted at or inside ``path`` (or that can't be told)."""
    try:
        mounts = [line.split()[4] for line in Path("/proc/self/mountinfo").read_text().splitlines()]
    except (OSError, IndexError):
        return True
    here = str(path.resolve())
    points = [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), m) for m in mounts]
    return any(p == here or p.startswith(here + "/") for p in points)


def _scan_leftovers(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The folders of games that are not installed; file system only. A store
    with anything under way is not looked at."""
    used = [_resolved(p) for p in plan["paths"]]

    def in_use(path: Path) -> bool:
        path = _resolved(path)
        return any(p == path or path in p.parents or p in path.parents for p in used)

    def folders(root: Path) -> list[Path]:
        try:
            return sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and not in_use(p))
        except OSError:
            return []

    out: list[dict[str, Any]] = []

    def add(kind: str, store: str, path: Path, name: str = "") -> None:
        out.append({"kind": kind, "store": store, "path": path, "name": name or path.name})

    for store, scan in (("xodus", _xodus_leftovers), ("ports", _port_leftovers), ("steam", _steam_leftovers)):
        if store in plan["roots"] and store not in plan["stores"]:
            scan(plan, folders, add)
    return out


def _xodus_leftovers(plan: dict[str, Any], folders: Callable, add: Callable) -> None:
    from .providers.xodus import MARKER
    for root in plan["roots"]["xodus"]:
        for lock in sorted(root.glob(".xodus-mounts-*")) if root.is_dir() else []:
            if not lock.is_symlink():
                add("lock", "xodus", lock)
        for folder in folders(root):
            if (_PRODUCT_ID.fullmatch(folder.name) and not (folder / MARKER).exists()
                    and f"xodus:{folder.name}".casefold() not in plan["installed"]):
                add("game", "xodus", folder)


def _port_leftovers(plan: dict[str, Any], folders: Callable, add: Callable) -> None:
    from .providers.ports import OLD_ROMS, ROMS, STATE
    ports = plan["ports"]
    try:
        chosen = json.loads(ports._chosen_file.read_text())
        listed = {ports.folder_name(e) for e in chosen.values()}
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as err:
        log.info("leftovers: ports are not looked at, their list can't be read: %s", err)
        return
    names = {ports.folder_name(e): e.get("projectName") or e.get("name") or "" for e in ports.known_entries()}
    for root in plan["roots"]["ports"]:
        for folder in folders(root):
            if folder.name.startswith("."):
                continue
            state = (folder / STATE).exists()
            own = folder.name.removesuffix(".new")      # a release being unpacked (_fetch)
            if own != folder.name and own in names.keys() | listed:
                add("port", "ports", folder, names.get(own, ""))
            elif folder.name in listed:
                if not state:       # chosen, and its install did not finish
                    add("port", "ports", folder, names.get(folder.name, ""))
            elif state or folder.name in names or any((folder / n).is_dir() for n in (".mudos-fetch", OLD_ROMS, ROMS)):
                add("port", "ports", folder, names.get(folder.name, ""))


def _steam_leftovers(plan: dict[str, Any], folders: Callable, add: Callable) -> None:
    from .providers.steam import _read_manifest_installdir
    named, roots = set(), plan["roots"]["steam"]
    for lib in [*roots, *([plan["steamClient"]] if plan["steamClient"] else [])]:
        for manifest in (lib / "steamapps").glob("appmanifest_*.acf"):
            name = _read_manifest_installdir(manifest)
            if not name:
                log.info("leftovers: Steam's games are not looked at, %s can't be read", manifest)
                return
            named.add(name.casefold())
    for root in roots:
        for folder in folders(root / "steamapps/common"):
            if (folder.name.casefold() not in named and not folder.name.startswith(".")
                    and not _STEAM_TOOLS.match(folder.name)):
                add("game", "steam", folder)


def _mount_identity(drive: dict[str, Any] | None) -> str:
    """Best unique identity token for mudos-helper's storage_mount:<dev>:<id>.

    Never uses a shared card-reader serial alone; falls back to diskseq+size.
    """
    if not drive:
        return ""
    raw_uuid = str(drive.get("uuid") or "").strip()
    if not raw_uuid and str(drive.get("id") or "").startswith("uuid:"):
        raw_uuid = str(drive["id"])[len("uuid:"):].strip()
    for candidate in (raw_uuid, str(drive.get("partuuid") or "").strip()):
        if candidate and IDENTITY_TOKEN_RE.fullmatch(candidate):
            return candidate
    diskseq = str(drive.get("diskSeq") or drive.get("partDiskSeq") or "").strip()
    raw_size = drive.get("partSize") or drive.get("total") or 0
    try:
        size = int(raw_size)
    except (ValueError, TypeError):
        size = 0
    if diskseq and size > 0:
        candidate = f"diskseq-{diskseq}-{size}"
        if IDENTITY_TOKEN_RE.fullmatch(candidate):
            return candidate
    return ""


def _mount_action(part: str, drive: dict[str, Any] | None) -> str:
    token = _mount_identity(drive)
    if not token:
        raise RpcError(f"Cannot safely identify /dev/{part} to mount it. Reconnect the drive and try again.", code=412)
    return f"storage_mount:{part}:{token}"


def _resolved(p: Path) -> Path:
    try:
        return p.resolve()
    except (OSError, RuntimeError):
        return Path(os.path.abspath(p))


def _check_move_source(raw: Any, roots: list[tuple[Path, int]], protected: list[Path],
                       title: str = "this game") -> Path:
    """The resolved install folder of one game, or RpcError. It must be an
    absolute path at least `depth` levels inside one of `roots`, and must
    not be (or contain) any protected directory: the home, a drive, a
    store's root."""
    s = str(raw or "").strip()
    if not s:
        raise RpcError(f"{title} has no install folder on record yet. Wait for the "
                       "store to finish refreshing, then try again.", code=412)
    p = Path(s)
    if not p.is_absolute():
        raise RpcError(f"{title}'s install folder is not a full path; it can't be moved.", code=412)
    src = _resolved(p)
    if not src.name:
        raise RpcError(f"{title}'s install folder can't be moved.", code=412)
    for prot in protected:
        pr = _resolved(prot)
        if src == pr or src in pr.parents:
            raise RpcError(f"{title}'s install folder is a library or home folder; "
                           "it can't be moved.", code=412)
    for root, depth in roots:
        r = _resolved(root)
        try:
            rel = src.relative_to(r)
        except ValueError:
            continue
        if len(rel.parts) >= depth:
            return src
    raise RpcError(f"{title}'s files are outside the console's game folders; "
                   "it can't be moved.", code=412)


def _check_move_dest(dst: Path, src: Path, dest_base: Path, protected: list[Path]) -> None:
    """Refuse a destination that is a library root, overlaps the source, or
    lies outside the target drive's folder for this store."""
    d = _resolved(dst)
    s = _resolved(src)
    base = _resolved(dest_base)
    if d == s or d in s.parents or s in d.parents:
        raise RpcError("The move's target overlaps the game's current folder.", code=412)
    if d == base or base not in d.parents:
        raise RpcError("The move's target is not a game folder on that drive.", code=412)
    for prot in protected:
        if d == _resolved(prot):
            raise RpcError("The move's target is a library folder.", code=412)


def _is_writable_root(mount_point: Path) -> bool:
    lib = mount_point / "MudosLibrary"
    if lib.is_dir():
        return os.access(lib, os.W_OK)
    return os.access(mount_point, os.W_OK)


def _below(src: Path, roots: list[tuple[Path, int]]) -> Path:
    """Where a ROM is under the roms folder it is in."""
    return next(src.relative_to(r) for r in (_resolved(root) for root, _ in roots) if r in src.parents)


def _disc_members(src: Path, dst: Path) -> list[tuple[Path, Path]]:
    """The files a .cue/.gdi/.m3u names, each with its place beside dst.
    A file outside the playlist's own folder can't keep its relative path,
    and one another game uses too can't leave: the move is refused rather
    than leaving a game broken."""
    from .providers.emulation import _referenced, _used_by_others
    out: list[tuple[Path, Path]] = []
    seen = {_resolved(src)}
    base = _resolved(src.parent)
    refs = [ref for ref in _referenced(src) if ref.is_file()]
    for ref in refs:
        r = _resolved(ref)
        if r in seen:
            continue
        seen.add(r)
        if ref.is_symlink() or base not in r.parents:
            raise RpcError(f"{src.name} uses {ref.name} from another folder; it can't be moved.", code=412)
        out.append((r, dst.parent / r.relative_to(base)))
    if shared := _used_by_others(src, refs):
        raise RpcError(f"Another game uses {shared[0].name} too, so {src.name} can't be moved.", code=412)
    return out


class _Stopped(Exception):
    pass


async def _to_the_end(work: Callable[..., None], *args: Any, **kwargs: Any) -> None:
    """Run file work in a thread that is never left going by itself. When the
    job is cancelled the thread is told to stop and waited for; past the
    point where it can stop, it finishes and the cancel comes too late."""
    stop = threading.Event()
    thread = asyncio.ensure_future(asyncio.to_thread(work, *args, stop, **kwargs))
    while True:
        try:
            return await asyncio.shield(thread)
        except _Stopped:
            raise asyncio.CancelledError from None
        except asyncio.CancelledError:
            stop.set()


def _tree(top: Path) -> dict[str, int | str]:
    """Every folder, file (its size) and link (where it points) of a game;
    OSError when one can't be read, never a list with something missing."""
    if not top.is_dir():
        return {"": top.stat().st_size}

    def fail(err: OSError) -> None:
        raise err
    found: dict[str, int | str] = {}
    for root, dirs, files in os.walk(top, onerror=fail):
        for name in dirs + files:
            path = Path(root) / name
            rel = str(path.relative_to(top))
            if path.is_symlink():
                found[rel] = "link " + os.readlink(path)
            else:
                found[rel] = "folder" if path.is_dir() else path.lstat().st_size
    return found


def _check_movable(src: Path, tree: dict[str, int | str], place: Path) -> None:
    """Refuse, before anything is copied, what can't arrive as it was."""
    for rel, what in tree.items():
        if isinstance(what, str) and what.startswith("link "):
            to = what.removeprefix("link ")
            inside = _resolved(src) in (_resolved(src / rel), *_resolved(src / rel).parents)
            if inside == os.path.isabs(to):     # it would point somewhere else, or nowhere
                raise RpcError(f"The game has a link ({rel}) that would not work on another drive, "
                               "so it can't be moved.", code=412)
    if src.is_dir() and place.is_dir() and not place.is_symlink() and not any(place.iterdir()):
        return
    if place.parent.is_dir() and any(p.name.casefold() == place.name.casefold() for p in place.parent.iterdir()):
        raise RpcError(f"There is already something called {place.name} on that drive. "
                       "Rename or delete it first.", code=409)


def _stat_matches(st: os.stat_result, dev: int, ino: int, is_dir: bool) -> bool:
    return st.st_dev == dev and st.st_ino == ino and stat.S_ISDIR(st.st_mode) == is_dir


def _tree_to_manifest(tree: dict[str, int | str]) -> list[dict[str, Any]]:
    manifest: list[dict[str, Any]] = []
    for rel, what in tree.items():
        if what == "folder":
            manifest.append({"rel": rel, "type": "dir"})
        elif isinstance(what, str) and what.startswith("link "):
            manifest.append({"rel": rel, "type": "link", "target": what.removeprefix("link ")})
        elif isinstance(what, int):
            manifest.append({"rel": rel, "type": "file", "size": what})
    return manifest


def _verify_manifest(dst: Path, dev: int, ino: int, is_dir: bool,
                     manifest: list[dict[str, Any]]) -> bool:
    try:
        top_st = dst.lstat()
    except OSError:
        return False
    if stat.S_ISLNK(top_st.st_mode) or not _stat_matches(top_st, dev, ino, is_dir):
        return False
    for member in manifest:
        if not isinstance(member, dict):
            return False
        rel = member.get("rel")
        kind = member.get("type")
        if not isinstance(rel, str):
            return False
        target = dst if rel == "" else (dst / rel)
        try:
            st = target.lstat()
        except OSError:
            return False
        if kind == "dir":
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                return False
        elif kind == "link":
            if not stat.S_ISLNK(st.st_mode):
                return False
            try:
                if os.readlink(target) != member.get("target"):
                    return False
            except OSError:
                return False
        elif kind == "file":
            size = member.get("size")
            if (type(size) is not int or stat.S_ISLNK(st.st_mode)
                    or not stat.S_ISREG(st.st_mode) or st.st_size != size):
                return False
        else:
            return False
    if is_dir:
        expected_rels = {m["rel"] for m in manifest if m.get("rel") != ""}
        try:
            actual_rels = set(_tree(dst))
        except OSError:
            return False
        if actual_rels != expected_rels:
            return False
    return True


def _move_copy(src: Path, dst: Path, job: Job, extras: list[tuple[Path, Path]], work: Path,
               stop: threading.Event, *,
               on_published: Callable[[list[dict[str, Any]]], None] | None = None) -> None:
    """Copy a game (a folder, or a file with the files it names) to its new
    place. It appears there only once every file is copied, checked and
    written out (P2-11); otherwise nothing is left there, and nothing already
    there is ever replaced. The game itself is not touched."""
    moves = [*extras, (src, dst)]       # the game's own file last
    trees = [_tree(s) for s, _ in moves]
    for (source, place), tree in zip(moves, trees, strict=True):
        _check_movable(source, tree, place)
    total = sum(size for tree in trees for size in tree.values() if isinstance(size, int))
    copied = 0

    def copy_file(source: Path, target: Path) -> None:
        nonlocal copied
        with open(source, "rb") as fin, open(target, "xb") as fout:
            while chunk := fin.read(1 << 20):
                if stop.is_set():
                    raise _Stopped
                fout.write(chunk)
                copied += len(chunk)
                job.update(progress=min(0.97, copied / max(total, 1)), downloaded=copied, total=total)
        with contextlib.suppress(OSError):
            shutil.copystat(source, target)

    done: list[tuple[Path, int, int, bool]] = []
    published: list[dict[str, Any]] = []
    work.mkdir(parents=True)
    try:
        for n, ((source, _), tree) in enumerate(zip(moves, trees, strict=True)):
            made = work / str(n)
            if source.is_dir():
                made.mkdir()
            for rel, what in tree.items():      # a folder always comes before what is in it
                if what == "folder":
                    (made / rel).mkdir()
                elif isinstance(what, str):
                    os.symlink(what.removeprefix("link "), made / rel)
                else:
                    copy_file(source / rel, made / rel)
        # On the drive before the source goes: a power cut or a pulled card
        # after the delete must not lose both copies.
        os.sync()
        if [_tree(work / str(n)) for n in range(len(moves))] != trees or [_tree(s) for s, _ in moves] != trees:
            raise RpcError("The copy is not complete, so the game stays where it was. Try again.")
        if stop.is_set():
            raise _Stopped
        for n, ((source, place), tree) in enumerate(zip(moves, trees, strict=True)):
            place.parent.mkdir(parents=True, exist_ok=True)
            _check_movable(source, tree, place)         # taken while it was copied
            (work / str(n)).rename(place)
            st = place.lstat()
            is_dir = stat.S_ISDIR(st.st_mode)
            done.append((place, st.st_dev, st.st_ino, is_dir))
            with contextlib.suppress(OSError):          # exFAT and NTFS may not offer it
                folder = os.open(place.parent, os.O_RDONLY)
                try:
                    os.fsync(folder)        # its new name too
                finally:
                    os.close(folder)
            published.append({
                "src": str(source),
                "dst": str(place),
                "dev": st.st_dev,
                "ino": st.st_ino,
                "isDir": is_dir,
                "manifest": _tree_to_manifest(tree),
            })
            if on_published is not None:
                on_published(list(published))
        if [_tree(place) for _, place in moves] != trees:
            raise RpcError("The copy is not complete, so the game stays where it was. Try again.")
    except BaseException:
        for place, dev, ino, is_dir in done:
            try:
                st = place.lstat()
            except OSError:
                continue
            if not stat.S_ISLNK(st.st_mode) and _stat_matches(st, dev, ino, is_dir):
                _remove_path_safe(place)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    job.update(progress=0.97, downloaded=total, total=total, force=True)


def _remove_path_safe(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _remove_moved(paths: list[Path], staging: Path, _stop: threading.Event) -> None:
    """Delete a moved game's old files: out of sight first, in one step each,
    so a power cut can't leave an old copy with files missing in sight."""
    try:
        staging.mkdir(parents=True)
        for n, path in enumerate(paths):
            path.rename(staging / str(n))
    except OSError as err:      # it stays, whole: a copy too many, never one too few
        log.warning("the old copy of a moved game stays at %s: %s", paths[0], err)
    shutil.rmtree(staging, ignore_errors=True)


def _path_size_no_follow(top: Path) -> int:
    total = 0
    if not top.exists() and not top.is_symlink():
        return 0
    if top.is_symlink() or not top.is_dir():
        try:
            return top.lstat().st_size
        except OSError:
            return 0
    for root, _dirs, files in os.walk(top, followlinks=False):
        for name in files:
            p = Path(root) / name
            try:
                total += p.lstat().st_size
            except OSError:
                continue
    return total


def _update_legendary_path(installed_json: Path, app_name: str, new_path: str) -> None:
    if not installed_json.is_file():
        return
    data = json.loads(installed_json.read_text())
    if isinstance(data, dict) and app_name in data and isinstance(data[app_name], dict):
        data[app_name]["install_path"] = new_path
        tmp = installed_json.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        tmp.replace(installed_json)
