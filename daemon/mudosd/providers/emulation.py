"""Emulated systems. Every ROM in ``~/Games/roms/<system>/`` is a game.

Systems are recipes (``recipes/systems/*.toml``): file extensions, the libretro
thumbnail set, the emulator (a RetroArch core from the system packages, or a
Flathub emulator with a seeded configuration) and the BIOS files it needs.

The player never picks files: anything put in the Inbox (from a phone, the
companion page or a USB stick) is sorted here. Files in ``Inbox/<system>/`` go
to that system; otherwise by extension, by looking inside zips, and by reading
disc headers (PS1/PS2/PSP/GameCube/Wii/Sega). BIOS files are recognised by hash
(or anything in ``Inbox/bios/``) and go to ``~/Games/bios``. What cannot be
identified stays in the Inbox.
"""

from __future__ import annotations

import asyncio
import configparser
import functools
import hashlib
import io
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from .. import emulator_mods, emulator_settings, flatpak_layers, integrity, native_emulators, procutil, recipes, retroarch_live
from ..recipes import Requirement
from ..achievements import ra_login
from ..seed_accounts import write_private
from .base import LaunchSpec, Provider, ProviderError

log = logging.getLogger("mudosd.emulation")

CORES = Path(os.environ.get("MUDOS_LIBRETRO_CORES") or "/usr/lib/libretro")

# Core options Mudos needs, by core: written into RetroArch's own per-core
# options file (config/<Core>/<Core>.opt) before the core starts, leaving the
# player's other options alone. Flycast keeps one memory card shared by every
# Dreamcast game in the BIOS folder by default, which save sync can't see or
# split per game: one card per game, beside its other saves (A1 is where
# games save).
CORE_OPTIONS: dict[str, tuple[str, dict[str, str]]] = {
    "flycast": ("Flycast", {"reicast_per_content_vmus": "VMU A1"}),
}


def retroarch_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "retroarch"


def set_core_options(core: str, home: Path | None = None, overrides: dict | None = None) -> None:
    """Make RetroArch's options file for `core` hold CORE_OPTIONS[core]."""
    if core not in CORE_OPTIONS and not overrides:
        return
    folder, defaults = CORE_OPTIONS.get(core, (next(iter(overrides or {}), ""), {}))
    wanted = defaults | (overrides or {}).get(folder, {})
    path = (home or retroarch_home()) / "config" / folder / f"{folder}.opt"
    try:
        lines = path.read_text().splitlines()
    except OSError:
        lines = []
    seen, out = set(), []
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if key in wanted:
            seen.add(key)
            line = f'{key} = "{wanted[key]}"'
        out.append(line)
    out += [f'{k} = "{v}"' for k, v in wanted.items() if k not in seen]
    text = "\n".join(out) + "\n"
    if not path.exists() or path.read_text() != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def adopt_shared_vmu(bios: Path, saves: Path, rom: Path) -> None:
    """A game's first per-game memory card starts as a copy of the shared one
    (bios/dc/vmu_save_A1.bin), so saves made before cards were per game are
    still there. A card holds many games' saves; the others do no harm.
    Flycast names a game's card after the disc's product code
    (MK-51035.A1.bin) and renames one named after the file to that: any
    card already in the game's save folder means it has one."""
    shared = bios / "dc" / "vmu_save_A1.bin"
    folder = saves / rom.parent.name
    mine = folder / f"{rom.stem}.A1.bin"
    has_card = folder.is_dir() and any(p.name.upper().endswith(".A1.BIN") for p in folder.iterdir())
    if shared.is_file() and not has_card:
        mine.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(shared, mine)
        log.info("memory card for %s started from the shared one", rom.stem)
THUMBS = "https://thumbnails.libretro.com/{system}/{kind}/{name}.png"
# Disc images whose system can only be told from their contents.
DISC_EXTENSIONS = {"iso", "bin", "cue", "img", "chd", "gdi", "cdi", "m3u", "cso"}
# Lists that reference other files (which then are not games of their own).
PLAYLISTS = {"cue", "gdi", "m3u"}


@dataclass
class System:
    id: str
    title: str
    libretro: str
    extensions: list[str]
    aliases: list[str]
    emulator: dict
    bios: list[Requirement] = field(default_factory=list)
    #: where in the BIOS folder this system's emulator looks for firmware
    firmware_dir: str = ""
    firmware_zip: bool = False   # firmware comes as a zip to unpack (Switch)
    released: str = ""           # first launch, YYYY-MM-DD: systems are listed newest first

    def firmware_path(self, bios_root: Path, file_name: str) -> Path:
        """Where a firmware file for this system belongs: a known BIOS entry's
        destination when the name matches, else the system's firmware folder."""
        name = Path(file_name).name
        for req in self.bios:
            if Path(req.dest).name.lower() == name.lower():
                return bios_root / req.dest
        return bios_root / self.firmware_dir / name

    @property
    def core(self) -> str:
        """The libretro core: the first installed of the recipe's choices."""
        cores = self.emulator.get("core", "")
        cores = [cores] if isinstance(cores, str) else list(cores)
        for core in cores:
            if (CORES / f"{core}_libretro.so").is_file():
                return core
        return cores[0] if cores else ""

    @property
    def flatpak(self) -> str:
        return self.emulator.get("flatpak", "")

    @property
    def kyty(self) -> bool:
        """Played by KytyPS5-Native (the kyty_ps5 provider), not an emulator here."""
        return bool(self.emulator.get("kyty"))


# What players call them, where it is not the title; and what plays each core's games.
SHORT = {"ps2": "PS2", "psx": "PS1", "ps3": "PS3", "ps4": "PS4", "ps5": "PS5", "psvita": "PS Vita", "nds": "Nintendo DS",
         "switch": "Switch", "switch2": "Switch 2", "3ds": "Nintendo 3DS", "genesis": "Mega Drive", "segacd": "Mega-CD",
         "pcengine": "PC Engine"}
EMULATORS = {"snes9x": "Snes9x", "dolphin": "Dolphin", "flycast": "Flycast", "ppsspp": "PPSSPP", "mgba": "mGBA",
             "mesen": "Mesen", "melonds": "melonDS", "mupen64plus_next": "Mupen64Plus", "mednafen_psx_hw": "Beetle PSX",
             "gambatte": "Gambatte", "genesis_plus_gx": "Genesis Plus GX", "picodrive": "PicoDrive", "kronos": "Kronos",
             "mednafen_pce_fast": "Beetle PCE", "mednafen_supergrafx": "Beetle SuperGrafx", "fbneo": "FinalBurn Neo",
             "mame": "MAME", "org.azahar_emu.Azahar": "Azahar", "net.rpcs3.RPCS3": "RPCS3", "net.pcsx2.PCSX2": "PCSX2",
             "io.github.stella_emu.Stella": "Stella", "info.cemu.Cemu": "Cemu", "dev.eden_emu.eden": "Eden",
             "xbox": "xemu", "ps4": "shadPS4", "psvita": "Vita3K", "xbox360": "Xenia", "switch2": "Lichii", "ps5": "KytyPS5"}


@functools.lru_cache(maxsize=1)
def played_with() -> dict[str, tuple[str, str]]:
    """{system id: (what it is called for short, its emulator's name)}."""
    return {s.id: (SHORT.get(s.id, s.title), EMULATORS.get(s.flatpak or s.core or s.id, "")) for s in load_systems().values()}


def load_systems() -> dict[str, System]:
    systems: dict[str, System] = {}
    for base in recipes.recipe_dirs():
        for path in sorted((base / "systems").glob("*.toml")):
            try:
                data = tomllib.loads(path.read_text())
                bios = [Requirement(**b) for b in data.get("bios", [])]
                systems.setdefault(data["id"], System(
                    id=data["id"], title=data["title"], libretro=data.get("libretro", ""),
                    extensions=[e.lower() for e in data.get("extensions", [])],
                    aliases=[a.lower() for a in data.get("aliases", [])],
                    emulator=data.get("emulator", {}), bios=bios,
                    firmware_dir=data.get("firmware_dir", ""),
                    firmware_zip=bool(data.get("firmware_zip", False)),
                    released=str(data.get("released", ""))))
            except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as err:
                log.error("ignoring bad system %s: %s", path, err)
    return systems


