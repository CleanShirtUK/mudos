"""Thunderstore's public community catalogue and BepInEx package layouts."""

from __future__ import annotations

import gzip
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import weakref
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from .mod_metadata import https_image, names, plain_text

log = logging.getLogger(__name__)
BASE = "https://thunderstore.io"
SCHEMA_VERSION = 1
CATALOGUE_TTL = 900
CATALOGUE_SECONDS = 240
MAX_RECORD_CHARS = 16 << 20
MAX_CATALOGUE_DB = 512 << 20
USER_AGENT = "mudos"
PACKAGE = re.compile(r"[A-Za-z0-9_]+-[A-Za-z0-9_]+")
VERSION = re.compile(r"\d+\.\d+\.\d+")
COMMUNITIES = {"inscryption": "inscryption", "cult of the lamb": "cult-of-the-lamb"}
LOADER_PACKS = {
    "BepInEx-BepInExPack_Inscryption": "BepInExPack_Inscryption",
    "BepInEx-BepInExPack_CultOfTheLamb": "BepInExPack_CultOfTheLamb",
}


def community_for(game: dict) -> str:
    if game.get("platform") != "windows":
        return ""
    return COMMUNITIES.get(game.get("title", "").strip().casefold(), "")


def read_url(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)


def json_array(response, deadline: float):
    """Stream a plain or gzip JSON array, holding at most one record in memory.

    A malformed or incomplete response fails the whole refresh. The bounds
    protect against corrupt data and compression bombs, never silently drop
    packages or versions.
    """
    with io.BufferedReader(response) as binary:
        raw = gzip.GzipFile(fileobj=binary) if binary.peek(2).startswith(b"\x1f\x8b") else binary
        with io.TextIOWrapper(raw, encoding="utf-8") as stream:
            decoder = json.JSONDecoder()
            buffer = ""
            ended = False

            def more():
                nonlocal buffer, ended
                if time.monotonic() > deadline:
                    raise ValueError("The catalogue took too long to download.")
                chunk = stream.read(64 << 10)
                ended = not chunk
                buffer += chunk
                if len(buffer) > MAX_RECORD_CHARS:
                    raise ValueError("A catalogue record exceeded the safe size limit.")

            def next_char():
                nonlocal buffer
                while True:
                    buffer = buffer.lstrip()
                    if buffer or ended:
                        return buffer[:1]
                    more()

            if next_char() != "[":
                raise ValueError("The catalogue did not contain a JSON array.")
            buffer = buffer[1:]
            if next_char() != "]":
                while True:
                    next_char()
                    while True:
                        try:
                            record, stop = decoder.raw_decode(buffer)
                            break
                        except json.JSONDecodeError:
                            if ended:
                                raise ValueError("The catalogue ended inside a record.") from None
                            more()
                    buffer = buffer[stop:]
                    yield record
                    delimiter = next_char()
                    if delimiter == "]":
                        break
                    if delimiter != ",":
                        raise ValueError("The catalogue has an invalid separator.")
                    buffer = buffer[1:]
            buffer = buffer[1:]
            if next_char():
                raise ValueError("Unexpected data after the catalogue.")


