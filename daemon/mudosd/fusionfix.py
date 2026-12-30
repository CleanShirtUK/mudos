"""Browse Fusion Fix (fusionfix.io) by game and download verified archives."""

from __future__ import annotations

import hashlib
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import metadata
from .mod_metadata import https_image, plain_text

BASE = "https://fusionfix.io"
INDEX_URL = f"{BASE}/assets/data/search.json"
PACKAGE = re.compile(r"fusionfix:([a-z0-9][a-z0-9_-]{0,63})")
SHA256 = re.compile(r"sha256:([a-fA-F0-9]{64})")
DEV_INFO_RE = re.compile(r'<script\b[^>]*\bid="ff-dev-info"[^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE)
META_DESC_RE = re.compile(r'<meta\b[^>]*\bname="description"[^>]*\bcontent="([^"]*)"', re.IGNORECASE)
META_DESC_ALT_RE = re.compile(r'<meta\b[^>]*\bcontent="([^"]*)"[^>]*\bname="description"', re.IGNORECASE)
MAX_DOWNLOAD = 2 << 30
MAX_PAGE_BYTES = 4 << 20
MAX_INDEX_BYTES = 4 << 20
INDEX_TTL = 3600
PAGE_TTL = 300
SUPPORTED_KINDS = {"fusionfix", "wfp"}
PC_PLATFORMS = {"windows", "linux"}
USER_AGENT = "Mudos/1.0"


def _request(url: str, accept: str = "*/*") -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})


def _fetch_bytes(url: str, *, limit: int, timeout: int = 15, accept: str = "*/*") -> bytes:
    with urllib.request.urlopen(_request(url, accept=accept), timeout=timeout) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The Fusion Fix response was too large.")
    return data


def _fetch_index() -> list[dict]:
    raw = _fetch_bytes(INDEX_URL, limit=MAX_INDEX_BYTES, accept="application/json")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("games"), list):
        raise TypeError("Fusion Fix returned an unexpected index.")
    return [
        row for row in data["games"]
        if isinstance(row, dict)
        and row.get("k") in SUPPORTED_KINDS
        and "pc" in (row.get("p") or [])
        and isinstance(row.get("id"), str)
        and PACKAGE.fullmatch(f"fusionfix:{row['id']}")
        and isinstance(row.get("t"), str)
    ]


def _numbers(text: str) -> list[str]:
    return re.findall(r"\d+", metadata.clean_title(text))


def _valid_download_path(path: object) -> str:
    if not isinstance(path, str):
        raise TypeError("Fusion Fix did not provide a download path.")
    if (not path.startswith("/dev/") or not path.lower().endswith(".zip")
            or ".." in path or "\\" in path or "\0" in path or "?" in path or "#" in path):
        raise ValueError("Fusion Fix returned an invalid download path.")
    return path


