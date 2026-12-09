"""Recipes: declarative descriptions of what the console can install.

``recipes/flatpak/*.toml`` are games from Flathub; ``recipes/systems/*.toml``
are emulated systems (see providers/emulation.py). Adding a Flatpak game is
adding a file; no code changes.

    id = "supertux"
    title = "SuperTux"
    description = "..."
    [source]
    flatpak = "org.supertuxproject.SuperTux"
    [launch]
    args = ["--fullscreen"]               # appended to ``flatpak run <app>``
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
    """A file the player supplies (an emulator's BIOS)."""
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
    description: str
    flatpak: str
    args: list[str]
    art: dict
    path: Path


def recipe_dirs() -> list[Path]:
    dirs = []
    if env := os.environ.get("MUDOS_RECIPES"):
        dirs += [Path(p) for p in env.split(":")]
    dirs += [Path(__file__).resolve().parents[2] / "recipes", Path("/usr/share/mudos/recipes")]
    return [d for d in dirs if d.is_dir()]


def load_flatpaks() -> dict[str, Recipe]:
    recipes: dict[str, Recipe] = {}
    for base in recipe_dirs():
        for path in sorted((base / "flatpak").glob("*.toml")):
            try:
                data = tomllib.loads(path.read_text())
                recipe = Recipe(
                    id=data["id"], title=data["title"], description=data.get("description", ""),
                    flatpak=data["source"]["flatpak"], args=list(data.get("launch", {}).get("args", [])),
                    art=data.get("art", {}), path=path)
            except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as err:
                log.error("ignoring bad recipe %s: %s", path, err)
                continue
            recipes.setdefault(recipe.id, recipe)  # earlier dirs override later ones
    return recipes