class Catalogue:
    """An immutable disk-backed snapshot, with all versions available to resolve.

    Keep the opened file alive while a refresh replaces its path, so a mod
    plan uses one consistent set of packages even during concurrent browsing.
    """
    def __init__(self, path: Path) -> None:
        self._db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, check_same_thread=False)
        self._lock = threading.Lock()
        if self._db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            self._db.close()
            raise sqlite3.DatabaseError("Thunderstore catalogue schema has changed.")
        self._db.execute("SELECT key, categories, icon FROM packages LIMIT 1").fetchone()
        weakref.finalize(self, self._db.close)

    def __getitem__(self, key: str) -> dict:
        with self._lock:
            row = self._db.execute("SELECT payload FROM packages WHERE key=?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return json.loads(row[0])

    def __contains__(self, key: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM packages WHERE key=?", (key,)).fetchone() is not None

    @staticmethod
    def _item(row: tuple) -> dict:
        key, name, owner, description, version, downloads, categories, icon = row
        categories = json.loads(categories)
        return {"id": key, "name": name, "author": owner, "description": description,
                "version": version, "downloads": downloads, "source": "Thunderstore",
                "categories": categories, "category": ", ".join(categories),
                "thumbnail": icon, "screenshots": [icon] if icon else []}

    def categories(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT category.value, count(*) FROM packages, json_each(packages.categories) AS category "
                "WHERE deprecated=0 GROUP BY category.value ORDER BY count(*) DESC, category.value COLLATE NOCASE"
            ).fetchall()
        return [{"id": name, "name": name, "count": count} for name, count in rows]

    def detail(self, key: str) -> dict:
        with self._lock:
            row = self._db.execute(
                "SELECT key, name, owner, description, version, downloads, categories, icon FROM packages WHERE key=?",
                (key,),
            ).fetchone()
        if row is None:
            raise KeyError(key)
        return self._item(row)

    def page(self, query: str, page: int, size: int, category: str = "") -> tuple[list[dict], str]:
        offset = (page - 1) * size
        with self._lock:
            rows = self._db.execute(
                "SELECT key, name, owner, description, version, downloads, categories, icon FROM packages "
                "WHERE deprecated=0 AND instr(search, ?) > 0 "
                "AND (? = '' OR EXISTS (SELECT 1 FROM json_each(categories) WHERE value=?)) "
                "ORDER BY downloads DESC, sort_name, key LIMIT ? OFFSET ?",
                (query.strip().casefold(), category, category, size + 1, offset),
            ).fetchall()
        return [self._item(row) for row in rows[:size]], str(page + 1) if len(rows) > size else ""


class Thunderstore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._catalogues: dict[str, tuple[float, Catalogue]] = {}
        self._lock = threading.Lock()

    def catalogue(self, community: str) -> Catalogue:
        if not re.fullmatch(r"[a-z0-9-]+", community):
            raise ValueError("Invalid Thunderstore community.")
        with self._lock:
            now = time.time()
            if (cached := self._catalogues.get(community)) and now - cached[0] < CATALOGUE_TTL:
                return cached[1]
            self.root.mkdir(parents=True, exist_ok=True)
            path = self.root / f"{community}.sqlite3"
            if not path.is_file() or now - path.stat().st_mtime >= CATALOGUE_TTL:
                self._refresh(community, path)
            try:
                catalogue = Catalogue(path)
            except sqlite3.Error:
                self._refresh(community, path)
                catalogue = Catalogue(path)
            self._catalogues[community] = path.stat().st_mtime, catalogue
            return catalogue

    def _refresh(self, community: str, path: Path) -> None:
        with tempfile.NamedTemporaryFile(dir=self.root, suffix=".sqlite3", delete=False) as pending:
            staged = Path(pending.name)
        try:
            with closing(sqlite3.connect(staged)) as db:
                db.execute("PRAGMA journal_mode=OFF")  # the temporary copy is published only when complete
                db.execute("PRAGMA page_size=4096")
                db.execute(f"PRAGMA max_page_count={MAX_CATALOGUE_DB // 4096}")
                db.execute("CREATE TABLE packages (key TEXT PRIMARY KEY, name TEXT, owner TEXT, description TEXT, "
                           "version TEXT, downloads INTEGER, sort_name TEXT, search TEXT, deprecated INTEGER, "
                           "payload TEXT, categories TEXT, icon TEXT)")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                try:
                    self._index(db, community)
                except (OSError, EOFError, ValueError, TypeError, KeyError) as err:
                    # Some CDNs deny requests to a shard. The original endpoint
                    # still works with the same streaming parser and disk bounds.
                    log.warning("Thunderstore %s chunk index unavailable (%s); using streaming catalogue", community, err)
                    db.execute("DELETE FROM packages")
                    self._load(db, f"{BASE}/c/{community}/api/v1/package/", time.monotonic() + CATALOGUE_SECONDS)
                db.commit()
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)

    def _index(self, db: sqlite3.Connection, community: str) -> None:
        deadline = time.monotonic() + CATALOGUE_SECONDS
        url = f"{BASE}/c/{community}/api/v1/package-listing-index/"
        with read_url(url) as response:
            for shard in json_array(response, deadline):
                if not isinstance(shard, str):
                    raise TypeError("Invalid catalogue shard URL.")
                address = urllib.parse.urlsplit(shard)
                if address.scheme != "https" or address.netloc != "ccdn.thunderstore.io":
                    raise ValueError("Invalid catalogue shard host.")
                self._load(db, shard, deadline)

    @staticmethod
    def _load(db: sqlite3.Connection, url: str, deadline: float) -> None:
        with read_url(url) as response:
            for package in json_array(response, deadline):
                key = package["full_name"]
                versions = package["versions"]
                if not PACKAGE.fullmatch(key) or not versions:
                    continue
                name = package["name"].replace("_", " ")
                latest = versions[0]
                description = plain_text(latest.get("description"))
                categories = names(package.get("categories"))
                icon = https_image(latest.get("icon"))
                # Browsing needs only the newest version's label. Preserve all
                # versions' dependency and download metadata for installed mods.
                payload = {"name": package["name"], "versions": [
                    {k: v[k] for k in ("version_number", "dependencies", "file_size") if k in v}
                    for v in versions
                ]}
                db.execute("INSERT OR REPLACE INTO packages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (key, name, package["owner"], description, latest["version_number"], latest.get("downloads", 0),
                            name.casefold(), f"{name} {key} {description}".casefold(), bool(package.get("is_deprecated")),
                            json.dumps(payload, separators=(",", ":")), json.dumps(categories), icon))