def _parse_page(slug: str, entry: dict, body: str) -> dict:
    info_match = DEV_INFO_RE.search(body)
    if not info_match:
        raise ValueError("Fusion Fix did not list a download for this game.")
    info = json.loads(info_match.group(1))
    if not isinstance(info, dict):
        raise TypeError("Fusion Fix returned invalid download metadata.")

    download_path = _valid_download_path(info.get("download"))
    artifact = info.get("artifact")
    if not isinstance(artifact, dict):
        raise TypeError("Fusion Fix did not include build details.")
    name = str(artifact.get("name") or "")
    size = artifact.get("size")
    digest_raw = str(artifact.get("digest") or "")
    digest_match = SHA256.fullmatch(digest_raw)
    if (not name.lower().endswith(".zip") or "/" in name or "\\" in name
            or type(size) is not int or not 0 < size <= MAX_DOWNLOAD
            or not digest_match):
        raise ValueError("Fusion Fix returned invalid build details.")
    expired = artifact.get("expired") is True

    repo = str(info.get("repo") or "")
    author = repo.split("/", 1)[0].strip() if "/" in repo else "ThirteenAG"
    run = info.get("run") if isinstance(info.get("run"), dict) else {}
    date = str(run.get("date") or "")[:10]
    sha = str(run.get("sha") or "")[:7]
    version = f"{date} ({sha})" if date and sha else (sha or date)

    desc_match = META_DESC_RE.search(body) or META_DESC_ALT_RE.search(body)
    description = plain_text(html.unescape(desc_match.group(1))) if desc_match else ""

    cover_path = entry.get("c")
    thumbnail = ""
    if isinstance(cover_path, str) and cover_path.startswith("/") and ".." not in cover_path:
        thumbnail = https_image(f"{BASE}{cover_path}", "fusionfix.io")

    shot_re = re.compile(rf"/assets/showcase/{re.escape(slug)}/[^\"'\s<>]+\.(?:webp|png|jpe?g)", re.IGNORECASE)
    screenshots = list(dict.fromkeys(
        url for path in shot_re.findall(body)
        if (url := https_image(f"{BASE}{path}", "fusionfix.io"))
    ))
    if not thumbnail and screenshots:
        thumbnail = screenshots[0]
    if not screenshots and thumbnail:
        screenshots = [thumbnail]

    return {
        "slug": slug,
        "id": f"fusionfix:{slug}",
        "name": "Fusion Fix",
        "gameTitle": str(entry.get("t") or ""),
        "author": author or "ThirteenAG",
        "source": "Fusion Fix",
        "category": "Fixes",
        "categories": ["Fixes"],
        "description": description,
        "thumbnail": thumbnail,
        "screenshots": screenshots,
        "version": version,
        "chooseFile": False,
        "expired": expired,
        "artifact": {
            "name": name,
            "size": size,
            "sha256": digest_match.group(1).lower(),
            "download": download_path,
        },
    }


def _fetch_page(slug: str, entry: dict) -> dict:
    raw = _fetch_bytes(f"{BASE}/games/{slug}/", limit=MAX_PAGE_BYTES, accept="text/html")
    return _parse_page(slug, entry, raw.decode("utf-8", errors="replace"))


def _public_item(page: dict, extensions: set[str]) -> dict:
    compatible = (not page["expired"]) and (".zip" in extensions)
    return {
        "id": page["id"],
        "name": page["name"],
        "author": page["author"],
        "source": page["source"],
        "category": page["category"],
        "categories": list(page["categories"]),
        "description": page["description"],
        "thumbnail": page["thumbnail"],
        "screenshots": list(page["screenshots"]),
        "version": page["version"],
        "chooseFile": False,
        "compatibility": "compatible" if compatible else "incompatible",
    }


