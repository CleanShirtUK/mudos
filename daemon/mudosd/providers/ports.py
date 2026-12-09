"""PC ports and recompilations, from Quiver's catalogue.

The list is quiverlauncher.com's public catalogue (the one Quiver Launcher
uses): for every port, its GitHub releases with each file's SHA-256, which
copy of the original game it takes (the dumps it accepts, by hash) and where
that copy goes (a file next to the port, a command-line flag, an argument or
an environment variable). Only ports the console can set up with nothing
asked of the player are listed: a Linux release, and every file it needs
delivered one of those ways.

The original game comes from the player's RomM server (matched by hash, or
by title and system and then checked) or from their phone: a one-time link
the console shows as a QR code (see Companion.request_file). Either way the
copy is checked against the dumps the port accepts before it is used.

Browsed in the Store; once installed a port is in the Library as "PC Ports".
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import tarfile
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
from pathlib import Path
from typing import Any

from ..metadata import Http, best_match
from .base import LaunchSpec, Provider, ProviderError

log = logging.getLogger("mudosd.ports")

API = "https://api.quiverlauncher.com/api/v1"
FALLBACK_API = "https://famous-wildebeest-660.convex.site/api/v1"
CATALOGUE_AGE = 12 * 3600
USER_AGENT = "mudos"
STATE = ".mudos-port.json"
PREPARE_LIMIT = 300     # seconds a port's first-run setup may take, at most
PREPARE_IDLE = 30       # ...and to start writing its archive

# Quiver's console ids → RomM's platform slugs.
ROMM_PLATFORMS = {
    "n64": {"n64"}, "ps1": {"psx"}, "snes": {"snes"}, "gcn": {"ngc"}, "gen": {"genesis", "genesis-slash-megadrive", "megadrive"},
    "gba": {"gba"}, "gbc": {"gbc"}, "gb": {"gb"}, "nes": {"nes", "famicom"}, "nds": {"nds"}, "ps2": {"ps2"},
    "psp": {"psp"}, "wii": {"wii"}, "dreamcast": {"dc"}, "arcade": {"arcade", "mame", "neogeoaes", "neogeomvs"},
    "sms": {"sms"}, "segacd": {"segacd"}, "32x": {"sega32"}, "vb": {"virtualboy"}, "3ds": {"3ds"},
    "x360": {"xbox360"}, "og xbox": {"xbox"}, "ps3": {"ps3"}, "ps4": {"ps4"}, "switch": {"switch"},
    "wiiu": {"wiiu"}, "saturn": {"saturn"},
}
CONSOLE_NAMES = {
    "n64": "Nintendo 64", "ps1": "PlayStation", "snes": "Super Nintendo", "gcn": "GameCube", "gen": "Mega Drive",
    "gba": "Game Boy Advance", "gbc": "Game Boy Color", "gb": "Game Boy", "nes": "NES", "nds": "Nintendo DS",
    "ps2": "PlayStation 2", "psp": "PSP", "wii": "Wii", "dreamcast": "Dreamcast", "arcade": "Arcade",
    "sms": "Master System", "segacd": "Mega-CD", "32x": "32X", "vb": "Virtual Boy", "3ds": "Nintendo 3DS",
    "x360": "Xbox 360", "og xbox": "Xbox", "ps3": "PlayStation 3", "ps4": "PlayStation 4", "switch": "Switch",
    "switch2": "Switch 2", "wiiu": "Wii U", "saturn": "Saturn",
}
# Not from a console: game data from PC releases, which the player has as folders.
NOT_CONSOLES = {"pc", "mobile", "ami", "dos"}

_N64_MAGIC = {bytes.fromhex("37804012"): 2,   # .v64: 16-bit byte-swapped
              bytes.fromhex("40123780"): 4}   # .n64: 32-bit little-endian


class PortsProvider(Provider):
    id = "ports"
    name = "PC Ports"
    kind = "store"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._http = Http(0.2)
        self._catalogue: list[dict] | None = None
        self._fetched = 0.0
        self._loading: asyncio.Task | None = None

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

    def _folder(self, entry: dict) -> Path:
        name = re.sub(r"[^A-Za-z0-9._-]+", "", entry["launcher"].get("folderName") or "") or entry["slug"]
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
            page = self._get("/apps?limit=100&os=linux&setup=easy" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else ""))
            if not isinstance(page, dict):
                break
            items += page.get("items") or []
            cursor = page.get("nextCursor") or ""
            if page.get("isDone") or not cursor or not page.get("items"):
                break
        return [e for e in items if suitable(e)]

    async def catalogue_entries(self, fresh: bool = False) -> list[dict]:
        """Every port the console can set up by itself."""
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
            return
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

    def held_for(self, entry: dict, setup: dict) -> Path | None:
        """The copy the player sent for this file, if any: its main file (a
        disc's .cue, whose tracks sit beside it)."""
        files = sorted(p for p in (self._held / entry["slug"] / setup["id"]).glob("*") if p.is_file())
        return next((p for p in files if p.suffix.lower() in DISC_SHEETS), files[0] if files else None)

    def romm_match(self, entry: dict, setup: dict, index: list[dict]) -> dict | None:
        """The RomM ROM that is this port's game: one of the accepted dumps by
        sha1 or CRC32; only when the port publishes neither (sha256 only, or
        any copy), the game by title on the same system, checked once it is
        downloaded."""
        sha1s = {d["value"].lower() for d in setup.get("accepted") or [] if d.get("algo") == "sha1"}
        crcs = {c["value"].lower().zfill(8) for c in setup.get("crc32") or []}
        for rom in index:
            if rom["sha1"] in sha1s or (rom["crc"] and rom["crc"].zfill(8) in crcs):
                return rom
        if sha1s or crcs:
            return None          # the server has no copy it takes (perhaps another revision)
        slugs = set().union(*(ROMM_PLATFORMS.get(c, set()) for c in entry.get("consoles") or []))
        candidates = [r for r in index if r["platform"] in slugs and _right_kind(setup, r["file"])]
        if not candidates:
            return None
        for game in entry.get("games") or []:
            if hit := best_match(game["title"], candidates):
                return hit
        return None

    def rom_state(self, entry: dict, index: list[dict] | None = None) -> list[dict]:
        """Each file the port needs and where it would come from:
        [{id, label, state: console | romm | missing, versions}]."""
        index = self._romm().rom_index() if index is None and self._romm() else (index or [])
        out = []
        for setup in needed(entry):
            state = ("console" if self.held_for(entry, setup)
                     else "romm" if self.romm_match(entry, setup, index) else "missing")
            out.append({"id": setup["id"], "label": setup.get("label") or "The game", "state": state,
                        "prompt": setup.get("prompt") or "",
                        "versions": [d.get("label") for d in setup.get("accepted") or [] if d.get("label")],
                        "extensions": setup.get("extensions") or []})
        return out

    # ---- the Store's view ---------------------------------------------------------------
    def _card(self, entry: dict, needs: list[dict], installed: set[str]) -> dict:
        art = entry.get("libraryArt") or {}
        missing = any(n["state"] == "missing" for n in needs)
        return {
            "id": "port:" + entry["slug"], "title": entry["name"], "offers": [],
            "art": {"cover": art.get("capsule") or entry.get("artwork") or "", "wide": art.get("header") or "",
                    "hero": art.get("hero") or "", "logo": art.get("logo") or ""},
            "port": {"slug": entry["slug"], "project": entry.get("projectName") or "",
                     "consoles": [CONSOLE_NAMES.get(c, c) for c in entry.get("consoles") or []],
                     "rom": "missing" if missing else "romm" if any(n["state"] == "romm" for n in needs) else "console",
                     "installed": entry["slug"] in installed},
        }

    def _installed(self) -> set[str]:
        return {g["key"] for g in self.ctx.db.games(self.id) if g["installed"]}

    async def sections(self) -> list[dict]:
        """The Store's shelves: ports whose game is at hand (RomM, or sent
        before), then ports still waiting for it. Most liked first."""
        entries = sorted(await self.catalogue_entries(), key=_liked)
        romm = self._romm()
        index = romm.rom_index() if romm else []
        installed = self._installed()
        ready, waiting = [], []
        for entry in entries:
            needs = self.rom_state(entry, index)
            card = self._card(entry, needs, installed)
            (waiting if card["port"]["rom"] == "missing" else ready).append(card)
        sections = []
        if ready:
            sections.append({"id": "ports-ready", "title": "PC ports & recompilations: your game is ready",
                             "items": ready})
        if waiting:
            sections.append({"id": "ports-needed", "title": "PC ports & recompilations: send your copy of the game",
                             "items": waiting})
        return sections

    async def search(self, query: str) -> list[dict]:
        words = query.casefold().split()
        hits = [e for e in await self.catalogue_entries()
                if all(w in " ".join([e["name"], e.get("projectName") or ""] +
                                     [g["title"] for g in e.get("games") or []]).casefold() for w in words)]
        installed = self._installed()
        return [self._card(e, self.rom_state(e), installed) for e in sorted(hits, key=_liked)]

    async def detail(self, slug: str) -> dict:
        entry = await self.entry(slug)
        needs = self.rom_state(entry)
        card = self._card(entry, needs, self._installed())
        verified = entry.get("verified") or {}
        return {**card, "description": entry.get("description") or "", "needs": needs,
                "gameId": f"{self.id}:{slug}", "version": verified.get("version") or entry.get("lastReleaseVersion") or "",
                "developer": (entry.get("developer") or {}).get("name") or "",
                "liked": entry.get("recommended") or 0,
                "reports": (entry.get("recommended") or 0) + (entry.get("reportIssues") or 0) + (entry.get("reportBroken") or 0),
                "rommSignedIn": self._romm() is not None}

    async def choose(self, slug: str) -> str:
        """Put a port in the library (not yet installed); returns its game id."""
        entry = await self.entry(slug)
        missing = [n["label"] for n in self.rom_state(entry) if n["state"] == "missing"]
        if missing:
            raise ProviderError("Needs " + " and ".join(missing) + " first.")
        chosen = self._chosen()
        chosen[slug] = entry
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
        waiting = [s for s in needed(entry) if not self.held_for(entry, s)]
        if not waiting:
            raise ValueError("This port has everything it needs.")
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
            self.ctx.rpc.notify("ports.changed", {"slug": slug})
            return setup.get("label") or "the game"
        raise ValueError(reasons[0] if reasons else "That is not a file this port takes.")

    # ---- for the shell ------------------------------------------------------------------
    async def rpc_detail(self, slug: str) -> dict:
        return await self.detail(slug)

    async def rpc_install(self, slug: str) -> dict:
        """Add the port to the library and install it: the download's job."""
        game_id = await self.choose(slug)
        return self.ctx.library.rpc_install(game_id)

    async def rpc_request_rom(self, slug: str) -> dict:
        """A one-time link for the player's phone to send the game the port
        still needs: {url, expires, label}."""
        entry = await self.entry(slug)
        missing = [n for n in self.rom_state(entry) if n["state"] == "missing"]
        if not missing:
            raise ProviderError("It has everything it needs.")
        need = missing[0]
        what = (" (" + ", ".join(need["versions"]) + ")") if need["versions"] else ""
        return self.ctx.companion.request_file(
            key="port:" + slug, title=f"{entry['name']}: {entry.get('projectName') or ''}".rstrip(": "),
            ask=f"Send your copy of {need['label']}{what}.",
            note=need["prompt"] or "The console checks it is a copy this port takes before using it.",
            extensions=need["extensions"], accept=lambda path: self.accept_sent(slug, path))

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
            entries.append({
                "key": slug, "title": entry["name"], "platform": "linux",
                "installed": bool(state), "install_path": str(folder),
                "art": {k: v for k, v in {"cover": art.get("capsule"), "hero": art.get("hero"),
                                          "logo": art.get("logo"), "landscape": art.get("header"),
                                          "icon": entry.get("artwork")}.items() if v},
                "extra": {"description": entry.get("description") or "", "project": entry.get("projectName") or "",
                          "version": (state or {}).get("version", ""),
                          "source": entry.get("projectName") or ""},
            })
        return entries

    async def install(self, game: dict, job) -> None:
        entry = self._chosen().get(game["key"])
        if not entry:
            raise ProviderError(f"{game['title']} is no longer chosen")
        job.update(stage="Finding the release", progress=-1, force=True)
        release = await asyncio.to_thread(self._release, entry)
        settings = release.get("installationOverride") or entry["launcher"]
        asset = pick_asset(release.get("assets") or [], settings.get("releaseAssetFilter") or "")
        if not asset:
            raise ProviderError(f"{entry['name']} {release.get('version', '')} has no Linux download.")
        checksum = (asset.get("checksum") or "").removeprefix("sha256:")
        if not checksum:
            raise ProviderError(f"{entry['name']} {release.get('version', '')} is not verified yet. Try again later.")
        folder = self._folder(entry)
        staging = folder.with_name(folder.name + ".new")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        try:
            job.update(stage="Downloading", progress=0.0, total=asset.get("size") or 0, force=True)
            archive = staging / Path(asset["filename"]).name
            await asyncio.to_thread(_download, asset["url"], archive, job, checksum)
            job.update(stage="Unpacking", progress=-1, force=True)
            await asyncio.to_thread(_unpack, archive, staging)
            exe = find_executable(staging, settings)
            if not exe:
                raise ProviderError(f"Could not find {entry['name']}'s program in its download.")
            for name in settings.get("filesToAdd") or []:
                target = _inside(staging, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
            # An update keeps everything the port made (saves, settings, its
            # extracted game data): the new files go over the old folder.
            if folder.is_dir():
                await asyncio.to_thread(_merge, staging, folder)
            else:
                staging.rename(folder)
            launch = []
            for setup in needed(entry, settings):
                launch.append(await self._provide(entry, setup, folder, job))
            exe = folder / exe.relative_to(staging)
            _write_state(folder, {"slug": entry["slug"], "version": release.get("version", ""),
                                  "exe": str(exe.relative_to(folder)), "launch": launch})
            await self._prepare(entry, folder, exe, launch, job)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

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
        env = {**os.environ, "DISPLAY": display, "APPIMAGE_EXTRACT_AND_RUN": "1", "SDL_AUDIODRIVER": "dummy"}
        env.pop("WAYLAND_DISPLAY", None)
        proc = None
        try:
            await asyncio.sleep(1)
            if exe.suffix.lower() == ".appimage":
                await asyncio.to_thread(_clear_appimage_extractions)
            proc = await asyncio.create_subprocess_exec(*argv, cwd=str(exe.parent), env=env,
                                                        stdout=asyncio.subprocess.DEVNULL,
                                                        stderr=asyncio.subprocess.DEVNULL)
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
            for p in (proc, xvfb):
                if p and p.returncode is None:
                    p.terminate()
                    try:
                        await asyncio.wait_for(p.wait(), 5)
                    except asyncio.TimeoutError:
                        p.kill()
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
        shutil.rmtree(temp, ignore_errors=True)
        try:
            held = self.held_for(entry, setup)
            if held is not None:
                files, source = [p for p in held.parent.iterdir() if p.is_file()], "The copy you sent"
            else:
                romm = self._romm()
                rom = self.romm_match(entry, setup, romm.rom_index()) if romm else None
                if not rom:
                    raise ProviderError(f"Needs {setup.get('label') or 'the game'}: send it from your phone "
                                        f"(the Store shows a link), or add it to RomM.")
                files = await romm.fetch_rom(rom, temp, job, unpack=not _takes_zip(setup))
                source = f"RomM's copy of {rom['name'] or rom['file']}"
            job.update(stage="Checking the game", progress=-1, force=True)
            temp.mkdir(parents=True, exist_ok=True)
            main, extras, why = await asyncio.to_thread(pick_dump, files, setup, temp)
            if main is None:
                raise ProviderError(f"{source} is not a copy {entry.get('projectName') or entry['name']} takes. {why}")
            if setup.get("destination"):
                target = _root(setup, folder) / setup["destination"]
            else:
                name = main.name if main.suffix.lower() in DISC_SHEETS else setup["id"] + _suffix(main, setup)
                target = folder / ".mudos-roms" / setup["id"] / name
            target.parent.mkdir(parents=True, exist_ok=True)
            for f, to in [(main, target), *((t, target.parent / t.name) for t in extras)]:
                if not (to.is_file() and _same(f, to)):
                    await asyncio.to_thread(shutil.copyfile, f, to)
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        return {"path": str(target), "flag": setup.get("flag") or "", "env": setup.get("env") or "",
                "positional": bool(setup.get("positional")) and not setup.get("flag")}

    async def uninstall(self, game: dict) -> None:
        chosen = self._chosen()
        entry = chosen.pop(game["key"], None)
        if entry:
            await asyncio.to_thread(shutil.rmtree, self._folder(entry), True)
            self._save_chosen(chosen)

    async def launch(self, game: dict) -> LaunchSpec:
        entry = self._chosen().get(game["key"])
        folder = self._folder(entry) if entry else None
        state = _read_state(folder) if folder else None
        if not state:
            raise ProviderError(f"{game['title']} is not installed")
        exe = folder / state["exe"]
        if not exe.is_file():
            raise ProviderError(f"{game['title']} is damaged; reinstall it")
        exe.chmod(exe.stat().st_mode | 0o111)
        argv, env = [str(exe)], {}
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


def suitable(entry: dict) -> bool:
    """A port the console can set up with nothing asked of the player."""
    consoles = set(entry.get("consoles") or [])
    files = needed(entry)
    return (entry.get("projectType") == "port" and "linux" in (entry.get("supportedOS") or [])
            and bool(consoles) and not consoles & NOT_CONSOLES
            and bool(files) and all(deliverable(s) for s in files)
            and bool((entry.get("verified") or {}).get("pinned")))


def _liked(entry: dict) -> tuple:
    good = (entry.get("recommended") or 0) + 0.5 * (entry.get("reportIssues") or 0)
    total = (entry.get("recommended") or 0) + (entry.get("reportIssues") or 0) + (entry.get("reportBroken") or 0)
    return (-(good + 1) / (total + 2), -total, entry["name"].casefold())


def pick_asset(assets: list[dict], pattern: str) -> dict | None:
    """The Linux x86-64 file: an AppImage first, then an archive."""
    linux = [a for a in assets if a.get("os") == "linux" and a.get("architecture") in ("x64", "universal", "unknown")]
    if pattern:
        try:
            matched = [a for a in linux if re.search(pattern, a["filename"], re.I)]
            linux = matched or linux
        except re.error:
            pass
    rank = {"appimage": 0, "zip": 1, "tar.gz": 2, "tar.xz": 2, "tar.bz2": 2, "tgz": 2}
    linux = [a for a in linux if not re.search(r"arm|aarch64|\.deb$|\.rpm$|\.flatpak$", a["filename"], re.I)]
    return min(linux, key=lambda a: rank.get((a.get("format") or "").lower(), 5), default=None)


def find_executable(folder: Path, settings: dict) -> Path | None:
    """The program to start: the catalogue's choice (globs), else the one
    AppImage, else the one executable file at the top."""
    files = [p for p in folder.rglob("*") if p.is_file()]
    for pattern in (settings.get("preferredExecutables") or {}).get("linux") or []:
        rx = re.compile(re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$", re.I)
        hits = sorted((p for p in files if rx.search(p.relative_to(folder).as_posix()) or rx.match(p.name)),
                      key=lambda p: len(p.parts))
        if hits:
            return hits[0]
    images = [p for p in files if p.suffix.lower() == ".appimage"]
    if len(images) == 1:
        return images[0]
    top = [p for p in folder.iterdir() if p.is_file() and _is_elf(p)]
    return top[0] if len(top) == 1 else None


def _is_elf(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(4) == b"\x7fELF" and not path.name.endswith(".so") and ".so." not in path.name
    except OSError:
        return False


DISC_SHEETS = (".cue", ".gdi")


def _takes_zip(setup: dict) -> bool:
    """An arcade set, say: the zip is the file the port wants, not a wrapper."""
    return "zip" in [e.lower().lstrip(".") for e in setup.get("extensions") or []]


def _tracks(sheet: Path) -> list[Path]:
    """The track files a .cue or .gdi names, those beside it."""
    try:
        text = sheet.read_text(errors="replace")
    except OSError:
        return []
    names = re.findall(r'^\s*FILE\s+"([^"]+)"', text, re.M | re.I) if sheet.suffix.lower() == ".cue" \
        else [line.split()[4].strip('"') for line in text.splitlines()[1:] if len(line.split()) >= 5]
    return [sheet.parent / Path(n).name for n in names if (sheet.parent / Path(n).name).is_file()]


def pick_dump(files: list[Path], setup: dict, scratch: Path | None = None) -> tuple[Path | None, list[Path], str]:
    """Among files (a download's, a zip's), the copy the port takes: (its
    main file, the tracks that go with it, "") or (None, [], why not). A disc
    sheet counts when it or one of its tracks is an accepted dump."""
    why = ""
    hashed = bool(setup.get("accepted") or setup.get("crc32"))
    for path in sorted(files, key=lambda p: p.suffix.lower() not in DISC_SHEETS):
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
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0) or job.total or 0
        done = 0
        while chunk := response.read(1 << 20):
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
    else:
        archive.chmod(0o755)  # AppImage or bare binary: keep as-is
        return
    archive.unlink()
    entries = list(dest.iterdir())
    # Flatten a single top-level directory, the common release layout.
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for child in inner.iterdir():
            child.rename(dest / child.name)
        inner.rmdir()
    # A zip that only wraps a tarball (keeps Unix permissions): unpack that too.
    elif len(entries) == 1 and re.search(r"\.tar(\.\w+)?$|\.tgz$", entries[0].name.lower()):
        _unpack(entries[0], dest)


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