class EmulationProvider(Provider):
    id = "emulation"
    name = "This console"   # ROMs already here (from the Inbox)
    kind = "system"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.systems: dict[str, System] = {}
        self._runs: bool | None = None

    # Always available: ROMs are listed (and the Inbox sorted) even while an
    # emulator is missing; each game says whether it can run.
    async def _retroarch_runs(self) -> bool:
        if self._runs is None:
            if not shutil.which("retroarch"):
                return False  # not cached: it may be installed later
            # A RetroArch newer than the rest of the system (partial upgrade)
            # cannot even start; treat it as missing rather than fail launches.
            try:
                await procutil.run(["retroarch", "--version"], timeout=20)
                self._runs = True
            except procutil.CommandError as err:
                log.warning("retroarch does not run: %s", err)
                self._runs = False
        return self._runs

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        self.systems = load_systems()
        await asyncio.to_thread(self.sort_inbox)
        flatpaks = await self._installed_flatpaks()
        retroarch = await self._retroarch_runs()
        storage = getattr(self.ctx, "storage", None)
        roms_roots = storage.roms_roots() if storage else [self.ctx.paths.roms]
        seen_keys: set[str] = set()
        entries = []
        for roms_root in roms_roots:
            for system in self.systems.values():
                folder = roms_root / system.id
                if not folder.is_dir():
                    continue
                ready = self._emulator_ready(system, flatpaks, retroarch)
                missing = self._missing_bios(system)
                for rom in _games_in(folder):
                    if not _nameable(rom):
                        log.warning("left out: a file in roms/%s whose name is not text (%r)", system.id, rom.name)
                        continue
                    if (system.emulator.get("boot") or "launch_extensions" in system.emulator) and not (
                            boot_file(system, rom) or rom.suffix.lower().lstrip(".") in launch_extensions(system)):
                        continue
                    rel = rom.relative_to(folder).as_posix()
                    key = f"{system.id}/{_short_hash(rel)}"
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    entries.append({
                        "key": key,
                        "title": clean_title(rom.stem),
                        "platform": system.id,
                        "installed": ready,
                        "install_path": str(rom),
                        "install_size": _size_of(rom),
                        "art": _thumbnails(system, rom.stem),
                        "extra": {"system": system.id, "rom": rel, "missing": missing,
                                  "source": system.title},
                    })
        return entries

    def _emulator_ready(self, system: System, flatpaks: set[str], retroarch: bool) -> bool:
        if system.kyty:
            kyty = self._kyty()
            return bool(kyty and self.ctx.profile == "bc250" and kyty.exe)
        if system.flatpak:
            return system.flatpak in flatpaks
        if system.emulator.get("native"):
            return native_emulators.binary(self.ctx.paths, system).is_file()
        return retroarch and (CORES / f"{system.core}_libretro.so").is_file()

    async def _installed_flatpaks(self) -> set[str]:
        if not any(s.flatpak for s in self.systems.values()) or not shutil.which("flatpak"):
            return set()
        try:
            out = await procutil.run(["flatpak", "list", "--user", "--app", "--columns=application"])
        except procutil.CommandError:
            return set()
        return {line.strip() for line in out.splitlines() if line.strip()}

    def missing_bios(self, system: System) -> list[str]:
        return self._missing_bios(system)

    def _bios_from_disc(self, system: System, rom: Path) -> None:
        """A PS3 disc carries the system software it needs (PS3_UPDATE/PS3UPDAT.PUP):
        with none installed, the game's own copy is used rather than asking."""
        rule = system.emulator.get("firmware_install")
        if not rule:
            return
        want = Path(rule["file"].replace("{bios}", str(self.ctx.paths.bios)))
        if want.is_file():
            return
        for folder in [rom.parent, *rom.parents][:4]:
            disc = next((p for p in (folder / "PS3_UPDATE" / want.name, folder / "ps3_update" / want.name.lower())
                         if p.is_file()), None)
            if disc is not None and disc.stat().st_size > 1 << 20:
                try:
                    want.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(disc, want.with_suffix(".part"))
                    want.with_suffix(".part").replace(want)
                    log.info("%s: system software from the game's disc (%s)", system.id, disc)
                except OSError as err:
                    log.warning("could not copy %s: %s", disc, err)
                return

    def _missing_bios(self, system: System) -> list[str]:
        """Names of BIOS files the player still has to supply (one per group)."""
        bios = self.ctx.paths.bios
        missing, groups = [], {}
        for req in system.bios:
            if getattr(req, "optional", False):
                continue
            present = (bios / req.dest).is_file()
            if req.group:
                groups.setdefault(req.group, []).append((req, present))
            elif not present:
                missing.append(req.name)
        for members in groups.values():
            if not any(present for _, present in members):
                missing.append(" or ".join(r.name for r, _ in members))
        return missing

    # ---- inbox -------------------------------------------------------------
    def sort_inbox(self) -> None:
        """Move ROMs and BIOS files out of the Inbox to where they belong."""
        inbox = self.ctx.paths.inbox
        if not inbox.is_dir():
            return
        known_bios = {}
        for system in self.systems.values():
            for req in system.bios:
                name = Path(req.dest).name.lower()
                known_bios[f"name:{system.id}/{name}"] = req.dest
                for digest in req.md5 + req.sha1:
                    known_bios[digest.lower()] = req.dest
                if not (req.md5 or req.sha1):   # per-console files (Switch keys): by name
                    known_bios.setdefault(f"name:{name}", req.dest)
        files = sorted(p for p in inbox.rglob("*") if p.is_file() and not p.name.startswith(".")
                       and p.relative_to(inbox).parts[0].casefold() != "mods")
        # Tracks referenced by a .cue/.gdi/.m3u travel with that file only.
        moved: set[Path] = {ref for p in files for ref in _own_files(p, inbox)}
        for path in files:
            if path in moved or not path.exists():
                continue
            rel = path.relative_to(inbox)
            nested_bios = len(rel.parts) > 2 and rel.parts[0].lower() == "bios"
            named_system = self._system_for_hint(rel.parts[1].lower()) if nested_bios else None
            if nested_bios and named_system and named_system.firmware_zip and path.suffix.lower() == ".zip":
                if self._unpack_firmware_zip(path, named_system):
                    moved.add(path)
                continue
            try:
                group = self._route(path, inbox, known_bios)
            except OSError as err:
                log.info("cannot read %s: %s", path.name, err)
                continue
            if not group:
                continue
            dest_dir, members = group
            if nested_bios and named_system and len(members) == 1 and isinstance(members[0], tuple):
                src, target = members[0]
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(target))
                except OSError as err:
                    log.warning("inbox: %r stays: %s", src.name, err)
                    continue
                moved.add(src)
                log.info("inbox: %s -> %s", src.name, target)
                continue
            places = {m: dest_dir / m.name for m in members}
            if path in members and len(members) > 1:
                # A disc sheet and its files keep their places beside each
                # other, and go together or not at all; the sheet last.
                if any(path.parent not in m.parents for m in members):
                    log.info("inbox: %r stays: it uses files of another folder", path.name)
                    continue
                places = {m: dest_dir / m.relative_to(path.parent) for m in [*members[1:], path]}
                if any(t.exists() for t in places.values()):
                    log.info("inbox: %r stays: some of its files are there already", path.name)
                    continue
            replace_bios = nested_bios and self.ctx.paths.bios in dest_dir.parents or (
                nested_bios and dest_dir == self.ctx.paths.bios)
            for member, target in places.items():
                if target.exists() and not replace_bios:
                    continue
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(member), str(target))
                except OSError as err:      # a full disk, no permission: the other games still list
                    log.warning("inbox: %r stays: %s", member.name, err)
                    break
                moved.add(member)
                log.info("inbox: %s -> %s", member.name, target.parent)

    def _unpack_firmware_zip(self, path: Path, system: System) -> bool:
        """Safely unpack an explicitly declared firmware zip (e.g. Switch/Switch 2)
        into bios/<firmware_dir>/, flattening member paths and recording .mudos-firmware."""
        fw_rel = system.firmware_dir or system.id
        dest_dir = self.ctx.paths.bios / fw_rel
        dest_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix="fw-", dir=dest_dir.parent) as tmp:
                stage = Path(tmp) / "fw"
                stage.mkdir()
                with zipfile.ZipFile(path) as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        if stat.S_ISLNK(info.external_attr >> 16):
                            raise ValueError(f"refusing symlink member {info.filename!r}")
                        member_path = Path(info.filename)
                        if member_path.is_absolute() or ".." in member_path.parts:
                            raise ValueError(f"refusing unsafe member {info.filename!r}")
                        name = member_path.name
                        if not name or name in (".", ".."):
                            continue
                        with zf.open(info) as src, open(stage / name, "wb") as out:
                            shutil.copyfileobj(src, out)
                dest_dir.mkdir(parents=True, exist_ok=True)
                # Clear stale .nca files only after the new archive has unpacked cleanly.
                for old in list(dest_dir.iterdir()):
                    if old.is_file() and old.name.lower().endswith(".nca"):
                        old.unlink(missing_ok=True)
                count = 0
                for item in stage.iterdir():
                    if item.is_file():
                        shutil.move(str(item), str(dest_dir / item.name))
                        count += 1
                (dest_dir / ".mudos-firmware").write_text(path.name + "\n")
            path.unlink(missing_ok=True)
            log.info("inbox: unpacked firmware %s (%d files) -> %s", path.name, count, dest_dir)
            return True
        except (OSError, ValueError, zipfile.BadZipFile) as err:
            log.warning("inbox: firmware zip %r stays: %s", path.name, err)
            return False

    def _route(self, path: Path, inbox: Path, known_bios: dict) -> tuple[Path, list] | None:
        rel = path.relative_to(inbox)
        hint = rel.parts[0].lower() if len(rel.parts) > 1 else ""
        ext = path.suffix.lower().lstrip(".")
        bios_dir = self.ctx.paths.bios
        nested_bios = hint == "bios" and len(rel.parts) > 2
        named_system = self._system_for_hint(rel.parts[1].lower() if nested_bios else hint)
        if nested_bios and named_system:
            low = path.name.lower()
            undup = _undup(path.name).lower()
            dest = (known_bios.get(f"name:{named_system.id}/{low}")
                    or known_bios.get(f"name:{named_system.id}/{undup}"))
            if not dest and path.stat().st_size <= 64 << 20 and ext not in PLAYLISTS:
                md5, sha1 = _digests(path)
                for req in named_system.bios:
                    if md5 in {d.lower() for d in req.md5} or sha1 in {d.lower() for d in req.sha1}:
                        dest = req.dest
                        break
            if dest:
                target = bios_dir / dest
                return target.parent, [(path, target)]
            # Explicitly scoped BIOS/firmware file: never fall through to another system's name map.
            fw_base = named_system.firmware_dir or named_system.id
            return bios_dir.joinpath(fw_base, *rel.parts[2:-1]), [path]
        specific_name = f"name:{named_system.id}/{path.name.lower()}" if named_system else ""
        if dest := known_bios.get(specific_name) or known_bios.get("name:" + path.name.lower()) or \
                known_bios.get("name:" + _undup(path.name).lower()):
            target = bios_dir / dest
            return target.parent, [path] if path.name == target.name else _renamed(path, target)
        if hint == "bios":
            return bios_dir.joinpath(*rel.parts[1:-1]), [path]
        for system in self.systems.values():
            keys = system.emulator.get("key_files") or {}
            if keys.get("ext") and ext == keys["ext"].lower():
                return bios_dir / keys["dir"], [path]
        if path.stat().st_size <= 64 << 20 and ext not in PLAYLISTS:
            md5, sha1 = _digests(path)
            if dest := known_bios.get(md5) or known_bios.get(sha1):
                target = bios_dir / dest
                return target.parent, [path] if path.name == target.name else _renamed(path, target)
        system = self._system_for_hint(hint) or self._identify(path, ext)
        if not system:
            return None
        members = [path] + [p for p in _own_files(path, inbox) if p.exists()]
        dest_dir = self.ctx.paths.roms / system.id
        if system.emulator.get("inbox_tree") and named_system is system:
            dest_dir = dest_dir.joinpath(*rel.parts[1:-1])
        return dest_dir, members

    def _system_for_hint(self, hint: str) -> System | None:
        if not hint:
            return None
        for system in self.systems.values():
            if hint == system.id or hint in system.aliases:
                return system
        return None

    def _identify(self, path: Path, ext: str) -> System | None:
        if ext == "zip":
            if _is_switch_firmware_zip(path):
                return None
            inner = _zip_extension(path)
            return self._by_extension(inner) if inner else None
        if ext == "cue":
            first = next(iter(_referenced(path)), None)
            return self._by_id(identify_disc(first)) if first and first.exists() else None
        if ext in ("iso", "bin", "img", "cso", "gcm"):
            if found := self._by_id(identify_disc(path)):
                return found
        if ext in DISC_EXTENSIONS - {"gdi", "cdi", "cso"}:
            return None  # ambiguous and unreadable here (e.g. chd): needs Inbox/<system>/
        return self._by_extension(ext)

    def _by_extension(self, ext: str) -> System | None:
        matches = [s for s in self.systems.values() if ext in s.extensions]
        return matches[0] if len(matches) == 1 else None

    def _by_id(self, system_id: str | None) -> System | None:
        return self.systems.get(system_id or "")

    # ---- lifecycle ---------------------------------------------------------
    def _system(self, game: dict) -> System:
        if not self.systems:
            self.systems = load_systems()
        try:
            return self.systems[game["extra"]["system"]]
        except KeyError:
            raise ProviderError(f"{game['title']}: unknown system") from None

    async def install(self, game: dict, job) -> None:
        """Installing an emulated game means getting its emulator."""
        system = self._system(game)
        if system.kyty:
            kyty = self._kyty()
            ready, why = await kyty.available() if kyty else (False, "Native PS5 emulation is not part of this console")
            if not ready:
                raise ProviderError(f"{game['title']}: {why}.")
            return
        if system.emulator.get("native"):
            await native_emulators.install(self.ctx.paths, system, job)
            return
        if not system.flatpak:
            self._runs = None  # look again: the system may have been updated since
            if await self._retroarch_runs() and (CORES / f"{system.core}_libretro.so").is_file():
                return
            raise ProviderError(f"The {system.title} emulator is missing or out of date; "
                                "the console needs a system update.")
        job.update(stage="Downloading emulator", progress=-1, force=True)

        def on_line(line: str) -> None:
            if (value := procutil.percent(line)) is not None:
                job.update(progress=value)

        await procutil.stream(["flatpak", "install", "--user", "--noninteractive", "-y",
                               "flathub", system.flatpak], on_line)
        await flatpak_layers.ensure_mangohud(system.flatpak)   # the performance overlay

    async def uninstall(self, game: dict) -> None:
        rom = Path(game["install_path"]) if game.get("install_path") else (self.ctx.paths.roms / game["extra"]["system"] / game["extra"]["rom"])
        own = _own_files(rom, rom.parent)
        shared = _used_by_others(rom, own)      # a disc another playlist plays too stays
        ports = getattr(getattr(self.ctx, "library", None), "providers", {}).get("ports")
        if ports is not None and rom.is_file():
            await asyncio.to_thread(ports.copy_removed, rom)
        for path in [*(p for p in own if p not in shared), rom]:
            path.unlink(missing_ok=True)

    async def launch(self, game: dict) -> LaunchSpec:
        system = self._system(game)
        rom = Path(game["install_path"]) if game.get("install_path") and Path(game["install_path"]).exists() else (self.ctx.paths.roms / system.id / game["extra"]["rom"])
        if not rom.exists():
            raise ProviderError(f"{game['title']} is no longer in the library")
        if system.kyty:
            return await self._kyty().launch_file(rom, game["id"])
        await self.prefetch_pads(system)
        return self.launch_rom(system, rom, game["title"], game["id"])

    async def prefetch_pads(self, system: System) -> None:
        """Probe the pads this system's config needs in a thread, before
        launch_rom: the SDL probe is a process with a 5-10 s timeout, and run
        there it froze the daemon (P2-31). launch_rom then reads the result."""
        flatpak, native = system.flatpak or "", bool(system.emulator.get("native"))
        pads = (system.id in ("wiiu", "3ds", "switch2") or flatpak == "dev.eden_emu.eden"
                or (system.id in NINTENDO_LABELS and not flatpak and not native and self._by_name()))
        names = flatpak == "net.rpcs3.RPCS3"
        if pads:
            _remember_pads("pads", await asyncio.to_thread(_probe_gamepads_now))
        if names:
            _remember_pads("names", await asyncio.to_thread(_pad_names_now))

    def _kyty(self):
        """The KytyPS5-Native provider, when this console has it."""
        library = getattr(self.ctx, "library", None)
        return (getattr(library, "providers", None) or {}).get("kyty_ps5")

    def system_for(self, *names: str) -> System | None:
        """The system a platform name (id or alias, e.g. RomM's slug) refers to."""
        if not self.systems:
            self.systems = load_systems()
        for name in names:
            name = (name or "").lower()
            for system in self.systems.values():
                if name == system.id or name in system.aliases:
                    return system
        return None

    def launch_rom(self, system: System, rom: Path, title: str = "", game_id: str = "") -> LaunchSpec:
        """Start any ROM file (ours or another provider's) in the system's emulator."""
        if "launch_extensions" in system.emulator and not (
                boot_file(system, rom) or rom.suffix.lower().lstrip(".") in launch_extensions(system)):
            raise ProviderError(f"{title or rom.stem} is not in a playable {system.title} format.")
        self._bios_from_disc(system, rom)
        if missing := self._missing_bios(system):
            raise ProviderError("Needs " + ", ".join(missing)
                                + ". Add it to the Inbox from your phone or a USB stick.")
        if rom.is_file() and (damaged := integrity.check_file(rom)):
            raise ProviderError(f"{title or rom.stem} cannot start: {damaged}. The file was cut short "
                                f"when it was copied. Replace it with a complete copy, then start it again.")
        keys = system.emulator.get("key_files")
        if keys:
            problem, key_file = disc_key_problem(rom, self.ctx.paths.bios / keys["dir"])
            if problem:
                raise ProviderError(ps3_key_message(problem, title or rom.stem, rom.stem, key_file,
                                                    "start it again"))
        rows = emulator_settings.settings(self.ctx.paths, system.id, game_id) if game_id else []
        values = emulator_settings.choice_values(rows)
        spec = self._launch_rom_configured(system, rom, emulator_settings.sections_for_values(system.id, values))
        if game_id and (mods := getattr(self.ctx, "mods", None)) is not None:
            patch, overlays = mods.emulator_profile(game_id)
            try:
                if patch:
                    if system.id not in emulator_mods.PATCH_SYSTEMS or not system.core:
                        raise ValueError("The selected emulator cannot apply this ROM patch.")
                    spec.argv.insert(-1, emulator_mods.patch_arg(patch, rom, system.extensions))
                if overlays:
                    self._mount_mod_packs(system, rom, spec, overlays)
            except (OSError, ValueError, zipfile.BadZipFile) as err:
                raise ProviderError(f"Could not apply mods for {title or rom.stem}: {err}") from err
        spec.option_system = system.id
        spec.option_values = values
        return spec

    def _mount_mod_packs(self, system: System, rom: Path, spec: LaunchSpec, packs: list[Path]) -> None:
        bwrap = shutil.which("bwrap")
        if not bwrap or any(not path.is_dir() for path in packs):
            raise ValueError("Check that the mod files and bubblewrap are installed.")
        mount = [bwrap, "--dev-bind", "/", "/"]
        if system.flatpak and (relative := emulator_mods.CONTENT_ROOTS.get(system.id)):
            title_id = emulator_mods.title_id_for(system.id, rom)
            if title_id and any(not (pack / title_id).is_dir() for pack in packs):
                raise ValueError("A mod identifies a different game title ID.")
            target = self.ctx.paths.home / ".var/app" / system.flatpak / relative
        elif system.id == "wiiu" and system.flatpak == "info.cemu.Cemu":
            target, scoped, config = self._cemu_pack_config(system, packs)
            mount.extend(["--ro-bind", str(scoped), str(config)])
        else:
            target, scoped, config = self._texture_config(system, rom, packs[-1])
            mount.extend(["--ro-bind", str(scoped), str(config)])
            if system.core == "mupen64plus_next":
                # The last enabled pack selects the format for this launch.
                if target.name == "hires_texture":
                    packs = [pack / target.name for pack in packs if (pack / target.name).is_dir()]
                else:
                    packs = [pack for pack in packs if not (pack / "hires_texture").is_dir()]
        target.mkdir(parents=True, exist_ok=True)
        for pack in (target, *packs):
            mount.extend(["--overlay-src", str(pack)])
        spec.argv = [*mount, "--ro-overlay", str(target), "--", *spec.argv]

    def _cemu_pack_config(self, system: System, packs: list[Path]) -> tuple[Path, Path, Path]:
        state = self.ctx.paths.home / ".var/app" / system.flatpak / "data/cemu"
        config, target = state / "settings.xml", state / "graphicPacks"
        if not config.exists():
            emulator_settings.cemu_config(config, {})
        try:
            doc = ET.parse(config)
        except ET.ParseError as err:
            raise ValueError("Could not read the Wii U configuration.") from err
        root = doc.getroot()
        if root.tag != "content":
            raise ValueError("Unrecognized Wii U configuration.")
        entries = root.find("GraphicPack")
        if entries is None:
            entries = ET.SubElement(root, "GraphicPack")
        for pack in packs:
            for rules in pack.rglob("rules.txt"):
                ET.SubElement(entries, "Entry", filename=str(target / rules.relative_to(pack)))
        scoped = packs[-1].parent / "pack-settings.xml"
        doc.write(scoped, encoding="utf-8", xml_declaration=True)
        return target, scoped, config

    def _texture_config(self, system: System, rom: Path, last_pack: Path) -> tuple[Path, Path, Path]:
        scratch = last_pack.parent / "texture-config"
        scratch.mkdir(exist_ok=True)
        saves = self.ctx.paths.games / "saves" / rom.parent.name
        if system.id == "ps2" and system.flatpak == "net.pcsx2.PCSX2":
            app = self.ctx.paths.home / ".var/app" / system.flatpak
            config = app / system.emulator["config"]
            target = config.parent.parent / "textures"
            scoped = scratch / "PCSX2.ini"
            shutil.copyfile(config, scoped)
            self._mkdir_and_merge_ini(scoped, {"Folders": {"Textures": target},
                                              "EmuCore/GS": {"LoadTextureReplacements": "true"}})
        elif system.core in {"dolphin", "ppsspp", "mupen64plus_next"}:
            if system.core == "dolphin":
                folder, target = "dolphin-emu", saves / "User/Load/Textures"
                options = {"dolphin_load_custom_textures": "enabled"}
            elif system.core == "ppsspp":
                folder, target = "PPSSPP", saves / "PSP/TEXTURES"
                options = {"ppsspp_texture_replacement": "enabled"}
            else:
                folder = "Mupen64Plus-Next"
                rice = (last_pack / "hires_texture").is_dir()
                target = self.ctx.paths.bios / "Mupen64plus" / ("hires_texture" if rice else "cache")
                enhanced = any(last_pack.glob("*.hts"))
                options = {
                    "mupen64plus-rdp-plugin": "gliden64",
                    "mupen64plus-txHiresEnable": "True",
                    "mupen64plus-EnableTextureCache": str(not rice),
                    "mupen64plus-EnableEnhancedHighResStorage": str(enhanced),
                    "mupen64plus-EnableEnhancedTextureStorage": str(enhanced),
                }
                if enhanced:
                    options["mupen64plus-txHiresFullAlphaChannel"] = "True"
            relative = Path("config") / folder / f"{folder}.opt"
            config = retroarch_home() / relative
            config.parent.mkdir(parents=True, exist_ok=True)
            if not config.exists():
                config.touch()
            scoped = scratch / relative
            scoped.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(config, scoped)
            set_core_options(system.core, home=scratch, overrides={folder: options})
        else:
            raise ValueError("The selected emulator cannot apply this texture pack.")
        return target, scoped, config

    def _launch_rom_configured(self, system: System, rom: Path, options: dict) -> LaunchSpec:
        console = getattr(self.ctx, "mode", "console") == "console"
        if system.flatpak:
            driver = ""
            if system.id == "wiiu":
                state = self.ctx.paths.home / ".var/app" / system.flatpak / "data/cemu"
                if options:
                    emulator_settings.cemu_config(state / "settings.xml", options)
                self._seed_cemu_pads(state)
            else:
                self._seed_flatpak_config(system, options)
            if system.flatpak == "net.rpcs3.RPCS3":
                self._seed_rpcs3_pads()
            self._link_flatpak_dirs(system)
            args = [a.replace("{rom}", str(rom)) for a in system.emulator.get("args", ["{rom}"])]
            if system.id == "atari2600" and options:
                args[:0] = [arg for option in options["Arguments"].items() for arg in option]
                if console and (bindings := self._stella_filter_bindings(system.flatpak)) is not None:
                    args[:0] = ["-event_ver", "6", "-keymap_emu", bindings]
                    driver = "stella"
            if system.id == "ps3" and options:
                args[:0] = ["--config", str(emulator_settings.rpcs3_config(self.ctx.paths.home, options))]
            fail = system.emulator.get("fatal_log")
            fatal = (fail["process"], fail["pattern"]) if fail else None
            at_once = system.emulator.get("quit") == "at_once"
            run = ["flatpak", "run", "--device=all", f"--filesystem={self.ctx.paths.games}",
                   f"--filesystem={self.ctx.paths.config}:ro"]
            if not rom.resolve().is_relative_to(self.ctx.paths.games.resolve()):
                run.append(f"--filesystem={rom.parent}:ro")
            run.append(system.flatpak)
            if first := self._firmware_install(system):
                # Installed into the emulator once, in the game's own scope, then
                # the game. The installer's windows are answered by the launcher
                # (launcher.SETUP_WINDOWS), which also ends it when it is done.
                script = shlex.join([*run, *first]) + "; exec " + shlex.join([*run, *args])
                return LaunchSpec(["sh", "-c", script], fatal_log=fatal, end_at_once=at_once)
            return LaunchSpec([*run, *args], fatal_log=fatal, end_at_once=at_once, option_driver=driver)
        if system.emulator.get("native"):
            return self._launch_native(system, rom, options)
        core = CORES / f"{system.core}_libretro.so"
        if not core.is_file():
            raise ProviderError(f"The {system.title} emulator is missing; update the console.")
        config = self._retroarch_config()
        frontend = options.pop(emulator_settings.RETROARCH, {})
        live = console and bool(frontend) and os.access(retroarch_live.EXE, os.X_OK)
        if live:
            frontend["stdin_cmd_enable"] = "true"
        set_core_options(system.core, overrides=options)
        if system.core == "flycast":
            adopt_shared_vmu(self.ctx.paths.bios, self.ctx.paths.games / "saves", rom)
        # Optional local tweaks (e.g. player order), applied after ours.
        override = config.with_name("override.cfg")
        layers = [str(config)]
        if names := self._button_names_config(system):
            layers.append(str(names))
        if override.is_file():
            layers.append(str(override))
        if frontend:
            prefs = config.with_name("game-video.cfg")
            prefs.write_text("".join(f'{key} = "{value}"\n' for key, value in frontend.items()))
            layers.append(str(prefs))
        configs = "|".join(layers)
        return LaunchSpec([str(retroarch_live.EXE) if live else "retroarch", "--fullscreen",
                           "--appendconfig", configs, "-L", str(core), str(rom)],
                          cwd=str(rom.parent), option_driver="retroarch" if live else "")

    def _stella_filter_bindings(self, app_id: str) -> str | None:
        """Add direct filter bindings to Stella's existing common key map."""
        db = self.ctx.paths.home / ".var/app" / app_id / "config/stella/stella.sqlite3"
        mappings = []
        if db.is_file():
            try:
                with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as connection:
                    rows = dict(connection.execute(
                        "SELECT setting,value FROM settings WHERE setting IN ('event_ver','keymap_emu')"))
                if rows.get("keymap_emu"):
                    if rows.get("event_ver") != "6":
                        return None
                    mappings = json.loads(rows["keymap_emu"])
                    if not isinstance(mappings, list) or not all(isinstance(item, dict) for item in mappings):
                        return None
            except (sqlite3.Error, ValueError):
                return None
        reserved = {key: emulator_settings.STELLA_FILTER_EVENTS[value]
                    for value, key in emulator_settings.STELLA_FILTER_KEYS.items()}
        for mapping in mappings:
            key = mapping.get("key")
            if isinstance(key, str) and key in reserved and mapping.get("mod") in (["ctrl", "alt"], ["alt", "ctrl"]):
                if mapping.get("event") != reserved[key]:
                    return None
        mappings.extend({"event": event, "key": key, "mod": ["ctrl", "alt"]} for key, event in reserved.items())
        return json.dumps(mappings, separators=(",", ":"))

    def _launch_native(self, system: System, rom: Path, options: dict) -> LaunchSpec:
        paths = self.ctx.paths
        app = native_emulators.binary(paths, system)
        if not app.is_file():
            raise ProviderError(f"The {system.title} emulator is missing. Install the game again.")
        # Keep experimenting with a new emulator from changing another
        # emulator's keys, shader cache, saves or configuration.
        state = paths.games / "emulator-data" / system.id
        config, data, cache = (state / name for name in ("config", "data", "cache"))
        for folder in (config, data, cache):
            folder.mkdir(parents=True, exist_ok=True)
        env = {"XDG_CONFIG_HOME": str(config), "XDG_DATA_HOME": str(data),
               "XDG_CACHE_HOME": str(cache), "APPIMAGE_EXTRACT_AND_RUN": "1"}
        args = [arg.replace("{rom}", str(rom)) for arg in system.emulator.get("args", ["{rom}"])]
        if system.id == "xbox":
            bios = paths.bios / "xbox"
            # xemu writes this disk while a game runs. The Inbox copy of a
            # player's own disk is kept as the initial image.
            disk = state / "xbox_hdd.qcow2"
            if not disk.exists():
                staging = disk.with_suffix(".part")
                shutil.copyfile(bios / "xbox_hdd.qcow2", staging)
                staging.replace(disk)
            q = json.dumps
            eeprom = data / "xemu/xemu/eeprom.bin"
            eeprom.parent.mkdir(parents=True, exist_ok=True)
            settings = config / "mudos-xemu.toml"
            scale = options.get("display.quality", {}).get("surface_scale", "1")
            settings.write_text("[general]\nshow_welcome = false\n\n"
                                f"[display.quality]\nsurface_scale = {scale}\n\n[sys.files]\n"
                                f"bootrom_path = {q(str(bios / 'mcpx_1.0.bin'))}\n"
                                f"flashrom_path = {q(str(bios / 'xbox-bios.bin'))}\n"
                                f"eeprom_path = {q(str(eeprom))}\n"
                                f"hdd_path = {q(str(disk))}\n")
            args[:0] = ["-config_path", str(settings)]
        elif system.id == "ps4":
            args[:0] = [flag for flag, enabled in options.get("Flags", {}).items() if enabled]
        elif system.id == "xbox360":
            args[:0] = [f"{arg}={value}" for arg, value in options.get("Arguments", {}).items()]
        elif system.id == "switch2":
            bios = paths.bios / "switch2"
            # Lichii uses its own XDG data dir, as a separate installation.
            root = data / "lichii"
            root.mkdir(exist_ok=True)
            keys = root / "keys"
            if not keys.exists() and not keys.is_symlink():
                keys.symlink_to(bios / "keys", target_is_directory=True)
            firmware = root / "nand/system/Contents/registered"
            if (bios / "firmware").is_dir() and not firmware.exists() and not firmware.is_symlink():
                firmware.parent.mkdir(parents=True, exist_ok=True)
                firmware.symlink_to(bios / "firmware", target_is_directory=True)
            local = config / "lichii/qt-config.ini"
            ui_defaults = {
                "fullscreen": "true",
                "fullscreen\\default": "false",
                "confirmStop": "2",
                "confirmStop\\default": "false",
                "calloutFlags": "4294967295",
                "calloutFlags\\default": "false",
                "check_for_updates": "false",
                "check_for_updates\\default": "false",
                "firstStart": "false",
                "firstStart\\default": "false",
                "first_launch": "false",
                "first_launch\\default": "false",
            }
            merged = dict(options)
            merged["UI"] = ui_defaults | dict(options.get("UI") or {})
            merged["Controls"] = _eden_controls_ini(names=self._by_name())
            self._mkdir_and_merge_ini(local, merged)

        elif system.id == "psvita":
            args[:0] = [arg for option in options.get("Arguments", {}).items() for arg in option]
            bios = paths.bios / "psvita"
            # The SDL frontend can install and run VPKs from the command
            # line. Install system software before invoking it.
            marker = state / "firmware-installed"
            if not marker.exists():
                script = shlex.join([str(app), "--frontend", "sdl", "--firmware", str(bios / "PSVUPDAT.PUP")])
                fonts = shlex.join([str(app), "--frontend", "sdl", "--firmware", str(bios / "PSP2UPDAT.PUP")])
                script += " && " + fonts + " && " + shlex.join(["touch", str(marker)])
                script += " && exec " + shlex.join([str(app), *args])
                return LaunchSpec(["sh", "-c", script], env=env, cwd=str(state))
        return LaunchSpec([str(app), *args], env=env, cwd=str(state))

    def _by_name(self) -> bool:
        pad = getattr(self.ctx, "gamepad", None)
        return not hasattr(pad, "buttons") or pad.buttons() == "names"

    def _button_names_config(self, system: System) -> Path | None:
        """Face buttons by name (F13, the default): for a system whose pads
        are labelled A/B/X/Y the Nintendo way, the pad's A is the game's A
        (RetroPad's A is the right-hand button, so by position an Xbox pad's
        A was a SNES game's B). None when by position, or another system."""
        if not self._by_name() or system.id not in NINTENDO_LABELS:
            return None
        path = self.ctx.paths.provider_config(self.id) / "buttons-by-name.cfg"
        pads = _probe_gamepads()
        text = "".join(f'input_player{n}_{k}_btn = "{v}"\n'
                       for n in range(1, 5)
                       for k, v in _face_buttons(pads[n-1] if n <= len(pads) else {}).items())
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_text() != text:
            path.write_text(text)
        return path

    # ---- emulator configuration -------------------------------------------
    def _retroarch_config(self) -> Path:
        """Console defaults layered over RetroArch's own config: no menu, our
        folders, SDL controllers (mapped by SDL's database, like the shell)."""
        games = self.ctx.paths.games
        settings = {
            "system_directory": self.ctx.paths.bios,
            "savefile_directory": games / "saves",
            "savestate_directory": games / "states",
            "screenshot_directory": games / "screenshots",
            # saves/<the content's folder>/<game>.srm, where save sync looks.
            # Not also by core: RetroArch 1.22 sorts by core by default
            # (saves/<folder>/mGBA/…), and those saves were never synced.
            "sort_savefiles_by_content_enable": "true",
            "sort_savestates_by_content_enable": "true",
            "sort_savefiles_enable": "false",
            "sort_savestates_enable": "false",
            "video_fullscreen": "true",
            "input_joypad_driver": "sdl2",
            "input_autodetect_enable": "true",
            # The Guide button belongs to the console; RetroArch's menu and
            # hotkeys stay out of the way.
            "input_menu_toggle_gamepad_combo": "0",
            "input_menu_toggle": "nul",
            "input_exit_emulator": "nul",
            "input_enable_hotkey": "nul",
            "quit_press_twice": "false",
            "pause_nonactive": "false",
            "config_save_on_exit": "false",
            "savestate_auto_save": "false",
            "video_driver": "vulkan",
            "notification_show_autoconfig": "false",
            # No RetroArch pop-ups or banners over the game.
            "menu_enable_widgets": "false",
            "video_font_enable": "false",
            # Commands from the console (save/load state from the Guide).
            "network_cmd_enable": "true",
            "network_cmd_port": "55355",
            # Surface core warnings/errors in the game's systemd journal.
            "log_verbosity": "true",
            "frontend_log_level": "2",
            "libretro_log_level": "2",
        }
        settings.update(_retropad_binds())
        # RetroAchievements, signed in once (System › Accounts): every core
        # that supports it earns them. Softcore, so save states still work;
        # RetroArch's own pop-ups stay off (the console shows unlocks).
        if ra := ra_login(self.ctx.paths.config):
            settings.update({"cheevos_enable": "true", "cheevos_username": ra["username"],
                             "cheevos_token": ra["token"], "cheevos_hardcore_mode_enable": "false",
                             "cheevos_auto_screenshot": "false", "cheevos_richpresence_enable": "true",
                             # Info: its "Awarding achievement" line, which the
                             # console follows to show an unlock at once.
                             "frontend_log_level": "1"})
        else:
            settings["cheevos_enable"] = "false"
        path = self.ctx.paths.provider_config(self.id) / "retroarch.cfg"
        path.parent.mkdir(parents=True, exist_ok=True)
        for key in ("savefile_directory", "savestate_directory", "screenshot_directory"):
            Path(settings[key]).mkdir(parents=True, exist_ok=True)
        text = "".join(f'{k} = "{v}"\n' for k, v in settings.items())
        if not path.exists() or path.read_text() != text:
            write_private(path, text.encode())      # it may hold the RetroAchievements token
        path.chmod(0o600)
        return path

    def _pick_bios(self, rule: dict) -> str:
        """A BIOS file name for emulators that need one chosen (PCSX2): files in
        the BIOS folder of the given size/extension, the preferred names first."""
        if not rule:
            return ""
        exts = tuple("." + e.lower() for e in rule.get("extensions", []))
        size = int(rule.get("size", 0))
        found = sorted(p.name for p in self.ctx.paths.bios.glob("*")
                       if p.is_file() and (not exts or p.suffix.lower() in exts)
                       and (not size or p.stat().st_size == size))
        for wanted in rule.get("prefer", []):
            for name in found:
                if wanted.lower() in name.lower():
                    return name
        return found[0] if found else ""

    def _firmware_install(self, system: System) -> list[str]:
        """Arguments installing system software into the emulator (RPCS3's
        PS3UPDAT.PUP), when the recipe has a step and it has not run yet."""
        rule = system.emulator.get("firmware_install")
        if not rule:
            return []
        if (self.ctx.paths.home / ".var/app" / system.flatpak / rule["check"]).exists():
            return []
        file = rule["file"].replace("{bios}", str(self.ctx.paths.bios))
        if not Path(file).is_file():
            return []
        return [a.replace("{file}", file) for a in rule["args"]]

    def _link_flatpak_dirs(self, system: System) -> None:
        """Point folders inside the emulator's sandbox data at our BIOS folder
        (Switch keys and firmware), so files from RomM or the Inbox just work.
        A real folder already holding files is left alone."""
        for relative, target in system.emulator.get("file_links", {}).items():
            link = self.ctx.paths.home / ".var/app" / system.flatpak / relative
            dest = Path(target.replace("{bios}", str(self.ctx.paths.bios)))
            if dest.is_file() and not link.exists() and not link.is_symlink():
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(dest)
        for relative, target in system.emulator.get("links", {}).items():
            link = self.ctx.paths.home / ".var/app" / system.flatpak / relative
            dest = Path(target.replace("{bios}", str(self.ctx.paths.bios)))
            dest.mkdir(parents=True, exist_ok=True)
            if link.is_symlink():
                if link.resolve() == dest.resolve():
                    continue
                link.unlink()
            elif link.is_dir():
                if any(link.iterdir()):
                    log.warning("%s has its own files; not linking it to %s", link, dest)
                    continue
                link.rmdir()
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(dest, target_is_directory=True)

    def _seed_cemu_pads(self, state: Path) -> None:
        """Create Wii U controller profiles from the detected SDL pads."""
        controllers = state / "controllerProfiles"
        counts = {}
        for index, pad in enumerate(_probe_gamepads()[:4]):
            guid = pad.get("rawGuid") or pad.get("guid")
            if not guid or not re.fullmatch("[0-9a-f]{32}", guid):
                continue
            ordinal = counts.get(guid, 0)
            counts[guid] = ordinal + 1
            profile = _cemu_pad(pad, f"{ordinal}_{guid}", self._by_name(), index)
            controllers.mkdir(parents=True, exist_ok=True)
            ET.ElementTree(profile).write(controllers / f"controller{index}.xml",
                                          encoding="utf-8", xml_declaration=True)

    def _seed_rpcs3_pads(self) -> None:
        """RPCS3 starts with no pad config, and then Player 1 is the keyboard:
        a controller does nothing. Bind each connected pad to a player through
        SDL. With no pad connected, the last file is kept."""
        text = rpcs3_pad_config(_pad_names())
        if not text:
            return
        path = (self.ctx.paths.home / ".var/app/net.rpcs3.RPCS3"
                / "config/rpcs3/input_configs/global/Default.yml")
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _seed_flatpak_config(self, system: System, overrides: dict | None = None) -> None:
        """Write the recipe's ini keys into the emulator's own config, keeping
        everything else the emulator stores there."""
        relative, sections = system.emulator.get("config"), system.emulator.get("ini")
        if not relative or (not sections and not overrides):
            return
        path = self.ctx.paths.home / ".var/app" / system.flatpak / relative
        values = {"{bios}": str(self.ctx.paths.bios), "{games}": str(self.ctx.paths.games),
                  "{bios_file}": self._pick_bios(system.emulator.get("bios_file", {}))}
        sections = {k: dict(v) for k, v in (sections or {}).items()}
        for section, fields in (overrides or {}).items():
            sections.setdefault(section, {}).update(fields)
        if system.flatpak == "net.pcsx2.PCSX2":     # RetroAchievements (see _retroarch_config)
            ra = ra_login(self.ctx.paths.config)
            sections["Achievements"] = ({"Enabled": "true", "Username": ra["username"], "Token": ra["token"],
                                         "ChallengeMode": "false", "Notifications": "false"}
                                        if ra else {"Enabled": "false", "Username": "", "Token": ""})
        if system.id == "3ds":
            pads = _probe_gamepads()
            if pads:
                sections.setdefault("Controls", {}).update(_azahar_controls_ini(pads[0], self._by_name()))
        if system.flatpak == "dev.eden_emu.eden":
            eden_controls = _eden_controls_ini(names=self._by_name())
            if eden_controls:
                sections.setdefault("Controls", {}).update(eden_controls)
        self._mkdir_and_merge_ini(path, sections, values)

    @staticmethod
    def _mkdir_and_merge_ini(path: Path, sections: dict, values: dict | None = None) -> None:
        values = values or {}
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str  # keys are case-sensitive
        try:
            with open(path, encoding="utf-8") as fh:
                parser.read_file(fh)
        except FileNotFoundError:
            pass
        except OSError as err:
            # Not an empty file: writing one now would lose what is in it.
            log.warning("%s cannot be read (%s): the emulator starts with it as it is", path, err.strerror)
            return
        changed = False
        for section, keys in sections.items():
            if not parser.has_section(section):
                parser.add_section(section)
            for key, value in keys.items():
                value = str(value)
                if "{bios_file}" in value and not values.get("{bios_file}"):
                    continue   # no BIOS yet: the emulator says so itself
                for token, real in values.items():
                    value = value.replace(token, real)
                if parser.get(section, key, fallback=None) != value:
                    parser.set(section, key, value)
                    changed = True
        if changed:
            path.parent.mkdir(parents=True, exist_ok=True)
            spaces = not path.name.endswith("qt-config.ini")
            if path.name == "PCSX2.ini":        # it can hold the RetroAchievements token
                text = io.StringIO()
                parser.write(text, space_around_delimiters=spaces)
                try:
                    # In one step: private, and never half written.
                    write_private(path.resolve(), text.getvalue().encode())
                except OSError as err:
                    log.warning("%s could not be changed (%s): PCSX2 starts with it as it is", path, err.strerror)
                return
            with open(path, "w", encoding="utf-8") as fh:
                parser.write(fh, space_around_delimiters=spaces)