class FusionFix:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._index: tuple[float, list[dict]] | None = None
        self._pages: dict[str, tuple[float, dict]] = {}

    def _games(self) -> list[dict]:
        now = time.monotonic()
        with self._lock:
            if self._index and now - self._index[0] < INDEX_TTL:
                return self._index[1]
        games = _fetch_index()
        with self._lock:
            self._index = (now, games)
        return games

    def match(self, title: str, platform: str) -> dict | None:
        if platform not in PC_PLATFORMS:
            return None
        want = metadata.norm(title)
        if not want:
            return None
        want_loose = metadata.norm_loose(title)
        want_nums = _numbers(title)
        games = self._games()

        # Pass 1: exact normalized title, short title, or alias.
        for entry in games:
            names = [entry["t"]]
            if entry.get("s"):
                names.append(entry["s"])
            if isinstance(entry.get("a"), list):
                names.extend(a for a in entry["a"] if isinstance(a, str))
            if any(metadata.norm(candidate) == want for candidate in names):
                return entry

        # Pass 2: loose match (drops edition words like "Complete Edition"), keeping numbers strict.
        if want_loose:
            for entry in games:
                names = [entry["t"]]
                if entry.get("s"):
                    names.append(entry["s"])
                for candidate in names:
                    if metadata.norm_loose(candidate) != want_loose:
                        continue
                    cand_nums = _numbers(candidate)
                    if want_nums and cand_nums and want_nums != cand_nums:
                        continue
                    if (want_nums and not cand_nums) or (cand_nums and not want_nums):
                        continue
                    return entry
        return None

    def _page(self, entry: dict, *, fresh: bool = False) -> dict:
        slug = entry["id"]
        now = time.monotonic()
        if not fresh:
            with self._lock:
                cached = self._pages.get(slug)
                if cached and now - cached[0] < PAGE_TTL:
                    return cached[1]
        page = _fetch_page(slug, entry)
        with self._lock:
            self._pages[slug] = (now, page)
        return page

    def categories(self, title: str, platform: str) -> list[dict]:
        if self.match(title, platform) is None:
            return []
        return [{"id": "fixes", "name": "Fixes", "count": 1}]

    def search(self, title: str, platform: str, query: str, page: int,
               extensions: set[str], category: str = "") -> tuple[list[dict], bool] | None:
        entry = self.match(title, platform)
        if entry is None:
            return None
        if page > 1 or (category and category.casefold() != "fixes"):
            return [], False
        info = self._page(entry)
        needle = query.strip().casefold()
        if needle:
            haystack = " ".join((
                info["name"],
                info["description"],
                info["gameTitle"],
                info["slug"],
                "fusion fix",
                "widescreen",
            )).casefold()
            if needle not in haystack:
                return [], False
        return [_public_item(info, extensions)], False

    def detail(self, title: str, platform: str, package: str, extensions: set[str]) -> dict:
        matched = PACKAGE.fullmatch(package)
        if not matched:
            raise ValueError("Choose a mod from this game's catalogue.")
        entry = self.match(title, platform)
        if entry is None or entry["id"] != matched[1]:
            raise ValueError("That mod belongs to a different game.")
        return _public_item(self._page(entry), extensions)

    def artifact(self, title: str, platform: str, package: str, extensions: set[str],
                 *, fresh: bool = False) -> tuple[str, str, dict]:
        matched = PACKAGE.fullmatch(package)
        if not matched:
            raise ValueError("Choose a mod from this game's catalogue.")
        entry = self.match(title, platform)
        if entry is None or entry["id"] != matched[1]:
            raise ValueError("That mod belongs to a different game.")
        if ".zip" not in extensions:
            raise ValueError("This game cannot install Fusion Fix archives.")
        info = self._page(entry, fresh=fresh)
        if info["expired"]:
            raise ValueError("This Fusion Fix build has expired and cannot be downloaded.")
        return info["name"], info["version"], dict(info["artifact"])


_ALLOWED_DOWNLOAD_HOSTS = (
    "fusionfix.io",
    "blob.core.windows.net",
    "github.com",
    "githubusercontent.com",
)


class _FileRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlparse(newurl)
        host = (url.hostname or "").lower()
        allowed = any(host == domain or host.endswith("." + domain) for domain in _ALLOWED_DOWNLOAD_HOSTS)
        if url.scheme != "https" or url.username or url.password or url.port not in (None, 443) or not allowed:
            raise ValueError("Fusion Fix redirected the download to an unsupported address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(file: dict, dest: Path, check) -> None:
    download_path = _valid_download_path(file.get("download"))
    expected_size = file["size"]
    if type(expected_size) is not int or not 0 < expected_size <= MAX_DOWNLOAD:
        raise ValueError("Invalid Fusion Fix file size.")
    expected_sha = str(file.get("sha256") or "").lower()
    if not re.fullmatch(r"[a-f0-9]{64}", expected_sha):
        raise ValueError("Invalid Fusion Fix file checksum.")

    opener = urllib.request.build_opener(_FileRedirects())
    digest = hashlib.sha256()
    size = 0
    with opener.open(_request(f"{BASE}{download_path}"), timeout=60) as source, dest.open("xb") as out:
        while chunk := source.read(1 << 20):
            check()
            size += len(chunk)
            if size > expected_size or size > MAX_DOWNLOAD:
                raise ValueError("The download exceeded the listed file size.")
            digest.update(chunk)
            out.write(chunk)
    if size != expected_size:
        raise ValueError("The download was incomplete.")
    if digest.hexdigest() != expected_sha:
        raise ValueError("The download checksum did not match Fusion Fix's build.")
