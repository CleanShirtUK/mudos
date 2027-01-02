"""PC ports and recompilations, from Quiver's catalogue.

The list is quiverlauncher.com's public catalogue (the one Quiver Launcher
uses): for every port, its GitHub releases with each file's SHA-256, which
copy of the original game it takes (the dumps it accepts, by hash) and where
that copy goes (a file next to the port, a command-line flag, an argument or
an environment variable). Three kinds are listed (see ``how``):

- "auto": every file it needs is delivered one of those ways.
- "pick": a cartridge console's port that asks for the game in its own
  window. The ROM is fetched all the same; while the port runs, its file
  dialogs (GTK's, zenity's, kdialog's) are answered with it, never shown
  (system/pick). Ports built on N64Recomp are given the ROM where they keep
  it, and started once off-screen at install to see that they keep it.
- "pc": built on a PC game's own files, which the player owns on Steam, GOG
  or Epic; recipes/ports says which game and how the port is started in
  its folder. The store installs the game, the port plays it.

The original game comes from the player's RomM server (matched by hash, or
by title and system and then checked) or from their phone: a one-time link
the console shows as a QR code (see Companion.request_file). Either way the
copy is checked against the dumps the port accepts before it is used.

Browsed in the Store; once installed a port is in the Library as "PC Ports".
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import logging
import os
import re
import shutil
import signal
import tarfile
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
from dataclasses import replace
from pathlib import Path
from typing import Any

from .. import ps4_pkg
from ..jobs import file_lock
from ..metadata import Http, best_match, norm
from ..recipes import load_port_adapters, load_port_setups
from .base import LaunchSpec, Provider, ProviderError, first_port_error, remove_partial, resumes

log = logging.getLogger("mudosd.ports")

API = "https://api.quiverlauncher.com/api/v1"
FALLBACK_API = "https://famous-wildebeest-660.convex.site/api/v1"
CATALOGUE_AGE = 12 * 3600
USER_AGENT = "mudos"
STATE = ".mudos-port.json"
# The game files Mudos puts in a port's folder: a plain name, so that a port's
# own file picker shows it (up to RC3 it was OLD_ROMS, which pickers hide).
ROMS = "mudos-roms"
OLD_ROMS = ".mudos-roms"
PREPARE_LIMIT = 300     # seconds a port's first-run setup may take, at most
PREPARE_IDLE = 30       # ...and to start writing its archive

# Quiver's console ids → RomM's platform slugs.
ROMM_PLATFORMS = {
    "n64": {"n64"}, "ps1": {"psx"}, "snes": {"snes"}, "gcn": {"ngc"}, "gen": {"genesis", "genesis-slash-megadrive", "megadrive"},
    "gba": {"gba"}, "gbc": {"gbc"}, "gb": {"gb"}, "nes": {"nes", "famicom"}, "nds": {"nds"}, "ps2": {"ps2"},
    "psp": {"psp"}, "wii": {"wii"}, "dreamcast": {"dc"}, "arcade": {"arcade", "mame", "neogeoaes", "neogeomvs"},
    "sms": {"sms"}, "segacd": {"segacd"}, "32x": {"sega32"}, "vb": {"virtualboy"}, "3ds": {"3ds"},
    "x360": {"xbox360"}, "og xbox": {"xbox"}, "ps3": {"ps3"}, "ps4": {"ps4"}, "ps5": {"ps5"},
    "switch": {"switch"}, "switch2": {"switch2", "switch-2", "nintendo-switch-2", "ns2"},
    "vita": {"psvita", "vita", "ps-vita", "playstation-vita"},
    "wiiu": {"wiiu"}, "saturn": {"saturn"},
}
CONSOLE_NAMES = {
    "n64": "Nintendo 64", "ps1": "PlayStation", "snes": "Super Nintendo", "gcn": "GameCube", "gen": "Mega Drive",
    "gba": "Game Boy Advance", "gbc": "Game Boy Color", "gb": "Game Boy", "nes": "NES", "nds": "Nintendo DS",
    "ps2": "PlayStation 2", "psp": "PSP", "wii": "Wii", "dreamcast": "Dreamcast", "arcade": "Arcade",
    "sms": "Master System", "segacd": "Mega-CD", "32x": "32X", "vb": "Virtual Boy", "3ds": "Nintendo 3DS",
    "x360": "Xbox 360", "og xbox": "Xbox", "ps3": "PlayStation 3", "ps4": "PlayStation 4", "switch": "Switch",
    "switch2": "Switch 2", "wiiu": "Wii U", "saturn": "Saturn", "pc": "PC",
}
# Not from a console: game data from PC releases, which the player has as folders.
NOT_CONSOLES = {"pc", "mobile", "ami", "dos"}
# Consoles whose games are one file, and its kinds: what a port that asks for
# the game in its own window is handed. (A disc is a folder or a set of
# files, which such a port may want in any of several forms.)
CARTRIDGES = {
    "n64": ["z64", "n64", "v64"], "snes": ["sfc", "smc"], "nes": ["nes"], "gb": ["gb"], "gbc": ["gbc", "gb"],
    "gba": ["gba"], "gen": ["md", "gen", "bin", "smd"], "sms": ["sms"], "nds": ["nds"], "32x": ["32x"], "vb": ["vb"],
}
# Disc systems, and the forms a port that asks for the game may take: a
# disc as its sheet (.cue/.gdi, tracks beside it) or one image.
DISCS = {
    "ps1": ["cue", "bin", "chd", "iso"], "ps2": ["iso", "chd"], "psp": ["iso", "cso"],
    "gcn": ["iso", "gcm", "rvz", "ciso"], "wii": ["iso", "wbfs", "rvz"], "dreamcast": ["gdi", "cdi", "chd"],
    "saturn": ["cue", "chd"], "segacd": ["cue", "chd"],
}
# Consoles whose games the player sends themselves (never RomM's): a dump is
# a folder or a large image, from a computer as often as a phone. The kinds
# of file that are the game, best first, for a port that asks for it.
SENT = {
    "x360": ["iso", "xex", "god"], "og xbox": ["iso", "xbe"], "switch": ["nsp", "xci", "nca"],
    "switch2": ["nsp", "xci", "nup"], "ps3": ["iso", "pkg", "bin"], "ps4": ["pkg", "bin"], "ps5": ["pkg", "bin"],
    "xone": ["xvc"], "xsx": ["xvc"], "wiiu": ["wux", "wud", "rpx"], "vita": ["vpk"], "3ds": ["3ds", "cci", "cia"],
}
# A dump's main file by name, when it has one (default.xex, EBOOT.BIN...).
_MAIN_NAMES = ("default.xex", "default.xbe", "eboot.bin", "main")
# Where the file-dialog stand-ins are installed (install.sh).
PICK_DIR = Path(os.environ.get("MUDOS_PICK_DIR") or "/usr/lib/mudos/pick")
# The id an N64Recomp game is registered under, e.g. "mm.n64.us.1.0": its
# ROM is kept as ~/.config/<program>/<id>.z64.
_RECOMP_ID = re.compile(rb"(?<![\w.])([a-z0-9_]{2,40}\.n64\.[a-z]{2}(?:\.[0-9]+)*)\x00")
_REGIONS = {"us": "the USA release", "jp": "the Japanese release", "eu": "the European release",
            "pal": "the European release"}
PC_STORES = ("steam", "gog", "epic")
# Quiver's console ids → this console's systems (recipes/systems): where a
# copy sent from the phone is filed, so it is a game in the library (on
# "This console") that the port plays.
SYSTEMS = {
    "n64": "n64", "snes": "snes", "nes": "nes", "gb": "gb", "gbc": "gbc", "gba": "gba", "nds": "nds",
    "gen": "genesis", "sms": "mastersystem", "ps1": "psx", "ps2": "ps2", "psp": "psp", "gcn": "gamecube",
    "wii": "wii", "dreamcast": "dreamcast", "arcade": "arcade", "segacd": "segacd", "saturn": "saturn",
    "switch": "switch", "switch2": "switch2", "ps3": "ps3", "ps4": "ps4", "ps5": "ps5",
    "wiiu": "wiiu", "3ds": "3ds", "og xbox": "xbox", "x360": "xbox360", "vita": "psvita",
}

_N64_MAGIC = {bytes.fromhex("37804012"): 2,   # .v64: 16-bit byte-swapped
              bytes.fromhex("40123780"): 4}   # .n64: 32-bit little-endian


class Within:
    """A job seen as one step of a bigger one (a port's job downloading the
    store game it plays): the step's stages are said as part of it."""

    def __init__(self, job, step: str) -> None:
        self._job = job
        self._step = step

    def update(self, *, force: bool = False, **fields) -> None:
        if fields.get("stage") and fields["stage"] != self._step:
            stage = str(fields["stage"])
            if stage.split()[0].endswith("ing"):   # "…, downloading"
                stage = stage[0].lower() + stage[1:]
            fields["stage"] = f"{self._step}, {stage}"
        self._job.update(force=force, **fields)

    def __getattr__(self, name: str):
        return getattr(self._job, name)


