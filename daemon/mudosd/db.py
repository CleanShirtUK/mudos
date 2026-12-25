"""SQLite storage for the catalogue, play history and settings."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable, Iterator
from urllib.parse import quote

from .paths import make_private

log = logging.getLogger("mudosd.db")

SCHEMA_VERSION = 5
SPARE = 16 << 20        # free space left alone when the library is copied aside

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id            TEXT PRIMARY KEY,          -- "<provider>:<key>"
    provider      TEXT NOT NULL,
    key           TEXT NOT NULL,
    title         TEXT NOT NULL,
    sort_title    TEXT NOT NULL,
    platform      TEXT NOT NULL DEFAULT '',  -- e.g. "windows", "linux", "snes"
    installed     INTEGER NOT NULL DEFAULT 0,
    install_path  TEXT NOT NULL DEFAULT '',
    storage_id    TEXT NOT NULL DEFAULT 'internal',
    install_size  INTEGER NOT NULL DEFAULT 0,
    download_size INTEGER NOT NULL DEFAULT 0,
    art           TEXT NOT NULL DEFAULT '{}', -- {"cover": url/path, "hero": ..., "logo": ..., "icon": ...}
    extra         TEXT NOT NULL DEFAULT '{}', -- provider-private data needed to install/launch
    added_at      REAL NOT NULL,
    installed_at  REAL NOT NULL DEFAULT 0,
    last_played   REAL NOT NULL DEFAULT 0,
    playtime      REAL NOT NULL DEFAULT 0,
    hidden        INTEGER NOT NULL DEFAULT 0,
    UNIQUE (provider, key)
);
CREATE INDEX IF NOT EXISTS games_recent ON games (last_played DESC) WHERE last_played > 0;
-- The player's own choices about a game. Kept apart from ``games``, which a
-- store refresh rewrites (and a sign-out empties): these survive both.
CREATE TABLE IF NOT EXISTS user_game (
    id        TEXT PRIMARY KEY,               -- games.id
    favourite INTEGER NOT NULL DEFAULT 0,
    hidden    INTEGER NOT NULL DEFAULT 0,
    art       TEXT NOT NULL DEFAULT '{}'      -- {"cover": url, ...} chosen by the player
);
-- What IGDB / SteamGridDB know about a game (see metadata.py).
CREATE TABLE IF NOT EXISTS metadata (
    id       TEXT PRIMARY KEY,                -- games.id
    fetched  REAL NOT NULL DEFAULT 0,         -- last lookup (a miss is recorded too)
    data     TEXT NOT NULL DEFAULT '{}'       -- {"summary", "genres", "year", "developer", "art": {...}, ...}
);
-- A game's achievements as last fetched (see achievements.py).
CREATE TABLE IF NOT EXISTS achievements (
    id       TEXT PRIMARY KEY,                -- games.id
    fetched  REAL NOT NULL DEFAULT 0,
    data     TEXT NOT NULL DEFAULT '{}'       -- {"items": [...], "total", "unlocked", "points"}
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

GAME_COLUMNS = ("id", "provider", "key", "title", "sort_title", "platform", "installed",
                "install_path", "storage_id", "install_size", "download_size", "art", "extra", "added_at",
                "installed_at", "last_played", "playtime", "hidden")


def sort_key(title: str) -> str:
    lowered = title.casefold().strip()
    for article in ("the ", "a ", "an "):
        if lowered.startswith(article):
            lowered = lowered[len(article):]
            break
    return lowered


def damaged(conn: sqlite3.Connection) -> bool:
    """Whether a database file is not one, or is broken inside (a disk fault,
    a file cut short). False when it is only locked or read-only."""
    try:
        return conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"
    except sqlite3.OperationalError:
        return False
    except sqlite3.DatabaseError:
        return True


def set_aside(path: Path) -> Path:
    """Move a damaged database (and its journal, which belongs to it) out of the way."""
    kept = path.with_name(path.name + ".damaged")
    for suffix in ("-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)
    path.replace(kept)
    return kept


# What a damaged library is worth reading for: the player's settings, choices
# and play time. The stores and look-ups give the rest again.
_KEPT = ("settings", "user_game", "games", "achievements")


def _salvage(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """Every row that still reads, from both ends of each table: a damaged
    page stops a scan, but not one coming the other way."""
    found: dict[str, list[dict]] = {}
    for table in _KEPT:
        rows: dict[Any, dict] = {}
        for order in ("ASC", "DESC"):
            try:
                for row in conn.execute(f"SELECT rowid AS rowid_, * FROM {table} ORDER BY rowid {order}"):
                    rows[row["rowid_"]] = {k: row[k] for k in row.keys() if k != "rowid_"}
            except sqlite3.DatabaseError as err:
                log.warning("damaged library, %s: %s", table, err)
        found[table] = list(rows.values())
    return found


def _private(path: Path) -> None:
    """Make a new database file its owner's only, before anything is in it
    (it holds the paired phones' tokens). SQLite gives -wal and -shm the same
    mode. One that exists is not opened: closing it would drop SQLite's locks."""
    if str(path) != ":memory:":
        with contextlib.suppress(OSError):      # there already, or SQLite says why
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600))