# Systems whose pads say A, B, X, Y as Nintendo's do (A right, B bottom,
# X top, Y left), run in RetroArch.
NINTENDO_LABELS = frozenset({"nes", "snes", "gb", "gbc", "gba", "nds", "gamecube", "wii"})
# RetroPad button -> SDL button, by name: A0 B1 X2 Y3 to RetroPad a b x y.
BY_NAME = {"a": 0, "b": 1, "x": 2, "y": 3}


def _face_buttons(pad: dict, names: bool = True) -> dict[str, int]:
    if not names:
        return {"a": 1, "b": 0, "x": 3, "y": 2}
    # SDL button labels A through Y have enum values 1..4. Unknown labels
    # (including PlayStation symbols) retain the Xbox convention.
    labels = pad.get("labels") or []
    if sorted(labels) == [1, 2, 3, 4]:
        return {key: labels.index(index + 1) for key, index in BY_NAME.items()}
    return BY_NAME


def _retropad_binds(players: int = 4) -> dict[str, str]:
    """Every controller seen through SDL's game-controller API has the same
    layout, so one mapping fits all pads (RetroArch ships no profiles for its
    sdl2 driver in Arch). SDL indices: A0 B1 X2 Y3 Back4 Guide5 Start6 L3 7
    R3 8 LB9 RB10 Up11 Down12 Left13 Right14; axes LX0 LY1 RX2 RY3 LT4 RT5.
    RetroPad naming is positional: b = bottom, a = right, y = left, x = top.
    Guide stays unbound: it belongs to the console."""
    buttons = {"b": 0, "a": 1, "y": 2, "x": 3, "select": 4, "start": 6, "l3": 7, "r3": 8,
               "l": 9, "r": 10, "up": 11, "down": 12, "left": 13, "right": 14}
    axes = {"l2": "+4", "r2": "+5", "l_x_minus": "-0", "l_x_plus": "+0", "l_y_minus": "-1",
            "l_y_plus": "+1", "r_x_minus": "-2", "r_x_plus": "+2", "r_y_minus": "-3", "r_y_plus": "+3"}
    binds = {}
    for n in range(1, players + 1):
        binds.update({f"input_player{n}_{k}_btn": str(v) for k, v in buttons.items()})
        binds.update({f"input_player{n}_{k}_axis": v for k, v in axes.items()})
        binds[f"input_player{n}_joypad_index"] = str(n - 1)
    return binds