class PortsProvider(Provider):
    id = "ports"
    name = "PC Ports"
    kind = "store"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._http = Http(0.2)
        self._catalogue: list[dict] | None = None
        self._catalogue_error = ""
        self._fetched = 0.0
        self._loading: asyncio.Task | None = None
        self.adapters = load_port_adapters()
        self._builds: dict[tuple, str] = {}

    async def available(self) -> tuple[bool, str]:
        return True, ""

    # ---- where things live -----------------------------------------------------------
    @property
    def root(self) -> Path:
        return self.ctx.paths.install_root(self.id)

    @property
    def _held(self) -> Path:
        """ROMs the player sent for ports, kept for installs and reinstalls."""
        return self.root / ".roms"

    @property
    def _chosen_file(self) -> Path:
        return self.ctx.paths.data / "ports.json"

    @property
    def _catalogue_file(self) -> Path:
        return self.ctx.paths.data / "ports-catalogue.json"

    def _chosen(self) -> dict[str, dict]:
        """Ports the player installed (or is installing): {slug: entry}."""
        try:
            return json.loads(self._chosen_file.read_text())
        except (OSError, ValueError):
            return {}

    def _save_chosen(self, chosen: dict) -> None:
        tmp = self._chosen_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(chosen))
        tmp.replace(self._chosen_file)

    def _roots(self) -> list[Path]:
        storage = getattr(self.ctx, "storage", None)
        return storage.provider_roots(self.id) if storage else [self.root]

    @staticmethod
    def folder_name(entry: dict) -> str:
        return re.sub(r"[^A-Za-z0-9._-]+", "", (entry.get("launcher") or {}).get("folderName") or "") or entry["slug"]

    def _folder(self, entry: dict, install_root: Path | None = None) -> Path:
        name = self.folder_name(entry)
        if install_root is not None:
            return Path(install_root) / name
        roots = self._roots()
        for r in roots:
            cand = r / name
            if _read_state(cand) is not None:
                return cand
        for r in roots:
            cand = r / name
            if cand.is_dir():
                return cand
        return self.root / name

    # ---- Quiver's catalogue ------------------------------------------------------------
    def _get(self, path: str) -> Any:
        for base in (API, FALLBACK_API):
            try:
                return self._http.call(base + path, headers={})
            except (OSError, ValueError) as err:
                last = err
        raise ProviderError(f"Could not reach the ports catalogue ({last}).")

    def _fetch_catalogue(self) -> list[dict]:
        items, cursor = [], ""
        for _ in range(50):
            page = self._get("/apps?limit=100&os=linux" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else ""))
            if not isinstance(page, dict):
                break
            items += page.get("items") or []
            cursor = page.get("nextCursor") or ""
            if page.get("isDone") or not cursor or not page.get("items"):
                break
        adapters = load_port_adapters()
        return [e for e in items if how(e, adapters)]

    async def catalogue_entries(self, fresh: bool = False) -> list[dict]:
        """Every port the console can set up (see ``how``)."""
        if self._catalogue is None:
            try:
                saved = json.loads(self._catalogue_file.read_text())
                self._catalogue, self._fetched = saved["items"], saved["fetched"]
            except (OSError, ValueError, KeyError):
                self._catalogue = []
        stale = fresh or time.time() - self._fetched > CATALOGUE_AGE or not self._catalogue
        if stale:
            if not self._loading or self._loading.done():
                self._loading = asyncio.create_task(self._reload())
            if not self._catalogue:          # nothing to show yet: wait for it
                await asyncio.shield(self._loading)
        return self._catalogue

    async def _reload(self) -> None:
        try:
            items = await asyncio.to_thread(self._fetch_catalogue)
        except ProviderError as err:
            log.warning("ports catalogue: %s", err)
            self._catalogue_error = str(err)
            return
        self._catalogue_error = ""
        self._catalogue, self._fetched = items, time.time()
        tmp = self._catalogue_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": items, "fetched": self._fetched}))
        tmp.replace(self._catalogue_file)
        log.info("ports catalogue: %d ports", len(items))

    async def entry(self, slug: str) -> dict:
        for e in await self.catalogue_entries():
            if e["slug"] == slug:
                return e
        if slug in (chosen := self._chosen()):
            return chosen[slug]
        raise ProviderError("That port is no longer in the catalogue.")

    # ---- where each port's game comes from ----------------------------------------------
    def _romm(self):
        romm = self.ctx.library.providers.get("romm")
        return romm if romm is not None and romm._auth() else None

    def supplied(self, entry: dict, setup: dict) -> Path | None:
        """The console's own copy of what the port asks for, when it is one
        the emulators use (Switch keys and firmware, PS3 firmware): from the
        BIOS folder, never asked for again."""
        for console in entry.get("consoles") or []:
            if kind := supply_kind(console, setup):
                path = self.ctx.paths.bios / SUPPLIES[kind]
                if path.is_file() or (path.is_dir() and any(path.iterdir())):
                    return path
        return None

    def _supply_env(self, entry: dict) -> dict[str, str]:
        """The console's keys and firmware for the file-dialog stand-ins: a
        dialog asking for keys (or firmware) is answered with them."""
        out = {}
        for console in entry.get("consoles") or []:
            for word, kind in (("keys", "switch-keys"), ("firmware", "switch-firmware")) if console in ("switch", "switch2") \
                    else (("firmware", "ps3-firmware"), ("pup", "ps3-firmware")) if console == "ps3" else ():
                path = self.ctx.paths.bios / SUPPLIES[kind]
                if path.exists():
                    out[word] = str(path)
        return out

    def held_for(self, entry: dict, setup: dict) -> Path | None:
        """The copy the player sent for this file, if any: its main file (a
        disc's .cue, whose tracks sit beside it)."""
        where = self._held / entry["slug"] / setup["id"]
        if setup.get("kind") in ("folder", "any") and where.is_dir() and (where / ".folder").exists():
            return where / "folder"                  # a folder that was sent
        files = sorted(p for p in where.glob("*") if p.is_file() and not p.name.startswith("."))
        return next((p for p in files if p.suffix.lower() in DISC_SHEETS), files[0] if files else None)

    def _waiting(self, entry: dict) -> list[dict]:
        """The files a port asks for that are neither kept for it nor the
        console's own."""
        return [s for s in wants(entry) if not self.held_for(entry, s) and not self.supplied(entry, s)]

    def romm_match(self, entry: dict, setup: dict, index: list[dict], *, allow_send: bool = False) -> dict | None:
        """The RomM ROM that is this port's game: one of the accepted dumps by
        sha1 or CRC32; only when the port publishes neither (sha256 only, or
        any copy), the game by title on the same system, checked once it is
        downloaded."""
        if setup.get("kind") in ("folder", "any") and not allow_send:
            return None                              # the player sends these
        # Remembered for as long as RomM's index is the same (it is replaced
        # whole on a refresh): matching by title against every ROM is the
        # Store's slowest work, and its answer only changes with the index.
        if len(index) <= 1:                          # one ROM checked on its own (a download)
            return self._romm_match(entry, setup, index, allow_send=allow_send)
        if index is not getattr(self, "_matches_for", None):
            self._matches_for, self._matches = index, {}
        key = (entry.get("slug"), setup.get("id"), tuple(g.get("title", "") for g in entry.get("games") or []),
               tuple(entry.get("consoles") or []), allow_send)
        if key not in self._matches:
            self._matches[key] = self._romm_match(entry, setup, index, allow_send=allow_send)
        return self._matches[key]

    def _romm_match(self, entry: dict, setup: dict, index: list[dict], *, allow_send: bool = False) -> dict | None:
        sha1s = {d["value"].lower() for d in setup.get("accepted") or [] if d.get("algo") == "sha1"}
        crcs = {c["value"].lower().zfill(8) for c in setup.get("crc32") or []}
        for rom in index:
            if rom["sha1"] in sha1s or (rom["crc"] and rom["crc"].zfill(8) in crcs):
                return rom
        if sha1s or crcs:
            return None          # the server has no copy it takes (perhaps another revision)
        # A folder on the server (a disc's tracks, a Switch game with its
        # updates) may hold the kind of file asked for: looked into before it
        # is downloaded (_check_folder). Not for a port that takes the zip
        # itself (an arcade set): a folder comes as a zip of its own.
        # The copies that are one file first, of two that match alike.
        # Nor for the console's keys or firmware, which are no part of a game.
        folders = allow_send or not (_takes_zip(setup) or any(supply_kind(c, setup) for c in entry.get("consoles") or []))
        candidates = sorted((r for r in self._on_console(entry, index)
                             if (_right_kind(setup, r["file"]) or (folders and r.get("folder")))
                             and not self._rejected(entry, setup, r)),
                            key=lambda r: bool(r.get("folder")))
        return self._by_title(entry, candidates, named=allow_send)

    @staticmethod
    def _on_console(entry: dict, index: list[dict]) -> list[dict]:
        slugs = set().union(*(ROMM_PLATFORMS.get(c, set()) for c in entry.get("consoles") or []))
        return [r for r in index if r["platform"] in slugs]

    @staticmethod
    def _by_title(entry: dict, candidates: list[dict], *, named: bool = False) -> dict | None:
        if not candidates:
            return None
        titles = [game["title"] for game in entry.get("games") or [] if game.get("title")]
        if not titles and named and entry.get("name"):
            titles = [entry["name"]]
        for title in titles:
            if hit := best_match(title, candidates):
                return hit
        return None

    def _rejected(self, entry: dict, setup: dict, rom: dict) -> str:
        """Why this ROM was found not to do for the port, if it was. Only for
        as long as RomM's list is the same: its rows are new on a refresh."""
        why, seen = getattr(self, "_no_good", {}).get((entry.get("slug"), setup.get("id"), str(rom.get("id"))), ("", None))
        return why if seen is rom else ""

    async def _check_folder(self, entry: dict, setup: dict, rom: dict, romm) -> None:
        """Before a folder of many gigabytes is downloaded: does it hold the
        kind of file the port takes? If not it is not offered again (the
        player can send a copy instead), and ProviderError says why."""
        if not rom.get("folder") or not hasattr(romm, "rom_files"):
            return
        files = await asyncio.to_thread(romm.rom_files, rom)
        if files is None or any(_right_kind(setup, f["name"], loose=True) for f in files):
            return                      # (RomM does not say: seen once it is here)
        kinds = sorted({Path(f["name"]).suffix.lower() for f in files} - {""})
        why = (f"RomM has {rom['name'] or rom['file']} as a folder"
               + (f" with {', '.join(kinds[:4])} files" if kinds else "")
               + f", but nothing in it is {_kinds(setup)}.")
        if not hasattr(self, "_no_good"):
            self._no_good = {}
        self._no_good[(entry.get("slug"), setup.get("id"), str(rom.get("id")))] = (why, rom)
        self._matches_for = None        # match again without it
        raise ProviderError(self._needs(setup, why))

    def romm_why_not(self, entry: dict, setup: dict, romm) -> str:
        """Why RomM gives no copy for this file, in a sentence."""
        if romm is None:
            return "RomM is not connected."
        index = romm.rom_index()
        if not index:
            return "RomM's list of games is empty or has not been read yet."
        label = next((g["title"] for g in entry.get("games") or [] if g.get("title")), "") or setup.get("label") or "the game"
        here = self._on_console(entry, index)
        rom = self._by_title(entry, here, named=True)
        if rom is None:
            console = next((CONSOLE_NAMES[c] for c in entry.get("consoles") or [] if c in CONSOLE_NAMES), "")
            return f"RomM has no {label}" + (f" for {console}." if console else ".")
        if why := self._rejected(entry, setup, rom):
            return why
        name = rom["name"] or rom["file"]
        if any(d.get("algo") == "sha1" for d in setup.get("accepted") or []) or setup.get("crc32"):
            versions = [d["label"] for d in setup.get("accepted") or [] if d.get("label")]
            takes = f" It takes: {', '.join(versions)}." if versions else ""
            if rom.get("folder"):
                return (f"RomM has {name} as a folder of files, which can't be checked against the version "
                        f"this port takes.{takes}")
            if not rom.get("sha1") and not rom.get("crc"):
                return f"RomM has {name}, but no checksum for it, so its version is not known.{takes}"
            return f"RomM has {name}, but another version than this port takes (its checksum differs).{takes}"
        if rom.get("folder"):
            return f"RomM has {name} as a folder of files, and this port takes one {_kinds(setup)} file."
        return f"RomM has {name} as {Path(rom['file']).suffix.lower() or 'a file of no known kind'}, not {_kinds(setup)}."

    @staticmethod
    def _needs(setup: dict, why: str) -> str:
        return (f"Needs {setup.get('label') or 'the game'}. {why} Send it from your phone (the Store shows a link), "
                "or add a copy it takes to RomM.")

    def _how(self, entry: dict) -> str | None:
        return how(entry, self.adapters)

    def _owned(self, spec: dict) -> dict | None:
        """The player's copy of a PC game on a PC store, installed first."""
        rows = [g for p in PC_STORES for g in self.ctx.db.games(p)]
        if spec.get("ids"):
            rows = [g for g in rows if g["id"] in spec["ids"]]
            return min(rows, key=lambda g: (not g["installed"], PC_STORES.index(g["provider"])), default=None)
        want = norm(spec["title"])
        hits = [g for g in rows if norm(g["title"]) == want]
        if not hits and (close := best_match(spec["title"], rows, key="title")):
            hits = [close]
        return min(hits, key=lambda g: (not g["installed"], PC_STORES.index(g["provider"])), default=None)

    def _store_name(self, provider: str) -> str:
        p = self.ctx.library.providers.get(provider)
        return p.name if p else provider

    def rom_state(self, entry: dict, index: list[dict] | None = None) -> list[dict]:
        """Each file the port needs and where it would come from:
        [{id, label, state: console | romm | missing, versions}]; for a port
        on a PC game, each game it plays: state owned (on the store named
        by "source"; "ready" when installed) or unowned."""
        if adapter := self.adapters.get(entry["slug"]):
            out = []
            for spec in adapter["games"]:
                store = self._owned(spec)
                out.append({"id": spec["id"], "label": spec["title"], "state": "owned" if store else "unowned",
                            "source": self._store_name(store["provider"]) if store else "",
                            "ready": bool(store and store["installed"]),
                            "prompt": "", "versions": [], "extensions": []})
            return out
        index = self._romm().rom_index() if index is None and self._romm() else (index or [])
        out = []
        for setup in wants(entry):
            if self.supplied(entry, setup):
                out.append({"id": setup["id"], "label": setup.get("label") or "Keys", "state": "supplied",
                            "prompt": "", "versions": [], "extensions": []})
                continue
            state = ("console" if self.held_for(entry, setup)
                     else "romm" if self.romm_match(entry, setup, index) else "missing")
            out.append({"id": setup["id"], "label": setup.get("label") or "The game", "state": state,
                        "prompt": setup.get("prompt") or "",
                        "versions": [d.get("label") for d in setup.get("accepted") or [] if d.get("label")],
                        "extensions": setup.get("extensions") or []})
        return out

    # ---- the Store's view ---------------------------------------------------------------
    @staticmethod
    def _clean_meta(entry: dict, how: str) -> tuple[str, str, str]:
        """Return (clean_title, snappy_designation, subheading) for a Quiver port/recomp."""
        raw_name = str(entry.get("name") or "").strip()
        project = str(entry.get("projectName") or "").strip()
        consoles = [CONSOLE_NAMES.get(c, c) for c in entry.get("consoles") or []]
        console_str = ", ".join(consoles)
        games_list = entry.get("games") or []

        # Clean title: prefer the underlying game title when single-game, or strip ugly
        # inline context like "(PC Port)", "(Recompilation)", " - Recomp", or ": ProjectName".
        title = raw_name
        if len(games_list) == 1 and isinstance(games_list[0], dict) and games_list[0].get("title"):
            title = str(games_list[0]["title"]).strip()
        else:
            title = re.sub(
                r"\s*[\(\[]\s*(?:pc\s*port|native\s*port|port|recomp(?:ilation)?|static\s*recomp(?:ilation)?|engine|decompilation|decompiled)\s*[\)\]]\s*$",
                "", title, flags=re.IGNORECASE
            ).strip()
            title = re.sub(
                r"\s*[-–—:]\s*(?:pc\s*port|native\s*port|static\s*recomp(?:ilation)?|recomp(?:ilation)?)\s*$",
                "", title, flags=re.IGNORECASE
            ).strip()
            if project and title.lower().endswith(f" ({project.lower()})"):
                title = title[:-(len(project) + 3)].strip()
            title = title or raw_name

        hay = f"{entry.get('slug', '')} {project} {raw_name} {entry.get('description', '')}".lower()
        if how == "pc":
            designation = "PC port"
            kind_desc = "Native PC Engine Port"
        elif how == "send" or "recomp" in hay:
            designation = "Recompiled"
            kind_desc = f"{console_str} Static Recompilation" if console_str else "Static Recompilation"
        else:
            designation = "PC port"
            kind_desc = f"{console_str} Native PC Port" if console_str else "Native PC Port"

        subheading = f"{project}, {kind_desc}" if project and project.lower() != title.lower() else kind_desc
        return title, designation, subheading

    def _card(self, entry: dict, needs: list[dict], installed: set[str]) -> dict:
        art = entry.get("libraryArt") or {}
        states = {n["state"] for n in needs}
        rom = next((s for s in ("missing", "owned", "unowned", "romm") if s in states), "console")
        how = self._how(entry) or ""
        title, designation, subheading = self._clean_meta(entry, how)
        return {
            "id": "port:" + entry["slug"], "title": title, "subheading": subheading, "offers": [],
            "art": {"cover": art.get("capsule") or entry.get("artwork") or "", "wide": art.get("header") or "",
                    "hero": art.get("hero") or "", "logo": art.get("logo") or ""},
            "port": {"slug": entry["slug"], "project": entry.get("projectName") or "",
                     "consoles": [CONSOLE_NAMES.get(c, c) for c in entry.get("consoles") or []],
                     "designation": designation, "subheading": subheading,
                     "rom": rom, "how": how,
                     "installed": entry["slug"] in installed},
        }

    def _installed(self) -> set[str]:
        """Slugs of installed ports (a port on PC games: any of its games)."""
        return {g["key"].partition("~")[0] for g in self.ctx.db.games(self.id) if g["installed"]}

    async def sections(self) -> list[dict]:
        """The Store's shelves: ports whose game is at hand (RomM, sent
        before, or a PC game the player owns), then ports still waiting for
        it. Most liked first. Ports on a PC game nobody here owns are left
        to search."""
        entries = sorted(await self.catalogue_entries(), key=_liked)
        if not entries and getattr(self, "_catalogue_error", ""):
            raise ProviderError(self._catalogue_error)
        romm = self._romm()
        index = romm.rom_index() if romm else []
        installed = self._installed()
        # The title matching (the slow part: every port's game against the
        # whole RomM index) is pure, so it runs in a worker thread and the
        # loop keeps answering; the loop below then finds every answer
        # remembered (romm_match). The database stays on the loop's thread.
        if len(index) > 1:
            todo = [(e, s) for e in entries if not self.adapters.get(e["slug"]) for s in wants(e)]
            await asyncio.to_thread(lambda: [self.romm_match(e, s, index) for e, s in todo])
        ready, waiting, sent = [], [], []
        for entry in entries:
            needs = self.rom_state(entry, index)
            card = self._card(entry, needs, installed)
            rom = card["port"]["rom"]
            if rom == "unowned":
                continue
            if rom != "missing":
                ready.append(card)
            else:
                (sent if self._how(entry) == "send" else waiting).append(card)
        sections = []
        if ready:
            # Available's shelf (one press installs them), not the Store's.
            sections.append({"id": "ports-ready", "title": "Native versions of games you own",
                             "subtitle": "One press installs the native version, and the game too if it is not installed yet",
                             "items": ready})
        if waiting:
            sections.append({"id": "ports-needed", "title": "Native versions: bring your game",
                             "subtitle": "They need your copy of the game first: send it from your phone, or add it to RomM",
                             "items": waiting})
        if sent:
            sections.append({"id": "ports-sent", "title": "Console classics, rebuilt",
                             "subtitle": "Rebuilt to run natively: send your game's files from your phone or a computer first",
                             "items": sent})
        return sections

    async def rpc_ready(self) -> list[dict]:
        """Available's shelf: native versions the player can install with one
        press (the game they play is owned and at hand), not installed yet,
        and not known to fail on this processor."""
        entries = {e["slug"]: e for e in await self.catalogue_entries()}
        ready = next((s for s in await self.sections() if s["id"] == "ports-ready"), None)
        return [c for c in (ready or {}).get("items", [])
                if not c["port"]["installed"] and not self.cannot_run(entries.get(c["port"]["slug"]) or {"slug": ""})]

    async def search(self, query: str) -> list[dict]:
        words = query.casefold().split()
        hits = [e for e in await self.catalogue_entries()
                if all(w in " ".join([e["name"], e.get("projectName") or ""] +
                                     [g["title"] for g in e.get("games") or []]).casefold() for w in words)]
        installed = self._installed()
        return [self._card(e, self.rom_state(e), installed) for e in sorted(hits, key=_liked)]

    async def _linux_build(self, entry: dict) -> str:
        """"" when the port has a Linux build this console can run, else why
        not (checked once per release)."""
        if why := self.cannot_run(entry):
            return why
        key = (entry["slug"], (entry.get("verified") or {}).get("version"))
        if key not in self._builds:
            try:
                release = await asyncio.to_thread(self._release, entry)
                settings = release.get("installationOverride") or entry["launcher"]
                ok = pick_asset(release.get("assets") or [], settings.get("releaseAssetFilter") or "")
                self._builds[key] = "" if ok else "Its release has no build for Linux on this kind of processor yet."
            except ProviderError:
                return ""                    # unknown: Install says, if so
        return self._builds[key]

    async def detail(self, slug: str) -> dict:
        entry = await self.entry(slug)
        needs = self.rom_state(entry)
        card = self._card(entry, needs, self._installed())
        verified = entry.get("verified") or {}
        return {**card, "description": entry.get("description") or "", "needs": needs,
                "gameId": self._game_ids(entry)[0], "gameIds": self._game_ids(entry),
                "how": self._how(entry) or "", "baseGameId": self._base(entry),
                "noBuild": await self._linux_build(entry), "version": verified.get("version") or entry.get("lastReleaseVersion") or "",
                "developer": (entry.get("developer") or {}).get("name") or "",
                "liked": entry.get("recommended") or 0,
                "reports": (entry.get("recommended") or 0) + (entry.get("reportIssues") or 0) + (entry.get("reportBroken") or 0),
                "rommSignedIn": self._romm() is not None}

    def _base(self, entry: dict) -> str:
        """The library game this port is shown under, if it is there."""
        base = self._plays(entry)
        return base if base and self.ctx.db.game(base) else ""

    def _game_ids(self, entry: dict) -> list[str]:
        """Its library entries: one, or one per PC game it plays that the
        player owns."""
        if adapter := self.adapters.get(entry["slug"]):
            ids = [f"{self.id}:{entry['slug']}~{g['id']}" for g in adapter["games"] if self._owned(g)]
            return ids or [f"{self.id}:{entry['slug']}~{adapter['games'][0]['id']}"]
        return [f"{self.id}:{entry['slug']}"]

    async def choose(self, slug: str, plays: str = "") -> str:
        """Put a port in the library (not yet installed); returns its game id.
        ``plays``: the library game it is installed for (else, found)."""
        entry = await self.entry(slug)
        needs = self.rom_state(entry)
        missing = [n["label"] for n in needs if n["state"] == "missing"]
        if missing and not plays:              # (a game in the library brings its own copy)
            raise ProviderError("Needs " + " and ".join(missing) + " first.")
        if needs and all(n["state"] == "unowned" for n in needs):
            raise ProviderError("Needs " + " or ".join(n["label"] for n in needs) + " from Steam, GOG or Epic.")
        chosen = self._chosen()
        chosen[slug] = {**entry, "_plays": plays or (self._plays(entry) if slug not in self.adapters else "")}
        self._save_chosen(chosen)
        await self.ctx.library.refresh_now(self.id)
        return f"{self.id}:{slug}"

    # ---- the ROM the player sends --------------------------------------------------------
    def accept_sent(self, slug: str, path: Path) -> str:
        """A file the player sent for a port: kept if it is one of the dumps
        a file the port still needs accepts (a zip is looked inside, unless
        the port takes zips; a disc's .cue comes with its tracks). Returns
        what it was taken as; raises ValueError saying why not."""
        entry = next((e for e in (self._catalogue or []) if e["slug"] == slug), None) or self._chosen().get(slug)
        if not entry:
            raise ValueError("That port is no longer listed.")
        waiting = self._waiting(entry)
        if not waiting:
            raise ValueError("This port has everything it needs.")
        if any(s.get("kind") in ("folder", "any") for s in waiting):
            if taken := self._accept_folder(entry, waiting, path):
                return taken
            waiting = [s for s in waiting if s.get("kind") not in ("folder", "any")]
            if not waiting:
                raise ValueError(_folder_why(entry, path))
        if path.is_dir():
            raise ValueError("Send a file for this one, not a folder.")
        files = [path]
        if path.suffix.lower() == ".zip" and not all(_takes_zip(s) for s in waiting):
            folder = path.with_name(path.name + ".d")
            try:
                with zipfile.ZipFile(path) as zf:
                    for member in zf.infolist():
                        _inside(folder, member.filename)
                    zf.extractall(folder)
            except zipfile.BadZipFile:
                raise ValueError("That zip could not be opened.") from None
            files = sorted(p for p in folder.rglob("*") if p.is_file()) + [path]
        reasons = []
        for setup in waiting:
            main, extras, why = pick_dump(files, setup)
            if main is None:
                reasons.append(why)
                continue
            dest = self._held / slug / setup["id"]
            shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True)
            for f in [main, *extras]:
                shutil.copyfile(f, dest / (f.name if f is not main or main.suffix.lower() in DISC_SHEETS
                                           else setup["id"] + _suffix(main, setup)))
            self._file_as_game(entry, dest, main.name if main.suffix.lower() in DISC_SHEETS
                               else setup["id"] + _suffix(main, setup))
            self.ctx.rpc.notify("ports.changed", {"slug": slug})
            return setup.get("label") or "the game"
        raise ValueError(reasons[0] if reasons else "That is not a file this port takes.")

    def _console_copy(self, entry: dict, held: Path) -> tuple[str, Path]:
        """Where the copy sent for a port is filed among the console's ROMs:
        (its system, the main file's path there)."""
        system = SYSTEMS.get((entry.get("consoles") or [""])[0], "")
        games = entry.get("games") or []
        stem = re.sub(r'[\\/:*?"<>|]+', "", games[0]["title"] if games else entry["name"]).strip() or entry["slug"]
        return system, self.ctx.paths.roms / system / (stem + held.suffix.lower())

    def _file_as_game(self, entry: dict, held_dir: Path, main_name: str) -> None:
        """A copy sent from the phone is a game in the library: linked (or
        copied) into ~/Games/roms/<system>/ under the game's name, with a
        disc's tracks beside it, for "This console" to list. The port is
        one way to play it, the system's emulator the other."""
        main = held_dir / main_name
        system, target = self._console_copy(entry, main)
        if not system:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        for f in sorted(held_dir.iterdir()):
            to = target if f == main else target.parent / f.name
            if to.exists():
                continue
            try:
                os.link(f, to)
            except OSError:
                shutil.copyfile(f, to)
        self.ctx.library.refresh("emulation")

    def _emulation_id(self, entry: dict, setup: dict) -> str:
        held = self.held_for(entry, setup)
        if not held:
            return ""
        with contextlib.suppress(OSError):           # found among the console's own ROMs
            found = (held.parent / FOUND).read_text().strip()
            return found if self.ctx.db.game(found) else ""
        system, target = self._console_copy(entry, held)
        if not system or not target.is_file():
            return ""
        from .emulation import _short_hash
        return f"emulation:{system}/{_short_hash(target.name)}"

    def _plays(self, entry: dict) -> str:
        """The library game a port plays: for a port on PC games, the first
        one the player owns; else the copy sent for it (filed on "This
        console") or the RomM ROM it is built on."""
        if adapter := self.adapters.get(entry["slug"]):
            return next((s["id"] for g in adapter["games"] if (s := self._owned(g))), "")
        setups = wants(entry)
        if not setups:
            return ""
        if sent := self._emulation_id(entry, setups[0]):
            return sent
        romm = self._romm()
        rom = self.romm_match(entry, setups[0], romm.rom_index()) if romm else None
        return f"romm:{rom['id']}" if rom else ""

    def _accept_folder(self, entry: dict, waiting: list[dict], path: Path) -> str:
        """A game folder (sent whole, or zipped) or, for a port that asks for
        the game itself, an image: kept for the setup it is, moved (dumps
        are large). "" when it is none of them."""
        sent = path
        if path.is_file() and path.suffix.lower() == ".zip":
            sent = path.with_name(path.name + ".d")
            try:
                with zipfile.ZipFile(path) as zf:
                    for member in zf.infolist():
                        _inside(sent, member.filename)
                    zf.extractall(sent)
            except zipfile.BadZipFile:
                raise ValueError("That zip could not be opened.") from None
        for setup in waiting:
            kind = setup.get("kind")
            if kind == "folder":
                if not sent.is_dir() or not (found := _holding(sent, setup.get("contains") or [])):
                    continue
            elif kind == "any":
                found = sent
                if sent.is_file() and not _right_kind(setup, sent.name, loose=True):
                    continue
            else:
                continue
            dest = self._held / entry["slug"] / setup["id"]
            shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True)
            if found.is_dir():
                shutil.move(str(found), dest / "folder")
                (dest / ".folder").touch()
            else:
                shutil.move(str(found), dest / found.name)
                self._file_as_game(entry, dest, found.name)
            self.ctx.rpc.notify("ports.changed", {"slug": entry["slug"]})
            return setup.get("label") or "the game"
        return ""

    # ---- for the shell ------------------------------------------------------------------
    async def rpc_detail(self, slug: str) -> dict:
        return await self.detail(slug)

    async def rpc_install(self, slug: str) -> dict:
        """Add the port to the library and install it: the download's job.
        A port on PC games: each game the player owns, the store's install
        first when it is not installed (the queue runs them in order)."""
        game_id = await self.choose(slug)
        adapter = self.adapters.get(slug)
        if not adapter:
            if plays := self._chosen()[slug].get("_plays"):
                self.ctx.library.set_play_with(plays, game_id)
            return self.ctx.library.rpc_install(game_id)
        job = None
        for spec in adapter["games"]:
            if (store := self._owned(spec)):
                job = self._install_pc_game(slug, spec, store)
        return job

    def _install_pc_game(self, slug: str, spec: dict, store: dict) -> dict:
        """One download: the port's job fetches the store's game first when
        it is not installed (see _install_pc), then sets the port up for it;
        Play on the game goes through the port."""
        port_id = f"{self.id}:{slug}~{spec['id']}"
        self.ctx.library.set_play_with(store["id"], port_id)
        return self.ctx.library.rpc_install(port_id)

    async def rpc_for_game(self, game_id: str) -> list[dict]:
        """The ports that play a library game, best liked first:
        [{slug, project, how, gameId (the port's), installed, version}].
        A PC game: the ports a recipe says play it. A RomM ROM: the ports
        built on it (one of the dumps they accept, or by title and system
        when they name none)."""
        game = self.ctx.db.game(game_id)
        if not game:
            return []
        found: list[tuple[dict, str]] = []
        if game["provider"] in PC_STORES:
            for slug, adapter in self.adapters.items():
                for spec in adapter["games"]:
                    if (store := self._owned(spec)) and store["id"] == game_id:
                        try:
                            found.append((await self.entry(slug), f"{self.id}:{slug}~{spec['id']}"))
                        except ProviderError:
                            pass
        elif game["provider"] in ("romm", "emulation"):
            rom = await asyncio.to_thread(self._as_rom, game)
            consoles = {c for c, slugs in ROMM_PLATFORMS.items() if rom and rom["platform"] in slugs}
            for entry in await self.catalogue_entries():
                entry_consoles = entry.get("consoles") or []
                if not consoles & set(entry_consoles) or self._how(entry) not in ("auto", "pick", "send"):
                    continue
                setups = [s for s in wants(entry)
                          if not any(supply_kind(c, s) for c in entry_consoles)]
                if setups and all(self.romm_match(entry, s, [rom], allow_send=True) for s in setups):
                    found.append((entry, f"{self.id}:{entry['slug']}"))
        out = []
        for entry, port_id in sorted(found, key=lambda f: _liked(f[0])):
            row = self.ctx.db.game(port_id)
            out.append({"slug": entry["slug"], "project": entry.get("projectName") or entry["name"],
                        "how": self._how(entry), "gameId": port_id, "installed": bool(row and row["installed"]),
                        # Known not to run here (found on an install): why.
                        "noBuild": self.cannot_run(entry),
                        "version": (entry.get("verified") or {}).get("version") or ""})
        return out

    def _as_rom(self, game: dict) -> dict | None:
        """A RomM ROM's index entry; a ROM on the console, as one (hashed)."""
        if game["provider"] == "romm":
            romm = self._romm()
            return next((r for r in romm.rom_index() if str(r["id"]) == game["key"]), None) if romm else None
        system = game["extra"].get("system", "")
        path = Path(game.get("install_path") or "")
        console = next((c for c, sysid in SYSTEMS.items() if sysid == system), "")
        if not console or not path.exists():
            return None
        is_dir = path.is_dir()
        sha1_hex, crc_hex = "", ""
        if not is_dir and path.is_file() and path.stat().st_size <= (512 << 20):
            sha1, crc = hashlib.sha1(), 0
            with open(path, "rb") as fh:
                while chunk := fh.read(1 << 20):
                    sha1.update(chunk)
                    crc = zlib.crc32(chunk, crc)
            sha1_hex, crc_hex = sha1.hexdigest(), f"{crc:08x}"
        return {"id": game["key"], "name": game["title"], "file": path.name, "folder": is_dir,
                "sha1": sha1_hex, "crc": crc_hex, "platform": next(iter(ROMM_PLATFORMS[console]))}

    async def rpc_install_for(self, game_id: str, slug: str) -> dict:
        """Install a port to play a library game (from its own files: RomM's
        ROM, or the PC game, installed from its store first if need be).
        Play on the game goes through the port from then on."""
        choice = next((c for c in await self.rpc_for_game(game_id) if c["slug"] == slug), None)
        if choice is None:
            raise ProviderError("That port does not play this game.")
        if adapter := self.adapters.get(slug):
            await self.choose(slug)
            part = choice["gameId"].partition("~")[2]
            spec = next(g for g in adapter["games"] if g["id"] == part)
            return self._install_pc_game(slug, spec, self.ctx.db.game(game_id))
        port_id = await self.choose(slug, plays=game_id)
        self.ctx.library.set_play_with(game_id, port_id)
        return self.ctx.library.rpc_install(port_id)

    async def rpc_check_files(self, slug: str) -> dict:
        """Look for the files a port still needs: in the inbox and the
        console's ROM folders, then on RomM when signed in. {found: [{label,
        where: console | romm}], missing: [label], why: what came close}."""
        entry = await self.entry(slug)
        before = {n["id"] for n in self.rom_state(entry) if n["state"] == "missing"}
        library, why = self.ctx.library, ""
        if before:
            # Sorts the inbox into the ROM folders, and lists those anew.
            await library.refresh_now("emulation")
            why = await asyncio.to_thread(self._look_here, entry)
        if self._romm() and any(n["state"] == "missing" for n in self.rom_state(entry)):
            await library.refresh_now("romm")
        needs = self.rom_state(entry)
        found = [{"label": n["label"], "where": "romm" if n["state"] == "romm" else "console"}
                 for n in needs if n["id"] in before and n["state"] != "missing"]
        missing = [n["label"] for n in needs if n["state"] == "missing"]
        if before and not missing:
            self.ctx.companion.end_request("port:" + slug)
        if found:
            self.ctx.rpc.notify("ports.changed", {"slug": slug})
        return {"found": found, "missing": missing, "why": why if missing else ""}

    def _look_here(self, entry: dict) -> str:
        """Blocking: each file the port waits for, looked for on the console
        and checked as one that is sent is. The player's own ROMs stay where
        they are (linked to); one from the inbox is taken. Returns why the
        nearest was not it, if one came near."""
        storage = getattr(self.ctx, "storage", None)
        roots = storage.roms_roots() if storage else [self.ctx.paths.roms]
        systems = [SYSTEMS[c] for c in entry.get("consoles") or [] if c in SYSTEMS]
        bios, inbox = self.ctx.paths.bios, self.ctx.paths.inbox
        places = [(root / s, False) for root in roots for s in systems] + [(bios, False), (inbox, True)]
        scratch = self.ctx.paths.games / ".incoming" / f"check-{entry['slug']}"
        titles = [g["title"] for g in entry.get("games") or [] if g.get("title")] or [entry["name"]]
        why = ""
        try:
            for setup in self._waiting(entry):
                for place, theirs in places:
                    if setup.get("kind") in ("folder", "any"):
                        hit = self._find_folder(place, setup, titles)
                        files = [hit] if hit else []
                        if not hit and theirs and self._take_zipped(entry, setup, place, titles):
                            break
                    else:
                        files, near = self._find_file(place, setup, titles, scratch)
                        why = why or near
                    if files:
                        self._keep_found(entry, setup, files, taken=theirs)
                        break
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        return why

    @staticmethod
    def _find_folder(place: Path, setup: dict, titles: list[str]) -> Path | None:
        """The game's folder (or, where one does, its image) in a place."""
        for path in sorted(place.iterdir()) if place.is_dir() else []:
            if path.name.startswith(".") or not _titled(path, titles):
                continue
            if path.is_dir():
                if setup.get("contains"):
                    if found := _holding(path, setup["contains"]):
                        return found
                elif setup.get("kind") == "folder" or any(_right_kind(setup, p.name, loose=True) for p in path.rglob("*")):
                    return path
            elif setup.get("kind") == "any" and _right_kind(setup, path.name, loose=True):
                return path
        return None

    def _take_zipped(self, entry: dict, setup: dict, inbox: Path, titles: list[str]) -> bool:
        """The game's folder waiting in the inbox as a zip of it."""
        for path in sorted(inbox.rglob("*.zip")) if inbox.is_dir() else []:
            if path.name.startswith(".") or not _titled(path, titles):
                continue
            try:
                if self._accept_folder(entry, [setup], path):
                    path.unlink(missing_ok=True)
                    return True
            except (OSError, ValueError, ProviderError) as err:
                log.info("not taken from the inbox: %s (%s)", path.name, err)
            finally:
                shutil.rmtree(path.with_name(path.name + ".d"), ignore_errors=True)
        return False

    def _find_file(self, place: Path, setup: dict, titles: list[str], scratch: Path) -> tuple[list[Path], str]:
        """([the file, its tracks], "") in a place, or ([], why the nearest
        was not it). By checksum where the port gives one: of those named
        like the game, and any small enough to read in a moment. Else by
        name, and an update only where an update is asked for."""
        hashed = bool(setup.get("accepted") or setup.get("crc32"))
        addon = bool(_ADDON.search(re.sub(r"[-_]", " ", f"{setup.get('id')} {setup.get('label')}")))
        files = [p for p in place.rglob("*") if p.is_file() and not p.name.startswith(".")
                 and _right_kind(setup, p.name)] if place.is_dir() else []
        named = [p for p in files if _titled(p, titles)]
        if hashed:
            files = named + [p for p in files if p not in named and _bytes(p) <= SMALL]
        else:
            files = [p for p in named if _addon(p) == addon]
        why = ""
        for path in files:
            shutil.rmtree(scratch, ignore_errors=True)
            scratch.mkdir(parents=True)
            inside = [path]
            try:
                if path.suffix.lower() == ".zip" and not _takes_zip(setup):
                    inside = _unzipped(path, scratch / "zip")
                main, tracks, no = pick_dump(inside, setup, scratch)
            except (OSError, zipfile.BadZipFile, ProviderError) as err:
                log.info("not looked into: %s (%s)", path.name, err)
                continue
            if main is None:
                if path in named and not why:
                    why = f"Found {path.name}, but it can't be used. {no}"
                continue
            # A zip, or an N64 dump in another order: kept as it is, and put
            # right when the port is installed.
            return [path, *(tracks if main == path else [])], ""
        return [], why

    def _keep_found(self, entry: dict, setup: dict, files: list[Path], *, taken: bool) -> None:
        """Files found on the console, for the port: links to the player's own,
        or moved here when they were only waiting in the inbox."""
        dest = self._held / entry["slug"] / setup["id"]
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True)
        for path in files:
            to = dest / ("folder" if path.is_dir() else path.name)
            if path.is_dir():
                (dest / ".folder").touch()
            if taken:
                shutil.move(str(path), to)
            else:
                to.symlink_to(path.resolve())
        main = files[0]
        if taken:
            if main.suffix.lower() != ".zip" and not (dest / "folder").exists():
                self._file_as_game(entry, dest, main.name)
            return
        own = next((g["id"] for g in self.ctx.db.games("emulation")
                    if g.get("install_path") and Path(g["install_path"]) == main), "")
        (dest / FOUND).write_text(own)

    async def rpc_request_rom(self, slug: str) -> dict:
        """A link to send the next file the port needs: {url, kind: rom |
        folder | file, facts: {name, platform, version, formats}}."""
        entry = await self.entry(slug)
        missing = [n for n in self.rom_state(entry) if n["state"] == "missing"]
        if not missing:
            raise ProviderError("It has everything it needs.")
        need = missing[0]
        setup = next((s for s in wants(entry) if s["id"] == need["id"]), {})
        folder = setup.get("kind") in ("folder", "any")
        words = re.sub(r"[-_]", " ", f"{setup.get('id')} {setup.get('label')}")
        kind = "folder" if folder else "file" if _NOT_THE_GAME.search(words) else "rom"
        takes = [e.lower().lstrip(".").upper() for e in setup.get("extensions") or []]
        facts = {"name": need["label"],
                 "platform": ", ".join(CONSOLE_NAMES.get(c, c) for c in entry.get("consoles") or []),
                 "version": ", ".join(need["versions"]),
                 "formats": ", ".join(dict.fromkeys((["Folder"] if folder else []) + takes + ["ZIP"]))}
        told = [{"label": label, "value": facts[k]} for k, label in
                (("name", "Game" if kind != "file" else "File"), ("platform", "Platform"), ("version", "Version"),
                 ("formats", "Formats")) if facts[k]]
        answer = {"kind": kind, "facts": facts}
        title = f"{entry['name']}: {entry.get('projectName') or ''}".rstrip(": ")
        if folder:
            holds = ", ".join(setup.get("contains") or [])
            return {**answer, **self.ctx.companion.request_file(
                key="port:" + slug, title=title, folder=True, extensions=[], facts=told,
                ask="Choose the game's folder" + (f" (it holds {holds})" if holds else "")
                    + (", its image" if setup.get("kind") == "any" and takes else "") + ", or a zip of it.",
                note="The console checks it before it is used.",
                accept=lambda path: self.accept_sent(slug, path))}
        return {**answer, **self.ctx.companion.request_file(
            key="port:" + slug, title=title, facts=told,
            ask="Choose the file. Make sure it's the correct version, platform and format.",
            note=need["prompt"] or "The console checks it is a copy this port takes before using it.",
            extensions=need["extensions"], accept=lambda path: self.accept_sent(slug, path))}

    async def rpc_supply_file(self, slug: str, path: str) -> dict:
        """Desktop mode: accept a local ROM/dump file or folder directly without a phone QR upload."""
        src = Path(path).expanduser()
        if not src.exists():
            raise ProviderError(f"File or folder not found: {path}")
        try:
            taken = await asyncio.to_thread(self.accept_sent, slug, src)
        except ValueError as err:
            raise ProviderError(str(err)) from err
        self.ctx.rpc.notify("ports.changed", {"slug": slug})
        return {"ok": True, "name": taken}

    def rpc_refresh(self) -> None:
        if not self._loading or self._loading.done():
            self._loading = asyncio.create_task(self._reload())

    # ---- the library ---------------------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        entries = []
        for slug, entry in self._chosen().items():
            folder = self._folder(entry)
            state = _read_state(folder)
            art = entry.get("libraryArt") or {}
            if adapter := self.adapters.get(slug):
                entries += self._pc_entries(entry, adapter, folder, state)
                continue
            how = self._how(entry) or ""
            clean_title, designation, subheading = self._clean_meta(entry, how)
            entries.append({
                "key": slug, "title": clean_title, "platform": "linux",
                "installed": bool(state), "install_path": str(folder),
                "install_size": _path_size_no_follow(folder) if state else 0,
                "art": {k: v for k, v in {"cover": art.get("capsule"), "hero": art.get("hero"),
                                          "logo": art.get("logo"), "landscape": art.get("header"),
                                          "icon": entry.get("artwork")}.items() if v},
                "extra": {"description": entry.get("description") or "", "project": entry.get("projectName") or "",
                          "version": (state or {}).get("version", ""),
                          "source": designation,
                          "designation": designation,
                          "subheading": subheading,
                          "plays": entry.get("_plays") or self._plays(entry)},
            })
        return entries

    def _pc_entries(self, entry: dict, adapter: dict, folder: Path, state: dict | None) -> list[dict]:
        """A port on PC games: an entry for each one the player owns, with
        the store's art (it is that game, played another way)."""
        out = []
        for spec in adapter["games"]:
            store = self._owned(spec)
            if not store:
                continue
            art = {**(store.get("art") or {}), **(store["user"].get("art") or {})}
            out.append({
                "key": f"{entry['slug']}~{spec['id']}", "title": spec["title"], "platform": "linux",
                "installed": spec["id"] in ((state or {}).get("games") or {}), "install_path": str(folder),
                "install_size": _path_size_no_follow(folder) if spec["id"] in ((state or {}).get("games") or {}) else 0,
                "art": art,
                "extra": {"description": entry.get("description") or "", "project": entry.get("projectName") or "",
                          "version": (state or {}).get("version", ""), "source": entry.get("projectName") or "",
                          "plays": store["id"]},
            })
        return out

    # ---- updates -------------------------------------------------------------
    async def updates(self) -> list[str]:
        """Installed ports whose project has a newer release than the one
        installed (an update keeps saves and settings: see install)."""
        out, newer = [], {}
        for game in self.ctx.db.games(self.id):
            if not game["installed"]:
                continue
            slug = game["key"].partition("~")[0]
            entry = self._chosen().get(slug)
            if not entry:
                continue
            if slug not in newer:
                state = _read_state(self._folder(entry)) or {}
                try:
                    release = await asyncio.to_thread(self._release, entry)
                except Exception as err:  # noqa: BLE001 - offline, rate-limited: next time
                    log.info("port %s: update check failed: %s", slug, err)
                    newer[slug] = False
                    continue
                newer[slug] = bool(state.get("version") and release.get("version")
                                   and state["version"] != release["version"])
            if newer[slug]:
                out.append(game["key"])
        return out

    async def update(self, game: dict, job) -> None:
        await self.install(game, job)

    async def install(self, game: dict, job, install_root=None) -> None:
        slug, _, part = game["key"].partition("~")
        entry = self._chosen().get(slug)
        if not entry:
            raise ProviderError(f"{game['title']} is no longer chosen")
        release = None
        folder = self._folder(entry, install_root=install_root) if install_root is not None else self._folder(entry)
        # What was there before a failed update or reinstall stays (it plays,
        # and has its saves), and so does data an earlier install left.
        installed, data = (folder / STATE).exists(), self._data(slug)
        had_data = data.exists()
        try:
            release = await asyncio.to_thread(self._release, entry)
            if part:
                await self._install_pc(entry, part, job, release, install_root=install_root)
            else:
                await self._install_native(entry, job, release, install_root=install_root)
        except BaseException as err:
            if not installed and not resumes(err, job):
                await asyncio.to_thread(remove_partial, folder.parent, folder)
                if not had_data:
                    await asyncio.to_thread(remove_partial, data.parent, data)
            if not isinstance(err, Exception):
                raise
            version = (release or {}).get("version") or (entry.get("verified") or {}).get("version") or "unknown release"
            stage = job.stage or "Finding the native version"
            message = f"{entry.get('projectName') or entry['name']} {version} — {stage}: {err}"
            log.exception("port %s: %s", slug, message)
            raise ProviderError(message) from err

    def _data(self, slug: str) -> Path:
        return self.ctx.paths.data / "port-data" / slug

    async def discard_partial(self, game: dict) -> None:
        slug = game["key"].partition("~")[0]
        if entry := self._chosen().get(slug):
            for root in self._roots():
                folder = root / self.folder_name(entry)
                if not (folder / STATE).exists():
                    await asyncio.to_thread(remove_partial, root, folder)

    async def _install_native(self, entry: dict, job, release: dict, install_root=None) -> None:
        if install_root is not None:
            release, settings, exe = await self._fetch(entry, job, release, install_root=install_root)
        else:
            release, settings, exe = await self._fetch(entry, job, release)
        folder = self._folder(entry, install_root=install_root) if install_root is not None else self._folder(entry)
        job.update(stage="Setting up the game", progress=-1, force=True)
        launch = []
        for setup in wants(entry, settings):
            launch.append(await self._provide(entry, setup, folder, job))
        state = {"slug": entry["slug"], "version": release.get("version", ""),
                 "exe": str(exe.relative_to(folder)), "launch": launch}
        manifest = await asyncio.to_thread(self._manifest, release, settings, entry["slug"])
        if manifest:
            # The port says itself how it is set up and started
            # (RecompLauncher's recomplauncher.json): that, with the inputs
            # filled in, the console's own keys and firmware among them.
            state["start"] = await self._recomp_launcher(entry, manifest, folder, exe, launch, job)
            _write_state(folder, state)
            return
        if not (self._how(entry) == "pick" and await self._settle_pick(entry, exe, launch, job)):
            await self._prepare(entry, folder, exe, launch, job)
        _write_state(folder, state)

    async def _install_pc(self, entry: dict, part: str, job, release: dict | None = None,
                          install_root=None) -> None:
        """One game of a port on PC games: the port (once, shared by its
        games), then where the player's installed copy is."""
        spec = next((g for g in self.adapters[entry["slug"]]["games"] if g["id"] == part), None)
        if spec is None:
            raise ProviderError("That game is no longer part of this port.")
        store = self._owned(spec)
        if store and store["installed"] and not store.get("install_path"):
            await self.ctx.library.refresh_now(store["provider"])      # just installed: where?
            store = self._owned(spec)
        if not store:
            raise ProviderError(f"Needs {spec['title']} from Steam, GOG or Epic.")
        # The port first (small), checked on this processor before a game
        # of several gigabytes is downloaded for it.
        folder = self._folder(entry, install_root=install_root) if install_root is not None else self._folder(entry)
        state = _read_state(folder) or {}
        release = release or await asyncio.to_thread(self._release, entry)
        if state.get("version") != release.get("version") or not (folder / state.get("exe", "-")).is_file():
            if install_root is not None:
                release, _, exe = await self._fetch(entry, job, release, install_root=install_root)
            else:
                release, _, exe = await self._fetch(entry, job, release)
            state = {**state, "slug": entry["slug"], "version": release.get("version", ""),
                     "exe": str(exe.relative_to(folder))}
        if not store["installed"]:
            if shutil.which("Xvfb"):
                job.update(stage="Checking it runs here", progress=-1, force=True)
                if await _crashes_at_start([str(folder / state["exe"])], folder, 4) == signal.SIGILL:
                    self._cannot_run(entry, state)
            store = await self._fetch_base(entry, spec, store, job)
        data = await asyncio.to_thread(_data_dir, Path(store["install_path"]), spec["files"])
        if data is None:
            raise ProviderError(f"{spec['title']} from {self._store_name(store['provider'])} does not have the "
                                f"files {entry.get('projectName') or 'the port'} plays ({', '.join(spec['files'])}).")
        cwd = data
        if self.adapters[entry["slug"]].get("layout") == "overlay":
            cwd = await asyncio.to_thread(_overlay, data, folder, folder / ".mudos-play" / spec["id"])
        args = [a.replace("{data}", str(data)) for a in spec["args"]]
        exe = (cwd if cwd != data else folder) / state["exe"]
        if shutil.which("Xvfb"):
            job.update(stage="Checking it runs here", progress=-1, force=True)
            if await _crashes_at_start([str(exe), *args], cwd) == signal.SIGILL:
                self._cannot_run(entry, state)
        state["games"] = {**(state.get("games") or {}), spec["id"]: {"cwd": str(cwd), "args": args, "data": str(data)}}
        _write_state(folder, state)

    @property
    def _cannot_run_file(self) -> Path:
        return self.ctx.paths.data / "ports-cannot-run.json"

    def _cannot_run(self, entry: dict, state: dict) -> None:
        """The port's build stops at an instruction this processor lacks:
        say so, and remember it (on disk: a restart of the daemon must not
        offer it again), so its pages stop offering it until a new release."""
        version = (entry.get("verified") or {}).get("version")
        why = (f"{entry.get('projectName') or entry['name']} {state.get('version', '')} is built for newer "
               "processors than this console's (it uses AVX-512), so it cannot run here. A later release may.")
        self._builds[(entry["slug"], version)] = why
        try:
            known = json.loads(self._cannot_run_file.read_text())
        except (OSError, ValueError):
            known = {}
        known[entry["slug"]] = {"version": version, "why": why}
        try:
            self._cannot_run_file.write_text(json.dumps(known, indent=1))
        except OSError as err:
            log.warning("could not remember that %s cannot run here: %s", entry["slug"], err)
        raise ProviderError(why)

    def cannot_run(self, entry: dict) -> str:
        """Why this release of the port cannot run here, if an install found so."""
        version = (entry.get("verified") or {}).get("version")
        if why := self._builds.get((entry["slug"], version)):
            return why
        try:
            known = json.loads(self._cannot_run_file.read_text()).get(entry["slug"]) or {}
        except (OSError, ValueError, AttributeError):
            return ""
        return known.get("why", "") if known.get("version") == version else ""

    async def _fetch_base(self, entry: dict, spec: dict, store: dict, job) -> dict:
        """The store's game the port plays, fetched as the first part of the
        port's own job (one entry in Downloads, not two that race: the
        port's job used to start while the store's was still downloading,
        and failed with "Install it from Steam first"). A download of it
        already queued or running is waited for instead."""
        source = self._store_name(store["provider"])
        project = entry.get("projectName") or "the native version"
        if self.ctx.jobs.pending(store["id"]):
            job.update(stage=f"Waiting for {spec['title']} to finish downloading", progress=-1, force=True)
            await self.ctx.jobs.wait_for(store["id"])
        else:
            job.update(stage=f"Waiting for other {source} downloads", progress=-1, force=True)
            async with self.ctx.jobs.lane(store["provider"]):
                job.update(stage=f"Fetching game data from {source}", progress=-1, force=True)
                await self.ctx.library.install_now(store["id"], Within(job, f"Fetching game data from {source}"))
        await self.ctx.library.refresh_now(store["provider"])
        got = self._owned(spec)
        if not got or not got["installed"]:
            raise ProviderError(f"{spec['title']} did not finish downloading from {source}, so {project} has "
                                f"nothing to play yet. Try Install again; if it stops at the same place, install "
                                f"{spec['title']} on its own first.")
        return got

    async def _fetch(self, entry: dict, job, release: dict | None = None,
                     install_root=None) -> tuple[dict, dict, Path]:
        """Download the port's release (checked against the catalogue's
        SHA-256) into its folder, over what is there: (release, its
        settings, the program)."""
        job.update(stage="Finding the native version", progress=-1, force=True)
        release = release or await asyncio.to_thread(self._release, entry)
        settings = release.get("installationOverride") or entry["launcher"]
        if adapter := self.adapters.get(entry["slug"]):
            settings = {**settings, "preferredExecutables": {"linux": adapter["exe"]},
                        "releaseAssetFilter": adapter.get("asset") or settings.get("releaseAssetFilter") or ""}
        # A local setup can name the executable in a multi-program archive.
        # Prefer its prepare program when start is built by that step.
        if own := load_port_setups().get(entry["slug"]):
            program = (own.get("prepare") or own.get("start") or {}).get("program")
            if program and not (settings.get("preferredExecutables") or {}).get("linux"):
                settings = {**settings, "preferredExecutables": {"linux": program}}
        asset = pick_asset(release.get("assets") or [], settings.get("releaseAssetFilter") or "")
        if not asset:
            raise ProviderError(f"{entry['name']} {release.get('version', '')} has no Linux download.")
        log.info("port %s: %s %s download %s", entry["slug"], entry.get("projectName") or entry["name"],
                 release.get("version", ""), asset.get("url", ""))
        checksum = (asset.get("checksum") or "").removeprefix("sha256:")
        if not checksum:
            raise ProviderError(f"{entry['name']} {release.get('version', '')} is not verified yet. Try again later.")
        folder = self._folder(entry, install_root=install_root) if install_root is not None else self._folder(entry)
        staging = folder.with_name(folder.name + ".new")
        await asyncio.to_thread(shutil.rmtree, staging, True)   # off the loop (P2-33)
        staging.mkdir(parents=True)
        try:
            job.update(stage="Downloading the native version", progress=0.0, total=asset.get("size") or 0, force=True)
            archive = staging / Path(asset["filename"]).name
            await asyncio.to_thread(_download, asset["url"], archive, job, checksum)
            job.update(stage="Setting up the native version", progress=-1, force=True)
            await asyncio.to_thread(_unpack, archive, staging)
            exe = find_executable(staging, settings)
            if not exe:
                raise ProviderError(f"Could not find {entry['name']}'s program in its download.")
            for name in settings.get("filesToAdd") or []:
                target = _inside(staging, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
            exe.chmod(exe.stat().st_mode | 0o111)
            # An update keeps everything the port made (saves, settings, its
            # extracted game data): the new files go over the old folder.
            if folder.is_dir():
                await asyncio.to_thread(_merge, staging, folder)
            else:
                staging.rename(folder)
            return release, settings, folder / exe.relative_to(staging)
        finally:
            await asyncio.to_thread(shutil.rmtree, staging, True)

    def _manifest(self, release: dict, settings: dict, slug: str = "") -> dict | None:
        """The port's recomplauncher.json, at the release's own tag (its repo
        and tag are in the download's address), if it has one; else one
        Mudos's recipes give for it (recipes/port-setup)."""
        if own := load_port_setups().get(slug):
            return own
        asset = pick_asset(release.get("assets") or [], settings.get("releaseAssetFilter") or "")
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/", (asset or {}).get("url") or "")
        if not m:
            return None
        for ref in (m.group(2), "HEAD"):
            url = f"https://raw.githubusercontent.com/{m.group(1)}/{urllib.parse.quote(ref)}/recomplauncher.json"
            try:
                data = self._http.call(url, headers={})
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and data.get("format") == 1 and (data.get("start") or data.get("prepare")):
                return data
        return None

    async def _recomp_launcher(self, entry: dict, manifest: dict, folder: Path, exe: Path,
                               launch: list[dict], job) -> dict:
        """Set a port up as its recomplauncher.json says: each input filled
        (what was fetched or sent; the console's keys and firmware for the
        rest), its prepare step run off-screen with its progress shown, its
        "done" files checked. How to start it: {argv, env}."""
        data = self._data(entry["slug"])     # saves live here: kept on uninstall
        data.mkdir(parents=True, exist_ok=True)
        inputs = {i["input"]: i["path"] for i in launch if i.get("input")}
        game = next((i["path"] for i in launch if i.get("pick") or not i.get("supply")), "")
        for item in manifest.get("inputs") or []:
            if item.get("id") in inputs:
                continue
            exts = [e for f in item.get("formats") or [] for e in f.get("extensions") or []]
            own = self.supplied(entry, {"id": item.get("id"), "label": item.get("label"), "role": item.get("role"),
                                        "extensions": exts})
            if own:
                inputs[item["id"]] = str(own)
            elif item.get("role") == "game" and game:
                inputs[item["id"]] = game

        def fill(text: str) -> str | None:
            text = text.replace("{data}", str(data)).replace("{install}", str(folder))
            for key, value in inputs.items():
                text = text.replace("{input:" + key + "}", value)
            return None if "{input:" in text else text      # an input nobody has: left out

        def command(part: dict) -> tuple[list[str], dict[str, str]]:
            program = _program(folder, part.get("program") or [])
            if program is None and exe.is_file() and (
                exe.suffix.lower() == ".appimage"
                or part is manifest.get("start")
                or not manifest.get("prepare")
            ):
                program = exe
            if program is None:
                raise ProviderError(f"Could not find {entry.get('projectName') or entry['name']}'s program "
                                    "its setup names.")
            program.chmod(program.stat().st_mode | 0o111)
            argv = [str(program)] + [a for a in map(fill, part.get("args") or []) if a is not None]
            env = {k: v for k, v in ((k, fill(str(v))) for k, v in (part.get("env") or {}).items()) if v is not None}
            if program.suffix.lower() == ".appimage":
                env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
            return argv, env

        if prepare := manifest.get("prepare"):
            argv, env = command(prepare)
            job.update(stage=prepare.get("label") or "Setting up the game", progress=-1, force=True)
            code, tail = await _run_prepare(argv, Path(argv[0]).parent, env, job)
            missing = [p for p in (fill(d) for d in prepare.get("done") or []) if p and not Path(p).exists()]
            if code != 0 or missing:
                why = first_port_error(tail) or (tail[-1] if tail else f"it stopped ({code})")
                log.warning("port %s setup exited %s; missing outputs: %s; output: %s", entry["slug"], code, missing, tail)
                raise ProviderError(f"{entry.get('projectName') or entry['name']} could not set the game up: {why}")
        if not manifest.get("start"):
            return {"argv": [str(exe)], "env": {}}
        argv, env = command(manifest["start"])
        return {"argv": argv, "env": env}

    async def _settle_pick(self, entry: dict, exe: Path, launch: list[dict], job) -> bool:
        """A port that asks for the game in its own window. One built on
        N64Recomp keeps the game it was given as ~/.config/<program>/<id>.z64
        and checks that copy each time it starts, deleting one that is not
        the release it takes: the ROM is put there, the port started once
        off-screen, and kept means taken. Any other port is answered when it
        asks (see launch). Whether it was one."""
        ids = await asyncio.to_thread(recomp_ids, exe)
        picked = [i for i in launch if i.get("pick")]
        if not ids or not picked:
            return False
        rom = Path(picked[0]["path"])
        config = _root({"root": "config"}, exe.parent) / exe.stem
        config.mkdir(parents=True, exist_ok=True)
        placed = []
        for gid in ids:
            target = config / f"{gid}.z64"
            if not (target.is_file() and _same(rom, target)):
                await asyncio.to_thread(shutil.copyfile, rom, target)
                placed.append(target)
        if not placed or not shutil.which("Xvfb"):
            return True
        job.update(stage="Checking the game with the port", progress=-1, force=True)
        await _offscreen([str(exe)], exe.parent, 12)
        if any(t.is_file() for t in placed):
            return True
        wanted = sorted({_REGIONS.get(g.split(".")[2], g.split(".")[2].upper()) for g in ids})
        name = entry.get("projectName") or entry["name"]
        raise ProviderError(f"{name} did not take that copy of the game: it takes {' or '.join(wanted)}. "
                            "Send that one from your phone, or add it to RomM.")

    async def _prepare(self, entry: dict, folder: Path, exe: Path, launch: list[dict], job) -> None:
        """The port's own first-run setup, done now and out of sight: ports
        built on libultraship turn the ROM into their game archive (.o2r /
        .otr) on first start, behind in-window questions. Started off-screen
        with the ROM as its argument, they build it at once; once it is
        written the port is closed, so Play goes straight into the game.
        A port that makes no archive within PREPARE_IDLE is simply closed."""
        if not shutil.which("Xvfb") or not launch:
            return
        job.update(stage="Setting up the game (first start)", progress=-1, force=True)
        start = time.time()
        roots = [folder, *_data_roots()]
        argv = [str(exe)] + [i["path"] for i in launch if not (i.get("flag") or i.get("positional") or i.get("env"))]
        argv = argv if len(argv) > 1 else [str(exe), launch[0]["path"]]
        display = f":{_free_display()}"
        xvfb = await asyncio.create_subprocess_exec("Xvfb", display, "-screen", "0", "1280x720x24", "-nolisten", "tcp",
                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        pick = next((i for i in launch if i.get("pick")), {})
        env = {**os.environ, **pick_env(pick.get("path", ""), pick.get("folder", ""), self._supply_env(entry)),
               "DISPLAY": display, "APPIMAGE_EXTRACT_AND_RUN": "1",
               "SDL_AUDIODRIVER": "dummy",
               "SDL_JOYSTICK_HIDAPI": "0",
               "SDL_HIDAPI_DISABLED": "1"}
        env.pop("WAYLAND_DISPLAY", None)
        proc = None
        try:
            await asyncio.sleep(1)
            if exe.suffix.lower() == ".appimage":
                await asyncio.to_thread(_clear_appimage_extractions)
            proc = await asyncio.create_subprocess_exec(*argv, cwd=str(exe.parent), env=env,
                                                        stdout=asyncio.subprocess.DEVNULL,
                                                        stderr=asyncio.subprocess.DEVNULL,
                                                        start_new_session=True)
            last: dict[str, int] = {}
            stable = 0
            while time.time() - start < PREPARE_LIMIT and proc.returncode is None:
                await asyncio.sleep(1)
                now = await asyncio.to_thread(_archives_since, roots, start)
                if not now and time.time() - start > PREPARE_IDLE:
                    break                     # not a port that sets itself up this way
                stable = stable + 1 if now and now == last else 0
                last = now
                if stable >= 4:
                    log.info("%s: first-run setup made %s", entry["slug"], ", ".join(Path(p).name for p in now))
                    break
        finally:
            if proc and proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), 5)
                except TimeoutError:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if xvfb and xvfb.returncode is None:
                try:
                    xvfb.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(xvfb.wait(), 5)
                except TimeoutError:
                    try:
                        xvfb.kill()
                    except ProcessLookupError:
                        pass
            if exe.suffix.lower() == ".appimage":
                await asyncio.to_thread(_clear_appimage_extractions)

    def _release(self, entry: dict) -> dict:
        slug = urllib.parse.quote(entry["slug"])
        page = self._get(f"/apps/{slug}/releases?limit=10")
        releases = (page or {}).get("items") or []
        want = (entry.get("verified") or {}).get("version")
        for release in releases:
            if release.get("version") == want:
                return release
        for release in releases:
            if not release.get("prerelease"):
                return release
        raise ProviderError(f"{entry['name']} has no release yet.")

    async def _provide(self, entry: dict, setup: dict, folder: Path, job) -> dict:
        """Get one file the port needs into place (a disc's tracks beside
        it); how the port is told where."""
        temp = folder / ".mudos-fetch"
        _clear_keeping_parts(temp)   # a download cut off last time carries on
        keep_parts = False
        try:
            if own := self.supplied(entry, setup):
                return await asyncio.to_thread(self._place_supplied, setup, own, folder)
            held = self.held_for(entry, setup)
            if setup.get("kind") in ("folder", "any"):
                if held is not None:
                    return await self._place_or_unpack_ps4(entry, setup, held.resolve(), folder, job, allow_symlink=True)
                base = self.ctx.db.game(entry.get("_plays") or "")
                base_path = Path(base.get("install_path") or "") if base and base.get("install_path") else None
                if base_path and base_path.exists():
                    return await self._place_or_unpack_ps4(entry, setup, base_path, folder, job, allow_symlink=True)
                romm = self._romm()
                if romm:
                    index = romm.rom_index()
                    rom = None
                    if base and base.get("provider") == "romm":
                        rom = next((r for r in index if str(r["id"]) == base["key"]), None)
                    if rom is None:
                        rom = self.romm_match(entry, setup, index, allow_send=True)
                    if rom and (files := romm.installed_files(rom["id"])):
                        src_path = files[0] if len(files) == 1 else Path(os.path.commonpath([str(f) for f in files]))
                        return await self._place_or_unpack_ps4(entry, setup, src_path, folder, job, allow_symlink=True)
                    if rom:
                        files = await romm.fetch_rom(rom, temp, job, unpack=not _takes_zip(setup))
                        if files:
                            src_path = files[0] if len(files) == 1 else Path(os.path.commonpath([str(f) for f in files]))
                            return await self._place_or_unpack_ps4(entry, setup, src_path, folder, job, allow_symlink=False)
                raise ProviderError(self._needs(setup, self.romm_why_not(entry, setup, romm)))
            base = self.ctx.db.game(entry.get("_plays") or "") if (entry.get("_plays") or "").startswith("emulation:") else None
            persistent = False
            if held is not None:
                # (Found in the ROM folder, they are links to it.)
                files = [p.resolve() for p in held.parent.iterdir() if p.is_file() and not p.name.startswith(".")]
                source = "The copy you sent" if held.parent.resolve() in [p.parent for p in files] else "Your copy on the console"
                persistent = True
            elif base and Path(base.get("install_path") or "").is_file():
                rom = Path(base["install_path"])
                files = [rom, *_tracks(rom)] if rom.suffix.lower() in DISC_SHEETS else [rom]
                source = "Your copy on the console"
                persistent = True
            else:
                romm = self._romm()
                rom = self.romm_match(entry, setup, romm.rom_index()) if romm else None
                if not rom:
                    raise ProviderError(self._needs(setup, self.romm_why_not(entry, setup, romm)))
                files = romm.installed_files(rom["id"])      # played in its emulator already: not fetched twice
                persistent = bool(files)
                if not files:
                    await self._check_folder(entry, setup, rom, romm)
                    files = await romm.fetch_rom(rom, temp, job, unpack=not _takes_zip(setup))
                source = f"RomM's copy of {rom['name'] or rom['file']}"
            job.update(stage="Checking the game", progress=-1, force=True)
            temp.mkdir(parents=True, exist_ok=True)
            if persistent and len(files) == 1 and files[0].suffix.lower() == ".zip" and not _takes_zip(setup):
                files, persistent = await asyncio.to_thread(_unzipped, files[0], temp / "zip"), False
            if _is_ps4_setup(entry, setup) and not _wants_raw_pkg(setup):
                eboots = [f for f in files if f.name.lower() == "eboot.bin"]
                pkgs = sorted(f for f in files if f.suffix.lower() == ".pkg")
                if eboots:
                    return await asyncio.to_thread(
                        self._place_sent, entry, setup, eboots[0].parent, folder, allow_symlink=persistent
                    )
                if pkgs:
                    target = _root(setup, folder) / setup["destination"] if setup.get("destination") else folder / ROMS / setup["id"] / "game"
                    await ps4_pkg.unpack_pkgs(pkgs, target, self.ctx.paths, job)
                    main = _main_file(target, setup)
                    return {"path": str(main), "folder": str(target),
                            "flag": setup.get("flag") or "", "env": setup.get("env") or "",
                            "positional": bool(setup.get("positional")) and not setup.get("flag"),
                            "input": setup.get("portInput") or "",
                            "pick": bool(setup.get("pick")) or not (deliverable(setup) or _folder_deliverable(setup))}
            main, extras, why = await asyncio.to_thread(pick_dump, files, setup, temp)
            if main is None:
                raise ProviderError(f"{source} is not a copy {entry.get('projectName') or entry['name']} takes. {why}")
            if setup.get("destination"):
                target = _root(setup, folder) / setup["destination"]
            else:
                name = main.name if main.suffix.lower() in DISC_SHEETS else setup["id"] + _suffix(main, setup)
                target = folder / ROMS / setup["id"] / name
            target.parent.mkdir(parents=True, exist_ok=True)
            for f, to in [(main, target), *((t, target.parent / t.name) for t in extras)]:
                if persistent and not _in_dir(f, temp):
                    if to.is_symlink() or to.is_file():
                        if _same(f, to):
                            continue
                        to.unlink()
                    await asyncio.to_thread(_link_or_copy, f, to, allow_symlink=True)
                elif not (to.is_file() and _same(f, to)):
                    await asyncio.to_thread(shutil.copyfile, f, to)
        except ProviderError as err:
            # RomM's download cut off part way: what arrived stays to resume.
            keep_parts = type(err).__name__ == "_Interrupted"
            raise
        except asyncio.CancelledError:
            # Paused, moved aside for another download, or the daemon
            # stopping (the job resumes on start): the .part carries on
            # later (P2-20). Only the player's cancel leaves nothing behind.
            keep_parts = bool(getattr(job, "_stop", "")) or not getattr(job, "cancelled_by_player", False)
            raise
        finally:
            # In a thread: a big unpacked port on exFAT or USB stalled the loop (P2-33).
            if keep_parts:
                await asyncio.to_thread(_clear_keeping_parts, temp)
            else:
                await asyncio.to_thread(shutil.rmtree, temp, True)
        return {"path": str(target), "flag": setup.get("flag") or "", "env": setup.get("env") or "",
                "positional": bool(setup.get("positional")) and not setup.get("flag"),
                "input": setup.get("portInput") or "",
                "pick": bool(setup.get("pick")) or not deliverable(setup)}

    def _place_supplied(self, setup: dict, own: Path, folder: Path) -> dict:
        """The console's keys or firmware for a port: linked where the
        catalogue puts it, else given by their own path."""
        target = own
        if setup.get("destination"):
            target = _root(setup, folder) / setup["destination"]
            if target.is_symlink() or target.is_file():
                target.unlink()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(own)
        return {"path": str(target), "flag": setup.get("flag") or "", "env": setup.get("env") or "",
                "positional": bool(setup.get("positional")) and not setup.get("flag"),
                "input": setup.get("portInput") or "", "supply": True, "pick": False}

    async def _place_or_unpack_ps4(self, entry: dict, setup: dict, src: Path, folder: Path, job,
                                   *, allow_symlink: bool = False) -> dict:
        """For PS4 setups, reuse an unpacked ``eboot.bin`` tree directly, or
        unpack ``.pkg`` files with Orbis before placing."""
        if _is_ps4_setup(entry, setup) and not _wants_raw_pkg(setup):
            if src.is_dir():
                if eboot := ps4_pkg.find_eboot(src):
                    return await asyncio.to_thread(
                        self._place_sent, entry, setup, eboot.parent, folder, allow_symlink=allow_symlink
                    )
                pkgs = sorted(p for p in src.rglob("*") if p.is_file() and p.suffix.lower() == ".pkg")
            elif src.is_file() and src.suffix.lower() == ".pkg":
                pkgs = [src]
            else:
                pkgs = []
            if pkgs:
                target = _root(setup, folder) / setup["destination"] if setup.get("destination") else folder / ROMS / setup["id"] / "game"
                await ps4_pkg.unpack_pkgs(pkgs, target, self.ctx.paths, job)
                main = _main_file(target, setup)
                return {"path": str(main), "folder": str(target),
                        "flag": setup.get("flag") or "", "env": setup.get("env") or "",
                        "positional": bool(setup.get("positional")) and not setup.get("flag"),
                        "input": setup.get("portInput") or "",
                        "pick": bool(setup.get("pick")) or not (deliverable(setup) or _folder_deliverable(setup))}
        return await asyncio.to_thread(self._place_sent, entry, setup, src, folder, allow_symlink=allow_symlink)

    def _place_sent(self, entry: dict, setup: dict, held: Path, folder: Path,
                    *, allow_symlink: bool = False) -> dict:
        """What the player sent, where the port wants it: linked (dumps are
        large, and the copy kept for reinstalls stays). How it is told."""
        if setup.get("destination"):
            target = _root(setup, folder) / setup["destination"]
        else:
            # (Several files from RomM come in the hidden folder they were fetched to.)
            target = folder / ROMS / setup["id"] / ("files" if held.name.startswith(".") else held.name)
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if held.is_dir():
            _link_tree(held, target, allow_symlink=allow_symlink)
        else:
            _link_or_copy(held, target, allow_symlink=allow_symlink)
        main = _main_file(target, setup) if target.is_dir() else target
        return {"path": str(main), "folder": str(target if target.is_dir() else target.parent),
                "flag": setup.get("flag") or "", "env": setup.get("env") or "",
                "positional": bool(setup.get("positional")) and not setup.get("flag"),
                "input": setup.get("portInput") or "",
                "pick": bool(setup.get("pick")) or not (deliverable(setup) or _folder_deliverable(setup))}

    async def after_move(self, game: dict, old_path: Path, new_path: Path) -> None:
        """Rewrite .mudos-port.json paths after a port folder moves to another drive."""
        state = _read_state(new_path)
        if not state:
            return
        pairs = _path_prefix_pairs(old_path, new_path)
        changed = False
        for key in ("launch", "start", "games"):
            if key in state:
                updated = _rewrite_paths(state[key], pairs)
                if updated != state[key]:
                    state[key] = updated
                    changed = True
        if changed:
            _write_state(new_path, state)

    async def on_base_game_moved(self, old_path: Path, new_path: Path) -> None:
        """Re-point symlinks and state references in installed ports when a base game moves."""
        pairs = _path_prefix_pairs(old_path, new_path, resolve_new=True)
        seen: set[Path] = set()
        for root in self._roots():
            if not root.is_dir():
                continue
            for folder in list(root.iterdir()):
                if folder.name.startswith(".") or not folder.is_dir() or folder.is_symlink():
                    continue
                resolved_folder = folder.resolve()
                if resolved_folder in seen:
                    continue
                seen.add(resolved_folder)
                state = _read_state(folder)
                if state is None:
                    continue
                for path in list(folder.rglob("*")):
                    if not path.is_symlink():
                        continue
                    try:
                        raw_target = os.readlink(path)
                    except OSError:
                        continue
                    new_target = _replace_prefix(raw_target, pairs)
                    if new_target != raw_target:
                        path.unlink()
                        path.symlink_to(new_target)
                changed = False
                for key in ("launch", "start", "games"):
                    if key in state:
                        updated = _rewrite_paths(state[key], pairs)
                        if updated != state[key]:
                            state[key] = updated
                            changed = True
                if changed:
                    _write_state(folder, state)

    async def uninstall(self, game: dict) -> None:
        """Removes the port's folder (a port on PC games: once none of its
        games is left; the games themselves stay in their stores)."""
        slug, _, part = game["key"].partition("~")
        chosen = self._chosen()
        entry = chosen.get(slug)
        folders = [self._folder(entry)] if entry else await asyncio.to_thread(self._unlisted, game, chosen)
        kept = False
        for folder in folders:
            if part and (state := _read_state(folder)):
                games = state.get("games") or {}
                games.pop(part, None)
                if games:
                    _write_state(folder, {**state, "games": games})
                    kept = True
                    continue
            if folder.is_symlink():
                folder.unlink(missing_ok=True)
            else:
                await asyncio.to_thread(shutil.rmtree, folder, True)
        if kept:
            return
        with contextlib.suppress(OSError):
            self._data(slug).rmdir()        # only when empty: a port's saves live in it
        if entry:
            chosen.pop(slug, None)
            self._save_chosen(chosen)

    def reads(self, port: dict, game: dict) -> bool:
        """Whether an installed port runs on the game's own files where they
        are, and so not without them: a PC game's, or a ROM on another drive
        (linked to; on the same one the port has it itself)."""
        if "~" in port["key"]:
            return True
        folder, files = Path(port.get("install_path") or ""), Path(game.get("install_path") or "")
        if not port.get("install_path") or not game.get("install_path") or not folder.is_dir():
            return False
        home = files.resolve() if files.is_dir() else files.parent.resolve()
        return any(_in_dir(p, home) for p in folder.rglob("*") if p.is_symlink())

    def copy_removed(self, path: Path) -> None:
        """A ROM is about to be deleted: what was kept of it for ports goes
        too, or its space would not come back."""
        for held in self._held.glob("*/*/*"):
            with contextlib.suppress(OSError):
                if held.is_file() and held.samefile(path):
                    shutil.rmtree(held.parent)

    def known_entries(self) -> list[dict]:
        """The catalogue as last read, without asking for it again."""
        if self._catalogue is None:
            try:
                return json.loads(self._catalogue_file.read_text())["items"]
            except (OSError, ValueError, KeyError, TypeError):
                return []
        return self._catalogue

    def _unlisted(self, game: dict, chosen: dict[str, dict]) -> list[Path]:
        """The folders of a port ports.json does not list (any more): those
        whose own state names it, its catalogue name, and where the library
        has it. Only directly in a ports folder, and never one that belongs
        to a listed port."""
        slug = game["key"].partition("~")[0]
        taken = {self.folder_name(e) for e in chosen.values()}
        names = {self.folder_name(e) for e in self.known_entries() if e.get("slug") == slug}
        path, out = str(game.get("install_path") or ""), []
        for root in self._roots():
            for folder in sorted(root.iterdir()) if root.is_dir() else []:
                if folder.name.startswith(".") or folder.name in taken or not folder.is_dir():
                    continue
                state = _read_state(folder)
                owner = state.get("slug") if isinstance(state, dict) else None
                if owner == slug or (owner is None and (folder.name in names or str(folder) == path)):
                    out.append(folder)
        return out

    async def launch(self, game: dict) -> LaunchSpec:
        slug = game["key"].partition("~")[0]
        entry = self._chosen().get(slug) or {}
        state = _read_state(self._folder(entry)) if entry else None
        identity = f"{entry.get('projectName') or game['title']} {(state or {}).get('version') or 'unknown release'}"
        log.info("port %s: %s launch", slug, identity)
        try:
            spec = await self._launch(game)
        except Exception as err:
            message = f"{identity} — launch: {err}"
            log.exception("port %s: %s", slug, message)
            raise ProviderError(message) from err
        spec.port_identity = identity
        # A port that ignores every close request (Amnesia) is ended frozen
        # under the Guide rather than played on through the grace.
        if (self.adapters.get(entry.get("slug", "")) or {}).get("quit") == "at_once":
            spec = replace(spec, end_at_once=True)
        return spec

    async def _launch(self, game: dict) -> LaunchSpec:
        slug, _, part = game["key"].partition("~")
        entry = self._chosen().get(slug)
        folder = self._folder(entry) if entry else None
        state = _read_state(folder) if folder else None
        played = ((state or {}).get("games") or {}).get(part) if part else None
        if not state or (part and not played):
            raise ProviderError(f"{game['title']} is not installed")
        state = await asyncio.to_thread(_show_roms, folder, state)
        exe = folder / state["exe"]
        if not exe.is_file():
            raise ProviderError(f"{game['title']} is damaged; reinstall it")
        exe.chmod(exe.stat().st_mode | 0o111)
        if played:
            if not Path(played.get("data") or played["cwd"]).is_dir():
                adapter = self.adapters.get(slug) or {}
                spec = next((g for g in adapter.get("games") or [] if g["id"] == part), None)
                store = self._owned(spec) if spec else None
                data = (await asyncio.to_thread(_data_dir, Path(store["install_path"]), spec["files"])
                        if store and store.get("installed") and store.get("install_path") else None)
                if data is None:
                    raise ProviderError(f"{game['title']} is not installed in its store any more; install it there.")
                cwd = data
                if adapter.get("layout") == "overlay":
                    cwd = await asyncio.to_thread(_overlay, data, folder, folder / ".mudos-play" / spec["id"])
                args = [a.replace("{data}", str(data)) for a in spec["args"]]
                played = {"cwd": str(cwd), "args": args, "data": str(data)}
                state["games"] = {**(state.get("games") or {}), spec["id"]: played}
                _write_state(folder, state)
            if Path(played["cwd"]) != Path(played.get("data") or played["cwd"]):   # an overlay: the port's own copy
                exe = Path(played["cwd"]) / state["exe"]
            return LaunchSpec([str(exe), *played["args"]], {}, cwd=played["cwd"])
        pick = next((i for i in state.get("launch") or [] if i.get("pick")), {})
        extra = self._supply_env(entry)
        if start := state.get("start"):
            env = {**pick_env(pick.get("path", ""), pick.get("folder", ""), extra), **start["env"]}
            if "APPIMAGE_EXTRACT_AND_RUN" in env:
                await asyncio.to_thread(_clear_appimage_extractions)
            return LaunchSpec(list(start["argv"]), env, cwd=str(Path(start["argv"][0]).parent))
        argv, env = [str(exe)], pick_env(pick.get("path", ""), pick.get("folder", ""), extra)
        for item in state.get("launch") or []:
            if item.get("positional"):
                argv.insert(1, item["path"])
            elif item.get("flag"):
                argv += [item["flag"] + item["path"]] if item["flag"].endswith("=") else [item["flag"], item["path"]]
            if item.get("env"):
                env[item["env"]] = item["path"]
        if exe.suffix.lower() == ".appimage":
            await asyncio.to_thread(_clear_appimage_extractions)
            env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
        return LaunchSpec(argv, env, cwd=str(exe.parent))


