"""SQLite storage for the catalogue, play history and settings."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1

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
    install_size  INTEGER NOT NULL DEFAULT 0,
    download_size INTEGER NOT NULL DEFAULT 0,
    art           TEXT NOT NULL DEFAULT '{}', -- {"cover": url/path, "hero": ..., "logo": ..., "icon": ...}
    extra         TEXT NOT NULL DEFAULT '{}', -- provider-private data needed to install/launch
    added_at      REAL NOT NULL,
    last_played   REAL NOT NULL DEFAULT 0,
    playtime      REAL NOT NULL DEFAULT 0,
    hidden        INTEGER NOT NULL DEFAULT 0,
    UNIQUE (provider, key)
);
CREATE INDEX IF NOT EXISTS games_recent ON games (last_played DESC) WHERE last_played > 0;
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

GAME_COLUMNS = ("id", "provider", "key", "title", "sort_title", "platform", "installed",
                "install_path", "install_size", "download_size", "art", "extra", "added_at",
                "last_played", "playtime", "hidden")


def sort_key(title: str) -> str:
    lowered = title.casefold().strip()
    for article in ("the ", "a ", "an "):
        if lowered.startswith(article):
            lowered = lowered[len(article):]
            break
    return lowered


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    # ---- games -------------------------------------------------------------
    def game(self, game_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return _game(row) if row else None

    def games(self, provider: str | None = None) -> list[dict]:
        if provider:
            rows = self.conn.execute("SELECT * FROM games WHERE provider = ? ORDER BY sort_title",
                                     (provider,))
        else:
            rows = self.conn.execute("SELECT * FROM games ORDER BY sort_title")
        return [_game(row) for row in rows]

    def sync_provider(self, provider: str, entries: Iterable[dict]) -> tuple[set[str], set[str]]:
        """Make the stored catalogue for ``provider`` match ``entries``.

        Play history survives a resync. Returns (changed ids, removed ids).
        """
        now = time.time()
        seen: set[str] = set()
        changed: set[str] = set()
        with self.conn:
            existing = {row["id"]: _game(row) for row in self.conn.execute(
                "SELECT * FROM games WHERE provider = ?", (provider,))}
            for entry in entries:
                game_id = f"{provider}:{entry['key']}"
                seen.add(game_id)
                record = {
                    "title": entry["title"],
                    "sort_title": sort_key(entry["title"]),
                    "platform": entry.get("platform") or "",
                    "installed": int(bool(entry.get("installed"))),
                    "install_path": entry.get("install_path") or "",
                    "install_size": int(entry.get("install_size") or 0),
                    "download_size": int(entry.get("download_size") or 0),
                    "art": entry.get("art") or {},
                    "extra": entry.get("extra") or {},
                }
                old = existing.get(game_id)
                if old is None:
                    self.conn.execute(
                        "INSERT INTO games (id, provider, key, title, sort_title, platform, installed,"
                        " install_path, install_size, download_size, art, extra, added_at)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (game_id, provider, entry["key"], record["title"], record["sort_title"],
                         record["platform"], record["installed"], record["install_path"],
                         record["install_size"], record["download_size"],
                         json.dumps(record["art"]), json.dumps(record["extra"]), now))
                    changed.add(game_id)
                elif any(old[k] != v for k, v in record.items()):
                    self.conn.execute(
                        "UPDATE games SET title=?, sort_title=?, platform=?, installed=?, install_path=?,"
                        " install_size=?, download_size=?, art=?, extra=? WHERE id=?",
                        (record["title"], record["sort_title"], record["platform"], record["installed"],
                         record["install_path"], record["install_size"], record["download_size"],
                         json.dumps(record["art"]), json.dumps(record["extra"]), game_id))
                    changed.add(game_id)
            removed = set(existing) - seen
            for game_id in removed:
                self.conn.execute("DELETE FROM games WHERE id = ?", (game_id,))
        return changed, removed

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
        self.conn.execute("UPDATE games SET last_played = ?, playtime = playtime + ? WHERE id = ?",
                          (started, max(0.0, ended - started), game_id))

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
    game["hidden"] = bool(game["hidden"])
    return game
