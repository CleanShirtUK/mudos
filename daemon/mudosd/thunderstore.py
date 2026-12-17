"""Thunderstore's public community catalogue and BepInEx package layouts."""

from __future__ import annotations

import json
import re
import shutil
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

BASE = "https://thunderstore.io"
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


class Thunderstore:
    def __init__(self) -> None:
        self._catalogues: dict[str, tuple[float, dict[str, dict]]] = {}

    def catalogue(self, community: str) -> dict[str, dict]:
        now = time.monotonic()
        cached = self._catalogues.get(community)
        if cached and now - cached[0] < 900:
            return cached[1]
        with read_url(f"{BASE}/c/{community}/api/v1/package/") as response:
            limit = 48 << 20
            payload = response.read(limit + 1)
        if len(payload) > limit:
            raise ValueError("The catalogue is too large to load.")
        packages = {
            p["full_name"]: p for p in json.loads(payload)
            if PACKAGE.fullmatch(p["full_name"]) and p["versions"]
        }
        self._catalogues[community] = now, packages
        return packages


def version_number(text: str) -> tuple[int, ...]:
    if not VERSION.fullmatch(text):
        raise ValueError("A mod has an invalid version number.")
    return tuple(int(n) for n in text.split("."))


def resolve(catalogue: dict, package: str, installed: dict) -> list[tuple[str, dict]]:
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