# ---- which ports, which files ---------------------------------------------------------------
def needed(entry: dict, settings: dict | None = None) -> list[dict]:
    """The files a port must have to play (optional ones are left out)."""
    files = (settings or entry["launcher"]).get("setupFiles") or []
    return [s for s in files if s.get("required", True) is not False]


def deliverable(setup: dict) -> bool:
    return (setup.get("kind", "file") == "file" and not setup.get("asGiven")
            and bool(setup.get("destination") or setup.get("flag") or setup.get("positional") or setup.get("env"))
            and setup.get("root", "app") in ("app", "data", "config", "localData"))


def how(entry: dict, adapters: dict | None = None) -> str | None:
    """How the console sets a port up, if it can: "auto" (every file it
    needs delivered as the catalogue says), "pick" (a cartridge console's
    port that asks for the game itself) or "pc" (on a PC game, as a recipe
    says). See the module's docstring."""
    if entry.get("slug") in (adapters or {}):
        return "pc"
    if not (entry.get("projectType") == "port" and "linux" in (entry.get("supportedOS") or [])
            and (entry.get("verified") or {}).get("pinned")):
        return None
    consoles = set(entry.get("consoles") or [])
    if not consoles or consoles & NOT_CONSOLES:
        return None
    files = needed(entry)
    if consoles <= set(SENT):
        # Sent by the player: folders the catalogue says where to put, files
        # it puts, and at most one it asks for itself; or, with no setup at
        # all, whatever the player sends, given when the port asks.
        if not files:
            return "send"
        loose = [s for s in files if not _handled(s, consoles)]
        return "send" if len(loose) <= 1 and all(_askable(s) or s.get("kind") == "folder" for s in loose) \
            and not any(s.get("kind") == "folder" and not _folder_deliverable(s) for s in loose) else None
    if files:
        # (Folders only for the consoles whose games are sent, above.)
        loose = [s for s in files if s.get("kind") == "folder" or not _handled(s, consoles)]
        if not loose:
            return "auto"
        # One file it asks for itself (named, with the dumps it takes): the
        # file-dialog stand-ins answer with it.
        one = loose[0]
        return "pick" if len(loose) == 1 and _askable(one) else None
    return "pick" if len(consoles) == 1 and consoles <= set(CARTRIDGES) | set(DISCS) else None


