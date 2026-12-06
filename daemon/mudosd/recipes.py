"""Recipes: declarative descriptions of ports, recompilations, free games and emulators.

A recipe is a TOML file. Adding a port is adding a file; no code changes.

    id = "supertux"
    title = "SuperTux"
    description = "..."
    kind = "game"                         # game | port | recomp | emulator
    [source]
    flatpak = "org.supertuxproject.SuperTux"   # or: github = "owner/repo", asset = "<regex>"
    [launch]
    args = ["--fullscreen"]               # appended to the flatpak/binary command
    [[requires]]                          # files the player supplies (ROMs, data)
    name = "Ocarina of Time (N64 ROM)"
    dest = "oot.z64"                      # where it must end up, relative to the data dir
    sha1 = ["cee6bc3c2a634b41728f2af8da54d9bf8cc14099"]
"""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("mudosd.recipes")


@dataclass
class Requirement:
    name: str
    dest: str
    sha1: list[str] = field(default_factory=list)
    md5: list[str] = field(default_factory=list)
    size: int = 0
    group: str = ""          # any one file of a group is enough (e.g. BIOS regions)
    optional: bool = False   # placed when found, never required


@dataclass
class Recipe:
    id: str
    title: str
    kind: str
    description: str
    source: dict
    launch: dict
    requires: list[Requirement]
    art: dict
    path: Path
    # Title to look artwork up under, when the port's own name finds nothing
    # (Starship is filed as Star Fox 64).
    lookup: str = ""

    @property
    def flatpak(self) -> str:
        return self.source.get("flatpak", "")

    @property
    def github(self) -> str:
        return self.source.get("github", "")


def recipe_dirs() -> list[Path]:
    dirs = []
    if env := os.environ.get("MUDOS_RECIPES"):
        dirs += [Path(p) for p in env.split(":")]
    dirs += [Path(__file__).resolve().parents[2] / "recipes", Path("/usr/share/mudos/recipes")]
    return [d for d in dirs if d.is_dir()]


def load(kind_dir: str) -> dict[str, Recipe]:
    recipes: dict[str, Recipe] = {}
    for base in recipe_dirs():
        for path in sorted((base / kind_dir).glob("*.toml")):
            try:
                data = tomllib.loads(path.read_text())
                recipe = Recipe(
                    id=data["id"], title=data["title"], kind=data.get("kind", "game"),
                    description=data.get("description", ""), source=data.get("source", {}),
                    launch=data.get("launch", {}), art=data.get("art", {}), path=path,
                    lookup=data.get("lookup", ""),
                    requires=[Requirement(**r) for r in data.get("requires", [])])
            except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as err:
                log.error("ignoring bad recipe %s: %s", path, err)
                continue
            recipes.setdefault(recipe.id, recipe)  # earlier dirs override later ones
    return recipes