def _cemu_pad(pad: dict, uuid: str, names: bool, index: int):
    # Mapping IDs follow Cemu's VPAD and ProController button enums.
    profile = ET.Element("emulated_controller")
    ET.SubElement(profile, "type").text = "Wii U Pro Controller" if index else "Wii U GamePad"
    controller = ET.SubElement(profile, "controller")
    ET.SubElement(controller, "api").text = "SDLController"
    ET.SubElement(controller, "uuid").text = uuid
    mappings = ET.SubElement(controller, "mappings")
    faces = _face_buttons(pad, names)
    controls = [faces[key] for key in ("a", "b", "x", "y")]
    controls.extend([9, 10, 42, 43, 6, 4])
    if index:
        controls.append(None)  # Pro Controller Home belongs to the Mudos Guide
    controls.extend([11, 12, 13, 14, 7, 8, 45, 39, 44, 38, 47, 41, 46, 40])
    for emulated, physical in enumerate(controls, start=1):
        if physical is None:
            continue
        entry = ET.SubElement(mappings, "entry")
        ET.SubElement(entry, "mapping").text = str(emulated)
        ET.SubElement(entry, "button").text = str(physical)
    return profile


def _azahar_controls_ini(pad: dict, names: bool) -> dict[str, str]:
    guid = pad.get("rawGuid") or pad.get("guid")
    if not guid or not re.fullmatch("[0-9a-f]{32}", guid):
        return {}
    controls = {**_face_buttons(pad, names), "select": 4, "start": 6, "l": 9, "r": 10,
                "up": 11, "down": 12, "left": 13, "right": 14}
    entries = {"profile": "0", r"profiles\size": "1", r"profiles\1\name": "Mudos"}
    prefix = f"engine:sdl,guid:{guid},port:0"
    for control, number in controls.items():
        token = _eden_bind_token(prefix, (pad.get("buttons") or {}).get(str(number)))
        if token:
            entries[f"profiles\\1\\button_{control}"] = '"' + token + '"'
            entries[f"profiles\\1\\button_{control}\\default"] = "false"
    axes = pad.get("axes") or {}
    left = axes.get("0"), axes.get("1")
    if all(axis and axis["type"] == "axis" for axis in left):
        entries[r"profiles\1\circle_pad"] = f'"{prefix},axis_x:{left[0]["index"]},axis_y:{left[1]["index"]}"'
        entries[r"profiles\1\circle_pad\default"] = "false"
    return entries