def _handled(setup: dict, consoles: set[str]) -> bool:
    """A file the console gets to the port without asking anyone: put where
    the catalogue says, given through the port's own RecompLauncher setup
    (portInput), or the console's own keys or firmware."""
    return (deliverable(setup) or _folder_deliverable(setup) or bool(setup.get("portInput"))
            or any(supply_kind(c, setup) for c in consoles))


def supply_kind(console: str, setup: dict) -> str:
    """Whether a file a port asks for is one the console already has for its
    emulators: "switch-keys", "switch-title-keys", "switch-firmware",
    "ps3-firmware", or ""."""
    text = " ".join(str(setup.get(k) or "") for k in ("id", "label", "prompt", "portInput", "role")).lower()
    exts = {e.lower().lstrip(".") for e in setup.get("extensions") or []}
    if console in ("switch", "switch2"):
        if "keys" in exts or "prod.keys" in text or "title.keys" in text or setup.get("role") == "key":
            return "switch-title-keys" if "title.keys" in text and "prod.keys" not in text else "switch-keys"
        if "firmware" in text:
            return "switch-firmware"
    if console == "ps3" and ("pup" in exts or "ps3updat" in text or "firmware" in text):
        return "ps3-firmware"
    return ""


SUPPLIES = {"switch-keys": "switch/keys/prod.keys", "switch-title-keys": "switch/keys/title.keys",
            "switch-firmware": "switch/firmware", "ps3-firmware": "ps3/PS3UPDAT.PUP"}