def version_number(text: str) -> tuple[int, ...]:
    if not VERSION.fullmatch(text):
        raise ValueError("A mod has an invalid version number.")
    return tuple(int(n) for n in text.split("."))


def resolve(catalogue: Catalogue | dict, package: str, installed: dict) -> list[tuple[str, dict]]:
    """Newest requested package plus dependencies in load order."""
    result, visiting = {}, set()

    def visit(key: str, minimum: str = "") -> None:
        if key in visiting:
            raise ValueError("The mod has circular dependencies.")
        if key not in catalogue:
            raise ValueError(f"Required mod {key} isn't available for this game.")
        if key in result:
            if minimum and version_number(result[key]["version_number"]) < version_number(minimum):
                raise ValueError(f"The mod requires another version of {key}.")
            return
        versions = catalogue[key]["versions"]
        current = installed.get(key)
        chosen = next((v for v in versions if current and v["version_number"] == current["version"]), None)
        if not (minimum and chosen and version_number(chosen["version_number"]) >= version_number(minimum)):
            chosen = max(versions, key=lambda v: version_number(v["version_number"]))
        if minimum and version_number(chosen["version_number"]) < version_number(minimum):
            raise ValueError(f"The mod requires a newer version of {key}.")
        visiting.add(key)
        for dependency in chosen.get("dependencies", []):
            dep_key, _, dep_version = dependency.rpartition("-")
            version_number(dep_version)
            visit(dep_key, dep_version)
        visiting.remove(key)
        result[key] = chosen

    visit(package)
    return list(result.items())


def stage_package(key: str, version: dict, dest: Path, extract: Callable, check: Callable[[], None]) -> None:
    if not PACKAGE.fullmatch(key):
        raise ValueError("Invalid mod name.")
    number = version["version_number"]
    version_number(number)
    owner, _, name = key.partition("-")
    path = dest.parent / f"{key}.zip"
    raw = dest.parent / f"{key}-raw"
    raw.mkdir()
    limit = 256 << 20
    with read_url(f"{BASE}/package/download/{owner}/{name}/{number}/", timeout=60) as response, path.open("xb") as target:
        total = 0
        while chunk := response.read(1 << 20):
            check()
            total += len(chunk)
            if total > limit:
                raise ValueError("A mod download was larger than 256 MiB.")
            target.write(chunk)
    if total != int(version["file_size"]):
        raise ValueError("A mod download was incomplete.")
    extract(path, raw, check)
    dest.mkdir()

    # BepInEx packs hold the loader and its doorstop shim together. Other
    # packages are placed into standard plugin/config/patcher directories.
    if loader := LOADER_PACKS.get(key):
        bundled = raw / loader
        if not (bundled / "winhttp.dll").is_file():
            raise ValueError("The mod loader package did not contain its Windows shim.")
        for member in bundled.iterdir():
            member.replace(dest / member.name)
        return
    metadata = {"manifest.json", "icon.png", "readme.md", "changelog.md", "license", "license.md"}
    bepin = dest / "BepInEx"
    plugin = bepin / "plugins" / key
    for member in raw.iterdir():
        check()
        if member.name.casefold() in metadata:
            continue
        if member.name == "BepInEx" and member.is_dir():
            shutil.copytree(member, bepin, dirs_exist_ok=True)
        elif member.name in {"plugins", "config", "patchers", "core"} and member.is_dir():
            target = plugin if member.name == "plugins" else bepin / member.name
            shutil.copytree(member, target, dirs_exist_ok=True)
        else:
            plugin.mkdir(parents=True, exist_ok=True)
            member.replace(plugin / member.name)
    if not any(p.is_file() for p in dest.rglob("*")):
        raise ValueError("The mod package contained no game files.")