# ---- RPCS3 (PS3) controller provisioning ----------------------------------

# What prefetch_pads found, for the launch that follows it: (when, value).
_PAD_CACHE: dict[str, tuple[float, list]] = {}
PAD_CACHE_SECONDS = 5.0


def _remember_pads(kind: str, value: list) -> None:
    _PAD_CACHE[kind] = (time.monotonic(), value)


def _recent_pads(kind: str) -> list | None:
    hit = _PAD_CACHE.get(kind)
    if hit and time.monotonic() - hit[0] < PAD_CACHE_SECONDS:
        return list(hit[1])
    return None


def _pad_names() -> list[str]:
    """Connected pads' SDL names, from prefetch_pads when it just ran."""
    recent = _recent_pads("names")
    return recent if recent is not None else _pad_names_now()


def _pad_names_now() -> list[str]:
    """Connected pads' SDL names, in SDL's order (sdl_pads.py --names, in a
    process of its own so SDL never loads into mudosd); empty if none."""
    helper = Path(__file__).resolve().parent.parent / "sdl_pads.py"
    try:
        done = subprocess.run([sys.executable, str(helper), "--names"], capture_output=True,
                              text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in done.stdout.splitlines() if line.strip()]


def rpcs3_pad_config(names: list[str], players: int = 4) -> str:
    """RPCS3's input_configs/global/Default.yml for these pads. RPCS3 names
    an SDL pad "<name> <n>", n counting pads of the same name from 1, and
    fills every bind left out with its SDL defaults. Its default PS button
    is Guide (and Back+Start), which would open RPCS3's home menu under the console's own
    Guide menu: "PS Button" is Back+Start only."""
    if not names:
        return ""
    seen: dict[str, int] = {}
    lines: list[str] = []
    for player, name in enumerate(names[:players], start=1):
        seen[name] = seen.get(name, 0) + 1
        device = f"{name} {seen[name]}".replace("\\", "\\\\").replace('"', '\\"')
        lines += [f"Player {player} Input:", "  Handler: SDL", f'  Device: "{device}"',
                  "  Config:", "    PS Button: Back&Start"]
    return "\n".join(lines) + "\n"