def _folder_deliverable(setup: dict) -> bool:
    """A folder the catalogue says where to put (or how to name to the port)."""
    return (setup.get("kind") == "folder"
            and bool(setup.get("destination") or setup.get("flag") or setup.get("env") or setup.get("positional"))
            and setup.get("root", "app") in ("app", "data", "config", "localData"))


def _askable(setup: dict) -> bool:
    return (setup.get("kind", "file") == "file" and not setup.get("portInput") and not setup.get("asGiven")
            and setup.get("root", "app") in ("app", "data", "config", "localData"))


def suitable(entry: dict) -> bool:
    """A port the console can set up with nothing asked of the player."""
    return how(entry) == "auto"


def wants(entry: dict, settings: dict | None = None) -> list[dict]:
    """The files the console finds for a port: those it says it needs, or
    for one that asks for the game itself, the game's ROM."""
    files = needed(entry, settings)
    kind = how(entry)
    if kind == "send" and not files:
        console = entry["consoles"][0]
        games = entry.get("games") or []
        return [{"id": "game", "label": games[0]["title"] if games else entry["name"], "kind": "any",
                 "extensions": SENT[console], "pick": True,
                 "prompt": "The port asks for the game in its own menu; the console answers with what you sent."}]
    if files or kind != "pick":
        return files
    console = entry["consoles"][0]
    games = entry.get("games") or []
    return [{"id": "game", "label": games[0]["title"] if games else entry["name"], "kind": "file",
             "extensions": CARTRIDGES.get(console) or DISCS[console], "pick": True,
             "prompt": "The port asks for the game in its own menu; the console answers with this copy."}]