def _narrow(path: Path) -> None:
    """The library and everything beside it (its log, its copy, a damaged
    one), from before they were made private."""
    for end in ("", "-wal", "-shm", ".bak", ".bak.tmp", ".new", ".damaged"):
        make_private(Path(f"{path}{end}"))


@contextlib.contextmanager
def _aside(path: Path) -> Iterator[Path]:
    """A copy of a database with its log (-wal), preferring memory-backed
    storage and falling back to temp or beside the database if that is full."""
    candidates: list[str | Path] = []
    seen: set[str] = set()
    for raw in (os.environ.get("XDG_RUNTIME_DIR"), tempfile.gettempdir(), path.parent):
        if not raw:
            continue
        key = str(raw)
        if key not in seen:
            seen.add(key)
            candidates.append(raw)
    tmp: str | None = None
    copy: Path | None = None
    last_err: OSError | None = None
    for base in candidates:
        attempt: str | None = None
        try:
            attempt = tempfile.mkdtemp(dir=base)
            target = Path(attempt) / path.name
            for end in ("", "-wal"):
                if (part := path.with_name(path.name + end)).is_file():
                    shutil.copyfile(part, target.with_name(target.name + end))
            tmp, copy = attempt, target
            break
        except OSError as err:
            last_err = err
            if attempt is not None:
                shutil.rmtree(attempt, ignore_errors=True)
    if copy is None or tmp is None:
        raise last_err if last_err is not None else OSError("could not copy database aside")
    try:
        yield copy
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Database:
    def __init__(self, path: Path) -> None:
        backup = path.with_name(path.name + ".bak")     # made at every good start
        self._db_path = path
        self._backup_path = backup
        self._revoked_path = path.with_name("companion-revoked.json")
        self.unsaved = False        # working from memory: see _from_memory
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            _narrow(path)
            lost = backup.is_file() and not (path.is_file() and path.stat().st_size)
            if not lost:
                self._connect(path)
                lost = damaged(self.conn) or self._garbled()
            if lost:
                self._recover(path, backup)
            self._open()
        except (OSError, sqlite3.OperationalError) as err:
            if isinstance(err, sqlite3.Error) and err.sqlite_errorcode & 0xff not in (
                    sqlite3.SQLITE_READONLY, sqlite3.SQLITE_FULL, sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_IOERR):
                raise
            self._from_memory(path, backup, err)
            return
        if not lost:
            self._back_up(backup)

    def _garbled(self) -> bool:
        """A setting that is not JSON any more: SQLite can't see that."""
        try:
            for row in self.conn.execute("SELECT value FROM settings"):
                json.loads(row[0])
        except sqlite3.OperationalError:
            return False        # a new library
        except (ValueError, TypeError):
            return True
        return False

    def _recover(self, path: Path, backup: Path) -> None:
        """Never a console that cannot start: what still reads is carried over
        to a new library (the rest from the copy made at a good start), and
        the damaged file is kept beside it. It is built to one side and takes
        its place whole: cut short, everything is as it was, to try again."""
        new = path.with_name(path.name + ".new")

        def clear() -> None:
            for end in ("", "-wal", "-shm", "-journal"):
                Path(f"{new}{end}").unlink(missing_ok=True)
        clear()
        try:
            self._connect(new)
            self._carry_over(path, backup)
            self._apply_revocations_to_conn()
            if damaged(self.conn):
                raise OSError("the new library does not read back")
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.conn.close()
            with open(new, "rb") as f:
                os.fsync(f.fileno())
            if path.is_file():
                kept = path.with_name(path.name + ".damaged")
                kept.unlink(missing_ok=True)
                os.link(path, kept)
                for end in ("-wal", "-shm"):    # the damaged one's
                    Path(f"{path}{end}").unlink(missing_ok=True)
            new.replace(path)
        except BaseException:
            self.conn.close()
            clear()
            raise
        log.error("the library was damaged or gone; it was put together again")
        self._connect(path)

    def _carry_over(self, path: Path, backup: Path) -> None:
        """Fill a new library with what still reads in the old one, then with
        what only the copy has."""
        self._open()
        kept: dict[str, list[dict]] = {}
        for source in (path, backup):
            if source.is_file():
                with _aside(source) as copy, closing(sqlite3.connect(copy)) as conn:
                    conn.row_factory = sqlite3.Row
                    for table, rows in _salvage(conn).items():
                        kept.setdefault(table, []).extend(rows)
        self.conn.execute("BEGIN")
        for table, rows in kept.items():
            columns = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for row in rows:
                row = {k: v for k, v in row.items() if k in columns}
                try:
                    for column in {"value", "data", "art", "extra"} & row.keys():
                        json.loads(row[column])
                    self.conn.execute(f"INSERT OR IGNORE INTO {table} ({', '.join(row)})"
                                      f" VALUES ({', '.join('?' * len(row))})", list(row.values()))
                except (sqlite3.IntegrityError, sqlite3.InterfaceError, sqlite3.DataError,
                        ValueError, TypeError) as err:
                    log.warning("damaged library, a row of %s: %s", table, err)
        self.conn.execute("COMMIT")
        log.info("library: carried over %s", ", ".join(f"{len(r)} {t}" for t, r in kept.items()))

    def _from_memory(self, path: Path, backup: Path, why: Exception) -> None:
        """A full disk, or one Linux made read-only after errors: the console
        starts with its library as it is, so there is a way to delete
        something. What changes is not kept, and the player is told."""
        for how in ("copy", "mode=ro", "immutable=1", "salvage"):
            self._connect(Path(":memory:"))
            try:
                if how == "salvage":
                    self._carry_over(path, backup)
                    break
                with contextlib.nullcontext(path) if how != "copy" else _aside(path) as file:
                    with closing(sqlite3.connect(f"file:{quote(str(file))}" + (f"?{how}" if file == path else ""),
                                                 uri=True)) as source:
                        source.execute("SELECT 1 FROM games LIMIT 1")
                        source.backup(self.conn)
                if damaged(self.conn) or self._garbled():
                    raise sqlite3.DatabaseError("damaged")
                self._open()
                break
            except (OSError, sqlite3.Error) as err:
                log.warning("reading the library (%s): %s", how, err)
        else:
            self._connect(Path(":memory:"))
            self._open()
        self._apply_revocations_to_conn()
        self.unsaved = True
        log.error("the library cannot be written (%s): nothing changed now is kept", why)

    def _load_revoked_devices(self, *, strict: bool = False) -> dict[str, list[str]] | None:
        try:
            raw = self._revoked_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError) as err:
            if strict:
                raise OSError(f"could not read device revocations: {err}") from err
            log.error("could not read device revocations (%s): failing closed", err)
            return None
        try:
            data = json.loads(raw)
        except (ValueError, TypeError) as err:
            if strict:
                raise OSError(f"could not parse device revocations: {err}") from err
            log.error("could not parse device revocations (%s): failing closed", err)
            return None
        if not isinstance(data, dict):
            if strict:
                raise OSError("device revocations file has invalid format")
            log.error("device revocations file has invalid format: failing closed")
            return None
        out: dict[str, list[str]] = {}
        for dev_id, hashes in data.items():
            if not isinstance(dev_id, str) or not isinstance(hashes, list) or not all(isinstance(h, str) and h for h in hashes):
                if strict:
                    raise OSError("device revocations file has invalid entry")
                log.error("device revocations file has invalid entry: failing closed")
                return None
            out[dev_id] = list(hashes)
        return out

    def record_revoked_device(self, device_id: str, token_hash: str = "") -> None:
        """Persist a device revocation independently of library.db.bak."""
        import hashlib
        revoked = self._load_revoked_devices(strict=True)
        if revoked is None:
            raise OSError("device revocations could not be loaded")
        hashes = list(revoked.get(device_id, []))
        if token_hash:
            norm = token_hash if token_hash.startswith("sha256:") else "sha256:" + hashlib.sha256(token_hash.encode()).hexdigest()
            if norm not in hashes:
                hashes.append(norm)
        revoked[device_id] = hashes
        self._revoked_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._revoked_path.with_name(self._revoked_path.name + ".tmp")
        payload = json.dumps(revoked, sort_keys=True).encode("utf-8")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(self._revoked_path)
            with contextlib.suppress(OSError):
                dir_fd = os.open(self._revoked_path.parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            raise

    def _apply_revocations_to_conn(self) -> None:
        import hashlib
        revoked = self._load_revoked_devices()
        if revoked == {}:
            return
        try:
            row = self.conn.execute("SELECT value FROM settings WHERE key = 'companion.devices'").fetchone()
        except sqlite3.OperationalError:
            return
        if not row:
            return
        if revoked is None:
            self.conn.execute("UPDATE settings SET value = '{}' WHERE key = 'companion.devices'")
            log.error("recovery: device revocations unreadable; cleared recovered companion devices")
            return
        revoked_ids = set(revoked)
        revoked_hashes = {h for hs in revoked.values() for h in hs}
        try:
            devices = json.loads(row[0])
        except (ValueError, TypeError):
            return
        if not isinstance(devices, dict):
            return
        kept: dict = {}
        removed = 0
        for dev_id, entry in devices.items():
            if dev_id in revoked_ids:
                removed += 1
                continue
            token = entry.get("token", "") if isinstance(entry, dict) else ""
            norm = (token if token.startswith("sha256:")
                    else ("sha256:" + hashlib.sha256(token.encode()).hexdigest() if isinstance(token, str) and token else ""))
            if norm and norm in revoked_hashes:
                removed += 1
                continue
            kept[dev_id] = entry
        if removed:
            self.conn.execute("UPDATE settings SET value = ? WHERE key = 'companion.devices'", (json.dumps(kept),))
            log.info("recovery: stripped %d revoked companion device(s)", removed)

    def refresh_backup(self) -> None:
        """Update the recovery copy after a change that must survive recovery."""
        if not self.unsaved:
            self._back_up(self._backup_path)

    def _back_up(self, backup: Path) -> None:
        """The copy _recover works from. Never made on a nearly full disk, nor
        from a library that lost most of what the copy has."""
        tmp = backup.with_name(backup.name + ".tmp")

        def rows(conn: sqlite3.Connection) -> int:
            return sum(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in _KEPT)
        try:
            tmp.unlink(missing_ok=True)
            size = self.conn.execute("PRAGMA page_count").fetchone()[0] * 4096
            if shutil.disk_usage(backup.parent).free < size + SPARE:
                log.warning("little free space: the library is not copied aside")
                return
            if backup.is_file():
                try:
                    with closing(sqlite3.connect(f"file:{quote(str(backup))}?immutable=1", uri=True)) as old:
                        if rows(self.conn) < rows(old) / 2:
                            log.warning("the library lost more than half of what its copy has: the copy stays")
                            return
                except sqlite3.DatabaseError as err:
                    log.warning("the library's copy does not read, a new one is made: %s", err)
            _private(tmp)
            with closing(sqlite3.connect(tmp)) as copy:
                self.conn.backup(copy)
            tmp.replace(backup)
        except (OSError, sqlite3.Error) as err:      # the old copy stays
            log.warning("could not copy the library aside: %s", err)
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)

    def _connect(self, path: Path) -> None:
        if hasattr(self, "conn"):
            self.conn.close()
        _private(path)
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        # Sorting a big library would otherwise need room on the disk: a full
        # one must still list, to have something to delete.
        self.conn.execute("PRAGMA temp_store=MEMORY")

    def _open(self) -> None:
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 3:
            self._retire_ports()
        if version < 4:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(games)")}
            if "installed_at" not in cols:
                self.conn.execute("ALTER TABLE games ADD COLUMN installed_at REAL NOT NULL DEFAULT 0")
                self.conn.execute("UPDATE games SET installed_at = added_at WHERE installed = 1 AND installed_at = 0")
        if version < 5:
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(games)")}
            if "storage_id" not in cols:
                self.conn.execute("ALTER TABLE games ADD COLUMN storage_id TEXT NOT NULL DEFAULT 'internal'")
        self.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def _retire_ports(self) -> None:
        """The "ports" provider is gone: its Flathub games are the "flatpak"
        provider's now (keeping their play history and the player's choices),
        the GitHub ports and recompilations are dropped."""
        flatpak = "(SELECT key FROM games WHERE provider = 'ports' AND json_extract(extra, '$.flatpak') <> '')"
        self.conn.executescript(f"""
            BEGIN;
            UPDATE OR REPLACE user_game SET id = 'flatpak:' || substr(id, 7)
                WHERE id LIKE 'ports:%' AND substr(id, 7) IN {flatpak};
            UPDATE OR REPLACE metadata SET id = 'flatpak:' || substr(id, 7)
                WHERE id LIKE 'ports:%' AND substr(id, 7) IN {flatpak};
            UPDATE OR REPLACE games SET id = 'flatpak:' || key, provider = 'flatpak'
                WHERE provider = 'ports' AND key IN {flatpak};
            DELETE FROM games WHERE provider = 'ports';
            DELETE FROM user_game WHERE id LIKE 'ports:%';
            DELETE FROM metadata WHERE id LIKE 'ports:%';
            COMMIT;
        """)

    # ---- games -------------------------------------------------------------
    _SELECT = ("SELECT g.*, u.favourite AS u_favourite, u.hidden AS u_hidden, u.art AS u_art,"
               " m.data AS m_data, m.fetched AS m_fetched FROM games g"
               " LEFT JOIN user_game u ON u.id = g.id LEFT JOIN metadata m ON m.id = g.id")

    def game(self, game_id: str) -> dict | None:
        row = self.conn.execute(self._SELECT + " WHERE g.id = ?", (game_id,)).fetchone()
        return _game(row) if row else None

    def games(self, provider: str | None = None) -> list[dict]:
        """Every game (of one provider), decoded. Remembered until anything
        is written: this connection's change count, and SQLite's data_version
        for another connection's. The library, metadata passes, the Store and
        the ports all read the whole library, often many times a second at
        start, and decoding it was most of the daemon's start-up time.
        The dicts are shared between callers: read them, never change them
        (copy one to change it). Each call gets a list of its own."""
        key = (self.conn.total_changes, self.conn.execute("PRAGMA data_version").fetchone()[0])
        if getattr(self, "_games_key", None) != key:
            self._games_key, self._games_memo = key, {}
        hit = self._games_memo.get(provider)
        if hit is None:
            hit = self._games_memo[provider] = self._games(provider)
        return list(hit)

    def _games(self, provider: str | None) -> list[dict]:
        if provider:
            rows = self.conn.execute(self._SELECT + " WHERE g.provider = ? ORDER BY g.sort_title",
                                     (provider,))
        else:
            rows = self.conn.execute(self._SELECT + " ORDER BY g.sort_title")
        return [_game(row) for row in rows]

    # ---- the player's choices -------------------------------------------------
    def set_user(self, game_id: str, **fields: Any) -> None:
        """favourite / hidden (bool) or art ({kind: url})."""
        unknown = set(fields) - {"favourite", "hidden", "art"}
        if unknown:
            raise ValueError(f"unknown user fields: {sorted(unknown)}")
        self.conn.execute("INSERT OR IGNORE INTO user_game (id) VALUES (?)", (game_id,))
        for key, value in fields.items():
            self.conn.execute(f"UPDATE user_game SET {key} = ? WHERE id = ?",
                              (json.dumps(value) if key == "art" else int(bool(value)), game_id))

    # ---- metadata ----------------------------------------------------------------
    def set_metadata(self, game_id: str, data: dict) -> None:
        self.conn.execute("INSERT INTO metadata (id, fetched, data) VALUES (?, ?, ?)"
                          " ON CONFLICT(id) DO UPDATE SET fetched = excluded.fetched, data = excluded.data",
                          (game_id, time.time(), json.dumps(data)))

    def clear_metadata(self, game_id: str | None = None) -> None:
        if game_id:
            self.conn.execute("DELETE FROM metadata WHERE id = ?", (game_id,))
        else:
            self.conn.execute("DELETE FROM metadata")

    def sync_provider(self, provider: str, entries: Iterable[dict],
                      mounted_storage_ids: set[str] | None = None,
                      resolve_storage_id=None) -> tuple[set[str], set[str]]:
        """Make the stored catalogue for ``provider`` match ``entries``.

        Play history survives a resync. Games installed on a currently
        unmounted removable drive keep their installed record so they show
        a "Drive disconnected" badge instead of vanishing.
        Returns (changed ids, removed ids).
        """
        now = time.time()
        seen: set[str] = set()
        changed: set[str] = set()
        with self.conn:
            existing = {row["id"]: _game(row) for row in self.conn.execute(
                "SELECT * FROM games WHERE provider = ?", (provider,))}
            for entry in entries:
                try:            # one entry that is not text must not stop the rest
                    f"{entry['key']}{entry.get('install_path') or ''}".encode()
                except UnicodeEncodeError:
                    log.warning("%s: an entry was left out, its name is not text: %r", provider, entry["key"])
                    continue
                title = str(entry.get("title") or entry["key"]).encode("utf-8", "replace").decode()
                game_id = f"{provider}:{entry['key']}"
                seen.add(game_id)
                old = existing.get(game_id)
                installed = int(bool(entry.get("installed")))
                install_path = entry.get("install_path") or ""
                install_size = int(entry.get("install_size") or 0)
                storage_id = entry.get("storage_id") or ""
                if installed and install_path and not storage_id and resolve_storage_id is not None:
                    storage_id = resolve_storage_id(install_path) or "internal"
                if not storage_id:
                    storage_id = (old.get("storage_id") if old else None) or "internal"
                # If the game was installed on a removable drive that is currently
                # unplugged, preserve its installed state so Library keeps it
                # visible with a "Drive disconnected" badge.
                if (not installed and old and old["installed"]
                        and old.get("storage_id") not in ("", "internal", None)
                        and mounted_storage_ids is not None
                        and old["storage_id"] not in mounted_storage_ids):
                    installed = 1
                    install_path = old["install_path"]
                    install_size = old["install_size"]
                    storage_id = old["storage_id"]
                record = {
                    "title": title,
                    "sort_title": sort_key(title),
                    "platform": entry.get("platform") or "",
                    "installed": installed,
                    "install_path": install_path,
                    "storage_id": storage_id if installed else "internal",
                    "install_size": install_size,
                    "download_size": int(entry.get("download_size") or 0),
                    "art": entry.get("art") or {},
                    "extra": entry.get("extra") or {},
                }
                if old is None:
                    installed_at = now if record["installed"] else 0.0
                    self.conn.execute(
                        "INSERT INTO games (id, provider, key, title, sort_title, platform, installed,"
                        " install_path, storage_id, install_size, download_size, art, extra, added_at, installed_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (game_id, provider, entry["key"], record["title"], record["sort_title"],
                         record["platform"], record["installed"], record["install_path"],
                         record["storage_id"], record["install_size"], record["download_size"],
                         json.dumps(record["art"]), json.dumps(record["extra"]), now, installed_at))
                    changed.add(game_id)
                elif any(old.get(k) != v for k, v in record.items()):
                    if not old["installed"] and record["installed"]:
                        installed_at = now
                    elif old["installed"] and not record["installed"]:
                        installed_at = 0.0
                    else:
                        installed_at = float(old.get("installed_at") or 0.0)
                    self.conn.execute(
                        "UPDATE games SET title=?, sort_title=?, platform=?, installed=?, install_path=?,"
                        " storage_id=?, install_size=?, download_size=?, art=?, extra=?, installed_at=? WHERE id=?",
                        (record["title"], record["sort_title"], record["platform"], record["installed"],
                         record["install_path"], record["storage_id"], record["install_size"],
                         record["download_size"], json.dumps(record["art"]), json.dumps(record["extra"]),
                         installed_at, game_id))
                    changed.add(game_id)
            removed = set(existing) - seen
            for game_id in list(removed):
                old = existing[game_id]
                # Preserve local/emulated games living on a currently disconnected drive.
                if (old["installed"] and old.get("storage_id") not in ("", "internal", None)
                        and mounted_storage_ids is not None
                        and old["storage_id"] not in mounted_storage_ids):
                    removed.discard(game_id)
                    continue
                self.conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
        return changed, removed

    # ---- achievements --------------------------------------------------------------
    def achievements(self, game_id: str) -> dict | None:
        row = self.conn.execute("SELECT fetched, data FROM achievements WHERE id = ?", (game_id,)).fetchone()
        return {**json.loads(row[1]), "fetched": row[0]} if row else None

    def all_achievements(self) -> dict[str, dict]:
        return {r[0]: {**json.loads(r[2]), "fetched": r[1]}
                for r in self.conn.execute("SELECT id, fetched, data FROM achievements")}

    def set_achievements(self, game_id: str, data: dict) -> None:
        body = {k: v for k, v in data.items() if k != "fetched"}
        self.conn.execute("INSERT INTO achievements (id, fetched, data) VALUES (?, ?, ?)"
                          " ON CONFLICT(id) DO UPDATE SET fetched = excluded.fetched, data = excluded.data",
                          (game_id, data.get("fetched") or time.time(), json.dumps(body)))

    def update_game(self, game_id: str, **fields: Any) -> None:
        if not fields:
            return
        unknown = set(fields) - set(GAME_COLUMNS)
        if unknown:
            raise ValueError(f"unknown game fields: {sorted(unknown)}")
        values = [json.dumps(v) if k in ("art", "extra") else v for k, v in fields.items()]
        assignments = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE games SET {assignments} WHERE id = ?", (*values, game_id))

    def record_play(self, game_id: str, started: float, ended: float) -> None:
        try:
            self.conn.execute("UPDATE games SET last_played = ?, playtime = playtime + ? WHERE id = ?",
                              (started, max(0.0, ended - started), game_id))
        except sqlite3.OperationalError as err:     # a disk the game filled must not keep it "closing" for ever
            log.warning("the play time of %s could not be written down: %s", game_id, err)

    # ---- settings ----------------------------------------------------------
    def setting(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.conn.execute("INSERT INTO settings (key, value) VALUES (?, ?)"
                          " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                          (key, json.dumps(value)))


def _game(row: sqlite3.Row) -> dict:
    game = dict(row)
    game["art"] = json.loads(game["art"])
    game["extra"] = json.loads(game["extra"])
    game["installed"] = bool(game["installed"])
    game["user"] = {"favourite": bool(game.pop("u_favourite", 0)), "hidden": bool(game.pop("u_hidden", 0)),
                    "art": json.loads(game.pop("u_art", None) or "{}")}
    game["hidden"] = game["user"]["hidden"]
    game["meta"] = json.loads(game.pop("m_data", None) or "{}")
    game["meta_fetched"] = game.pop("m_fetched", None) or 0.0
    return game
