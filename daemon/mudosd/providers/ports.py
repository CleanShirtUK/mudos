"""Ports, recompilations and free games, described by recipes.

Sources:
  * Flathub: installed per-user with ``flatpak install --user``.
  * GitHub releases: the newest asset matching a regex is downloaded into
    ``~/Games/ports/<id>/`` and unpacked (zip, tar.*, or a bare AppImage).

Player-supplied files (ROMs, game data) are matched by hash from the Inbox and
copied to where the port expects them, so ports never need a file picker.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from .. import procutil, recipes
from ..recipes import Recipe, Requirement
from .base import LaunchSpec, Provider, ProviderError

log = logging.getLogger("mudosd.ports")

FLATHUB_ICON = "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/{}.png"
USER_AGENT = "mudos"


class PortsProvider(Provider):
    id = "ports"
    name = "Ports & Free Games"
    kind = "ports"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.recipes: dict[str, Recipe] = {}

    async def available(self) -> tuple[bool, str]:
        if not shutil.which("flatpak"):
            return False, "Flatpak is not installed"
        return True, ""

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        self.recipes = recipes.load("ports")
        installed_flatpaks = await self._installed_flatpaks()
        # Where each base ROM would come from: already in place, on the
        # console (Inbox or ROMs), or on the player's RomM server.
        local = await asyncio.to_thread(_local_hashes, self.ctx.paths.inbox, self.ctx.paths.roms) \
            if any(r.requires for r in self.recipes.values()) else set()
        romm = self.ctx.library.providers.get("romm")
        romm_hashes = romm.known_hashes() if romm else set()
        romm_signed_in = bool(romm and romm._auth())
        entries = []
        for recipe in self.recipes.values():
            if recipe.flatpak:
                installed = recipe.flatpak in installed_flatpaks
            else:
                installed = (self._dir(recipe) / ".mudos-installed").exists()
            needs = [{"name": r.name, "state": self._req_state(recipe, r, local, romm_hashes)}
                     for r in recipe.requires]
            missing = [n["name"] for n in needs if n["state"] != "ready"]
            art = dict(recipe.art)
            if recipe.flatpak:
                art.setdefault("icon", FLATHUB_ICON.format(recipe.flatpak))
            entries.append({
                "key": recipe.id, "title": recipe.title, "platform": "linux",
                "installed": installed, "install_path": str(self._dir(recipe)),
                "art": art,
                "extra": {"kind": recipe.kind, "description": recipe.description, "lookup": recipe.lookup,
                          "missing": missing, "needs": needs, "flatpak": recipe.flatpak,
                          "blocked": "" if installed else _blocked(needs, romm_signed_in)},
            })
        return entries

    async def _installed_flatpaks(self) -> set[str]:
        try:
            out = await procutil.run(["flatpak", "list", "--user", "--app", "--columns=application"])
        except procutil.CommandError as err:
            log.warning("flatpak list failed: %s", err)
            return set()
        return {line.strip() for line in out.splitlines() if line.strip()}

    def _recipe(self, game: dict) -> Recipe:
        if not self.recipes:
            self.recipes = recipes.load("ports")
        try:
            return self.recipes[game["key"]]
        except KeyError:
            raise ProviderError(f"no recipe for {game['title']}") from None

    def _dir(self, recipe: Recipe) -> Path:
        return self.ctx.paths.ports / recipe.id

    def _data_dir(self, recipe: Recipe) -> Path:
        """Where player-supplied files go: the port's own data directory."""
        if recipe.flatpak:
            relative = recipe.source.get("data_dir", "")
            return Path.home() / ".var/app" / recipe.flatpak / relative
        return self._dir(recipe) / recipe.source.get("data_dir", "")

    def _req_path(self, recipe: Recipe, req: Requirement) -> Path:
        """Where a required file goes: next to the port, or ``~/...`` for ports
        that look in their own data folder."""
        if req.dest.startswith("~/"):
            return self.ctx.paths.home / req.dest[2:]
        return self._data_dir(recipe) / req.dest

    def _requirement_met(self, recipe: Recipe, req: Requirement) -> bool:
        return self._req_path(recipe, req).is_file()

    def _req_state(self, recipe: Recipe, req: Requirement, local: set[str], romm: set[str]) -> str:
        """ready (in place) | console (Inbox or ROMs) | romm (on the server) | missing"""
        if self._requirement_met(recipe, req):
            return "ready"
        wanted = {h.lower() for h in (*req.sha1, *req.md5)}
        if wanted & local:
            return "console"
        if wanted & romm:
            return "romm"
        return "missing"

    # ---- install -----------------------------------------------------------
    async def install(self, game: dict, job) -> None:
        recipe = self._recipe(game)
        if recipe.flatpak:
            await self._install_flatpak(recipe, job)
        elif recipe.github:
            await self._install_github(recipe, job)
        else:
            raise ProviderError(f"{recipe.title} has no install source")
        await self.place_requirements(recipe, job)

    async def _install_flatpak(self, recipe: Recipe, job) -> None:
        job.update(stage="Downloading", progress=-1, force=True)

        def on_line(line: str) -> None:
            if (value := procutil.percent(line)) is not None:
                job.update(progress=value)

        await procutil.stream(["flatpak", "install", "--user", "--noninteractive", "-y",
                               "flathub", recipe.flatpak], on_line)

    def _kept_saves(self, recipe: Recipe) -> Path:
        """Where a port's saves wait while it is uninstalled."""
        return self.ctx.paths.games / "saves" / "ports" / recipe.id

    async def _install_github(self, recipe: Recipe, job) -> None:
        job.update(stage="Finding latest release", progress=-1, force=True)
        release = await asyncio.to_thread(_github_latest, recipe.github)
        pattern = re.compile(recipe.source.get("asset", r".*linux.*"), re.IGNORECASE)
        asset = next((a for a in release.get("assets", []) if pattern.search(a["name"])), None)
        if not asset:
            raise ProviderError(f"no Linux download found in {recipe.github} {release.get('tag_name')}")
        target = self._dir(recipe)
        staging = target.with_name(target.name + ".partial")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        archive = staging / asset["name"]
        job.update(stage="Downloading", total=asset.get("size", 0), force=True)
        await asyncio.to_thread(_download, asset["browser_download_url"], archive, job)
        job.update(stage="Unpacking", progress=-1, force=True)
        await asyncio.to_thread(_unpack, archive, staging)
        # Keep player-supplied files across reinstalls/updates.
        if target.exists():
            for req in recipe.requires:
                if req.dest.startswith("~/"):
                    continue   # lives outside the port's folder
                old = target / recipe.source.get("data_dir", "") / req.dest
                if old.is_file():
                    new = staging / recipe.source.get("data_dir", "") / req.dest
                    new.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(old, new)
            _move_saves(target / recipe.source.get("data_dir", ""), staging / recipe.source.get("data_dir", ""))
            shutil.rmtree(target)
        # Saves set aside by an uninstall come back.
        kept = self._kept_saves(recipe)
        if kept.is_dir():
            _move_saves(kept, staging / recipe.source.get("data_dir", ""))
            shutil.rmtree(kept, ignore_errors=True)
        staging.rename(target)
        # Files the port needs to exist, e.g. portable.txt so a port keeps its
        # config (and validated ROM) next to itself instead of in ~/.config.
        for name in recipe.source.get("create", []):
            marker = target / name
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        (target / ".mudos-installed").write_text(json.dumps({"tag": release.get("tag_name")}))

    async def place_requirements(self, recipe: Recipe, job=None) -> list[str]:
        """Copy matching Inbox files into place. Returns the names still missing."""
        missing = [r for r in recipe.requires if not self._requirement_met(recipe, r)]
        if not missing:
            return []
        if job:
            job.update(stage="Looking for your game files", progress=-1, force=True)
        # ROMs may already have been sorted out of the Inbox by emulation.
        hashes = await asyncio.to_thread(hash_files, self.ctx.paths.inbox, self.ctx.paths.roms)
        still = []
        for req in missing:
            match = next((path for path, (sha1, md5) in hashes.items()
                          if sha1 in req.sha1 or md5 in req.md5), None)
            # N64 dumps also come byte-swapped (.v64) or little-endian (.n64);
            # the recipes name the big-endian (.z64) hashes.
            swapped = None
            if match is None:
                swapped = next((path for path, (sha1, md5) in
                                (await asyncio.to_thread(n64_hashes, hashes)).items()
                                if sha1 in req.sha1 or md5 in req.md5), None)
            if match is None and swapped is None:
                # Not on the console: the player's RomM may have it.
                dest = self._req_path(recipe, req)
                romm = self.ctx.library.providers.get("romm")
                try:
                    placed = bool(romm) and await romm.fetch_by_hash(req.sha1, req.md5, dest, job)
                except ProviderError as err:
                    log.info("%s: RomM lookup failed: %s", recipe.id, err)
                    placed = False
                if not placed:
                    still.append(req.name)
                continue
            dest = self._req_path(recipe, req)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if swapped is not None:
                await asyncio.to_thread(dest.write_bytes, n64_to_z64(swapped.read_bytes()))
                match = swapped
            else:
                await asyncio.to_thread(shutil.copy2, match, dest)
            log.info("%s: placed %s from %s", recipe.id, req.dest, match.name)
        return still

    async def uninstall(self, game: dict) -> None:
        recipe = self._recipe(game)
        if recipe.flatpak:
            await procutil.run(["flatpak", "uninstall", "--user", "--noninteractive", "-y",
                                recipe.flatpak])
        else:
            # Saves live in the port's folder: set them aside for a reinstall.
            await asyncio.to_thread(_move_saves, self._data_dir(recipe), self._kept_saves(recipe))
            await asyncio.to_thread(shutil.rmtree, self._dir(recipe), True)

    def _binary(self, recipe: Recipe) -> Path | None:
        """The launch binary; a glob (e.g. "*.appimage") because release
        asset names change from version to version."""
        pattern = recipe.launch["binary"]
        if any(c in pattern for c in "*?["):
            return next(iter(sorted(self._dir(recipe).glob(pattern))), None)
        return self._dir(recipe) / pattern

    # ---- launch ------------------------------------------------------------
    async def launch(self, game: dict) -> LaunchSpec:
        recipe = self._recipe(game)
        missing = await self.place_requirements(recipe)
        if missing:
            raise ProviderError("Needs: " + ", ".join(missing)
                                + ". Add the file to the Inbox from your phone or a USB stick.")
        for seed in recipe.launch.get("seed", []):
            path = Path(os.path.expanduser(seed["file"].replace("~", str(self.ctx.paths.home), 1)))
            await asyncio.to_thread(seed_settings, path, seed.get("set", {}))
        args = [str(a) for a in recipe.launch.get("args", [])]
        env = {k: str(v) for k, v in recipe.launch.get("env", {}).items()}
        if recipe.flatpak:
            return LaunchSpec(["flatpak", "run", recipe.flatpak, *args], env)
        binary = self._binary(recipe)
        if not binary or not binary.exists():
            raise ProviderError(f"{recipe.title} is damaged; reinstall it")
        binary.chmod(binary.stat().st_mode | 0o111)
        if binary.suffix.lower() == ".appimage":
            await asyncio.to_thread(_clear_appimage_extractions)
        setup = self._setup_marker(recipe)
        answers = self._setup_answers(recipe) if setup else []
        return LaunchSpec([str(binary), *args], {"APPIMAGE_EXTRACT_AND_RUN": "1", **env},
                          cwd=str(binary.parent), pointer=bool(setup), pointer_until=setup,
                          answers=answers)

    def _setup_answers(self, recipe: Recipe) -> list[tuple[str, list[str], str]]:
        """The recipe's answers to its first-run windows ([[launch.setup_answers]]:
        window, steps). In steps, {rom} is the first base ROM where it was put."""
        rom = str(self._req_path(recipe, recipe.requires[0])) if recipe.requires else ""
        return [(a["window"], [step.replace("{rom}", rom) for step in a["steps"]], a.get("end", ""))
                for a in recipe.launch.get("setup_answers", [])]

    def _setup_marker(self, recipe: Recipe) -> str:
        """The file a port's own first-run setup (mouse-only dialogs) creates,
        if that setup is still to do; else ""."""
        done = recipe.launch.get("setup_done")
        if not done:
            return ""
        path = (self.ctx.paths.home / done[2:]) if done.startswith("~/") else self._dir(recipe) / done
        return "" if path.exists() else str(path)