def recomp_ids(exe: Path) -> list[str]:
    """The games an N64Recomp program is built for ("mm.n64.us.1.0"), from
    its own strings; none for any other program."""
    try:
        if exe.stat().st_size > (256 << 20) or not _is_elf(exe):
            return []
        data = exe.read_bytes()
    except OSError:
        return []
    if b"mod_config" not in data and b"recomp" not in data.lower():
        return []
    return sorted({m.decode() for m in _RECOMP_ID.findall(data)})


def pick_env(path: str, folder: str = "", extra: dict[str, str] | None = None) -> dict[str, str]:
    """What a port runs with so its own file dialogs are answered with the
    game (system/pick), never shown: GTK's through a preloaded library,
    zenity's and kdialog's by stand-ins first on PATH."""
    lib = PICK_DIR / "libmudos-pick.so"
    if not (path or extra) or not lib.is_file():
        return {}
    preload = " ".join(p for p in (str(lib), os.environ.get("LD_PRELOAD", "")) if p)
    return {"LD_PRELOAD": preload, "PATH": f"{PICK_DIR / 'bin'}:{os.environ.get('PATH', '/usr/bin')}",
            "MUDOS_PICK_FILE": path, "MUDOS_PICK_FOLDER": folder or (str(Path(path).parent) if path else ""),
            # A dialog whose title or filter names one of these gets it:
            # "keys=/…/prod.keys;firmware=/…/firmware".
            "MUDOS_PICK_EXTRA": ";".join(f"{k}={v}" for k, v in (extra or {}).items())}