# ---- Eden (Switch) controller provisioning ---------------------------------
# Query SDL3 in a short-lived child process so we get each connected pad's
# exact raw joystick button/axis/hat indices and GUID for Eden's `engine:sdl`
# config without keeping SDL initialized inside mudosd.
_SDL3_PROBE_SCRIPT = r"""
import ctypes, json, sys

class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_uint8 * 16)]

class AxisIn(ctypes.Structure):
    _fields_ = [("axis", ctypes.c_int), ("axis_min", ctypes.c_int), ("axis_max", ctypes.c_int)]

class HatIn(ctypes.Structure):
    _fields_ = [("hat", ctypes.c_int), ("hat_mask", ctypes.c_int)]

class InputUnion(ctypes.Union):
    _fields_ = [("button", ctypes.c_int), ("axis", AxisIn), ("hat", HatIn)]

class AxisOut(ctypes.Structure):
    _fields_ = [("axis", ctypes.c_int), ("axis_min", ctypes.c_int), ("axis_max", ctypes.c_int)]

class OutputUnion(ctypes.Union):
    _fields_ = [("button", ctypes.c_int), ("axis", AxisOut)]

class GamepadBinding(ctypes.Structure):
    _fields_ = [
        ("input_type", ctypes.c_int),
        ("input", InputUnion),
        ("output_type", ctypes.c_int),
        ("output", OutputUnion),
    ]

try:
    sdl = ctypes.CDLL("libSDL3.so.0")
except OSError:
    print("[]")
    sys.exit(0)

sdl.SDL_InitSubSystem.argtypes = [ctypes.c_uint32]
sdl.SDL_InitSubSystem.restype = ctypes.c_bool
sdl.SDL_GetGamepads.argtypes = [ctypes.POINTER(ctypes.c_int)]
sdl.SDL_GetGamepads.restype = ctypes.POINTER(ctypes.c_uint32)
sdl.SDL_GetGamepadGUIDForID.argtypes = [ctypes.c_uint32]
sdl.SDL_GetGamepadGUIDForID.restype = GUID
sdl.SDL_OpenGamepad.argtypes = [ctypes.c_uint32]
sdl.SDL_OpenGamepad.restype = ctypes.c_void_p
sdl.SDL_GetGamepadButtonLabel.argtypes = [ctypes.c_void_p, ctypes.c_int]
sdl.SDL_GetGamepadBindings.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
sdl.SDL_GetGamepadBindings.restype = ctypes.POINTER(ctypes.POINTER(GamepadBinding))
sdl.SDL_CloseGamepad.argtypes = [ctypes.c_void_p]
sdl.SDL_free.argtypes = [ctypes.c_void_p]

if not sdl.SDL_InitSubSystem(0x00002000):  # SDL_INIT_GAMEPAD
    print("[]")
    sys.exit(0)

HAT_NAMES = {1: "up", 2: "right", 4: "down", 8: "left"}
count = ctypes.c_int(0)
ids = sdl.SDL_GetGamepads(ctypes.byref(count))
out = []
for i in range(count.value):
    jid = ids[i]
    raw_guid = bytes(sdl.SDL_GetGamepadGUIDForID(jid).data).hex()
    # Eden clears the joystick-name CRC in GUID bytes 2..3.
    guid = (raw_guid[:4] + "0000" + raw_guid[8:]).lower()
    buttons = {}
    axes = {}
    gp = sdl.SDL_OpenGamepad(jid)
    labels = [sdl.SDL_GetGamepadButtonLabel(gp, i) for i in range(4)] if gp else []
    if gp:
        bcount = ctypes.c_int(0)
        binds = sdl.SDL_GetGamepadBindings(gp, ctypes.byref(bcount))
        for bi in range(bcount.value):
            b = binds[bi].contents
            in_spec = None
            if b.input_type == 1:  # SDL_GAMEPAD_BINDTYPE_BUTTON
                in_spec = {"type": "button", "index": b.input.button}
            elif b.input_type == 2:  # SDL_GAMEPAD_BINDTYPE_AXIS
                in_spec = {"type": "axis", "index": b.input.axis.axis,
                           "min": b.input.axis.axis_min, "max": b.input.axis.axis_max}
            elif b.input_type == 3:  # SDL_GAMEPAD_BINDTYPE_HAT
                in_spec = {"type": "hat", "hat": b.input.hat.hat,
                           "direction": HAT_NAMES.get(b.input.hat.hat_mask, "")}
            if not in_spec:
                continue
            if b.output_type == 1:  # button
                buttons[str(b.output.button)] = in_spec
            elif b.output_type == 2:  # axis
                axes[str(b.output.axis.axis)] = in_spec
        if binds:
            sdl.SDL_free(binds)
        sdl.SDL_CloseGamepad(gp)
    out.append({"guid": guid, "rawGuid": raw_guid, "labels": labels, "buttons": buttons, "axes": axes})
if ids:
    sdl.SDL_free(ids)
sdl.SDL_Quit()
print(json.dumps(out))
"""


