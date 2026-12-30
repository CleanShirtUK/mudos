"""Full file manager backend for the Mudos Companion page.

Exposes ``/home/mudos`` and all mounted game/USB drives reported by
``ctx.storage.drives()``, plus quick-jump bookmarks (ROMs, BIOS, Saves,
Screenshots, Games, Logs, Themes, Inbox) and legacy ``area`` aliases.

Safety invariants:
- Every resolved path stays strictly inside its requested root (except legacy
  ``roms`` -> ``romm`` symlinks, preserving RomM library links).
- Root directories and ``library.db`` (plus ``-wal``/``-shm``) cannot be
  deleted, renamed, or moved.
- Inline downloads (``inline=1``) are restricted strictly to safe raster image
  types (never HTML/SVG/JS) with ``X-Content-Type-Options: nosniff``.
- Text editor reads/writes enforce a 2 MiB cap, reject binary NUL files and
  non-UTF-8 content, and write atomically while preserving file permissions.
- Archive extraction validates every member against zip-slip, escaping
  symlinks/hardlinks, device nodes, and disk-space / size limits BEFORE writing.
- ZIP downloads stream ZIP64 directly with no ``/tmp`` staging or 4 GiB cap,
  skipping escaping symlinks.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import io
import logging
import os
import posixpath
import queue
import secrets
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.parse
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.companion.fs")

MAX_EDIT_BYTES = 2 * 1024 * 1024
MAX_EXTRACT_BYTES = 8 * 1024 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 50000
UPLOAD_FREE_MARGIN_INTERNAL = 1 << 30
UPLOAD_FREE_MARGIN_EXTERNAL = 512 << 20
EXTRACT_FREE_MARGIN = 512 << 20

INLINE_IMAGES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tar", ".zip")

TEXT_EXTS = frozenset({
    ".txt", ".md", ".log", ".ini", ".cfg", ".conf", ".toml", ".yaml", ".yml",
    ".json", ".xml", ".csv", ".tsv", ".sh", ".bash", ".zsh", ".py", ".qml",
    ".js", ".ts", ".css", ".html", ".htm", ".svg", ".env", ".service", ".timer",
    ".socket", ".desktop", ".rules", ".opts", ".properties", ".m3u", ".cue",
    ".gdi", ".nfo", ".lst", ".patch", ".diff", ".glsl", ".vert", ".frag",
})

BINARY_EXTS = frozenset({
    ".bin", ".iso", ".chd", ".rvz", ".wbfs", ".nsp", ".xci", ".nca", ".nsz",
    ".3ds", ".cia", ".cso", ".pbp", ".vpk", ".pkg", ".zip", ".7z", ".rar",
    ".tar", ".gz", ".xz", ".bz2", ".zst", ".png", ".jpg", ".jpeg", ".webp",
    ".gif", ".bmp", ".ico", ".mp3", ".ogg", ".wav", ".flac", ".mp4", ".mkv",
    ".webm", ".avi", ".exe", ".dll", ".so", ".dylib", ".appimage", ".pdf",
    ".db", ".sqlite", ".sqlite3", ".sav", ".srm", ".state", ".sfc", ".smc",
    ".nes", ".gb", ".gbc", ".gba", ".nds", ".z64", ".n64", ".v64", ".md",
    ".gen", ".gg", ".sms", ".pce", ".rom",
})


def _is_archive_name(name: str) -> bool:
    low = name.lower()
    return any(low.endswith(suf) for suf in ARCHIVE_SUFFIXES)


def _archive_stem(name: str) -> str:
    low = name.lower()
    for suf in ARCHIVE_SUFFIXES:
        if low.endswith(suf):
            return name[: len(name) - len(suf)] or "extracted"
    return Path(name).stem or "extracted"


def _is_image_name(name: str) -> bool:
    return Path(name).suffix.lower() in INLINE_IMAGES


def _is_editable_candidate(name: str, is_dir: bool, is_symlink: bool, size: int) -> bool:
    if is_dir or is_symlink or size > MAX_EDIT_BYTES:
        return False
    low = name.lower()
    ext = Path(low).suffix
    if ext == ".md":
        # .md could be Mega Drive ROM or Markdown; allow small files (<256 KiB) to be inspected.
        return size <= 256 * 1024
    if ext in TEXT_EXTS:
        return True
    if ext in BINARY_EXTS:
        return False
    return size <= 256 * 1024


def _clean_segment(raw: str, *, allow_hidden: bool = True) -> str:
    name = str(raw or "").strip()
    if not name or name in (".", ".."):
        raise ValueError("That name cannot be used.")
    if any(ch in name for ch in ("/", "\\", "\x00")) or any(ord(ch) < 32 for ch in name):
        raise ValueError("That name contains invalid characters.")
    if not allow_hidden and name.startswith("."):
        raise ValueError("Hidden names are not allowed here.")
    if len(name.encode("utf-8", "replace")) > 200:
        raise ValueError("That name is too long.")
    return name


def _clean_rel_parts(rel: str) -> list[str]:
    text = str(rel or "").replace("\\", "/")
    if "\x00" in text:
        raise PermissionError("Invalid path.")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise PermissionError("Invalid path.")
    return parts


def _unique_path(path: Path) -> Path:
    if not path.exists() and not path.is_symlink():
        return path
    stem, ext = path.stem, path.suffix
    if path.name.lower().endswith(".tar.gz"):
        stem, ext = path.name[:-7], ".tar.gz"
    for n in range(2, 10000):
        cand = path.with_name(f"{stem} ({n}){ext}")
        if not cand.exists() and not cand.is_symlink():
            return cand
    raise ValueError("Too many files with that name.")


def _disk_stats(path: Path) -> tuple[int, int, int]:
    try:
        u = shutil.disk_usage(path)
        return u.total, u.used, u.free
    except OSError:
        return 0, 0, 0


class CompanionFileManager:
    def __init__(self, ctx: Context, on_changed: Callable[[Path], None] | None = None) -> None:
        self.ctx = ctx
        self._on_changed = on_changed
        self._zip_tokens: dict[str, tuple[float, list[dict], str]] = {}

    # ---- roots & bookmarks -----------------------------------------------------
    def areas(self) -> dict[str, tuple[str, Path]]:
        games = self.ctx.paths.games
        return {
            "roms": ("ROMs", self.ctx.paths.roms),
            "romm": ("Downloaded from RomM", games / "romm"),
            "bios": ("BIOS & firmware", self.ctx.paths.bios),
            "saves": ("Saves", games / "saves"),
            "states": ("Save states", games / "states"),
            "screenshots": ("Screenshots", games / "screenshots"),
            "inbox": ("Inbox", self.ctx.paths.inbox),
            "themes": ("Themes", self.ctx.paths.themes),
            "logs": ("Logs", games / "logs"),
        }

    def _external_drives(self) -> list[dict]:
        storage = getattr(self.ctx, "storage", None)
        if storage is None or not hasattr(storage, "drives"):
            return []
        try:
            drives = storage.drives()
        except Exception:
            log.warning("companion_fs: failed to list storage drives", exc_info=True)
            return []
        out = []
        seen: set[Path] = set()
        home_res = self.ctx.paths.home.resolve()
        for d in drives:
            if not isinstance(d, dict) or d.get("id") == "internal" or not d.get("mounted"):
                continue
            mp = str(d.get("mountPoint") or "").strip()
            if not mp:
                continue
            p = Path(mp)
            if not p.is_dir():
                continue
            rp = p.resolve()
            if rp == home_res or rp in seen:
                continue
            seen.add(rp)
            out.append({**d, "_path": p})
        return out

    def _root_map(self) -> dict[str, Path]:
        roots: dict[str, Path] = {"home": self.ctx.paths.home}
        for d in self._external_drives():
            roots[f"drive:{d['id']}"] = d["_path"]
        for aid, (_, p) in self.areas().items():
            roots[aid] = p
        return roots

    def _protected_paths(self) -> set[Path]:
        db_path = self.ctx.paths.database
        protected = set()
        for p in (db_path, Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
            with contextlib.suppress(OSError):
                protected.add(p.resolve())
        return protected

    def _is_root_path(self, resolved: Path) -> bool:
        for p in self._root_map().values():
            with contextlib.suppress(OSError):
                if resolved == p.resolve():
                    return True
        return False

    def roots_payload(self) -> dict:
        home_path = self.ctx.paths.home
        home_res = home_path.resolve()
        htot, hused, hfree = _disk_stats(home_path)
        roots = [{
            "id": "home",
            "name": "Home",
            "kind": "internal",
            "path": str(home_path),
            "removable": False,
            "fstype": "",
            "total": htot,
            "used": hused,
            "free": hfree,
        }]
        for d in self._external_drives():
            mp: Path = d["_path"]
            tot, used, free = _disk_stats(mp)
            roots.append({
                "id": f"drive:{d['id']}",
                "name": str(d.get("name") or d["id"]),
                "kind": str(d.get("kind") or "external"),
                "path": str(mp),
                "removable": bool(d.get("removable")),
                "fstype": str(d.get("fstype") or ""),
                "total": tot,
                "used": used,
                "free": free,
            })

        def _bm(bid: str, name: str, path: Path, fallback_root: str) -> dict:
            try:
                rel = path.resolve().relative_to(home_res).as_posix()
                return {"id": bid, "name": name, "root": "home", "path": "" if rel == "." else rel}
            except (OSError, ValueError):
                return {"id": bid, "name": name, "root": fallback_root, "path": ""}

        games = self.ctx.paths.games
        bookmarks = [
            {"id": "home", "name": "Home", "root": "home", "path": ""},
            _bm("games", "Games", games, "home"),
            _bm("roms", "ROMs", self.ctx.paths.roms, "roms"),
            _bm("romm", "RomM", games / "romm", "romm"),
            _bm("bios", "BIOS & firmware", self.ctx.paths.bios, "bios"),
            _bm("saves", "Saves", games / "saves", "saves"),
            _bm("states", "Save states", games / "states", "states"),
            _bm("screenshots", "Screenshots", games / "screenshots", "screenshots"),
            _bm("themes", "Themes", self.ctx.paths.themes, "themes"),
            _bm("logs", "Logs", games / "logs", "logs"),
            _bm("inbox", "Inbox", self.ctx.paths.inbox, "inbox"),
        ]
        # Drop duplicate Games bookmark if games dir isn't inside home
        seen_bm = set()
        deduped = []
        for bm in bookmarks:
            key = (bm["root"], bm["path"])
            if bm["id"] == "games" and key in seen_bm:
                continue
            seen_bm.add(key)
            deduped.append(bm)
        return {"roots": roots, "bookmarks": deduped}

    # ---- containment -----------------------------------------------------------
    def _base_root(self, root_id: str) -> Path:
        roots = self._root_map()
        if root_id not in roots:
            raise FileNotFoundError(root_id)
        base = roots[root_id]
        if root_id in self.areas():
            base.mkdir(parents=True, exist_ok=True)
        return base

    def _allowed_resolved_roots(self, root_id: str, base: Path) -> list[Path]:
        allowed = [base.resolve()]
        # Legacy compatibility: symlinks in roms/ pointing into romm/ are allowed.
        if root_id == "roms":
            romm = self.areas()["romm"][1]
            if romm.exists():
                allowed.append(romm.resolve())
        return allowed

    def resolve(self, root_id: str, rel: str = "") -> Path:
        base = self._base_root(root_id)
        parts = _clean_rel_parts(rel)
        target = base.joinpath(*parts).resolve()
        allowed = self._allowed_resolved_roots(root_id, base)
        if not any(target == r or r in target.parents for r in allowed):
            raise PermissionError(rel)
        return target

    def entry(self, root_id: str, rel: str) -> Path:
        """Return the entry path itself (a symlink, never its target)."""
        base = self._base_root(root_id)
        parts = _clean_rel_parts(rel)
        if not parts:
            return base.resolve()
        parent = self.resolve(root_id, "/".join(parts[:-1]))
        candidate = parent / parts[-1]
        if candidate.is_symlink():
            return candidate
        return self.resolve(root_id, "/".join(parts))

    def _guard_mutable(self, path: Path, root_id: str, rel: str) -> None:
        if not _clean_rel_parts(rel):
            raise PermissionError("Cannot modify a root folder.")
        if not path.is_symlink():
            resolved = path.resolve()
            if self._is_root_path(resolved):
                raise PermissionError("Cannot modify a root folder.")
            if resolved in self._protected_paths():
                raise PermissionError("Cannot modify the console's database file.")
        elif path.resolve() in self._protected_paths():
            raise PermissionError("Cannot modify the console's database file.")

    def _notify_path(self, path: Path) -> None:
        if self._on_changed is None:
            return
        with contextlib.suppress(OSError):
            self._on_changed(path.resolve())

    # ---- listing ---------------------------------------------------------------
    def list_dir(self, root_id: str, rel: str = "", show_hidden: bool = False) -> dict:
        folder = self.resolve(root_id, rel)
        if not folder.is_dir():
            raise FileNotFoundError(rel)
        entries = []
        for p in folder.iterdir():
            if not show_hidden and p.name.startswith("."):
                continue
            is_link = p.is_symlink()
            try:
                lst = p.lstat()
                st = p.stat() if is_link else lst
                is_dir = stat.S_ISDIR(st.st_mode)
                size = 0 if is_dir else st.st_size
                mtime = st.st_mtime
                broken = False
            except OSError:
                if not is_link:
                    continue
                is_dir = False
                size = 0
                mtime = 0.0
                broken = True
            entries.append({
                "name": p.name,
                "dir": is_dir,
                "symlink": is_link,
                "broken": broken,
                "size": size,
                "mtime": mtime,
                "editable": False if broken else _is_editable_candidate(p.name, is_dir, is_link, size),
                "image": False if (is_dir or broken) else _is_image_name(p.name),
                "archive": False if (is_dir or broken) else _is_archive_name(p.name),
            })
        entries.sort(key=lambda e: (not e["dir"], e["name"].casefold()))
        tot, used, free = _disk_stats(folder)
        clean_rel = "/".join(_clean_rel_parts(rel))
        return {
            "root": root_id,
            "path": clean_rel,
            "entries": entries,
            "total": tot,
            "used": used,
            "free": free,
        }

    # ---- download / upload -----------------------------------------------------
    async def download(self, root_id: str, rel: str, writer: asyncio.StreamWriter, *, inline: bool = False) -> None:
        path = self.resolve(root_id, rel)
        if not path.is_file():
            raise FileNotFoundError(rel)
        size = path.stat().st_size
        quoted = urllib.parse.quote(path.name)
        ext = path.suffix.lower()
        if inline and ext in INLINE_IMAGES:
            ctype = INLINE_IMAGES[ext]
            disp = f"inline; filename*=UTF-8''{quoted}"
        else:
            ctype = "application/octet-stream"
            disp = f"attachment; filename*=UTF-8''{quoted}"
        head = [
            "HTTP/1.1 200 OK",
            f"Content-Type: {ctype}",
            f"Content-Length: {size}",
            f"Content-Disposition: {disp}",
            "Connection: close",
            "Cache-Control: no-store",
            "X-Content-Type-Options: nosniff",
        ]
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode("latin-1"))
        with open(path, "rb") as f:  # noqa: ASYNC230
            while chunk := f.read(1 << 20):
                writer.write(chunk)
                await writer.drain()

    async def upload(
        self,
        root_id: str,
        rel_dir: str,
        subpath: str,
        length: int,
        headers: dict[str, str],
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        overwrite: bool = False,
    ) -> dict:
        dest_root = self.resolve(root_id, rel_dir)
        if not dest_root.is_dir():
            raise FileNotFoundError(rel_dir)
        sub_parts = _clean_rel_parts(subpath)
        if not sub_parts:
            raise ValueError("Missing file name.")
        clean_parts = [_clean_segment(p, allow_hidden=True) for p in sub_parts]
        target_parent = dest_root
        for part in clean_parts[:-1]:
            cand = target_parent / part
            if cand.is_symlink():
                raise PermissionError("Cannot upload through a symlink.")
            cand.mkdir(exist_ok=True)
            target_parent = cand
        # Re-check containment after creating subdirs.
        allowed = self._allowed_resolved_roots(root_id, self._base_root(root_id))
        tp_res = target_parent.resolve()
        if not any(tp_res == r or r in tp_res.parents for r in allowed):
            raise PermissionError("Invalid upload destination.")

        filename = clean_parts[-1]
        margin = UPLOAD_FREE_MARGIN_EXTERNAL if root_id.startswith("drive:") else UPLOAD_FREE_MARGIN_INTERNAL
        free = shutil.disk_usage(target_parent).free
        if length > free - margin:
            raise OSError(errno.ENOSPC, "Not enough space on that drive.")

        final_target = target_parent / filename
        if not overwrite:
            final_target = _unique_path(final_target)
        elif final_target.is_dir() and not final_target.is_symlink():
            raise FileExistsError(filename)

        partial = target_parent / f".{filename}.{secrets.token_hex(3)}.partial"
        if headers.get("expect", "").lower() == "100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            await writer.drain()
        received = 0
        try:
            with open(partial, "wb") as out:  # noqa: ASYNC230
                while received < length:
                    chunk = await asyncio.wait_for(reader.read(min(1 << 20, length - received)), 60)
                    if not chunk:
                        raise ConnectionError("upload interrupted")
                    out.write(chunk)
                    received += len(chunk)
            if overwrite:
                if final_target.exists() or final_target.is_symlink():
                    self._guard_mutable(final_target, root_id, "/".join([*_clean_rel_parts(rel_dir), *clean_parts]))
                os.replace(partial, final_target)
            else:
                partial.rename(final_target)
        finally:
            partial.unlink(missing_ok=True)
        self._notify_path(final_target)
        return {"name": final_target.name, "path": "/".join([*clean_parts[:-1], final_target.name]), "size": length}

    # ---- text editor -----------------------------------------------------------
    def read_text(self, root_id: str, rel: str) -> dict:
        path = self.resolve(root_id, rel)
        if not path.is_file():
            raise FileNotFoundError(rel)
        st = path.stat()
        if st.st_size > MAX_EDIT_BYTES:
            raise OverflowError("This file is too large to edit in the browser (max 2 MB).")
        raw = path.read_bytes()
        if b"\x00" in raw:
            raise TypeError("This file is binary and cannot be edited as text.")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as err:
            raise TypeError("This file is not valid UTF-8 text.") from err
        return {
            "root": root_id,
            "path": "/".join(_clean_rel_parts(rel)),
            "name": path.name,
            "content": text,
            "size": st.st_size,
            "mtime": st.st_mtime,
        }

    def write_text(self, root_id: str, rel: str, content: str) -> dict:
        if not isinstance(content, str):
            raise ValueError("Content must be text.")  # noqa: TRY004 - HTTP handler maps ValueError to 400.
        data = content.encode("utf-8")
        if len(data) > MAX_EDIT_BYTES:
            raise OverflowError("This file is too large to save in the browser (max 2 MB).")
        parts = _clean_rel_parts(rel)
        if not parts:
            raise PermissionError("Cannot write to a root folder.")
        filename = _clean_segment(parts[-1], allow_hidden=True)
        parent = self.resolve(root_id, "/".join(parts[:-1]))
        if not parent.is_dir():
            raise FileNotFoundError("Parent folder does not exist.")
        target = parent / filename
        if target.is_symlink():
            raise PermissionError("Refusing to overwrite a symbolic link.")
        if target.is_dir():
            raise IsADirectoryError(filename)
        if target.exists():
            self._guard_mutable(target, root_id, rel)
        mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o644
        fd, tmp_name = tempfile.mkstemp(prefix=f".{filename}.", dir=str(parent))
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, mode)
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        self._notify_path(target)
        st = target.stat()
        return {"ok": True, "name": target.name, "size": st.st_size, "mtime": st.st_mtime}

    # ---- folder & item operations ---------------------------------------------
    def mkdir(self, root_id: str, rel: str, name: str) -> str:
        folder = self.resolve(root_id, rel)
        if not folder.is_dir():
            raise FileNotFoundError(rel)
        clean = _clean_segment(name, allow_hidden=True)
        target = folder / clean
        target.mkdir()
        return clean

    def rename(self, root_id: str, rel: str, to: str) -> str:
        path = self.entry(root_id, rel)
        self._guard_mutable(path, root_id, rel)
        clean = _clean_segment(to, allow_hidden=True)
        target = path.with_name(clean)
        if target.exists() or target.is_symlink():
            raise FileExistsError(clean)
        path.rename(target)
        self._notify_path(path)
        self._notify_path(target)
        return clean

    def _validate_items(self, items: object) -> list[tuple[str, str, Path]]:
        if not isinstance(items, list) or not items:
            raise ValueError("No items selected.")
        out: list[tuple[str, str, Path]] = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Invalid item.")  # noqa: TRY004 - HTTP handler maps ValueError to 400.
            rid = str(item.get("root") or "")
            rel = str(item.get("path") or "")
            out.append((rid, rel, self.entry(rid, rel)))
        return out

    async def delete(self, items: list[dict]) -> dict:
        resolved = self._validate_items(items)
        for rid, rel, path in resolved:
            self._guard_mutable(path, rid, rel)
            if not path.exists() and not path.is_symlink():
                raise FileNotFoundError(rel)
        for _rid, _rel, path in resolved:
            if path.is_dir() and not path.is_symlink():
                await asyncio.to_thread(shutil.rmtree, path)
            else:
                path.unlink(missing_ok=True)
            self._notify_path(path)
        return {"ok": True, "count": len(resolved)}

    async def copy(self, items: list[dict], dest_root_id: str, dest_rel: str) -> dict:
        resolved = self._validate_items(items)
        dest_dir = self.resolve(dest_root_id, dest_rel)
        if not dest_dir.is_dir():
            raise FileNotFoundError(dest_rel)
        dest_res = dest_dir.resolve()
        for _rid, _rel, src in resolved:
            if not src.exists() and not src.is_symlink():
                raise FileNotFoundError(_rel)
            if src.is_dir() and not src.is_symlink():
                src_res = src.resolve()
                if dest_res == src_res or src_res in dest_res.parents:
                    raise ValueError(f"Cannot copy '{src.name}' into itself.")

        def _do_copy() -> list[str]:
            names = []
            for _rid, _rel, src in resolved:
                dst = _unique_path(dest_dir / src.name)
                if src.is_symlink():
                    os.symlink(os.readlink(src), dst)
                elif src.is_dir():
                    shutil.copytree(src, dst, symlinks=True)
                else:
                    shutil.copy2(src, dst)
                names.append(dst.name)
            return names

        names = await asyncio.to_thread(_do_copy)
        self._notify_path(dest_dir)
        return {"ok": True, "names": names}

    async def move(self, items: list[dict], dest_root_id: str, dest_rel: str) -> dict:
        resolved = self._validate_items(items)
        dest_dir = self.resolve(dest_root_id, dest_rel)
        if not dest_dir.is_dir():
            raise FileNotFoundError(dest_rel)
        dest_res = dest_dir.resolve()
        for rid, rel, src in resolved:
            self._guard_mutable(src, rid, rel)
            if not src.exists() and not src.is_symlink():
                raise FileNotFoundError(rel)
            if src.is_dir() and not src.is_symlink():
                src_res = src.resolve()
                if dest_res == src_res or src_res in dest_res.parents:
                    raise ValueError(f"Cannot move '{src.name}' into itself.")

        def _do_move() -> list[str]:
            names = []
            for _rid, _rel, src in resolved:
                if src.parent.resolve() == dest_res:
                    names.append(src.name)
                    continue
                dst = _unique_path(dest_dir / src.name)
                shutil.move(str(src), str(dst))
                names.append(dst.name)
            return names

        names = await asyncio.to_thread(_do_move)
        for _rid, _rel, src in resolved:
            self._notify_path(src)
        self._notify_path(dest_dir)
        return {"ok": True, "names": names}

    # ---- zip / extract ---------------------------------------------------------
    def _prune_zip_tokens(self) -> None:
        now = time.monotonic()
        expired = [tok for tok, (exp, _items, _name) in self._zip_tokens.items() if now > exp]
        for tok in expired:
            self._zip_tokens.pop(tok, None)

    def _resolve_zip(self, items: list[dict], name: str) -> tuple[list[tuple[str, str, Path]], str]:
        resolved = self._validate_items(items)
        for _rid, rel, src in resolved:
            if not src.exists() or src.is_symlink():
                raise FileNotFoundError(rel)
        default_name = f"{resolved[0][2].name}.zip" if len(resolved) == 1 else "mudos-files.zip"
        zip_name = _clean_segment(name, allow_hidden=False) if name else default_name
        if not zip_name.lower().endswith(".zip"):
            zip_name += ".zip"
        return resolved, zip_name

    def prepare_zip(self, items: list[dict], name: str) -> dict:
        self._prune_zip_tokens()
        _resolved, zip_name = self._resolve_zip(items, name)
        while len(self._zip_tokens) >= 32:
            oldest = next(iter(self._zip_tokens))
            self._zip_tokens.pop(oldest, None)
        token = secrets.token_urlsafe(24)
        self._zip_tokens[token] = (time.monotonic() + 60.0, list(items), zip_name)
        return {"token": token, "name": zip_name}

    def consume_zip(self, token: str) -> tuple[list[dict], str]:
        self._prune_zip_tokens()
        entry = self._zip_tokens.pop(token, None)
        if not entry:
            raise FileNotFoundError("Download link expired. Try again.")
        _exp, items, zip_name = entry
        return items, zip_name

    async def zip_download(self, items: list[dict], name: str, writer: asyncio.StreamWriter) -> None:
        resolved, zip_name = self._resolve_zip(items, name)
        allowed_by_item = [
            self._allowed_resolved_roots(rid, self._base_root(rid)) for rid, _, _ in resolved
        ]

        q: queue.Queue[bytes | BaseException | None] = queue.Queue(maxsize=4)
        stop = threading.Event()

        class _Aborted(Exception):
            pass

        class _StreamSink(io.RawIOBase):
            def __init__(self) -> None:
                self._buf = bytearray()

            def writable(self) -> bool:
                return True

            def seekable(self) -> bool:
                return False

            def _emit(self, data: bytes) -> None:
                while not stop.is_set():
                    try:
                        q.put(data, timeout=0.2)
                        return
                    except queue.Full:
                        continue
                raise _Aborted()

            def write(self, b) -> int:
                if stop.is_set():
                    raise _Aborted()
                self._buf.extend(b)
                if len(self._buf) >= 512 << 10:
                    data = bytes(self._buf)
                    self._buf.clear()
                    self._emit(data)
                return len(b)

            def flush(self) -> None:
                if self._buf:
                    data = bytes(self._buf)
                    self._buf.clear()
                    self._emit(data)

        def _build_zip() -> None:
            sink = _StreamSink()
            used_arc: set[str] = set()

            def _unique_arc(arc: str) -> str:
                if arc not in used_arc:
                    used_arc.add(arc)
                    return arc
                p = Path(arc)
                for n in range(2, 10000):
                    cand = str(p.with_name(f"{p.stem} ({n}){p.suffix}"))
                    if cand not in used_arc:
                        used_arc.add(cand)
                        return cand
                raise ValueError("Too many duplicate entries in archive.")

            def _write_file(zf: zipfile.ZipFile, fp: Path, arc: str, st: os.stat_result) -> None:
                zinfo = zipfile.ZipInfo.from_file(fp, arc)
                zinfo.compress_type = zipfile.ZIP_STORED
                force64 = st.st_size >= (1 << 31)
                with zf.open(zinfo, "w", force_zip64=force64) as dst, fp.open("rb") as src_f:
                    while chunk := src_f.read(1 << 20):
                        if stop.is_set():
                            raise _Aborted()
                        dst.write(chunk)

            try:
                with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
                    for (_rid, _rel, src), allowed in zip(resolved, allowed_by_item, strict=True):
                        if stop.is_set():
                            raise _Aborted()
                        if src.is_file():
                            _write_file(zf, src, _unique_arc(src.name), src.stat())
                        elif src.is_dir():
                            base_arc = _unique_arc(src.name)
                            for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
                                dp = Path(dirpath)
                                rel_root = dp.relative_to(src)
                                dirnames[:] = sorted(d for d in dirnames if not (dp / d).is_symlink())
                                for fn in sorted(filenames):
                                    if stop.is_set():
                                        raise _Aborted()
                                    fp = dp / fn
                                    if fp.is_symlink():
                                        try:
                                            r = fp.resolve()
                                            if not any(r == a or a in r.parents for a in allowed):
                                                continue
                                        except OSError:
                                            continue
                                        continue
                                    try:
                                        st = fp.stat()
                                    except OSError:
                                        continue
                                    arc = (
                                        posixpath.join(base_arc, rel_root.as_posix(), fn)
                                        if rel_root.parts
                                        else posixpath.join(base_arc, fn)
                                    )
                                    _write_file(zf, fp, arc, st)
                sink.flush()
            except _Aborted:
                return
            except BaseException as err:  # noqa: BLE001
                with contextlib.suppress(queue.Full):
                    q.put(err, timeout=1.0)
            finally:
                while not stop.is_set():
                    try:
                        q.put(None, timeout=0.2)
                        break
                    except queue.Full:
                        continue

        quoted = urllib.parse.quote(zip_name)
        head = [
            "HTTP/1.1 200 OK",
            "Content-Type: application/zip",
            "Transfer-Encoding: chunked",
            f"Content-Disposition: attachment; filename*=UTF-8''{quoted}",
            "Connection: close",
            "Cache-Control: no-store",
            "X-Content-Type-Options: nosniff",
        ]
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode("latin-1"))
        await writer.drain()
        task = asyncio.create_task(asyncio.to_thread(_build_zip))
        try:
            while True:
                item = await asyncio.to_thread(q.get)
                if item is None:
                    writer.write(b"0\r\n\r\n")
                    await writer.drain()
                    break
                if isinstance(item, BaseException):
                    raise item
                writer.write(f"{len(item):x}\r\n".encode("ascii") + item + b"\r\n")
                await writer.drain()
        finally:
            stop.set()
            while not task.done():
                try:
                    q.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.01)
            await task

    async def extract(self, root_id: str, rel: str, dest_rel: str = "") -> dict:
        archive = self.resolve(root_id, rel)
        if not archive.is_file():
            raise FileNotFoundError(rel)
        if not _is_archive_name(archive.name):
            raise ValueError("Unsupported archive format.")

        parent_dir = archive.parent
        if dest_rel:
            dest_dir = self.resolve(root_id, dest_rel)
            if not dest_dir.is_dir():
                raise FileNotFoundError(dest_rel)
        else:
            dest_dir = _unique_path(parent_dir / _archive_stem(archive.name))

        free = shutil.disk_usage(parent_dir).free
        max_bytes = min(MAX_EXTRACT_BYTES, max(0, free - EXTRACT_FREE_MARGIN))
        low = archive.name.lower()

        def _validate_member_name(member: str) -> str:
            norm = member.replace("\\", "/")
            if "\x00" in norm or norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":" and norm[0].isalpha()):
                raise PermissionError(f"Unsafe path in archive: {member}")
            parts = [p for p in norm.split("/") if p not in ("", ".")]
            if any(p == ".." for p in parts):
                raise PermissionError(f"Unsafe path in archive: {member}")
            return "/".join(parts)

        def _do_extract() -> str:
            created = False
            try:
                if low.endswith(".zip"):
                    with zipfile.ZipFile(archive, "r") as zf:
                        infos = zf.infolist()
                        if len(infos) > MAX_ARCHIVE_MEMBERS:
                            raise OverflowError("Archive has too many entries.")
                        total = 0
                        plan: list[tuple[zipfile.ZipInfo, str, bool]] = []
                        for info in infos:
                            mode = (info.external_attr >> 16) & 0o170000
                            if mode == stat.S_IFLNK:
                                raise PermissionError(f"Archive contains a symbolic link: {info.filename}")
                            if mode in (stat.S_IFBLK, stat.S_IFCHR, stat.S_IFIFO):
                                raise PermissionError(f"Archive contains a special file: {info.filename}")
                            clean = _validate_member_name(info.filename)
                            if not clean:
                                continue
                            total += max(0, info.file_size)
                            if total > max_bytes:
                                raise OverflowError("Archive is too large to extract safely.")
                            plan.append((info, clean, info.is_dir()))
                        if not dest_dir.exists():
                            dest_dir.mkdir(parents=True)
                            created = True
                        dest_res = dest_dir.resolve()
                        for info, clean, is_dir in plan:
                            target = dest_res / clean
                            if target != dest_res and dest_res not in target.parents:
                                raise PermissionError(f"Unsafe path in archive: {info.filename}")
                            if is_dir:
                                target.mkdir(parents=True, exist_ok=True)
                            else:
                                target.parent.mkdir(parents=True, exist_ok=True)
                                with zf.open(info, "r") as src, open(target, "wb") as dst:
                                    shutil.copyfileobj(src, dst, 1 << 20)
                else:
                    tar_source: Path = archive
                    tmp_tar: Path | None = None
                    if low.endswith(".tar.zst"):
                        if not shutil.which("zstd"):
                            raise ValueError("Extracting .tar.zst requires zstd on the console.")
                        fd, tn = tempfile.mkstemp(prefix="mudos-unzst-", suffix=".tar")
                        os.close(fd)
                        tmp_tar = Path(tn)
                        with open(tmp_tar, "wb") as out_f:
                            res = subprocess.run(["zstd", "-dc", str(archive)], stdout=out_f, stderr=subprocess.PIPE, check=False)
                        if res.returncode != 0:
                            tmp_tar.unlink(missing_ok=True)
                            raise ValueError("Could not decompress .tar.zst archive.")
                        tar_source = tmp_tar
                    try:
                        with tarfile.open(tar_source, "r:*") as tf:
                            members = tf.getmembers()
                            if len(members) > MAX_ARCHIVE_MEMBERS:
                                raise OverflowError("Archive has too many entries.")
                            total = 0
                            plan_t: list[tuple[tarfile.TarInfo, str]] = []
                            for m in members:
                                if m.issym() or m.islnk():
                                    raise PermissionError(f"Archive contains a link: {m.name}")
                                if not (m.isfile() or m.isdir()):
                                    raise PermissionError(f"Archive contains a special file: {m.name}")
                                clean = _validate_member_name(m.name)
                                if not clean:
                                    continue
                                total += max(0, m.size)
                                if total > max_bytes:
                                    raise OverflowError("Archive is too large to extract safely.")
                                plan_t.append((m, clean))
                            if not dest_dir.exists():
                                dest_dir.mkdir(parents=True)
                                created = True
                            dest_res = dest_dir.resolve()
                            for m, clean in plan_t:
                                target = dest_res / clean
                                if target != dest_res and dest_res not in target.parents:
                                    raise PermissionError(f"Unsafe path in archive: {m.name}")
                                if m.isdir():
                                    target.mkdir(parents=True, exist_ok=True)
                                else:
                                    target.parent.mkdir(parents=True, exist_ok=True)
                                    src = tf.extractfile(m)
                                    if src is None:
                                        continue
                                    with src, open(target, "wb") as dst:
                                        shutil.copyfileobj(src, dst, 1 << 20)
                    finally:
                        if tmp_tar is not None:
                            tmp_tar.unlink(missing_ok=True)
                return dest_dir.name
            except BaseException:
                if created:
                    shutil.rmtree(dest_dir, ignore_errors=True)
                raise

        folder_name = await asyncio.to_thread(_do_extract)
        self._notify_path(dest_dir)
        return {"ok": True, "folder": folder_name}