def _overlay(data: Path, port: Path, dest: Path) -> Path:
    """A folder to start a port in that expects to be copied into the game's
    install: links to the game's files, the port's own files over them
    (each folder merged the same way). The store's install is untouched."""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)

    def lay(src: Path, into: Path, over: bool) -> None:
        for item in src.iterdir():
            if item.name in (STATE, ".mudos-play") or item.name.startswith(".mudos"):
                continue
            target = into / item.name
            if target.is_symlink() and target.is_dir() and item.is_dir() and over:
                # A game folder the port adds to: made real, both merged in.
                linked = target.resolve()
                target.unlink()
                target.mkdir()
                lay(linked, target, False)
                lay(item, target, True)
            elif target.is_dir() and not target.is_symlink() and item.is_dir():
                lay(item, target, over)
            else:
                if target.is_symlink() or target.exists():
                    if not over:
                        continue
                    target.unlink()
                if over and item.is_file() and _is_elf(item) and item.stat().st_mode & 0o111:
                    # Its programs are copies: one that finds its files beside
                    # itself (/proc/self/exe) must find the game's.
                    shutil.copy2(item, target)
                else:
                    target.symlink_to(item)

    lay(data, dest, False)
    lay(port, dest, True)
    return dest


def _holding(root: Path, contains: list[str], depth: int = 3) -> Path | None:
    """The folder at or under ``root`` that holds everything a dump should
    (any case); root itself when nothing is named."""
    return _data_dir(root, contains, depth) if contains else root


def _folder_why(entry: dict, path: Path) -> str:
    wanted = [", ".join(s.get("contains") or []) for s in needed(entry) if s.get("kind") == "folder"]
    if wanted and wanted[0]:
        return f"That is not the game's folder: it should hold {wanted[0]}. Send the folder itself, or a zip of it."
    return "That is not something this port takes."


def _main_file(folder: Path, setup: dict) -> Path:
    """In a sent folder, the file that is the game (default.xex, an image),
    for a port that asks for a file; the folder itself if none stands out."""
    files = [p for p in folder.rglob("*") if p.is_file() or p.is_symlink()]
    for name in _MAIN_NAMES:
        hit = sorted((p for p in files if p.name.lower() == name), key=lambda p: len(p.parts))
        if hit:
            return hit[0]
    for ext in [e.lower() for e in setup.get("extensions") or []]:
        hit = sorted((p for p in files if p.suffix.lower() == "." + ext), key=lambda p: -p.stat().st_size)
        if hit:
            return hit[0]
    return folder


def _link_or_copy(src: Path, dest: Path, *, allow_symlink: bool = False) -> None:
    try:
        os.link(src, dest)
    except OSError:
        if allow_symlink:
            dest.symlink_to(src.resolve())
        else:
            shutil.copy2(src, dest)


def _link_tree(src: Path, dest: Path, *, allow_symlink: bool = False) -> None:
    """``src``'s files at ``dest``, hard-linked where the disk allows (or
    symlinked cross-device when ``allow_symlink`` is set)."""
    for path in src.rglob("*"):
        to = dest / path.relative_to(src)
        if path.is_dir():
            to.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            to.parent.mkdir(parents=True, exist_ok=True)
            _link_or_copy(path, to, allow_symlink=allow_symlink)
    dest.mkdir(parents=True, exist_ok=True)


def _in_dir(path: Path, directory: Path) -> bool:
    try:
        return path.resolve().is_relative_to(directory.resolve())
    except OSError:
        return False


def _path_size_no_follow(top: Path) -> int:
    total = 0
    if not top.exists() and not top.is_symlink():
        return 0
    if top.is_symlink() or not top.is_dir():
        try:
            return top.lstat().st_size
        except OSError:
            return 0
    for root, _dirs, files in os.walk(top, followlinks=False):
        for name in files:
            p = Path(root) / name
            try:
                total += p.lstat().st_size
            except OSError:
                continue
    return total


def _path_prefix_pairs(old_path: Path, new_path: Path, *, resolve_new: bool = False) -> list[tuple[str, str]]:
    new_str = str(new_path.resolve() if resolve_new else new_path).rstrip("/")
    candidates = [str(old_path).rstrip("/")]
    try:
        res_old = str(old_path.resolve()).rstrip("/")
        if res_old not in candidates:
            candidates.append(res_old)
    except OSError:
        pass
    return [(c, new_str) for c in candidates if c]


def _replace_prefix(value: str, pairs: list[tuple[str, str]]) -> str:
    for old_prefix, new_prefix in pairs:
        if value == old_prefix:
            return new_prefix
        if value.startswith(old_prefix + "/"):
            return new_prefix + value[len(old_prefix):]
    return value


def _rewrite_paths(obj: Any, pairs: list[tuple[str, str]]) -> Any:
    if isinstance(obj, str):
        return _replace_prefix(obj, pairs)
    if isinstance(obj, list):
        return [_rewrite_paths(x, pairs) for x in obj]
    if isinstance(obj, dict):
        return {k: _rewrite_paths(v, pairs) for k, v in obj.items()}
    return obj


def _data_dir(root: Path, files: list[str], depth: int = 3) -> Path | None:
    """The folder in a PC game's install holding all of ``files`` (any case;
    files or folders)."""
    want = {f.lower() for f in files}
    level = [root]
    for _ in range(depth + 1):
        nxt = []
        for folder in level:
            try:
                children = list(folder.iterdir())
            except OSError:
                continue
            if want <= {c.name.lower() for c in children}:
                return folder
            nxt += [c for c in children if c.is_dir() and not c.name.startswith(".")]
        level = nxt
    return None


def _program(folder: Path, names: list[str]) -> Path | None:
    """The program a recomplauncher.json names (one per system): this
    console's, a Linux one, found anywhere in the port's folder."""
    wanted = [n.lower() for n in names if not n.lower().endswith(".exe")]
    files = sorted((p for p in folder.rglob("*") if p.is_file() and ".mudos" not in p.parts[len(folder.parts):][0]),
                   key=lambda p: len(p.parts))
    for name in wanted:
        for p in files:
            if p.name.lower() == name:
                return p
    return None


async def _run_prepare(argv: list[str], cwd: Path, env: dict[str, str], job,
                       limit: float = 3600) -> tuple[int, list[str]]:
    """A port's own setup step, off-screen, with its "progress <0..1> <step>"
    lines shown on the install. (exit code, its last lines)."""
    display = f":{_free_display()}"
    xvfb = await asyncio.create_subprocess_exec("Xvfb", display, "-screen", "0", "1280x720x24", "-nolisten", "tcp",
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL) \
        if shutil.which("Xvfb") else None
    full = {**os.environ, **env, "SDL_AUDIODRIVER": "dummy"}
    if xvfb:
        full["DISPLAY"] = display
        full.pop("WAYLAND_DISPLAY", None)
    tail: list[str] = []
    first_error = ""
    proc = None
    try:
        await asyncio.sleep(1)
        proc = await asyncio.create_subprocess_exec(*argv, cwd=str(cwd), env=full, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                                                    start_new_session=True)
        assert proc.stdout is not None

        async def read() -> None:
            nonlocal first_error
            while line := await proc.stdout.readline():
                text = line.decode(errors="replace").strip()
                m = re.match(r"progress\s+([0-9.]+)\s*(.*)", text)
                if m:
                    job.update(progress=min(1.0, float(m.group(1))), **({"stage": m.group(2)} if m.group(2) else {}))
                elif (event := _json_line(text)) is not None:
                    # --progress-json kind: {"type":"progress","message","percent"},
                    # then {"type":"result","success","error"}.
                    if event.get("type") == "progress" and isinstance(event.get("percent"), (int, float)):
                        job.update(progress=min(1.0, max(0.0, event["percent"] / 100)),
                                   **({"stage": event["message"]} if event.get("message") else {}))
                    elif event.get("type") == "result" and event.get("error"):
                        reason = str(event["error"]).splitlines()[0][:500]
                        first_error = first_error or reason
                        tail[:] = (tail + [reason])[-5:]
                elif text:
                    first_error = first_error or first_port_error([text])
                    tail[:] = (tail + [text[:500]])[-5:]
            await proc.wait()

        try:
            await asyncio.wait_for(read(), limit)
        except TimeoutError:
            tail.append("it took too long")
            return -1, ([first_error] if first_error else []) + tail
        return proc.returncode or 0, ([first_error] if first_error else []) + tail
    finally:
        if proc and proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
        if xvfb and xvfb.returncode is None:
            xvfb.kill()
            await xvfb.wait()


def _json_line(text: str) -> dict | None:
    if not text.startswith("{"):
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def _crashes_at_start(argv: list[str], cwd: Path, seconds: float = 6) -> int:
    """Start a program off-screen for a few seconds: the signal that ended
    it (SIGILL: built for instructions this processor lacks), or 0."""
    display = f":{_free_display()}"
    xvfb = await asyncio.create_subprocess_exec("Xvfb", display, "-screen", "0", "1280x720x24", "-nolisten", "tcp",
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    env = {**os.environ, "DISPLAY": display, "SDL_AUDIODRIVER": "dummy"}
    env.pop("WAYLAND_DISPLAY", None)
    proc = None
    try:
        await asyncio.sleep(1)
        proc = await asyncio.create_subprocess_exec(*argv, cwd=str(cwd), env=env, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                                                    start_new_session=True)
        try:
            code = await asyncio.wait_for(proc.wait(), seconds)
            return -code if code < 0 else 0
        except TimeoutError:
            return 0
    finally:
        if proc and proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)    # some ignore a polite stop (R.E.L.I.V.E.)
            except ProcessLookupError:
                pass
            await proc.wait()
        if xvfb.returncode is None:
            xvfb.kill()
            await xvfb.wait()


