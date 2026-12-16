"""Browse GameBanana by game and download a selected file from its listing."""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://gamebanana.com"
PACKAGE = re.compile(r"gamebanana:([1-9][0-9]{0,10})")
MAX_DOWNLOAD = 2 << 30


def _title(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.replace("®", "").replace("™", ""))
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"User-Agent": "Mudos/1.0", "Accept": "application/json"})


def _json(route: str, **params) -> dict:
    url = f"{BASE}/apiv11/{route}?{urllib.parse.urlencode(params)}"
    with urllib.request.urlopen(_request(url), timeout=12) as response:
        limit = 8 << 20
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("The GameBanana response was too large.")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise TypeError("GameBanana returned an unexpected response.")
    return result


class GameBanana:
    def __init__(self) -> None:
        self._games: dict[str, tuple[float, int | None]] = {}

    def game_id(self, title: str) -> int | None:
        name = _title(title)
        if not name:
            return None
        now = time.monotonic()
        cached = self._games.get(name)
        if cached and now - cached[0] < 3600:
            return cached[1]
        response = _json("Util/Search/Results", _sModelName="Game", _sSearchString=title, _nPerpage=20)
        matches = {row["_idRow"] for row in response.get("_aRecords", [])
                   if row.get("_sModelName") == "Game" and _title(row.get("_sName", "")) == name}
        game_id = matches.pop() if len(matches) == 1 else None
        self._games[name] = now, game_id
        return game_id

    def search(self, title: str, query: str) -> list[dict]:
        game_id = self.game_id(title)
        if game_id is None:
            return []
        if query:
            response = _json("Util/Search/Results", _sModelName="Mod", _sSearchString=query,
                             _idGameRow=game_id, _nPerpage=30)
        else:
            response = _json("Mod/Index", **{"_aFilters[Generic_Game]": game_id, "_nPerpage": 30})
        return [
            {"id": f"gamebanana:{row['_idRow']}", "name": row["_sName"],
             "author": (row.get("_aSubmitter") or {}).get("_sName", ""),
             "description": (row.get("_aRootCategory") or {}).get("_sName", ""),
             "source": "GameBanana", "version": "", "chooseFile": True}
            for row in response.get("_aRecords", [])
            if row.get("_sModelName") == "Mod" and row.get("_bHasFiles")
            and (row.get("_aGame") or {}).get("_idRow") == game_id
        ]

    def files(self, title: str, package: str, extensions: set[str]) -> tuple[str, list[dict]]:
        match = PACKAGE.fullmatch(package)
        if not match or (game_id := self.game_id(title)) is None:
            raise ValueError("Choose a mod from this game's catalogue.")
        data = _json(f"Mod/{match[1]}/ProfilePage")
        if (data.get("_aGame") or {}).get("_idRow") != game_id:
            raise ValueError("That mod belongs to a different game.")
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
                          "version": row.get("_sVersion") or "", "description": row.get("_sDescription") or ""})
        return data["_sName"], files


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
