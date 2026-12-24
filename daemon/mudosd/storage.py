"""Multi-storage management: internal drive, microSD cards, USB & secondary drives.

Handles block-device discovery via lsblk, auto-mounting of Linux game drives,
one-click formatting via allow-listed mudos-helper actions, per-drive install
roots, disconnected-drive preservation, and background moving of installed games.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import procutil
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context
    from .jobs import Job

log = logging.getLogger("mudosd.storage")

LINUX_FS = {"ext4", "btrfs", "xfs", "f2fs"}
SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/efi", "/home", "/var", "/usr", "/etc"}
DEV_RE = re.compile(r"^(mmcblk[0-9]+|sd[a-z]+|nvme[0-9]+n[0-9]+)$")
PART_RE = re.compile(r"^(mmcblk[0-9]+p[0-9]+|sd[a-z]+[0-9]+|nvme[0-9]+n[0-9]+p[0-9]+)$")
LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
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
             "NAME,PATH,SIZE,TYPE,FSTYPE,MOUNTPOINT,LABEL,PARTLABEL,PARTTYPE,UUID,MODEL,RM,TRAN,HOTPLUG,PKNAME,SERIAL,WWN"],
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
                    if not any(j.kind == "move" for j in self.ctx.jobs.jobs):
                        await self._clear_staging()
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
        for d in drives:
            if d["id"] in self._ejected_ids:
                continue
            if (d.get("needsMount") and d.get("partName")
                    and (d["id"] in known or d["name"].upper().startswith("MUDOS"))):
                try:
                    await self._run_helper(f"storage_mount:{d['partName']}")
                except (RpcError, procutil.CommandError, OSError) as err:
                    log.warning("auto-mount %s skipped: %s", d["partName"], err)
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

    async def rpc_format(self, device: str = "", id: str = "", total: int = 0,  # noqa: A002
                         label: str = "MUDOS_GAMES") -> dict[str, Any]:
        """Erase the drive the player was asked about: `id` and `total` are
        the formatId and total the list had for it. The helper checks its size
        and number once more, right before it erases."""
        dev = Path(device).name if device.startswith("/dev/") else device.strip()
        if not DEV_RE.fullmatch(dev):
            raise RpcError(f"Unsupported block device: {device}")
        clean_label = re.sub(r"[^A-Za-z0-9_]", "_", (label or "MUDOS_GAMES"))[:16].strip("_") or "MUDOS_GAMES"
        if not LABEL_RE.fullmatch(clean_label):
            clean_label = "MUDOS_GAMES"
        d = next((d for d in self.drives(force=True) if d.get("devName") == dev), None)
        if not d or not id or d["formatId"] != id or not total or d["total"] != total:
            raise RpcError("Nothing was erased: that drive was taken out or changed. Choose it again.", code=409)
        if d.get("osDisk"):
            raise RpcError(f"/dev/{dev} holds {d['osDisk']}: Mudos won't format it.", code=412)
        if not d["needsFormat"] or not d["diskSeq"]:
            raise RpcError("Nothing was erased: Mudos can't format this drive.", code=412)
        log.info("formatting /dev/%s as %s for Mudos", dev, clean_label)
        await self._run_helper(f"storage_format:{dev}:{clean_label}:{d['total']}:{d['diskSeq']}")
        await asyncio.sleep(1.0)
        out = self.rpc_list()
        self._last_ids = tuple((d["id"], bool(d["ready"]), str(d.get("mountPoint") or "")) for d in out["drives"])
        self.ctx.rpc.notify("storage.changed", out)
        return out

    async def rpc_mount(self, device: str, id: str = "") -> dict[str, Any]:  # noqa: A002
        part = Path(device).name if device.startswith("/dev/") else device.strip()
        if not PART_RE.fullmatch(part):
            raise RpcError(f"Unsupported partition: {device}")
        if id and self._still_there(id).get("partName") != part:
            raise RpcError("That drive was taken out or changed. Choose it again.", code=409)
        await self._run_helper(f"storage_mount:{part}")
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
        """Where a moving game's files are until they are all there, or while
        they are being deleted: out of every store's sight, on the same drive
        as `beside` (a rename from there is all or nothing)."""
        try:
            same = games_root.stat().st_dev == beside.stat().st_dev
        except OSError:
            same = False
        return (games_root if same else beside) / MOVING

    async def _clear_staging(self) -> None:
        """What a move cut short by a power cut left behind."""
        for d in self.drives():
            if d.get("ready") and d.get("gamesRoot") and (left := Path(d["gamesRoot"]) / MOVING).is_dir():
                log.info("removing what an interrupted move left on %s", d["name"])
                for item in left.iterdir():
                    await asyncio.to_thread(shutil.rmtree, item, True)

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
        if (game.get("extra") or {}).get("managedInstall"):
            raise RpcError("Manage this game's installation in its launcher from Accounts.", code=412)
        if not game.get("installed"):
            raise RpcError(f"{game['title']} is not installed.", code=412)
        self.ctx.library.check_not_running(game)
        current_sid = game.get("storage_id") or "internal"
        if current_sid == target_storage_id:
            raise RpcError(f"{game['title']} is already on {self.drive_name(target_storage_id)}.")
        target = self.drive(target_storage_id)
        if not target or not target.get("ready"):
            raise RpcError("Target storage drive is not ready.", code=412)
        if not self.is_mounted(current_sid):
            raise RpcError(f"Reconnect {self.drive_name(current_sid)} before moving {game['title']}.", code=412)
        need = int(game.get("install_size") or 0)
        if need and target["free"] and need > target["free"] - 128 * 1024 * 1024:
            raise RpcError(f"Not enough free space on {target['name']}.", code=412)
        # P0-1: an install path that is empty (a fresh install before the
        # store's refresh fills it in), relative, or a store/drive root would
        # make the move copy the daemon's working directory (~mudos) and then
        # delete it. Refuse before any job runs; work() re-checks the target.
        is_steam_move = game["provider"] == "steam" and self.ctx.mode == "console"
        if not is_steam_move:
            _check_move_source(game.get("install_path"), self._move_roots(game["provider"]),
                               self._protected_roots(), game["title"])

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
                    self.ctx.library.refresh("steam")
                    return

            src = _check_move_source(game.get("install_path"), self._move_roots(provider_id),
                                     self._protected_roots(), game["title"])
            if not src.exists():
                raise RpcError(f"Could not find installed files for {game['title']}.")
            if provider_id == "romm":
                system_id = game["extra"].get("system", "unknown")
                rom_id = str(game["extra"].get("rom_id", game["key"]))
                dst = dest_provider_root / system_id / rom_id
            elif provider_id == "emulation":
                system_id = game["extra"].get("system", "unknown")
                dst = Path(target["gamesRoot"]) / "roms" / system_id / src.name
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
            await asyncio.to_thread(_copy_with_progress, src, dst, job, extras,
                                    self._staging(Path(target["gamesRoot"]), dest_base))
            # Update provider metadata where needed (e.g. legendary installed.json)
            if provider_id == "epic":
                _update_legendary_path(self.ctx.paths.provider_config("epic") / "installed.json",
                                       game["extra"].get("appName", game["key"]), str(dst))
            # The game is there from here on, whatever stops the clean-up.
            self.ctx.db.update_game(game_id, install_path=str(dst), storage_id=target_storage_id)
            self.ctx.library.touch(game_id)
            job.update(stage="Cleaning up old copy", progress=0.98, force=True)
            if src.is_dir():
                old_root = next((Path(d["gamesRoot"]) for d in self.drives() if d["id"] == current_sid
                                 and d.get("gamesRoot")), src.parent)
                await asyncio.to_thread(_remove_whole, src, self._staging(old_root, src.parent))
            elif src.is_file():
                src.unlink(missing_ok=True)
            for esrc, _ in extras:
                esrc.unlink(missing_ok=True)
            self.ctx.library.refresh(provider_id)

        return self.ctx.jobs.submit(game_id, f"Move {game['title']}", "move", work).public()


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


def _disc_members(src: Path, dst: Path) -> list[tuple[Path, Path]]:
    """The files a .cue/.gdi/.m3u names, each with its place beside dst.
    A file outside the playlist's own folder can't keep its relative path:
    the move is refused rather than leaving the game broken."""
    from .providers.emulation import _referenced
    out: list[tuple[Path, Path]] = []
    seen = {_resolved(src)}
    base = _resolved(src.parent)
    for ref in _referenced(src):
        if not ref.exists() or not ref.is_file():
            continue
        r = _resolved(ref)
        if r in seen:
            continue
        seen.add(r)
        try:
            rel = r.relative_to(base)
        except ValueError:
            raise RpcError(f"{src.name} uses {ref.name} from another folder; it can't be moved.",
                           code=412) from None
        out.append((r, dst.parent / rel))
    return out


def _remove_whole(folder: Path, staging: Path) -> None:
    """Delete a game's folder. Out of sight first, in one step: one cut short
    by a power cut must not read as an installed game with files missing."""
    gone = staging / uuid.uuid4().hex
    try:
        staging.mkdir(parents=True, exist_ok=True)
        folder.rename(gone)
    except OSError:
        gone = folder
    shutil.rmtree(gone, ignore_errors=True)


def _copy_with_progress(src: Path, dst: Path, job: Job,
                        extras: list[tuple[Path, Path]] | tuple = (), staging: Path | None = None) -> None:
    """Copy a game (a folder, or a file with the files it names) and flush
    it to the target drive before the source can be deleted (P2-11). It takes
    its place only once every file is there: cancelled, failed or cut short
    by a power cut, nothing is left that looks like the game."""
    total = _dir_size(src) + sum(_dir_size(e) for e, _ in extras)
    copied = 0
    buf = 1024 * 1024
    token = job.run_token() if hasattr(job, "run_token") else None
    work = (staging or dst.parent / MOVING) / uuid.uuid4().hex

    def copy_file(sfile: Path, dfile: Path) -> None:
        nonlocal copied
        with open(sfile, "rb") as fin, open(dfile, "wb") as fout:
            while chunk := fin.read(buf):
                if token is not None:
                    job.check_stop(token)
                fout.write(chunk)
                copied += len(chunk)
                if total > 0:
                    job.update(progress=min(0.97, copied / total), downloaded=copied, total=total)
        try:
            shutil.copystat(sfile, dfile)
        except OSError:
            pass

    def copy_folder(target: Path) -> None:
        target.mkdir()
        for root, dirs, files in os.walk(src):
            target_dir = target / Path(root).relative_to(src)
            for d in list(dirs):
                sdir = Path(root) / d
                if sdir.is_symlink():
                    # Kept as the link it is (os.walk doesn't follow it).
                    os.symlink(os.readlink(sdir), target_dir / d)
                    dirs.remove(d)
                else:
                    (target_dir / d).mkdir(exist_ok=True)
            for fname in files:
                sfile = Path(root) / fname
                dfile = target_dir / fname
                if sfile.is_symlink():
                    os.symlink(os.readlink(sfile), dfile)
                    continue
                copy_file(sfile, dfile)

    work.mkdir(parents=True)
    try:
        places = []         # (its copy, where it goes): the game's own file last
        if src.is_file():
            for n, (sfile, dfile) in enumerate([*extras, (src, dst)]):
                copy_file(sfile, work / str(n))
                places.append((work / str(n), dfile))
        else:
            copy_folder(work / "game")
            places.append((work / "game", dst))
        # On the drive before the source goes: a power cut or a pulled card
        # after the delete must not lose both copies.
        os.sync()
        if token is not None:
            job.check_stop(token)
        for made, place in places:
            place.parent.mkdir(parents=True, exist_ok=True)
            if place.is_dir() and not place.is_symlink():
                shutil.rmtree(place)
            made.replace(place)
            folder = os.open(place.parent, os.O_RDONLY)
            try:
                os.fsync(folder)        # its new name too
            finally:
                os.close(folder)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    job.update(progress=0.97, downloaded=total, total=total, force=True)


def _update_legendary_path(installed_json: Path, app_name: str, new_path: str) -> None:
    if not installed_json.is_file():
        return
    try:
        data = json.loads(installed_json.read_text())
        if isinstance(data, dict) and app_name in data and isinstance(data[app_name], dict):
            data[app_name]["install_path"] = new_path
            tmp = installed_json.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2) + "\n")
            tmp.replace(installed_json)
    except (OSError, ValueError) as err:
        log.warning("could not update legendary installed.json for %s: %s", app_name, err)