async def _offscreen(argv: list[str], cwd: Path, seconds: float) -> None:
    """Run a program on a private, invisible display for a while (or until
    it ends), with no sound, then end it."""
    display = f":{_free_display()}"
    xvfb = await asyncio.create_subprocess_exec("Xvfb", display, "-screen", "0", "1280x720x24", "-nolisten", "tcp",
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    env = {**os.environ, "DISPLAY": display, "SDL_AUDIODRIVER": "dummy"}
    env.pop("WAYLAND_DISPLAY", None)
    proc = None
    try:
        await asyncio.sleep(1)
        proc = await asyncio.create_subprocess_exec(*argv, cwd=str(cwd), env=env, stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
        try:
            await asyncio.wait_for(proc.wait(), seconds)
        except TimeoutError:
            pass
    finally:
        for p in (proc, xvfb):
            if p and p.returncode is None:
                p.terminate()
                try:
                    await asyncio.wait_for(p.wait(), 5)
                except TimeoutError:
                    p.kill()


def _liked(entry: dict) -> tuple:
    good = (entry.get("recommended") or 0) + 0.5 * (entry.get("reportIssues") or 0)
    total = (entry.get("recommended") or 0) + (entry.get("reportIssues") or 0) + (entry.get("reportBroken") or 0)
    return (-(good + 1) / (total + 2), -total, entry["name"].casefold())


def pick_asset(assets: list[dict], pattern: str) -> dict | None:
    """The Linux x86-64 file: an AppImage first, then an archive."""
    linux = [a for a in assets if a.get("os") == "linux" and a.get("architecture") in ("x64", "universal", "unknown")]
    if pattern:
        try:
            matched = [a for a in linux if re.search(pattern, a["filename"], re.IGNORECASE)]
            linux = matched or linux
        except re.error:
            pass
    rank = {"appimage": 0, "zip": 1, "tar.gz": 2, "tar.xz": 2, "tar.bz2": 2, "tgz": 2}
    linux = [a for a in linux if not re.search(r"arm|aarch64|flatpak|\.deb$|\.rpm$", a["filename"], re.IGNORECASE)]
    return min(linux, key=lambda a: rank.get((a.get("format") or "").lower(), 5), default=None)


def find_executable(folder: Path, settings: dict) -> Path | None:
    """The program to start: the catalogue's choice (globs), else the one
    AppImage, else the one executable file at the top (or nested)."""
    files = [p for p in folder.rglob("*") if p.is_file()]
    for pattern in (settings.get("preferredExecutables") or {}).get("linux") or []:
        rx = re.compile(re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$", re.IGNORECASE)
        hits = sorted((p for p in files if rx.search(p.relative_to(folder).as_posix()) or rx.match(p.name)),
                      key=lambda p: len(p.parts))
        if hits:
            return hits[0]
    images = [p for p in files if p.suffix.lower() == ".appimage"]
    if len(images) == 1:
        return images[0]
    top = [p for p in folder.iterdir() if p.is_file() and _is_elf(p)]
    if len(top) == 1:
        return top[0]
    if not top:
        nested = [p for p in files if _is_elf(p)]
        if len(nested) == 1:
            return nested[0]
    return None


def _is_elf(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(4) == b"\x7fELF" and not path.name.endswith(".so") and ".so." not in path.name
    except OSError:
        return False


DISC_SHEETS = (".cue", ".gdi")


# In a port's own folder for a file: the library game it was found as.
FOUND = ".found"
SMALL = 128 << 20           # checked by checksum whatever its name
_NOT_THE_GAME = re.compile(r"(?<![a-z])(bios|firmware|keys?|upd|updates?|dlcs?|patch(es)?)(?![a-z])", re.IGNORECASE)


def _titled(path: Path, titles: list[str]) -> bool:
    """Named like one of these games, or in a folder that is."""
    from .emulation import clean_title
    names = [{"name": clean_title(path.name if path.is_dir() else path.stem)}, {"name": clean_title(path.parent.name)}]
    return any(best_match(t, names) for t in titles)


def _unzipped(path: Path, folder: Path) -> list[Path]:
    with zipfile.ZipFile(path) as zf:
        for member in zf.infolist():
            _inside(folder, member.filename)
        zf.extractall(folder)
    return sorted(p for p in folder.rglob("*") if p.is_file())


def _is_ps4_setup(entry: dict, setup: dict) -> bool:
    if str(setup.get("system") or "").lower() == "ps4":
        return True
    consoles = [str(c).lower() for c in (entry.get("consoles") or [])]
    return "ps4" in consoles


def _wants_raw_pkg(setup: dict) -> bool:
    """True only when a PS4 setup strictly wants a raw .pkg file, not unpacked files."""
    contains = [str(c).lower() for c in (setup.get("contains") or [])]
    if any("eboot.bin" in c for c in contains):
        return False
    exts = [e.lower().lstrip(".") for e in (setup.get("extensions") or [])]
    return exts == ["pkg"]


def _takes_zip(setup: dict) -> bool:
    """An arcade set, say: the zip is the file the port wants, not a wrapper."""
    return "zip" in [e.lower().lstrip(".") for e in setup.get("extensions") or []]


def _tracks(sheet: Path) -> list[Path]:
    """The track files a .cue or .gdi names, those beside it."""
    try:
        text = sheet.read_text(errors="replace")
    except OSError:
        return []
    names = re.findall(r'^\s*FILE\s+"([^"]+)"', text, re.MULTILINE | re.IGNORECASE) if sheet.suffix.lower() == ".cue" \
        else [line.split()[4].strip('"') for line in text.splitlines()[1:] if len(line.split()) >= 5]
    return [sheet.parent / Path(n).name for n in names if (sheet.parent / Path(n).name).is_file()]


_ADDON = re.compile(r"(?<![a-z])(upd|updates?|dlcs?|patch(es)?|mods?|hacks?|demos?|cheats?)(?![a-z])", re.IGNORECASE)
# A Switch title's id ends in 000; its updates' in 800, its DLC's in others.
_TITLE_ID = re.compile(r"\[(01[0-9a-f]{14})\]", re.IGNORECASE)


def _addon(path: Path) -> bool:
    """Named as an update, DLC or the like, by its own name or its folder's
    (RomM keeps them in update/, dlc/...)."""
    if title := _TITLE_ID.search(path.name):
        return not title.group(1).endswith("000")
    return bool(_ADDON.search(path.stem) or _ADDON.fullmatch(path.parent.name))


def _bytes(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _kinds(setup: dict) -> str:
    """".nsp or .xci", for a sentence."""
    exts = ["." + e.lower().lstrip(".") for e in setup.get("extensions") or []]
    return " or ".join([", ".join(exts[:-1]), exts[-1]] if len(exts) > 1 else exts) or "the kind of file it takes"


def pick_dump(files: list[Path], setup: dict, scratch: Path | None = None) -> tuple[Path | None, list[Path], str]:
    """Among files (a download's, a zip's), the copy the port takes: (its
    main file, the tracks that go with it, "") or (None, [], why not). A disc
    sheet counts when it or one of its tracks is an accepted dump."""
    why = ""
    hashed = bool(setup.get("accepted") or setup.get("crc32"))
    # A folder's game before its updates and DLC, which are the same kind of
    # file; the largest of what is left. (By checksum, the order is no matter.)
    for path in sorted(files, key=lambda p: (p.suffix.lower() not in DISC_SHEETS, _addon(p), -_bytes(p), p.name)):
        if not _right_kind(setup, path.name, loose=True):
            continue
        tracks = _tracks(path) if path.suffix.lower() in DISC_SHEETS else []
        candidate = _as_wanted(path, setup, scratch)
        ok, why = check_dump(candidate, setup)
        if not ok and tracks and hashed:
            ok = any(check_dump(t, setup)[0] for t in tracks)
        if ok:
            return candidate, tracks, ""
        if candidate != path:
            candidate.unlink(missing_ok=True)
    return None, [], why or "Nothing in it is the right kind of file" + (
        " (" + ", ".join("." + e for e in setup.get("extensions") or []) + ")." if setup.get("extensions") else ".")


def _right_kind(setup: dict, name: str, loose: bool = False) -> bool:
    exts = [e.lower().lstrip(".") for e in setup.get("extensions") or []]
    if not exts:
        return True
    suffix = Path(name).suffix.lower().lstrip(".")
    # A byte-swapped N64 dump becomes a .z64 once put in order; a zip is unpacked.
    alike = {"z64", "n64", "v64"}
    return suffix in exts or (suffix in alike and bool(alike & set(exts))) or (not loose and suffix == "zip")


def _suffix(path: Path, setup: dict) -> str:
    exts = [e.lower().lstrip(".") for e in setup.get("extensions") or []]
    suffix = path.suffix.lower()
    if suffix.lstrip(".") in {"n64", "v64"} and "z64" in exts:
        return ".z64"
    return suffix or ("." + exts[0] if exts else "")


def _as_wanted(path: Path, setup: dict, scratch: Path | None = None) -> Path:
    """An N64 dump in the order the port's hashes are of (big-endian .z64):
    a converted copy (in ``scratch``, else beside it), or the file itself."""
    try:
        with open(path, "rb") as fh:
            width = _N64_MAGIC.get(fh.read(4))
        if width is None or path.stat().st_size > (128 << 20):
            return path
    except OSError:
        return path
    data = path.read_bytes()
    out = bytearray(data)
    for i in range(width):
        out[i::width] = data[width - 1 - i::width]
    converted = (scratch or path.parent) / (path.stem + ".converted.z64")
    converted.write_bytes(bytes(out))
    return converted


def check_dump(path: Path, setup: dict) -> tuple[bool, str]:
    """Whether a file is one of the dumps the port accepts; if not, why."""
    accepted = setup.get("accepted") or []
    crcs = {c["value"].lower().zfill(8) for c in setup.get("crc32") or []}
    if not accepted and not crcs:
        return _right_kind(setup, path.name, loose=True), "It is not the right kind of file."
    sha1, sha256, crc = hashlib.sha1(), hashlib.sha256(), 0
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            sha1.update(chunk)
            sha256.update(chunk)
            crc = zlib.crc32(chunk, crc)
    have = {"sha1": sha1.hexdigest(), "sha256": sha256.hexdigest()}
    if any(have.get(d.get("algo"), "") == d["value"].lower() for d in accepted) or f"{crc:08x}" in crcs:
        return True, ""
    versions = [d.get("label") for d in accepted if d.get("label")]
    return False, ("It is a different version of the game. It takes: " + ", ".join(versions) + "."
                   if versions else "It is not a copy this port takes (its checksum differs).")


def _same(a: Path, b: Path) -> bool:
    return a.stat().st_size == b.stat().st_size and _sha1(a) == _sha1(b)


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _root(setup: dict, folder: Path) -> Path:
    home = Path.home()
    return {"data": Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share"),
            "localData": Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share"),
            "config": Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")}.get(setup.get("root", "app"), folder)


def _inside(folder: Path, rel: str) -> Path:
    target = (folder / rel).resolve()
    if not target.is_relative_to(folder.resolve()):
        raise ProviderError("The catalogue named a file outside the port's folder.")
    return target


def _show_roms(folder: Path, state: dict) -> dict:
    """An install from RC3 or before: its game files go from the hidden
    folder to the plain one, and the state with them. The old name stays as a
    link, for a path the port itself has saved. Each step can be the last one
    done (a power cut): the next start carries on. A drive that has no links
    keeps the old folder."""
    old, new = folder / OLD_ROMS, folder / ROMS
    try:
        if old.is_dir() and not old.is_symlink():
            if os.path.lexists(new):
                return state
            trial = folder / ".mudos-link"
            trial.unlink(missing_ok=True)
            trial.symlink_to(ROMS)
            old.rename(new)
            trial.rename(old)
        elif new.is_dir() and not os.path.lexists(old) and (folder / ".mudos-link").is_symlink():
            (folder / ".mudos-link").rename(old)
        if not old.is_symlink():
            return state
        pairs = [(str(old), str(new))]
        for group in sorted(p for p in new.iterdir() if p.is_dir() and not p.is_symlink()):
            hidden, shown = group / ".mudos-fetch", group / "files"
            if hidden.is_dir() and not hidden.is_symlink() and not os.path.lexists(shown):
                hidden.rename(shown)
            if shown.is_dir() and not os.path.lexists(hidden) and str(old / group.name / ".mudos-fetch") in json.dumps(state, ensure_ascii=False):
                hidden.symlink_to("files")
            if hidden.is_symlink():
                pairs.insert(0, (str(old / group.name / ".mudos-fetch"), str(shown)))
        moved = {**state, **{k: _rewrite_paths(state[k], pairs) for k in ("launch", "start", "games") if k in state}}
        if moved != state:
            _write_state(folder, moved)
        return moved
    except OSError as err:
        log.info("%s: its game files stay in %s: %s", folder.name, OLD_ROMS, err)
        return state


def _read_state(folder: Path) -> dict | None:
    try:
        return json.loads((folder / STATE).read_text())
    except (OSError, ValueError):
        return None


def _write_state(folder: Path, state: dict) -> None:
    (folder / STATE).write_text(json.dumps(state))


def _merge(src: Path, dest: Path) -> None:
    for path in src.rglob("*"):
        target = dest / path.relative_to(src)
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, target)


def _data_roots() -> list[Path]:
    home = Path.home()
    return [Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share"),
            Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")]


def _archives_since(roots: list[Path], since: float) -> dict[str, int]:
    """Game archives (.o2r, .otr) written since ``since``: {path: size}. The
    data folders are looked at two levels deep (their own folder per app)."""
    found = {}
    for root in roots:
        pattern = "**/*" if root.name not in (".local", "share", ".config") else "*/*"
        for path in root.glob(pattern) if root.is_dir() else []:
            try:
                if path.suffix.lower() in (".o2r", ".otr") and path.stat().st_mtime >= since - 1:
                    found[str(path)] = path.stat().st_size
            except OSError:
                continue
    return found


def _free_display() -> int:
    for n in range(90, 120):
        if not Path(f"/tmp/.X11-unix/X{n}").exists() and not Path(f"/tmp/.X{n}-lock").exists():
            return n
    raise ProviderError("No free off-screen display for the first-run setup.")


# ---- downloads --------------------------------------------------------------------------------
def _download(url: str, dest: Path, job, sha256: str) -> None:
    token = job.run_token() if hasattr(job, "run_token") else None
    with file_lock(dest):
        _download_locked(url, dest, job, sha256, token)


def _download_locked(url: str, dest: Path, job, sha256: str, token) -> None:
    """Paused, it stops before its next piece (job.check_stop)."""
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0) or job.total or 0
        done = 0
        while chunk := response.read(1 << 20):
            if token is not None:
                job.check_stop(token)
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            job.update(downloaded=done, total=total, progress=done / total if total else -1)
    if digest.hexdigest().lower() != sha256.lower():
        dest.unlink(missing_ok=True)
        raise ProviderError("The download is not the file the catalogue verified (its checksum differs). "
                            "Try again later.")


def _unpack(archive: Path, dest: Path) -> None:
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                _inside(dest, member.filename)
            zf.extractall(dest)
            for member in zf.infolist():          # zip keeps Unix modes in the high bits
                mode = member.external_attr >> 16
                if mode & 0o111:
                    (dest / member.filename).chmod(mode & 0o777)
    elif re.search(r"\.tar(\.\w+)?$|\.tgz$", name):
        with tarfile.open(archive) as tf:
            tf.extractall(dest, filter="data")
    elif name.endswith(".deb"):
        _unpack_deb(archive, dest)
    else:
        archive.chmod(0o755)  # AppImage or bare binary: keep as-is
        return
    archive.unlink()
    entries = list(dest.iterdir())
    # Flatten a single top-level directory, the common release layout.
    if len(entries) == 1 and entries[0].is_dir():
        # Out of the way first: it may hold a file of its own name
        # (opengorky/opengorky).
        inner = entries[0].rename(entries[0].with_name(entries[0].name + ".mudos-flatten"))
        for child in inner.iterdir():
            child.rename(dest / child.name)
        inner.rmdir()
    # A zip that only wraps a tarball (keeps Unix permissions) or a Debian
    # package: unpack that too.
    elif len(entries) == 1 and re.search(r"\.tar(\.\w+)?$|\.tgz$|\.deb$", entries[0].name.lower()):
        _unpack(entries[0], dest)


def _unpack_deb(archive: Path, dest: Path) -> None:
    """A Debian package's files (its data.tar), as installed under /."""
    with open(archive, "rb") as fh:
        if fh.read(8) != b"!<arch>\n":
            raise ProviderError("The download is not a package that can be opened.")
        while len(header := fh.read(60)) == 60:
            member, size = header[:16].decode(errors="replace").strip().rstrip("/"), int(header[48:58])
            data = fh.read(size)
            if size % 2:
                fh.read(1)
            if member.startswith("data.tar"):
                with tarfile.open(fileobj=io.BytesIO(data)) as tf:
                    tf.extractall(dest, filter="data")
                return
    raise ProviderError("The package has no files in it.")


def _clear_appimage_extractions() -> None:
    """AppImages here run extracted (APPIMAGE_EXTRACT_AND_RUN) into /tmp, which
    is memory; a game that is stopped rather than quit leaves its copy behind.
    Only one game runs at a time, so before the next starts, none is in use."""
    tmp = Path(os.environ.get("TMPDIR") or "/tmp")
    for path in tmp.glob("appimage_extracted_*"):
        try:
            if path.is_dir() and path.stat().st_uid == os.getuid():
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            continue


def _clear_keeping_parts(folder: Path) -> None:
    """Empty a fetch folder except for partial downloads (``*.part`` and their
    ``.part.tag``), which the next try resumes from."""
    if not folder.is_dir():
        return
    for item in folder.iterdir():
        if item.is_file() and item.name.endswith((".part", ".part.tag")):
            continue
        shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)