# ---- helpers (run in threads) ---------------------------------------------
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

def seed_settings(path: Path, values: dict) -> None:
    """Fill in settings a port would otherwise ask for on first start, in a
    ``key value`` per line config file. Only empty or missing keys change, so
    the player's own choices stay."""
    lines = path.read_text().splitlines() if path.is_file() else []
    seen = set()
    for i, line in enumerate(lines):
        key, _, value = line.partition(" ")
        if key in values:
            seen.add(key)
            if not value.strip():
                lines[i] = f"{key} {values[key]}"
    lines += [f"{k} {v}" for k, v in values.items() if k not in seen]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")



def _github_latest(repo: str) -> dict:
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                     headers={"User-Agent": USER_AGENT,
                                              "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _download(url: str, dest: Path, job) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while chunk := response.read(1 << 20):
            out.write(chunk)
            done += len(chunk)
            job.update(downloaded=done, total=total, progress=done / total if total else -1)


def _unpack(archive: Path, dest: Path) -> None:
    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
    elif re.search(r"\.tar(\.\w+)?$|\.tgz$", name):
        with tarfile.open(archive) as tf:
            tf.extractall(dest, filter="data")
    else:
        archive.chmod(0o755)  # AppImage or bare binary: keep as-is
        return
    archive.unlink()
    entries = [p for p in dest.iterdir()]
    # Flatten a single top-level directory, the common release layout.
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for child in inner.iterdir():
            child.rename(dest / child.name)
        inner.rmdir()
    # A zip that only wraps a tarball (keeps Unix permissions): unpack that too.
    elif len(entries) == 1 and re.search(r"\.tar(\.\w+)?$|\.tgz$", entries[0].name.lower()):
        _unpack(entries[0], dest)


_N64_MAGIC = {bytes.fromhex("37804012"): 2,   # .v64: 16-bit byte-swapped
              bytes.fromhex("40123780"): 4}   # .n64: 32-bit little-endian
_n64_cache: dict[tuple, tuple[str, str]] = {}


def n64_to_z64(data: bytes) -> bytes:
    """An N64 ROM in big-endian (.z64) order, whatever order it came in."""
    width = _N64_MAGIC.get(data[:4])
    if width is None:
        return data
    out = bytearray(data)
    for i in range(width):
        out[i::width] = data[width - 1 - i::width]
    return bytes(out)


def n64_hashes(hashes: dict[Path, tuple[str, str]]) -> dict[Path, tuple[str, str]]:
    """sha1/md5 of the .z64 form of every byte-swapped N64 ROM among the files."""
    import hashlib
    result = {}
    for path in hashes:
        try:
            st = path.stat()
            if st.st_size > (64 << 20) or st.st_size % 4:
                continue
            with open(path, "rb") as fh:
                if fh.read(4) not in _N64_MAGIC:
                    continue
            key = (str(path), st.st_size, st.st_mtime)
            if key not in _n64_cache:
                data = n64_to_z64(path.read_bytes())
                _n64_cache[key] = (hashlib.sha1(data).hexdigest(), hashlib.md5(data).hexdigest())
            result[path] = _n64_cache[key]
        except OSError:
            continue
    return result


def _blocked(needs: list[dict], romm_signed_in: bool) -> str:
    """Why a port cannot be installed yet: a base ROM that is nowhere to be
    found. Empty when everything it needs is at hand."""
    absent = [n["name"] for n in needs if n["state"] == "missing"]
    if not absent:
        return ""
    what = " and ".join(absent)
    if romm_signed_in:
        return f"Your RomM server does not have {what}. Add it to RomM and it is fetched when you install."
    return f"Needs {what}. Sign in to RomM (Accounts) to fetch it from there, or copy it to the console's Inbox."


def _local_hashes(*folders: Path) -> set[str]:
    """sha1/md5 of ROM-sized files on the console, plus the .z64 form of
    byte-swapped N64 dumps. Big files (disc images) are skipped: no base ROM
    a port needs is anywhere near their size."""
    found: dict[Path, tuple[str, str]] = {}
    from .emulation import _digests
    for folder in folders:
        for path in folder.rglob("*") if folder.is_dir() else []:
            try:
                if not path.is_file() or path.stat().st_size > (128 << 20):
                    continue
                md5, sha1 = _digests(path)
            except OSError:
                continue
            found[path] = (sha1, md5)
    out = {h for pair in found.values() for h in pair}
    out.update(h for pair in n64_hashes(found).values() for h in pair)
    return out


def hash_files(*folders: Path) -> dict[Path, tuple[str, str]]:
    """sha1/md5 of every file under the folders (bounded to 1 GiB per file;
    cached by size and mtime, so unchanged files are read once)."""
    from .emulation import _digests
    result = {}
    for folder in folders:
        for path in folder.rglob("*") if folder.is_dir() else []:
            if not path.is_file() or path.stat().st_size > (1 << 30):
                continue
            md5, sha1 = _digests(path)
            result[path] = (sha1, md5)
    return result


# What ports keep their progress in, next to themselves (portable mode):
# a saves folder (recompilations, Ghostship) or *.sav files (Starship, SpaghettiKart).
SAVE_NAMES = ("saves", "Saves")
SAVE_SUFFIXES = (".sav",)


def _move_saves(src: Path, dest: Path) -> None:
    """Move a port's save files and folders from src to dest, replacing older copies."""
    if not src.is_dir():
        return
    for entry in src.iterdir():
        if entry.name in SAVE_NAMES or (entry.is_file() and entry.suffix.lower() in SAVE_SUFFIXES):
            dest.mkdir(parents=True, exist_ok=True)
            target = dest / entry.name
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
            shutil.move(str(entry), str(target))