def _probe_sysfs_gamepads() -> list[dict]:
    """Fallback when SDL3 cannot be queried: read USB/BT joystick IDs from sysfs
    and assume standard Linux xpad button/axis layout."""
    out = []
    for js in sorted(Path("/sys/class/input").glob("js*")):
        id_dir = js / "device" / "id"
        if not id_dir.is_dir():
            continue
        try:
            bustype = int((id_dir / "bustype").read_text().strip(), 16)
            vendor = int((id_dir / "vendor").read_text().strip(), 16)
            product = int((id_dir / "product").read_text().strip(), 16)
            version = int((id_dir / "version").read_text().strip(), 16)
        except (OSError, ValueError):
            continue
        guid = struct.pack("<HHHHHHHH", bustype, 0, vendor, 0, product, 0, version, 0).hex()
        out.append({
            "guid": guid,
            "buttons": {
                "0": {"type": "button", "index": 0}, "1": {"type": "button", "index": 1},
                "2": {"type": "button", "index": 2}, "3": {"type": "button", "index": 3},
                "4": {"type": "button", "index": 6}, "6": {"type": "button", "index": 7},
                "7": {"type": "button", "index": 9}, "8": {"type": "button", "index": 10},
                "9": {"type": "button", "index": 4}, "10": {"type": "button", "index": 5},
                "11": {"type": "hat", "hat": 0, "direction": "up"},
                "12": {"type": "hat", "hat": 0, "direction": "down"},
                "13": {"type": "hat", "hat": 0, "direction": "left"},
                "14": {"type": "hat", "hat": 0, "direction": "right"},
            },
            "axes": {
                "0": {"type": "axis", "index": 0, "min": -32768, "max": 32767},
                "1": {"type": "axis", "index": 1, "min": -32768, "max": 32767},
                "2": {"type": "axis", "index": 3, "min": -32768, "max": 32767},
                "3": {"type": "axis", "index": 4, "min": -32768, "max": 32767},
                "4": {"type": "axis", "index": 2, "min": -32768, "max": 32767},
                "5": {"type": "axis", "index": 5, "min": -32768, "max": 32767},
            },
        })
    return out


def _probe_gamepads() -> list[dict]:
    """The connected pads, from prefetch_pads when it just ran."""
    recent = _recent_pads("pads")
    return recent if recent is not None else _probe_gamepads_now()


