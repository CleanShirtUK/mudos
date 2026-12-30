"""Browse GameBanana by game and download a selected file from its listing."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from .mod_metadata import https_image, plain_text, summary

BASE = "https://gamebanana.com"
PACKAGE = re.compile(r"gamebanana:([1-9][0-9]{0,10})")
MAX_DOWNLOAD = 2 << 30
PLATFORMS = {
    "wii u": "wiiu", "wiiu": "wiiu", "nintendo wii u": "wiiu",
    "switch": "switch", "nintendo switch": "switch", "ns": "switch",
    "switch 2": "switch2", "nintendo switch 2": "switch2", "ns2": "switch2",
    "gamecube": "gamecube", "gcn": "gamecube", "wii": "wii", "n64": "n64",
    "3ds": "3ds", "nintendo 3ds": "3ds", "ds": "nds", "nintendo ds": "nds",
    "ps2": "ps2", "playstation 2": "ps2", "psp": "psp",
    "pc": "pc", "windows": "windows", "linux": "linux",
}
# These entries have distinct games or editions that the search can conflate.
GAMES = {
    "the legend of zelda breath of the wild": {"wiiu": 5866, "switch": 6386},
    "the legend of zelda tears of the kingdom": {"switch": 7617},
    "super mario 3d world": {"wiiu": 5872},
    "super mario 3d world bowser s fury": {"switch": 8482},
}
ALIASES = {
    "zelda breath of the wild": "the legend of zelda breath of the wild",
    "zelda tears of the kingdom": "the legend of zelda tears of the kingdom",
}


def _title(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.replace("®", "").replace("™", ""))
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def _game_title(text: str) -> tuple[str, str]:
    suffix = re.search(r"(?:\(([^()]*)\)|\[([^\[\]]*)\])\s*$", text)
    if suffix and (platform := PLATFORMS.get(_title(suffix[1] or suffix[2] or ""))):
        return _title(text[:suffix.start()]), platform
    bare = re.search(r"[\s._-]+(pc|windows|linux)\s*$", text, re.IGNORECASE)
    if bare and (head := _title(text[:bare.start()])):
        return head, PLATFORMS[bare.group(1).casefold()]
    return _title(text), ""


def _page(response: dict, page: int) -> tuple[list[dict], bool]:
    records = response["_aRecords"]
    metadata = response["_aMetadata"]
    if (not isinstance(records, list) or not isinstance(metadata, dict)
            or any(not isinstance(row, dict) for row in records)):
        raise TypeError("GameBanana returned an unexpected page.")
    complete = metadata.get("_bIsComplete")
    if type(complete) is bool:
        return records, not complete
    count, size = metadata.get("_nRecordCount"), metadata.get("_nPerpage")
    if type(count) is not int or type(size) is not int or count < 0 or size < 1:
        raise ValueError("GameBanana did not report pagination metadata.")
    return records, page * size < count


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": "Mudos/1.0", "Accept": "application/json"})


def _json(route: str, **params) -> dict | list:
    url = f"{BASE}/apiv11/{route}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(_request(url), timeout=12) as response:
        limit = 8 << 20
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The GameBanana response was too large.")
    result = json.loads(data)
    if not isinstance(result, (dict, list)):
        raise TypeError("GameBanana returned an unexpected response.")
    return result


class GameBanana:
    def __init__(self) -> None:
        self._games: dict[tuple[str, str], tuple[float, int]] = {}
        self._categories = lru_cache(maxsize=64)(_categories)
        self._profiles = lru_cache(maxsize=128)(_profile)

    def game_id(self, title: str, platform: str) -> int | None:
        platform = PLATFORMS.get(platform, platform)
        name, suffix = _game_title(title)
        if not name or (suffix and suffix != platform and not (suffix == "pc" and platform in {"windows", "linux"})):
            return None
        name = ALIASES.get(name, name)
        if name in GAMES:
            return GAMES[name].get(platform)
        now = time.monotonic()
        key = name, platform
        cached = self._games.get(key)
        if cached and now - cached[0] < 3600:
            return cached[1]

        matches: dict[str, set[int]] = {}
        # Game search is fuzzy and can return hundreds of unrelated titles.
        # Look for exact titles and recognized platform qualifiers in its top results.
        search_title = title if not suffix else name
        for page in range(1, 4):
            response = _json("Util/Search/Results", _sModelName="Game", _sSearchString=search_title, _nPage=page)
            records, more = _page(response, page)
            for row in records:
                if row.get("_sModelName") != "Game":
                    continue
                candidate, target = _game_title(row["_sName"])
                if candidate == name and type(row["_idRow"]) is int and row["_idRow"] > 0:
                    matches.setdefault(target, set()).add(row["_idRow"])
            if not more:
                break
        qualified = matches.get(platform, set()) if platform else set()
        if not qualified and platform in {"windows", "linux"}:
            qualified = matches.get("pc", set())
        candidates = qualified or (matches.get("", set()) if not (matches.keys() - {""}) else set())
        game_id = next(iter(candidates)) if len(candidates) == 1 else None
        if game_id is not None:
            self._games[key] = now, game_id
        return game_id

    def categories(self, title: str, platform: str) -> list[dict]:
        game_id = self.game_id(title, platform)
        return self._categories(game_id, int(time.monotonic() / 900)) if game_id else []

    def search(self, title: str, platform: str, query: str, page: int,
               extensions: set[str], category: str = "") -> tuple[list[dict], bool] | None:
        game_id = self.game_id(title, platform)
        if game_id is None:
            return None
        if category and not re.fullmatch(r"[1-9][0-9]{0,10}", category):
            raise ValueError("Invalid GameBanana category.")
        if query and not category:
            response = _json("Util/Search/Results", _sModelName="Mod", _sSearchString=query,
                             _idGameRow=game_id, _nPage=page)
        else:
            params = {"_aFilters[Generic_Game]": game_id, "_nPerpage": 30, "_nPage": page}
            if category:
                params["_aFilters[Generic_Category]"] = category
            if query:
                params["_aFilters[Generic_Name]"] = "contains," + query
            response = _json("Mod/Index", **params)
        records, more = _page(response, page)
        items = [
            {"id": f"gamebanana:{row['_idRow']}", **_metadata(row),
             "source": "GameBanana", "chooseFile": True}
            for row in records
            if row.get("_sModelName") == "Mod" and row.get("_bHasFiles")
            and (row.get("_aGame") or {}).get("_idRow") == game_id
            and PACKAGE.fullmatch(f"gamebanana:{row.get('_idRow')}")
        ]
        if items:
            cache_window = int(time.monotonic() / 300)

            def enrich(item):
                try:
                    data = self._profiles(game_id, item["id"], cache_window)
                    metadata = _metadata(data)
                    item.update({key: value for key, value in metadata.items() if value})
                    item["compatibility"] = "compatible" if _compatible_files(data, extensions) else "incompatible"
                except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, AttributeError):
                    item["compatibility"] = "unknown"
                item["description"] = summary(item["summary"] or item["description"])

            # Reuse the compatibility check's profile for descriptions and
            # media, in parallel, and leave failed checks retryable.
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(enrich, items))
        return items, more

    def detail(self, title: str, platform: str, package: str, extensions: set[str]) -> dict:
        game_id = self.game_id(title, platform)
        if game_id is None:
            raise ValueError("Choose a mod from this game's catalogue.")
        data = self._profiles(game_id, package, int(time.monotonic() / 300))
        files = _compatible_files(data, extensions)
        return {"id": package, **_metadata(data), "source": "GameBanana", "chooseFile": True,
                "files": files, "compatibility": "compatible" if files else "incompatible"}

    def files(self, title: str, platform: str, package: str, extensions: set[str],
              fresh: bool = False) -> tuple[str, list[dict]]:
        game_id = self.game_id(title, platform)
        if game_id is None:
            raise ValueError("Choose a mod from this game's catalogue.")
        window = int(time.monotonic() / 300)
        data = _profile(game_id, package, window) if fresh else self._profiles(game_id, package, window)
        return data["_sName"], _compatible_files(data, extensions)


def _categories(game_id: int, _cache_window: int) -> list[dict]:
    response = _json("Mod/Categories", _idGameRow=game_id, _sSort="count")
    if isinstance(response, dict):
        response = response.get("_aRecords", [response])
    categories = []
    for row in response:
        category_id, name = row.get("_idRow"), row.get("_sName")
        count = row.get("_nItemCount")
        if (type(category_id) is int and category_id > 0 and name and not row.get("_bIsObsolete")
                and count != 0):
            categories.append({"id": str(category_id), "name": name, "count": count})
    return categories


def _metadata(row: dict) -> dict:
    category = row.get("_aRootCategory") or row.get("_aCategory") or {}
    short = plain_text(row.get("_sDescription"))
    description = plain_text(row.get("_sText")) or short
    thumbnail, screenshots = "", []
    for image in (row.get("_aPreviewMedia") or {}).get("_aImages") or []:
        base = (image.get("_sBaseUrl") or "").rstrip("/")
        file = image.get("_sFile") or ""
        if not file:
            continue
        full = https_image(base + "/" + file, "gamebanana.com")
        if full:
            screenshots.append(full)
            if not thumbnail:
                thumbnail = https_image(base + "/" + (image.get("_sFile530") or file), "gamebanana.com") or full
    return {"name": row.get("_sName", ""), "author": (row.get("_aSubmitter") or {}).get("_sName", ""),
            "category": category.get("_sName", ""), "summary": short, "description": description,
            "thumbnail": thumbnail, "screenshots": list(dict.fromkeys(screenshots)),
            "version": row.get("_sVersion") or "", "downloads": row.get("_nDownloadCount"), "likes": row.get("_nLikeCount")}


def _profile(game_id: int, package: str, _cache_window: int) -> dict:
    match = PACKAGE.fullmatch(package)
    if not match:
        raise ValueError("Choose a mod from this game's catalogue.")
    data = _json(f"Mod/{match[1]}/ProfilePage")
    if (data.get("_aGame") or {}).get("_idRow") != game_id:
        raise ValueError("That mod belongs to a different game.")
    return data


def _compatible_files(data: dict, extensions: set[str]) -> list[dict]:
    files = []
    for row in data.get("_aFiles", []):
        name = row.get("_sFile", "")
        file_id, size = row.get("_idRow"), row.get("_nFilesize")
        digest = row.get("_sMd5Checksum") or ""
        if (row.get("_bIsArchived") or type(file_id) is not int or file_id <= 0
                or type(size) is not int or not 0 < size <= MAX_DOWNLOAD
                or row.get("_sAvResult") not in (None, "", "clean")
                or Path(name).suffix.lower() not in extensions or not re.fullmatch(r"[a-fA-F0-9]{32}", digest)):
            continue
        files.append({"id": str(file_id), "name": name, "size": size, "md5": digest.lower(),
                      "version": row.get("_sVersion") or "", "description": plain_text(row.get("_sDescription"))})
    return files


class _FileRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlparse(newurl)
        host = url.hostname or ""
        if (url.scheme != "https" or url.username or url.password or url.port not in (None, 443)
                or not (host == "gamebanana.com" or host.endswith(".gamebanana.com"))):
            raise ValueError("GameBanana redirected the download to an unsupported address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(file: dict, dest: Path, check) -> None:
    file_id = int(file["id"])
    opener = urllib.request.build_opener(_FileRedirects())
    digest = hashlib.md5(usedforsecurity=False)
    size = 0
    with opener.open(_request(f"{BASE}/dl/{file_id}"), timeout=60) as source, dest.open("xb") as out:
        while chunk := source.read(1 << 20):
            check()
            size += len(chunk)
            if size > file["size"]:
                raise ValueError("The download exceeded the listed file size.")
            digest.update(chunk)
            out.write(chunk)
    if size != file["size"] or digest.hexdigest() != file["md5"]:
        raise ValueError("The download did not match GameBanana's file checksum.")
