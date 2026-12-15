"""Recipes: declarative descriptions of what the console can install.

``recipes/flatpak/*.toml`` are games from Flathub; ``recipes/systems/*.toml``
are emulated systems (see providers/emulation.py); ``recipes/ports/*.toml``
are PC ports that play a PC game the player owns (see load_port_adapters).
Adding a Flatpak game is adding a file; no code changes.

    id = "supertux"
    title = "SuperTux"
    description = "..."
    [source]
    flatpak = "org.supertuxproject.SuperTux"
    [launch]
    args = ["--fullscreen"]               # appended to ``flatpak run <app>``
"""

from __future__ import annotations

import json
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
    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share"))
    dirs += [
        Path(__file__).resolve().parents[2] / "recipes",
        xdg_data / "mudos/recipes",
        Path("/usr/share/mudos/recipes"),
    ]
    seen: list[Path] = []
    for d in dirs:
        try:
            r = d.resolve()
        except OSError:
            continue
        if r.is_dir() and r not in seen:
            seen.append(r)
    return seen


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


def load_port_adapters() -> dict[str, dict]:
    """PC ports built on a PC game's own files, which the player has from a
    PC store (Steam, GOG, Epic): what Quiver's catalogue does not say.

        slug = "<the port's slug in Quiver's catalogue>"
        exe = ["relive"]                 # its program, as file-name globs
        asset = "^Amnesia-linux"         # which Linux download, when several (a regex)
        layout = "overlay"               # optional: see below
        quit = "at_once"                 # optional: Quit ends it frozen, no grace
        [[games]]                        # each game it plays: a library entry
        id = "ao"
        title = "Oddworld: Abe's Oddysee"   # as the stores name it
        ids = ["steam:15700"]            # optional: only these store entries
        files = ["s1.lvl", "r1.lvl"]     # in the game's folder (files or folders)
        args = ["AO"]                    # "{data}": the game's folder

    It is started in the game's folder. With layout "overlay", a port meant
    to be copied into the game's install is started in a folder of its own
    instead, where the game's files are linked and the port's lie over
    them: the store's install is never changed.
    """
    adapters: dict[str, dict] = {}
    for base in recipe_dirs():
        for path in sorted((base / "ports").glob("*.toml")):
            try:
                data = tomllib.loads(path.read_text())
                games = [{"id": g["id"], "title": g["title"], "files": list(g.get("files", [])),
                          "args": list(g.get("args", [])), "ids": list(g.get("ids", []))} for g in data["games"]]
                adapter = {"slug": data["slug"], "exe": list(data.get("exe", [])), "games": games,
                           "asset": data.get("asset", ""), "layout": data.get("layout", ""),
                           "quit": data.get("quit", "")}
            except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as err:
                log.error("ignoring bad recipe %s: %s", path, err)
                continue
            adapters.setdefault(adapter["slug"], adapter)
    return adapters


def load_port_setups() -> dict[str, dict]:
    """How a port is set up and started, for ports whose own repository has
    no recomplauncher.json: the same format (1), with the port's catalogue
    slug beside it, in recipes/port-setup/*.json. Earlier dirs win."""
    setups: dict[str, dict] = {}
    for base in recipe_dirs():
        for path in sorted((base / "port-setup").glob("*.json")):
            try:
                data = json.loads(path.read_text())
                slug = data.pop("slug")
                if data.get("format") != 1 or not (data.get("start") or data.get("prepare")):
                    raise ValueError("not a format 1 setup with a start or prepare step")
            except (OSError, KeyError, ValueError, AttributeError) as err:
                log.error("ignoring bad port setup %s: %s", path, err)
                continue
            setups.setdefault(slug, data)
    return setups