def _probe_gamepads_now() -> list[dict]:
    try:
        env = {**os.environ, "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}
        res = subprocess.run([sys.executable, "-c", _SDL3_PROBE_SCRIPT],
                             capture_output=True, text=True, timeout=5, env=env)
        if res.returncode == 0 and res.stdout.strip():
            pads = json.loads(res.stdout)
            if isinstance(pads, list) and pads:
                return pads
    except (OSError, subprocess.SubprocessError, ValueError) as err:
        log.debug("SDL3 gamepad probe failed, falling back to sysfs: %s", err)
    return _probe_sysfs_gamepads()


def _eden_bind_token(prefix: str, spec: dict | None, *, trigger: bool = False) -> str:
    if not spec:
        return ""
    kind = spec.get("type")
    if kind == "button":
        return f'"{prefix},button:{spec["index"]}"'
    if kind == "hat" and spec.get("direction"):
        return f'"{prefix},hat:{spec.get("hat", 0)},direction:{spec["direction"]}"'
    if kind == "axis":
        invert = "-" if spec.get("max", 1) < spec.get("min", 0) else "+"
        return f'"{prefix},axis:{spec["index"]},threshold:0.5,invert:{invert}"'
    return ""


def _eden_controls_ini(pads: list[dict] | None = None, *, names: bool = True) -> dict[str, str]:
    """Build Eden's [Controls] INI entries for every connected gamepad (up to 4).
    Eden assigns `port` per normalized GUID and binds raw SDL joystick inputs."""
    if pads is None:
        pads = _probe_gamepads()
    if not pads:
        return {}
    btn_map = {
        "minus": "4", "plus": "6", "lstick": "7", "rstick": "8",
        "l": "9", "r": "10",
        "dup": "11", "ddown": "12", "dleft": "13", "dright": "14",
    }
    seen_guid: dict[str, int] = {}
    out: dict[str, str] = {
        "controller_navigation\\default": "false",
        "controller_navigation": "true",
    }
    bound = 0
    for pad in pads[:4]:
        guid = str(pad.get("guid", "")).lower()
        if not re.fullmatch(r"[0-9a-f]{32}", guid):
            continue
        player = bound
        bound += 1
        port = seen_guid.get(guid, 0)
        seen_guid[guid] = port + 1
        prefix = f"engine:sdl,port:{port},guid:{guid}"
        out[f"player_{player}_type\\default"] = "false"
        out[f"player_{player}_type"] = "0"   # Pro Controller
        out[f"player_{player}_connected\\default"] = "false"
        out[f"player_{player}_connected"] = "true"
        out[f"player_{player}_vibration_enabled\\default"] = "false"
        out[f"player_{player}_vibration_enabled"] = "true"
        buttons = pad.get("buttons") or {}
        axes = pad.get("axes") or {}
        faces = {k: str(v) for k, v in _face_buttons(pad, names).items()}
        for eden_key, sdl_btn in (btn_map | faces).items():
            tok = _eden_bind_token(prefix, buttons.get(sdl_btn))
            if tok:
                out[f"player_{player}_button_{eden_key}\\default"] = "false"
                out[f"player_{player}_button_{eden_key}"] = tok
        for eden_key, sdl_axis in (("zl", "4"), ("zr", "5")):
            tok = _eden_bind_token(prefix, axes.get(sdl_axis), trigger=True)
            if tok:
                out[f"player_{player}_button_{eden_key}\\default"] = "false"
                out[f"player_{player}_button_{eden_key}"] = tok
        for stick_key, ax_x, ax_y in (("lstick", "0", "1"), ("rstick", "2", "3")):
            sx, sy = axes.get(ax_x), axes.get(ax_y)
            if sx and sy and sx.get("type") == "axis" and sy.get("type") == "axis":
                out[f"player_{player}_{stick_key}\\default"] = "false"
                out[f"player_{player}_{stick_key}"] = (
                    f'"{prefix},axis_x:{sx["index"]},axis_y:{sy["index"]},'
                    f'deadzone:0.15,invert_x:+,invert_y:+,range:1.0,threshold:0.5"'
                )
    for unused in range(bound, 8):
        out[f"player_{unused}_connected\\default"] = "false"
        out[f"player_{unused}_connected"] = "false"
    return out


# ---- ROM folders ------------------------------------------------------------
def launch_extensions(system: System) -> set[str]:
    return set(system.emulator.get("launch_extensions", system.extensions))


def boot_file(system: System, rom: Path) -> bool:
    """Whether a file matches a recipe's exact boot filename or path."""
    path = rom.as_posix().casefold()
    return any(path == pattern.casefold() or path.endswith("/" + pattern.casefold())
               for pattern in system.emulator.get("boot", []))


def _games_in(folder: Path) -> list[Path]:
    """Playable entries: files not referenced by a .cue/.gdi/.m3u next to them."""
    files = [p for p in folder.rglob("*") if p.is_file() and not p.name.startswith(".")]
    # RomM writes an .m3u for any multi-file download, listing everything in
    # it (scripts, audio, tools): only a playlist of discs is a game.
    bundles = {p for p in files if p.suffix.lower() == ".m3u" and not disc_playlist(p)}
    referenced = set()
    for path in files:
        if path.suffix.lower().lstrip(".") in PLAYLISTS and path not in bundles:
            referenced.update(_referenced(path))
    games = []
    for path in files:
        ext = path.suffix.lower().lstrip(".")
        if path in referenced or path in bundles or ext in ("sav", "srm", "state", "txt", "nfo", "jpg", "png"):
            continue
        games.append(path)
    return sorted(games, key=lambda p: p.name.lower())


def disc_playlist(m3u: Path, exts: set[str] = frozenset()) -> bool:
    """Whether every entry of an .m3u is a disc image (or the system's own file)."""
    discs = set(exts) | DISC_EXTENSIONS | {"pbp", "ccd", "mds", "rvz", "wbfs", "chd"}
    try:
        lines = [l.strip() for l in m3u.read_text(errors="replace").splitlines()]
    except OSError:
        return False
    entries = [l for l in lines if l and not l.startswith("#")]
    return bool(entries) and all(Path(e).suffix.lower().lstrip(".") in discs for e in entries)


def _nameable(path: Path) -> bool:
    """Whether a file's name is text (one from an old archive may not be):
    nothing else can be listed, stored or shown."""
    try:
        str(path).encode()
    except UnicodeEncodeError:
        return False
    return True


def _own_files(path: Path, folder: Path) -> list[Path]:
    """The files a .cue/.gdi/.m3u refers to that are really in `folder`. A
    sheet can name any file on the console ("../../saves/x.srm"): only its
    own are ever moved or deleted with it."""
    root = folder.resolve()
    return [p for p in _referenced(path) if p.is_file() and root in p.resolve().parents]


def _used_by_others(path: Path, refs: list[Path]) -> list[Path]:
    """Those of a disc sheet's files that another sheet near it names too."""
    if not refs:
        return []
    mine = {p.resolve() for p in [path, *refs]}
    theirs = {ref.resolve() for other in path.parent.rglob("*")
              if other.suffix.lower().lstrip(".") in PLAYLISTS and other.is_file() and other.resolve() not in mine
              for ref in _referenced(other)}
    return [ref for ref in refs if ref.resolve() in theirs]


def _referenced(path: Path, seen: frozenset[Path] = frozenset()) -> list[Path]:
    """Files a .cue/.gdi/.m3u refers to (and, for .m3u, what those refer to)."""
    ext = path.suffix.lower().lstrip(".")
    if ext not in PLAYLISTS:
        return []
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    names: list[str] = []
    if ext == "cue":
        names = re.findall(r'^\s*FILE\s+"?(.+?)"?\s+\w+\s*$', text, re.MULTILINE | re.IGNORECASE)
    elif ext == "gdi":
        for line in text.splitlines()[1:]:
            parts = re.findall(r'"[^"]+"|\S+', line)
            if len(parts) >= 5:
                names.append(parts[4].strip('"'))
    else:
        names = [l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")]
    found = []
    seen = seen | {path.resolve()}
    for name in names:
        child = path.parent / name
        if "\0" in name or child.resolve() in seen:      # a playlist that lists itself
            continue
        found.append(child)
        found += _referenced(child, seen) if child.is_file() else []
    return found


def _size_of(rom: Path) -> int:
    return sum(p.stat().st_size for p in [rom, *_referenced(rom)] if p.exists())


def _short_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:12]


_TAGS = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_DUMP_TAG = re.compile(
    r"(?:[\s._-]+(?:decrypted|encrypted|trimmed|untrimmed|nkit|rev\s*[a-z0-9]+|v\d+\.\d+(?:\.\d+)*))+$",
    re.I,
)


def clean_title(stem: str) -> str:
    """"Legend of Zelda, The - A Link to the Past (USA) [!]" -> "The Legend of Zelda - A Link to the Past"."""
    title = _TAGS.sub("", stem).strip() or stem
    title = _DUMP_TAG.sub("", title).strip(" -_.") or title
    title = re.sub(r"^(.*?), (The|A|An)( - |$)", r"\2 \1\3", title)
    return title.replace("_", " ").strip()


def _thumbnails(system: System, stem: str) -> dict:
    """libretro-thumbnails, keyed by the No-Intro/Redump name (the file name)."""
    if not system.libretro:
        return {}
    name = re.sub(r'[&*/:`<>?\\|"]', "_", stem)

    def url(kind: str) -> str:
        return THUMBS.format(system=urllib.parse.quote(system.libretro),
                             kind=kind, name=urllib.parse.quote(name))

    return {"cover": url("Named_Boxarts"), "hero": url("Named_Snaps"), "landscape": url("Named_Titles")}


# ---- identification -----------------------------------------------------------
_digest_cache: dict[tuple[str, int, float], tuple[str, str]] = {}


def _digests(path: Path) -> tuple[str, str]:
    """(md5, sha1) of a file, cached by path, size and mtime."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime)
    if key not in _digest_cache:
        md5, sha1 = hashlib.md5(), hashlib.sha1()
        with open(path, "rb") as fh:
            while chunk := fh.read(1 << 20):
                md5.update(chunk)
                sha1.update(chunk)
        _digest_cache[key] = (md5.hexdigest(), sha1.hexdigest())
    return _digest_cache[key]


def _undup(name: str) -> str:
    """A browser's copy name back to the file's own: 'PS3UPDAT(1).PUP' and
    'prod (2).keys' are PS3UPDAT.PUP and prod.keys."""
    return re.sub(r"\s*\(\d+\)(?=\.[^.]+$)", "", name)


def _renamed(path: Path, target: Path) -> list[Path]:
    """BIOS files must have the name the core expects."""
    renamed = path.with_name(target.name)
    if not renamed.exists():
        path.rename(renamed)
    return [renamed]


def _is_switch_firmware_zip(path: Path) -> bool:
    """True for Switch/Switch 2 firmware archives so they are never treated as ROMs."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n.lower() for n in zf.namelist() if not n.endswith("/")]
    except (zipfile.BadZipFile, OSError):
        return False
    if any(n.endswith(".cnmt.nca") for n in names):
        return True
    return sum(1 for n in names if n.endswith(".nca")) >= 5


def _zip_extension(path: Path) -> str:
    """The extension of the ROM inside a single-game zip."""
    try:
        with zipfile.ZipFile(path) as zf:
            exts = {Path(n).suffix.lower().lstrip(".") for n in zf.namelist() if not n.endswith("/")}
    except (zipfile.BadZipFile, OSError):
        return ""
    exts -= {"txt", "nfo", "diz", "jpg", "png"}
    return exts.pop() if len(exts) == 1 else ""


class FileSource:
    """A disc image on the console's drive, read by offset."""

    def __init__(self, path: Path) -> None:
        self.fh = open(path, "rb")

    def read_at(self, offset: int, size: int) -> bytes:
        self.fh.seek(offset)
        return self.fh.read(size)

    def close(self) -> None:
        self.fh.close()


class _Disc:
    """Reads 2048-byte logical sectors from .iso (2048) or raw .bin (2352) images,
    from a file or anything with read_at(offset, size) (a server, by range)."""

    def __init__(self, source) -> None:
        self.src = source if hasattr(source, "read_at") else FileSource(source)
        head = self.src.read_at(0, 16)
        self.raw = head[:12] == b"\x00" + b"\xff" * 10 + b"\x00"
        self.offset = 0
        if self.raw:
            self.offset = 24 if self.src.read_at(15, 1) == b"\x02" else 16  # mode 2 / mode 1

    def close(self) -> None:
        self.src.close()

    def sector(self, lba: int, count: int = 1) -> bytes:
        if not self.raw:
            return self.src.read_at(lba * 2048, 2048 * count)
        return b"".join(self.src.read_at((lba + i) * 2352 + self.offset, 2048) for i in range(count))

    def root_entries(self) -> dict[str, tuple[int, int]]:
        pvd = self.sector(16)
        if pvd[1:6] != b"CD001":
            return {}
        record = pvd[156:190]
        return self.entries(int.from_bytes(record[2:6], "little"), int.from_bytes(record[10:14], "little"))

    def find(self, path: str) -> tuple[int, int] | None:
        """(lba, size) of a file by its path from the root, or None."""
        entries = self.root_entries()
        parts = path.upper().split("/")
        for part in parts[:-1]:
            if part not in entries:
                return None
            entries = self.entries(*entries[part])
        return entries.get(parts[-1])

    def entries(self, lba: int, size: int) -> dict[str, tuple[int, int]]:
        data = self.sector(lba, max(1, min(8, (size + 2047) // 2048)))
        entries, pos = {}, 0
        while pos < len(data):
            length = data[pos]
            if length == 0:
                pos = (pos // 2048 + 1) * 2048  # records never span sectors
                continue
            name_len = data[pos + 32]
            name = data[pos + 33:pos + 33 + name_len].decode("latin-1").split(";")[0].upper()
            entries[name] = (int.from_bytes(data[pos + 2:pos + 6], "little"),
                             int.from_bytes(data[pos + 10:pos + 14], "little"))
            pos += length
        return entries


# ---- PS3 disc keys ------------------------------------------------------------
# A plain Redump PS3 dump is encrypted: RPCS3 needs its disc key, a .dkey (32
# hex characters) or .key (16 bytes) named like the image, beside it or in its
# redump folder. Odd-numbered regions of the region table in sector 0 are
# AES-128-CBC encrypted, each sector with its LBA as IV. A key is right when it
# decrypts LIC.DAT ("PS3LICDA") or EBOOT.BIN ("SCE"), RPCS3's own test.
KEY_OK, KEY_MISSING, KEY_UNREADABLE, KEY_WRONG = "", "missing", "unreadable", "wrong"
_KEY_PROBES = (("PS3_GAME/LICDIR/LIC.DAT", b"PS3LICDA"), ("PS3_GAME/USRDIR/EBOOT.BIN", b"SCE\x00"))


def ps3_key_check(disc: "_Disc", stem: str, folders: list[Path]) -> tuple[str, Path | None]:
    """(problem, key file) for a PS3 disc image: KEY_OK when it plays as it is
    (decrypted, or 3k3y with its key built in) or a key file unlocks it."""
    head = disc.sector(0, 2)
    if head[0xF70:0xF80].endswith(b"3K BLD"):
        return KEY_OK, None
    probes = [(disc.find(path), magic) for path, magic in _KEY_PROBES]
    probes = [(entry[0], magic) for entry, magic in probes if entry]
    encrypted = _encrypted_regions(head)
    sealed = [(lba, magic) for lba, magic in probes if any(a <= lba <= b for a, b in encrypted)]
    if not sealed or any(disc.sector(lba)[:len(magic)] == magic for lba, magic in sealed):
        return KEY_OK, None   # not an encrypted image
    key_file = next((folder / (stem + ext) for folder in folders for ext in (".dkey", ".key")
                     if (folder / (stem + ext)).is_file()), None)
    if key_file is None:
        return KEY_MISSING, None
    key = _read_disc_key(key_file)
    if key is None:
        return KEY_UNREADABLE, key_file
    for lba, magic in sealed:
        block = disc.sector(lba)[:16]
        iv = bytes(12) + lba.to_bytes(4, "big")
        plain = bytes(a ^ b for a, b in zip(_aes_decrypt_block(key, block), iv))
        if plain.startswith(magic):
            return KEY_OK, key_file
    return KEY_WRONG, key_file


def ps3_key_message(problem: str, title: str, stem: str, key_file: Path | None, then: str) -> str:
    """What to tell the player, and what to do about it."""
    if problem == KEY_MISSING:
        return (f"{title} is an encrypted PS3 disc and needs its disc key, \"{stem}.dkey\". "
                f"redump.org lists the key on this disc's page. Add it to the game in RomM (the ISO "
                f"and the key together in one folder, roms/ps3/{stem}/), or send it to the console "
                f"from your phone (Tools › Files from your phone). Then {then}.")
    name = key_file.name if key_file else stem + ".dkey"
    if problem == KEY_UNREADABLE:
        return (f"\"{name}\" is not a disc key: a .dkey holds 32 hexadecimal characters, a .key "
                f"16 bytes. Replace it with the key from redump.org's page for {title}. Then {then}.")
    return (f"\"{name}\" does not unlock {title}: it is the key of another disc or version. "
            f"Replace it with the key for exactly this disc ({stem}) from redump.org. Then {then}.")


def disc_key_problem(iso: Path, key_dir: Path) -> tuple[str, Path | None]:
    """ps3_key_check for an image on the console (beside it, then key_dir)."""
    if iso.suffix.lower() != ".iso":
        return KEY_OK, None
    try:
        disc = _Disc(iso)
        try:
            return ps3_key_check(disc, iso.stem, [iso.parent, key_dir])
        finally:
            disc.close()
    except (OSError, IndexError, ValueError):
        return KEY_OK, None   # not a disc image we can read: the emulator will say


def _encrypted_regions(sector0: bytes) -> list[tuple[int, int]]:
    """Sector ranges of the encrypted (odd) regions in a PS3 disc's region table."""
    count = int.from_bytes(sector0[0:4], "big")
    if not 1 <= count <= 127:
        return []
    regions, first = [], 0
    for i in range(count * 2 - 1):
        last = int.from_bytes(sector0[12 + i * 4:16 + i * 4], "big") - i % 2
        if i % 2:
            regions.append((first, last))
        first = last + 1
    return regions


def _read_disc_key(path: Path) -> bytes | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) == 16:
        return data
    text = data.decode("ascii", "replace").strip()
    if re.fullmatch(r"[0-9A-Fa-f]{32}", text):
        return bytes.fromhex(text)
    return None


def _aes_decrypt_block(key: bytes, block: bytes) -> bytes:
    """One AES-128 block, decrypted (openssl: no Python crypto library needed)."""
    out = subprocess.run(["openssl", "enc", "-d", "-aes-128-ecb", "-nopad", "-K", key.hex()],
                         input=block, capture_output=True, timeout=10)
    if out.returncode != 0 or len(out.stdout) != 16:
        raise ValueError("openssl could not decrypt")
    return out.stdout


def identify_disc(path: Path) -> str | None:
    """System id of a disc image from its contents, or None."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(0x40)
        if head[0x1C:0x20] == b"\xc2\x33\x9f\x3d":
            return "gamecube"
        if head[0x18:0x1C] == b"\x5d\x1c\x9e\xa3":
            return "wii"
        if head[:4] == b"CISO" and path.suffix.lower() == ".cso":
            return "psp"
        for start in (0x00, 0x10):
            if head[start:start + 14] == b"SEGADISCSYSTEM":
                return "segacd"
            if head[start:start + 15] == b"SEGA SEGASATURN":
                return "saturn"
        disc = _Disc(path)
        try:
            entries = disc.root_entries()
            if "PSP_GAME" in entries or "UMD_DATA.BIN" in entries:
                return "psp"
            if "SYSTEM.CNF" in entries:
                lba, size = entries["SYSTEM.CNF"]
                cnf = disc.sector(lba)[:size].upper()
                if b"BOOT2" in cnf:
                    return "ps2"
                if b"BOOT" in cnf:
                    return "psx"
        finally:
            disc.close()
    except (OSError, IndexError, ValueError):
        return None
    return None
