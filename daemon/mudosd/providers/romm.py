"""RomM: a self-hosted ROM library (https://github.com/rommapp/romm) as a game source.

Signing in pairs the console with the server once: the player enters the
server's address and either the 8-digit pairing code RomM shows under
Client API Tokens (exchanged here for the token) or a token itself. The
token and address live in the provider's auth file, readable by the console
user only.

Every ROM on a platform the console emulates is listed. Installing downloads
it (and the platform's firmware) to ~/Games/romm/<system>/<rom id>/, outside
the folders the emulation provider scans, so a game is listed once; playing
it uses the emulation provider's emulators and settings.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.client
import json
import math
import os
import threading
import time
import re
import logging
import shutil
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from .. import integrity, ps4_pkg
from ..integrity import bytes_text
from ..seed_accounts import write_private
from .base import Provider, ProviderError, SignIn
from ..jobs import file_lock
from ..metadata import clean_title
from .emulation import (_Disc, _games_in, _thumbnails, disc_playlist, disc_key_problem,
                        launch_extensions, ps3_key_check, ps3_key_message)

log = logging.getLogger(__name__)

USER_AGENT = "mudos"
LOCAL_CHECK_EVERY = 300   # seconds before asking again whether the address at home answers
PAGE = 500
COMPLETE = ".mudos-complete"
KEPT_IN = ("mudos-roms", ".mudos-roms")   # where a port keeps its game files (the second from RC3 and before)
SURE_BY_SIZE = 1 << 20    # a file this big with the very size RomM gives is the same one, whatever its name


class RommProvider(Provider):
    id = "romm"
    name = "RomM"
    kind = "store"
    needs_account = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._me: tuple[str, str] | None = None   # (url, account name)
        self._index: list[dict] | None = None     # every ROM on the server (see rom_index)

    # ---- credentials -------------------------------------------------------
    @property
    def _auth_file(self) -> Path:
        return self.ctx.paths.provider_config(self.id) / "auth.json"

    def _auth(self) -> dict[str, str] | None:
        try:
            data = json.loads(self._auth_file.read_text())
        except (OSError, ValueError):
            return None
        if not (isinstance(data, dict) and data.get("url") and data.get("token")):
            return None
        # At home, the server's local address when it answers there (F7):
        # faster than going out and back in, and it works when the public
        # address does not. Which one is chosen in the background, never
        # holding up a request; the public address until the first check.
        if local := data.get("localUrl"):
            data["publicUrl"] = data["url"]
            if self._local_ok(local):
                data["url"] = local
        return data

    def _local_ok(self, local: str) -> bool:
        seen = getattr(self, "_local_seen", None)
        if seen is None or seen[0] != local or time.monotonic() - seen[2] > LOCAL_CHECK_EVERY:
            if not getattr(self, "_local_checking", False):
                self._local_checking = True
                threading.Thread(target=self._check_local, args=(local,), daemon=True).start()
        return bool(seen and seen[0] == local and seen[1])

    def _check_local(self, local: str) -> None:
        try:
            req = urllib.request.Request(local + "/api/heartbeat", headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=3) as resp:
                ok = resp.status == 200
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            ok = False
        previous = getattr(self, "_local_seen", None)
        if not previous or previous[1] != ok:
            log.info("RomM: %s", f"using the address at home, {local}" if ok else "the address at home does not answer; using the public one")
        self._local_seen = (local, ok, time.monotonic())
        self._local_checking = False

    def _save_auth(self, url: str, token: str, local: str = "") -> None:
        write_private(self._auth_file, json.dumps(
            {"url": url, "token": token, **({"localUrl": local} if local else {})}).encode())
        self._local_seen = None

    # ---- http --------------------------------------------------------------
    def _request(self, path: str, *, auth: dict | None = None, data: bytes | None = None,
                 base: str | None = None, timeout: int = 30) -> urllib.request.Request:
        auth = auth or self._auth()
        if not auth and base is None:
            raise ProviderError("Sign in to RomM first.")
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {auth['token']}"
        if data is not None:
            headers["Content-Type"] = "application/json"
        return urllib.request.Request((base or auth["url"]) + path, data=data, headers=headers)

    def _get_json(self, path: str, auth: dict | None = None) -> Any:
        try:
            with urllib.request.urlopen(self._request(path, auth=auth), timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as err:
            if err.code in (401, 403):
                raise ProviderError("RomM refused the console's token. Sign in to RomM again.") from err
            raise ProviderError(f"RomM error {err.code}.") from err
        except (OSError, http.client.HTTPException, ValueError) as err:
            raise ProviderError("Could not reach the RomM server.") from err

    # ---- status ------------------------------------------------------------
    def has_credentials(self) -> bool:
        return self._auth_file.is_file()

    async def account(self) -> dict[str, Any] | None:
        auth = self._auth()
        if not auth:
            return None
        public = auth.get("publicUrl") or auth["url"]
        if not self._me or self._me[0] != public:
            name = urllib.parse.urlparse(public).hostname or public
            try:  # a friendlier name when the token may read the user (scope me.read)
                me = await asyncio.to_thread(self._get_json, "/api/users/me", auth)
                name = f"{me.get('username') or name} on {urllib.parse.urlparse(public).hostname}"
            except ProviderError:
                pass
            self._me = (public, name)
        return {"name": self._me[1]}

    # ---- sign in -----------------------------------------------------------
    async def sign_in_start(self) -> SignIn:
        previous = self._auth()
        return SignIn(
            method="form", url="",
            message="In RomM, open Administration › Client API Tokens, create a token for this "
                    "console and choose Pair to get a code.",
            fields=[
                {"id": "url", "label": "Server address", "kind": "url",
                 "value": (previous.get("publicUrl") or previous["url"]) if previous else "https://"},
                {"id": "localUrl", "label": "Address at home (optional)", "kind": "url", "optional": True,
                 "value": (previous or {}).get("localUrl", "")},
                # Signed in already: leave it empty to keep the token (to add
                # the address at home without pairing again).
                {"id": "code", "label": "Pairing code (or the token itself)", "kind": "code", "value": "",
                 "optional": bool(previous)},
            ])

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        try:
            values = captured if isinstance(captured, dict) else json.loads(captured)
        except (TypeError, ValueError):
            raise ProviderError("Enter the server address and pairing code.") from None
        url = _normalise_url(values.get("url", ""))
        # At home a server is usually plain http: that unless a scheme is given.
        local = str(values.get("localUrl") or "").strip()
        local = "" if local in ("", "https://", "http://") else _normalise_url(local if "://" in local else "http://" + local)
        code = "".join(str(values.get("code", "")).split())
        previous = self._auth()
        if not code and previous:
            code = previous["token"]
        if not url or not code:
            raise ProviderError("Enter the server address and pairing code.")
        token = code if code.startswith("rmm_") else await asyncio.to_thread(self._exchange, url, code)
        auth = {"url": url, "token": token}
        platforms = await asyncio.to_thread(self._get_json, "/api/platforms", auth)
        if not isinstance(platforms, list):
            raise ProviderError("That server did not answer like RomM.")
        self._save_auth(url, token, local)
        self._me = None
        self._index = None
        self._index_file.unlink(missing_ok=True)

    def _exchange(self, url: str, code: str) -> str:
        body = json.dumps({"code": code}).encode()
        request = self._request("/api/client-tokens/exchange", auth={}, base=url, data=body)
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                data = json.load(resp)
        except urllib.error.HTTPError as err:
            raise ProviderError("RomM did not accept that code. Codes last 5 minutes; "
                                "make a new one and try again.") from err
        except (urllib.error.URLError, TimeoutError, ValueError) as err:
            raise ProviderError("Could not reach the RomM server at that address.") from err
        token = _find_token(data)
        if not token:
            raise ProviderError("RomM did not return a token.")
        return token

    async def sign_out(self) -> None:
        self._auth_file.unlink(missing_ok=True)
        self._me = None

    # ---- catalogue ---------------------------------------------------------
    @property
    def _emulation(self):
        return self.ctx.library.provider("emulation")

    def _folder(self, system_id: str, rom_id: int | str, install_root: Path | None = None) -> Path:
        if install_root is not None:
            return Path(install_root) / system_id / str(rom_id)
        storage = getattr(self.ctx, "storage", None)
        roots = storage.provider_roots(self.id) if storage else [self.ctx.paths.install_root(self.id)]
        for root in roots:
            candidate = root / system_id / str(rom_id)
            if (candidate / COMPLETE).is_file():
                return candidate
        return self.ctx.paths.install_root(self.id) / system_id / str(rom_id)

    async def catalogue(self) -> list[dict]:
        if not self._auth():
            return []
        emulation = self._emulation
        platforms = await asyncio.to_thread(self._get_json, "/api/platforms")
        systems, slugs = {}, {}
        for p in platforms:
            if not isinstance(p, dict) or "id" not in p:
                log.warning("RomM: skipped malformed platform row: %r", p)
                continue
            pid = p["id"]
            slug = p.get("slug", "")
            fs_slug = p.get("fs_slug", "")
            if isinstance(pid, bool) or not isinstance(pid, (int, str)):
                log.warning("RomM: skipped malformed platform row (id=%r): invalid platform id", pid)
                continue
            if not isinstance(slug, str) or not isinstance(fs_slug, str):
                log.warning("RomM: skipped malformed platform row (id=%r): invalid slug", pid)
                continue
            try:
                system = emulation.system_for(slug, fs_slug)
            except (TypeError, ValueError, AttributeError) as err:
                log.warning("RomM: skipped malformed platform row (id=%r): %s", pid, err)
                continue
            slugs[pid] = slug
            if system and p.get("rom_count"):
                systems[pid] = system
        entries, index = [], []
        offset = 0
        while True:
            query = urllib.parse.urlencode({"limit": PAGE, "offset": offset, "order_by": "name"})
            page = await asyncio.to_thread(self._get_json, f"/api/roms?{query}")
            if not isinstance(page, dict) or not isinstance(page.get("items"), list):
                # Not a library with no games in it: those here stay listed.
                raise ProviderError("The RomM server's answer could not be read.")
            items = page["items"]
            for rom in items:
                if not _usable(rom):    # one odd row must not hide the rest
                    log.warning("RomM: a game was left out, its id or file name cannot be used")
                    continue
                try:
                    missing = bool(rom.get("missing_from_fs"))
                    platform_id = rom.get("platform_id")
                    system = systems.get(platform_id)
                    size = _parse_size(rom.get("fs_size_bytes"))
                    row_index = None if missing else _index_entry(rom, slugs.get(platform_id, ""), size)
                    entry = None if (not system or missing) else self._entry(rom, system, size)
                except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as err:
                    log.warning("RomM: skipped malformed game row (id=%r): %s", rom.get("id"), err)
                    continue
                if row_index is not None:
                    index.append(row_index)
                if entry is not None:
                    entries.append(entry)
            offset += len(items)
            if not items or offset >= int(page.get("total") or 0):
                break
        entries += self._kept({e["key"] for e in entries})
        if index != self._index:
            self._index = index
            await asyncio.to_thread(_write_json, self._index_file, index)
            self.ctx.rpc.notify("romm.indexChanged", {})
        return entries

    def _kept(self, listed: set[str]) -> list[dict]:
        """Games downloaded here that the server no longer lists (deleted
        there, or it is reading its folders again): still here to play, and to
        uninstall, with their play time."""
        return [{k: g[k] for k in ("key", "title", "platform", "installed", "install_path", "install_size",
                                   "download_size", "art", "extra")}
                for g in self.ctx.db.games(self.id)
                if g["installed"] and g["key"] not in listed and g["install_path"]
                and (Path(g["install_path"]) / COMPLETE).is_file()]

    def _entry(self, rom: dict, system, size: int | None = None) -> dict:
        if size is None:
            size = _parse_size(rom.get("fs_size_bytes"))
        folder = self._folder(system.id, rom["id"])
        installed = (folder / COMPLETE).is_file()
        fs_name = rom.get("fs_name") if isinstance(rom.get("fs_name"), str) else ""
        stem = _clean_name(rom.get("fs_name_no_ext"), fs_name)
        art = _thumbnails(system, stem)
        if str(rom.get("url_cover") or "").startswith("https://"):
            art = {**art, "cover": rom["url_cover"]}
        raw_title = _clean_name(rom.get("name"), fs_name) or stem
        matched = bool(rom.get("igdb_id") or rom.get("sgdb_id"))
        title = raw_title if matched else (clean_title(raw_title) or raw_title)
        return {
            "key": str(rom["id"]),
            "title": title,
            "platform": system.id,
            "installed": installed,
            "install_path": str(folder) if installed else "",
            "install_size": size if installed else 0,
            "download_size": size,
            "art": art,
            "extra": {"system": system.id, "rom_id": rom["id"], "fs_name": fs_name,
                      "platform_id": rom.get("platform_id"),
                      # A folder on the server: RomM sends its one file, or a zip of several.
                      "folder": not rom.get("has_simple_single_file", True),
                      # RomM's checksum of the file, when it made one (it skips big files).
                      "sha1": (rom.get("sha1_hash") or "") if rom.get("has_simple_single_file", True) else "",
                      "source": f"RomM, {system.title}",
                      "description": rom.get("summary") or "",
                      "info": _info(rom),
                      **({"unsupported": why} if (why := _unplayable(rom, system) or (
                          "PS5 games play on the ASRock BC-250 only"
                          if system.kyty and getattr(self.ctx, "profile", "") != "bc250" else "")) else {})},
        }

    # ---- every ROM on the server, for PC ports that need one --------------
    @property
    def _index_file(self) -> Path:
        return self.ctx.paths.data / "romm-index.json"

    def rom_index(self) -> list[dict]:
        """Every ROM on the server, emulated here or not, as of the last
        refresh: [{id, name, file, platform (RomM's slug), size, sha1, md5,
        crc}]. Kept on disk, so a server that is briefly away still counts."""
        if not self._auth():
            return []
        if self._index is None:
            try:
                kept = json.loads(self._index_file.read_text())
            except (OSError, ValueError):
                kept = []
            self._index = []
            if isinstance(kept, list):
                for r in kept:
                    if not (isinstance(r, dict) and _plain(r.get("file"))
                            and isinstance(r.get("platform", ""), str)):
                        continue
                    name = _clean_name(r.get("name"), r.get("file"))
                    if not name:
                        continue
                    self._index.append({**r, "name": name})       # one from before names were checked
        return self._index

    async def fetch_rom(self, rom: dict, folder: Path, job, unpack: bool = True) -> list[Path]:
        """Download one ROM of the index into ``folder`` (unpacked if it came
        zipped, unless ``unpack`` is off: arcade sets stay zips). Returns the
        files it gave."""
        folder.mkdir(parents=True, exist_ok=True)
        job.update(stage=f"Fetching {rom['name'] or rom['file']} from RomM", progress=0.0,
                   total=rom.get("size") or 0, force=True)
        path = f"/api/roms/{rom['id']}/content/{urllib.parse.quote(rom['file'])}"
        got = None if rom.get("folder") else await asyncio.to_thread(
            self._take_kept, self._kept_by_ports(rom["id"]), folder / rom["file"], rom.get("size") or 0,
            rom.get("sha1") or "", job)
        if got is None:
            got = await asyncio.to_thread(self._download, path, folder / rom["file"], job)
        # A folder game (a disc's .cue and tracks) arrives as a zip under the
        # folder's name: known by what it is, not what it is called.
        if unpack and (got.suffix.lower() == ".zip" or zipfile.is_zipfile(got)):
            await asyncio.to_thread(_unzip, got, folder)
            got.unlink(missing_ok=True)
        return [p for p in folder.rglob("*") if p.is_file()]

    def installed_files(self, rom_id) -> list[Path]:
        """The files of a game installed from RomM (to play in its emulator),
        for a port that runs on the same one. [] when it is not here whole."""
        game = self.ctx.db.game(f"romm:{rom_id}")
        folder = Path((game or {}).get("install_path") or "")
        if not (game or {}).get("install_path") or not (folder / COMPLETE).is_file():
            return []
        return sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith("."))

    def _kept_unpacked_ps4(self, rom_id) -> Path | None:
        """An already-unpacked PS4 game folder (holding ``eboot.bin``) kept by a
        port built on this ROM. Runs on the service's own thread (reads DB)."""
        db = getattr(self.ctx, "db", None)
        for port in db.games("ports") if db is not None else []:
            if (port.get("extra") or {}).get("plays") != f"romm:{rom_id}" or not port.get("install_path"):
                continue
            for name in KEPT_IN:
                top = Path(port["install_path"]) / name
                if top.is_dir() and not top.is_symlink():
                    if eboot := ps4_pkg.find_eboot(top):
                        return eboot.parent
        return None

    def _kept_by_ports(self, rom_id) -> list[Path]:
        """The game files ports built on this ROM already hold. (Reads the
        database: on the service's own thread, not a download's.)"""
        db = getattr(self.ctx, "db", None)
        found: dict[Path, None] = {}
        for port in db.games("ports") if db is not None else []:
            if (port.get("extra") or {}).get("plays") != f"romm:{rom_id}" or not port.get("install_path"):
                continue
            for name in KEPT_IN:
                top = Path(port["install_path"]) / name
                if top.is_dir() and not top.is_symlink():
                    found.update((p, None) for p in sorted(top.rglob("*")) if p.is_file())
        return list(found)

    def _take_kept(self, kept: list[Path], dest: Path, size: int, sha1: str, job) -> Path | None:
        """One file of a game from what a port already holds, in place of
        downloading it again: linked, or copied from another drive. Where it
        went, or None when none of them is that file."""
        want = sha1.lower()
        for path in kept:
            have = path.stat().st_size
            opened = dest.suffix.lower() == ".zip" and path.suffix.lower() != ".zip"   # a port had it unpacked
            if opened:
                if not want:
                    continue
            elif not have or (have != size if size else path.name != dest.name):
                continue
            elif path.name != dest.name and (path.suffix.lower() != dest.suffix.lower()
                                             or (not want and have < SURE_BY_SIZE)):
                continue
            if want:
                job.update(stage="Checking the copy on this console", progress=-1, force=True)
                if _sha1_of(path, job) != want and (opened or not _zip_holds(path, want)):
                    continue
            to = dest.with_suffix(path.suffix) if opened else dest
            to.parent.mkdir(parents=True, exist_ok=True)
            log.info("%s: from a port's copy, not downloaded", to.name)
            _link_or_copy(path, to, job)
            return to
        return None

    def rom_files(self, rom: dict) -> list[dict] | None:
        """What a folder on the server holds: [{name (its path in it), sha1,
        crc}], or None when RomM does not say (away, or an older one)."""
        try:
            detail = self._get_json(f"/api/roms/{rom['id']}")
        except ProviderError as err:
            log.info("files of %s: %s", rom.get("file"), err)
            return None
        files = detail.get("files") if isinstance(detail, dict) else None
        if not isinstance(files, list):
            return None
        out = [{"name": f"{f.get('file_path') or ''}/{f['file_name']}".lstrip("/"),
                "sha1": str(f.get("sha1_hash") or "").lower(), "crc": str(f.get("crc_hash") or "").lower()}
               for f in files if isinstance(f, dict) and isinstance(f.get("file_name"), str)]
        return out or None

    # ---- lifecycle ---------------------------------------------------------
    def _system(self, game: dict):
        system = self._emulation.system_for(game["extra"]["system"])
        if not system:
            raise ProviderError(f"{game['title']}: this console has no emulator for it")
        return system

    async def install(self, game: dict, job, install_root=None) -> None:
        extra = game["extra"]
        system = self._system(game)
        # A game that cannot play (RomM's copy cut short, a PS3 disc without its
        # key) is refused before anything is downloaded, with what to do.
        job.update(stage="Checking", progress=-1, force=True)
        await asyncio.to_thread(self._check_before, game, system)
        # The emulator first (a Flatpak for some systems), so a download is playable.
        await self._emulation.install({"title": game["title"], "extra": {"system": system.id}}, job)
        await self._firmware(extra["platform_id"], system, job)

        folder = self._folder(system.id, extra["rom_id"], install_root=install_root)
        name = extra["fs_name"]
        if (folder / COMPLETE).is_file():
            return          # here already, whole (Install pressed twice): never fetched over itself
        if system.id == "ps4":
            unpacked_src = self._kept_unpacked_ps4(extra["rom_id"])
            if unpacked_src is not None:
                job.update(stage="Linking from this console", progress=-1, force=True)
                folder.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(_link_tree_share, unpacked_src, folder / "game")
                if pick_boot(system, _games_in(folder)) is not None:
                    (folder / COMPLETE).touch()
                    if game.get("id"):
                        self.ctx.db.update_game(game["id"], install_path=str(folder))
                    log.info("%s: reused unpacked PS4 files from port (%s)", game["title"], unpacked_src)
                    return
                await asyncio.to_thread(shutil.rmtree, folder / "game", True)
        # A game of several files comes a file at a time when the server can
        # send them so (F11): each carries on from where it stopped, and the
        # files done stay done. Otherwise it comes as one zip.
        plan = await asyncio.to_thread(self._file_plan, game) if extra.get("folder") else None
        # A download the console stopped (a restart, a reboot, a pause) carries
        # on from its .part (and files already whole); anything else goes.
        if plan:
            keep = {folder / rel for _, rel, _, _ in plan["files"]}
        else:
            keep = {folder / name}
        keep = {k.with_name(k.name + ext) for k in keep for ext in (".part", ".part.tag")} | (keep if plan else set())
        if folder.is_dir():
            _clear_except(folder, keep)
        folder.mkdir(parents=True, exist_ok=True)
        path = f"/api/roms/{extra['rom_id']}/content/{urllib.parse.quote(name)}"
        job.update(stage="Downloading", progress=0.0, total=game.get("download_size") or 0, force=True)
        try:
            if plan:
                dest = await asyncio.to_thread(self._download_files, extra["rom_id"], plan, folder, job,
                                               self._kept_by_ports(extra["rom_id"]))
            else:
                dest = None if extra.get("folder", extra.get("multi")) else await asyncio.to_thread(
                    self._take_kept, self._kept_by_ports(extra["rom_id"]), folder / name,
                    int(game.get("download_size") or 0), extra.get("sha1") or "", job)
                if dest is None:
                    # Named as the server names it (a folder game arrives as its file or a zip).
                    job.update(stage="Downloading", force=True)
                    dest = await asyncio.to_thread(self._download, path, folder / name, job, extra.get("sha1", ""))
            if not plan and extra.get("folder", extra.get("multi")) and dest.suffix.lower() == ".zip":
                job.update(stage="Unpacking", progress=-1, force=True)
                await asyncio.to_thread(_unzip, dest, folder)
            job.update(stage="Checking", progress=-1, force=True)
            await asyncio.to_thread(self._check_after, game, system, folder)
            if system.id == "ps4" and pick_boot(system, _games_in(folder)) is None:
                pkgs = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".pkg")
                if pkgs:
                    await ps4_pkg.unpack_pkgs(pkgs, folder / "game", self.ctx.paths, job)
                    if pick_boot(system, _games_in(folder)) is None:
                        raise ProviderError(
                            f"{game['title']}: unpacked PlayStation 4 package did not contain eboot.bin."
                        )
                    for pkg in pkgs:
                        pkg.unlink(missing_ok=True)
                    _remove_empty_dirs(folder, keep={folder, folder / "game"})
            if system.kyty and dest.suffix.lower() == ".zar":
                # Faster to read than RomM's zstd copy: see KytyPs5Provider.to_lz4.
                await self._emulation._kyty().to_lz4(dest, job)
        except asyncio.CancelledError:
            # Stopped by the console shutting down: the .part stays to resume.
            # Deletes run in a thread: a big folder on exFAT or USB stalled
            # the loop (P2-33). The thread finishes even if this is cancelled.
            if getattr(job, "cancelled_by_player", False):
                await asyncio.to_thread(shutil.rmtree, folder, True)
            raise
        except _Interrupted:
            # What arrived stays for the next try; the rest of the folder goes.
            await asyncio.to_thread(_clear_except, folder, keep)
            raise
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, folder, True)
            raise
        (folder / COMPLETE).touch()
        # Populate install_path immediately so saves & launch work before async catalogue refresh finishes.
        if game.get("id"):
            self.ctx.db.update_game(game["id"], install_path=str(folder))

    def _file_plan(self, game: dict) -> dict | None:
        """A multi-file game's files, to fetch one at a time: [(file id, path
        in the game folder, size, sha1)] and the playlist name RomM's zip
        would carry. None when it should come as the zip: no files listed, very many
        (a request each), paths outside the game's own folder, or a server
        that answers a file's request with the whole zip (older RomM)."""
        extra = game["extra"]
        try:
            rom = self._get_json(f"/api/roms/{extra['rom_id']}")
        except ProviderError:
            return None
        if not isinstance(rom, dict) or not _plain(rom.get("fs_name")):
            return None
        files = rom.get("files") or []
        if not 1 <= len(files) <= PER_FILE_MAX:
            return None
        root = "/".join(p.strip("/") for p in (rom.get("fs_path") or "", rom.get("fs_name") or "") if p)
        plan = []
        for f in files:
            fid, name = f.get("id"), f.get("file_name") or ""
            sub = (f.get("file_path") or "").strip("/")
            if not fid or not name or "/" in name or "\\" in name:
                return None
            if sub == root:
                rel = name
            elif sub.startswith(root + "/"):
                rel = f"{sub[len(root) + 1:]}/{name}"
            else:
                return None
            if any(part in ("", ".", "..") for part in rel.split("/")):
                return None
            plan.append((fid, rel, int(f.get("file_size_bytes") or 0), f.get("sha1_hash") or ""))
        fid, rel = plan[0][0], plan[0][1]
        first = Path(rel).name
        request = self._request(f"/api/roms/{extra['rom_id']}/content/{urllib.parse.quote(first)}?file_ids={fid}")
        request.add_header("Range", "bytes=0-0")
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                served = _served_name(resp.headers.get("Content-Disposition", ""))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
            log.info("%s: no file-at-a-time download (%s); as one zip", game["title"], err)
            return None
        if served and served != first:
            log.info("%s: RomM sends %s for one file; as one zip", game["title"], served)
            return None
        return {"files": plan, "m3u": f"{rom['fs_name']}.m3u"}

    def _download_files(self, rom_id, plan: dict, folder: Path, job, kept: list[Path] = ()) -> Path:
        """Each file of the plan into the game folder, skipping those already
        whole; then RomM's playlist (its zip carries one) when the files hold
        none. Progress is over the whole game. Returns the folder."""
        files = plan["files"]
        total = sum(size for _, _, size, _ in files)
        base = 0
        for fid, rel, size, sha1 in files:
            dest = folder / rel
            whole = dest.is_file() and (not size or dest.stat().st_size == size)
            if not whole and not self._take_kept(kept, dest, size, sha1, job):
                job.update(stage="Downloading", force=True)
                dest.parent.mkdir(parents=True, exist_ok=True)
                path = f"/api/roms/{rom_id}/content/{urllib.parse.quote(dest.name)}?file_ids={fid}"
                got = self._download(path, dest, _GameProgress(job, base, total), sha1)
                if got != dest:
                    got.replace(dest)
            base += size or dest.stat().st_size
            job.update(downloaded=base, total=total, progress=base / total if total else -1)
        rels = [rel for _, rel, _, _ in files]
        if len(rels) > 1 and not any(r.lower().endswith(".m3u") for r in rels):
            (folder / plan["m3u"]).write_text("\n".join(rels) + "\n")
        return folder

    def _download(self, path: str, dest: Path, job, sha1: str = "") -> Path:
        """Download to ``dest``, renamed to the file name the server gives. Returns the file.
        A transfer that ends short of its length, or whose checksum is not RomM's, fails.
        Paused, it stops before its next piece (job.check_stop), keeping the .part."""
        token = job.run_token() if hasattr(job, "run_token") else None   # this run, before waiting for the file
        with file_lock(dest):
            return RommProvider._download_locked(self, path, dest, job, sha1, token)

    def _download_locked(self, path: str, dest: Path, job, sha1: str, token) -> Path:
        part = dest.with_name(dest.name + ".part")
        digest = hashlib.sha1() if sha1 else None
        # Carrying on needs proof the server's file is the one begun: its ETag
        # (or date), sent back with If-Range. RomM builds a multi-file game's
        # zip on demand and may build it again; a changed file comes whole.
        tag = part.with_name(part.name + ".tag")
        validator = tag.read_text().strip() if tag.is_file() else ""
        have = part.stat().st_size if part.is_file() and validator else 0
        request = self._request(path)
        if have:
            request.add_header("Range", f"bytes={have}-")
            request.add_header("If-Range", validator)
        try:
            with urllib.request.urlopen(request, timeout=60) as resp:
                if (resp.headers.get_content_type() == "text/html"
                        and dest.suffix.lower() not in (".html", ".htm")):
                    # A Wi-Fi sign-in page, or a proxy's: never the game, and
                    # never written over what already arrived.
                    raise _Interrupted("Something other than the RomM server answered. If this network has a "
                                       "sign-in page, sign in to it, then install the game again.")
                resumed = have > 0 and resp.status == 206
                if digest and resumed:   # the checksum covers the whole file
                    with open(part, "rb") as old:
                        while block := old.read(1 << 20):
                            digest.update(block)
                if served := _served_name(resp.headers.get("Content-Disposition", "")):
                    dest = dest.with_name(served)
                done = have if resumed else 0
                if hasattr(job, "resumable"):
                    job.resumable = resumed or bool(_stamp(resp))
                if not resumed:
                    stamp = _stamp(resp)
                    if stamp:
                        tag.write_text(stamp)
                    else:
                        tag.unlink(missing_ok=True)
                sent = int(resp.headers.get("Content-Length") or 0)
                length = sent + done if sent else 0
                total = length or job.total or 0
                if resumed:
                    log.info("resuming %s at %s", dest.name, bytes_text(done))
                with open(part, "ab" if resumed else "wb") as out:
                    while chunk := resp.read(1 << 20):
                        if token is not None:
                            job.check_stop(token)
                        out.write(chunk)
                        if digest:
                            digest.update(chunk)
                        done += len(chunk)
                        job.update(downloaded=done, total=total, progress=done / total if total else -1)
            if length and done != length:
                # The server ended the transfer early. What arrived stays when
                # it can be carried on from (the server named the file with a
                # validator), so installing again resumes instead of starting
                # a large download over.
                if tag.is_file():
                    raise _Interrupted(f"The download stopped early ({bytes_text(done)} of "
                                       f"{bytes_text(length)}). Install it again to carry on where it stopped.")
                part.unlink(missing_ok=True)
                raise ProviderError(f"The download stopped early ({bytes_text(done)} of {bytes_text(length)}). "
                                    "Install it again.")
            if digest and digest.hexdigest().lower() != sha1.lower() and not _zip_holds(part, sha1):
                part.unlink(missing_ok=True)
                raise ProviderError("The download does not match RomM's copy (its checksum differs). "
                                    "Install it again. If it happens again, the network or the RomM "
                                    "server's disk may be at fault.")
        except urllib.error.HTTPError as err:
            # The server refusing or in trouble says nothing about what
            # already arrived: it stays, to carry on from.
            if err.code in (401, 403):
                raise _Interrupted("RomM refused the console's token. Sign in to RomM again, "
                                   "then install the game again.") from err
            if err.code in (408, 429) or err.code >= 500:
                raise _Interrupted(f"The RomM server is having trouble (error {err.code}). Install it again "
                                   "later to carry on where it stopped.") from err
            part.unlink(missing_ok=True)
            if err.code == 416 and have:   # what was kept is no use: from the start
                return self._download_locked(path, dest, job, sha1, token)
            raise ProviderError(f"RomM could not send the game (error {err.code}).") from err
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as err:
            # What arrived stays: installing again carries on from it.
            raise _Interrupted("Lost the connection to the RomM server. Install it again "
                                "to carry on where it stopped.") from err
        part.replace(dest)
        tag.unlink(missing_ok=True)
        return dest

    # ---- is it whole, can it play -------------------------------------------
    def _check_before(self, game: dict, system) -> None:
        """Before downloading: the server's copy's own header (read by range)
        against its size, and a PS3 disc's key. Unknown formats and servers
        that cannot send ranges pass: the checks after the download remain."""
        extra, title = game["extra"], game["title"]
        name = extra["fs_name"]
        keys = system.emulator.get("key_files")
        key_dir = self.ctx.paths.bios / keys["dir"] if keys else None
        if extra.get("folder"):
            if key_dir is not None:
                self._check_folder_keys(game, key_dir)
            return
        source = _RangeSource(self, f"/api/roms/{extra['rom_id']}/content/{urllib.parse.quote(name)}")
        try:
            size = int(game.get("download_size") or 0)
            expected = integrity.expected_size(source, name)
            if expected and size and size < expected:
                raise ProviderError(
                    f"RomM's copy of {title} is incomplete: {name} is {bytes_text(size)}, but the file "
                    f"itself says it should be {bytes_text(expected)}. It was probably cut short when it "
                    f"was copied to the RomM server. Replace it there with a complete copy, then install "
                    f"it again.")
            if key_dir is not None and name.lower().endswith(".iso"):
                stem = Path(name).stem
                problem, key_file = ps3_key_check(_Disc(source), stem, [key_dir])
                if problem:
                    raise ProviderError(ps3_key_message(problem, title, stem, key_file, "install it again"))
        except _NoRange as err:
            log.info("%s: no range reads from RomM (%s); checking after the download", title, err)
        except (OSError, IndexError, ValueError) as err:
            log.info("%s: could not check before downloading: %s", title, err)

    def _check_folder_keys(self, game: dict, key_dir: Path) -> None:
        """A folder game arrives as one zip, so its disc cannot be read first:
        an ISO with no key beside it on RomM and none on the console is refused."""
        try:
            files = self._get_json(f"/api/roms/{game['extra']['rom_id']}").get("files") or []
        except ProviderError:
            return
        names = {f.get("file_name", "") for f in files}
        lower = {n.lower() for n in names}
        for iso in (n for n in names if n.lower().endswith(".iso")):
            stem = Path(iso).stem
            if any(f"{stem}{ext}".lower() in lower or (key_dir / f"{stem}{ext}").is_file()
                   for ext in (".dkey", ".key")):
                continue
            raise ProviderError(ps3_key_message("missing", game["title"], stem, None, "install it again"))

    def _check_after(self, game: dict, system, folder: Path) -> None:
        """After downloading: every file whole, and a PS3 disc's key right."""
        for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.name != COMPLETE):
            if problem := integrity.check_file(path):
                raise ProviderError(f"The download of {game['title']} is not whole: {problem}. Install it "
                                    f"again. If it happens again, the copy on the RomM server is damaged.")
        if keys := system.emulator.get("key_files"):
            for iso in sorted(folder.rglob("*.iso")):
                problem, key_file = disc_key_problem(iso, self.ctx.paths.bios / keys["dir"])
                if problem:
                    raise ProviderError(ps3_key_message(problem, game["title"], iso.stem, key_file,
                                                        "install it again"))

    async def _firmware(self, platform_id: int, system, job) -> None:
        """The platform's BIOS files from RomM, for any the console does not have yet."""
        try:
            files = await asyncio.to_thread(self._get_json, f"/api/firmware?platform_id={platform_id}")
        except ProviderError as err:   # a token without firmware.read: the game may still run
            log.info("romm firmware list: %s", err)
            return
        files = files if isinstance(files, list) else []
        skip = (".txt", ".md")
        if system.firmware_zip:   # the archive replaces its loose files
            await self._firmware_zip(files, system, job)
            skip += (".zip", ".nca")
        for fw in files:
            name = Path(fw.get("file_name") or "").name
            if not name or name.lower().endswith(skip):
                continue
            dest = system.firmware_path(self.ctx.paths.bios, name)
            if dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            job.update(stage=f"Downloading {name}", progress=-1, force=True)
            try:
                await asyncio.to_thread(
                    self._download, f"/api/firmware/{fw['id']}/content/{urllib.parse.quote(name)}",
                    dest, job)
            except ProviderError as err:
                log.warning("romm firmware %s: %s", name, err)

    async def _firmware_zip(self, files: list, system, job) -> None:
        """Firmware shipped as one archive (Switch): fetch the newest zip once
        and unpack it into the system's firmware folder."""
        zips = sorted((f for f in files if str(f.get("file_name", "")).lower().endswith(".zip")),
                      key=lambda f: _version_key(f["file_name"]))
        if not zips:
            return
        fw = zips[-1]
        name = Path(fw["file_name"]).name
        folder = self.ctx.paths.bios / system.firmware_dir
        marker = folder / ".mudos-firmware"
        if marker.is_file() and marker.read_text().strip() == name:
            return
        folder.mkdir(parents=True, exist_ok=True)
        job.update(stage="Downloading system firmware", progress=0.0, total=fw.get("file_size_bytes") or 0, force=True)
        archive = folder.parent / (name + ".download")
        try:
            got = await asyncio.to_thread(
                self._download, f"/api/firmware/{fw['id']}/content/{urllib.parse.quote(name)}", archive, job)
            job.update(stage="Unpacking firmware", progress=-1, force=True)
            await asyncio.to_thread(_unzip, got, folder)
            got.unlink(missing_ok=True)
            # The emulator wants the files directly in the folder.
            for nested in [p for p in folder.rglob("*") if p.is_file() and p.parent != folder]:
                nested.replace(folder / nested.name)
            marker.write_text(name + "\n")
        except (ProviderError, OSError, zipfile.BadZipFile) as err:
            log.warning("romm firmware %s: %s", name, err)
        finally:
            archive.unlink(missing_ok=True)

    async def uninstall(self, game: dict) -> None:
        folder = Path(game["install_path"]) if game.get("install_path") else self._folder(game["extra"]["system"], game["extra"]["rom_id"])
        await asyncio.to_thread(shutil.rmtree, folder, True)

    async def launch(self, game: dict):
        system = self._system(game)
        folder = Path(game["install_path"]) if game.get("install_path") and Path(game["install_path"]).is_dir() else self._folder(system.id, game["extra"]["rom_id"])
        if not (folder / COMPLETE).is_file():
            raise ProviderError(f"{game['title']} is not downloaded")
        rom = pick_boot(system, _games_in(folder))
        if rom is None:
            raise ProviderError(f"{game['title']}: nothing playable was downloaded")
        if system.kyty:      # a PS5 game: KytyPS5-Native starts the .zar as it is
            return await self._emulation._kyty().launch_file(rom, game["id"])
        await self._emulation.prefetch_pads(system)
        return self._emulation.launch_rom(system, rom, game["title"], game["id"])


def _unplayable(rom: dict, system) -> str:
    """Why a RomM entry can't be played as the server holds it, or "". On a
    disc system, a folder holding one small file (Valkyrie Profile: a 72-byte
    .m3u) is a disc list or cue sheet whose discs are not on the server:
    installed, it started nothing."""
    discs = (getattr(system, "id", "") in DISC_SYSTEMS
             or {e.lower().lstrip(".") for e in getattr(system, "extensions", [])} & DISC_ONLY)
    if (discs and rom.get("has_nested_single_file") and not rom.get("has_multiple_files")
            and 0 < int(rom.get("fs_size_bytes") or 0) < SMALLEST_DISC):
        return ("RomM has only this game's disc list, not its discs. Add the disc "
                "images to its folder on the RomM server, then refresh.")
    return ""


def _stamp(resp) -> str:
    """The server's validator for the file (a strong ETag or its date), which
    a stopped download needs to carry on; "" when it gives none (a multi-file
    game zipped on request)."""
    stamp = resp.headers.get("ETag") or resp.headers.get("Last-Modified") or ""
    return "" if stamp.startswith("W/") else stamp


# Disc images (not playlists): a system that takes these reads discs.
DISC_ONLY = {"iso", "bin", "img", "chd", "cdi", "cso", "pbp"}
# Disc systems whose recipe lists no extensions (their emulator takes any).
DISC_SYSTEMS = {"psx", "ps2", "ps3", "psp", "saturn", "segacd", "dreamcast", "gamecube", "wii"}
SMALLEST_DISC = 1 << 20     # no disc image is under 1 MB; a playlist always is


class _Interrupted(ProviderError):
    """A download cut off part way: its .part is kept to carry on from."""


class _NoRange(Exception):
    """The server sent the whole file instead of the part asked for."""


class _RangeSource:
    """A file on the RomM server, read by range, in cached 64 KiB blocks: a
    disc's header and directories without downloading the disc."""
    BLOCK = 64 * 1024

    def __init__(self, provider: "RommProvider", path: str) -> None:
        self.provider, self.path = provider, path
        self.blocks: dict[int, bytes] = {}

    def _block(self, index: int) -> bytes:
        if index not in self.blocks:
            if len(self.blocks) > 256:
                self.blocks.clear()
            request = self.provider._request(self.path)
            start = index * self.BLOCK
            request.add_header("Range", f"bytes={start}-{start + self.BLOCK - 1}")
            try:
                with urllib.request.urlopen(request, timeout=30) as resp:
                    if resp.status != 206:
                        raise _NoRange(f"status {resp.status}")
                    self.blocks[index] = resp.read(self.BLOCK)
            except urllib.error.HTTPError as err:
                if err.code == 416:          # past the end of the file
                    self.blocks[index] = b""
                else:
                    raise _NoRange(f"error {err.code}") from err
            except (urllib.error.URLError, TimeoutError) as err:
                raise _NoRange(str(err)) from err
        return self.blocks[index]

    def read_at(self, offset: int, size: int) -> bytes:
        out = bytearray()
        while size > 0:
            index, skip = divmod(offset, self.BLOCK)
            chunk = self._block(index)[skip:skip + size]
            if not chunk:
                break
            out += chunk
            offset += len(chunk)
            size -= len(chunk)
        return bytes(out)

    def close(self) -> None:
        self.blocks.clear()


def pick_boot(system, roms: list[Path]) -> Path | None:
    """The file to start from a downloaded game: the recipe's boot patterns
    (a PS3 disc folder's EBOOT.BIN), else a multi-disc playlist, else for
    systems whose folders hold base game + updates the largest, else the first."""
    for pattern in system.emulator.get("boot", []):
        for rom in roms:
            if rom.match(pattern) or rom.name.lower() == pattern.lower():
                return rom
    exts = launch_extensions(system)
    # Shallowest first: a bundle's tools/ or extras/ can hold more ROMs.
    playable = sorted((r for r in roms if r.suffix.lower().lstrip(".") in exts),
                      key=lambda r: len(r.parts))
    if not playable and "launch_extensions" not in system.emulator:
        playable = roms
    # RomM writes an .m3u for any multi-file game, listing everything in it
    # (scripts, audio): only a playlist of discs is one to start from.
    if (m3u := next((r for r in roms if r.suffix.lower() == ".m3u" and TRIMMED not in r.parts), None)) \
            and disc_playlist(m3u, exts) and (present := _discs_present(m3u)):
        return present
    if system.emulator.get("boot_largest"):
        return max(playable, key=lambda r: r.stat().st_size, default=None)
    return playable[0] if playable else None


TRIMMED = ".mudos"   # a game folder's playlist of only the discs it has


def _discs_present(m3u: Path) -> Path | None:
    """The playlist to start from: the .m3u itself when every disc it lists
    is there; when some are not (RomM's playlist names four, the server has
    two), a copy listing only those there, as RetroArch opens every listed
    disc at start and refuses the game over one missing. The copy keeps the
    name (in .mudos/), so saves are the same ones when the rest arrive.
    None when none of its discs are there."""
    lines = [l.strip() for l in m3u.read_text(errors="replace").splitlines()]
    entries = [l for l in lines if l and not l.startswith("#")]
    have = [e for e in entries if (m3u.parent / e).is_file()]
    if len(have) == len(entries):
        return m3u
    missing = [e for e in entries if e not in have]
    log.warning("%s: %d of its %d discs are not here (%s); starting from the ones that are",
                m3u.name, len(missing), len(entries), ", ".join(missing))
    if not have:
        return None
    trimmed = m3u.parent / TRIMMED / m3u.name
    text = "".join(f"../{e}\n" for e in have)
    trimmed.parent.mkdir(exist_ok=True)
    if not trimmed.is_file() or trimmed.read_text() != text:
        trimmed.write_text(text)
    return trimmed


def _normalise_url(url: str) -> str:
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url
    url = url.rstrip("/")
    if url.endswith("/api"):
        url = url[:-4]
    parsed = urllib.parse.urlparse(url)
    return url if parsed.scheme in ("http", "https") and parsed.netloc else ""


def _find_token(data: Any) -> str:
    """The rmm_ token wherever the exchange response puts it."""
    if isinstance(data, str):
        return data if data.startswith("rmm_") else ""
    if isinstance(data, dict):
        for value in data.values():
            if found := _find_token(value):
                return found
    if isinstance(data, list):
        for value in data:
            if found := _find_token(value):
                return found
    return ""


def _sha1_of(path: Path, job) -> str:
    token = job.run_token() if hasattr(job, "run_token") else None
    digest = hashlib.sha1()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            if token is not None:
                job.check_stop(token)
            digest.update(block)
    return digest.hexdigest()


def _link_tree_share(src: Path, dest: Path) -> None:
    """Link an unpacked tree from ``src`` to ``dest`` (hardlink where allowed,
    symlink across devices) so no second copy takes disk space."""
    if dest.exists() or dest.is_symlink():
        if dest.is_dir() and not dest.is_symlink():
            shutil.rmtree(dest)
        else:
            dest.unlink(missing_ok=True)
    dest.mkdir(parents=True, exist_ok=True)
    for path in src.rglob("*"):
        to = dest / path.relative_to(src)
        if path.is_dir():
            to.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            to.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(path, to)
            except OSError:
                to.symlink_to(path.resolve())


def _remove_empty_dirs(root: Path, keep: set[Path]) -> None:
    """Remove empty subdirectories below ``root`` after temporary .pkg cleanup."""
    keep_resolved = {p.resolve() for p in keep}
    for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if d.resolve() in keep_resolved:
            continue
        try:
            d.rmdir()
        except OSError:
            pass


def _link_or_copy(src: Path, dest: Path, job) -> None:
    """Linked where the drive allows it (no room taken); else copied, by way
    of a .part so that one cut off is never taken for the file."""
    dest.unlink(missing_ok=True)
    try:
        os.link(src, dest)
        return
    except OSError:
        pass
    token = job.run_token() if hasattr(job, "run_token") else None
    part, total, done = dest.with_name(dest.name + ".part"), src.stat().st_size, 0
    part.with_name(part.name + ".tag").unlink(missing_ok=True)     # a download never carries on from a copy
    job.update(stage="Copying from this console", progress=0.0, force=True)
    with open(src, "rb") as f, open(part, "wb") as out:
        while block := f.read(1 << 20):
            if token is not None:
                job.check_stop(token)
            out.write(block)
            done += len(block)
            job.update(progress=done / total)
    part.replace(dest)


def _zip_holds(path: Path, sha1: str) -> bool:
    """A zipped ROM: RomM's checksum is either a single ROM inside the zip
    or (for multi-file zips like MAME/FBNeo arcade ROMsets) the concatenated
    contents of all files inside the zip."""
    want = sha1.lower()
    try:
        if not zipfile.is_zipfile(path):
            return False
        with zipfile.ZipFile(path) as z:
            infos = [info for info in z.infolist() if not info.is_dir()]
            concat = hashlib.sha1()
            for info in infos:
                h = hashlib.sha1()
                with z.open(info) as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                        concat.update(chunk)
                if h.hexdigest().lower() == want:
                    return True
            if concat.hexdigest().lower() == want:
                return True
            # Some RomM versions hash multi-file zips sorted by filename.
            if len(infos) > 1:
                sorted_infos = sorted(infos, key=lambda i: i.filename)
                if [i.filename for i in sorted_infos] != [i.filename for i in infos]:
                    sconcat = hashlib.sha1()
                    for info in sorted_infos:
                        with z.open(info) as f:
                            for chunk in iter(lambda: f.read(1 << 20), b""):
                                sconcat.update(chunk)
                    if sconcat.hexdigest().lower() == want:
                        return True
    except (OSError, zipfile.BadZipFile):
        return False
    return False


def _served_name(disposition: str) -> str:
    """The file name from a Content-Disposition header (RFC 6266/5987), made safe."""
    import email.message
    msg = email.message.Message()
    msg["Content-Disposition"] = disposition
    name = msg.get_filename() or ""
    name = urllib.parse.unquote(name)
    name = Path(name.replace("\\", "/")).name
    return "" if name in ("", ".", "..") or name.startswith(".") else name


MAX_INT64 = (1 << 63) - 1


def _parse_size(value: Any) -> int:
    """Normalize a ROM byte size to a nonnegative signed 64-bit integer."""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise ValueError(f"invalid size: {value!r}")
    if isinstance(value, int):
        size = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"invalid size: {value!r}")
        size = int(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            size = int(text)
        except ValueError:
            parsed = float(text)
            if not math.isfinite(parsed):
                raise ValueError(f"invalid size: {value!r}")
            size = int(parsed)
    else:
        raise ValueError(f"invalid size: {value!r}")
    if not (0 <= size <= MAX_INT64):
        raise ValueError(f"size out of range: {value!r}")
    return size


def _clean_name(value: Any, fallback: Any = "") -> str:
    """Return a non-empty stripped string name, falling back to a filename stem."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(fallback, str) and fallback.strip():
        return Path(fallback).stem.strip()
    return ""


def _index_entry(rom: dict, platform: str, size: int | None = None) -> dict:
    if not isinstance(platform, str):
        raise TypeError(f"invalid platform slug: {platform!r}")
    if size is None:
        size = _parse_size(rom.get("fs_size_bytes"))
    file_name = rom.get("fs_name") if isinstance(rom.get("fs_name"), str) else ""
    name = _clean_name(rom.get("name"), file_name)
    if not name:
        raise ValueError("missing or invalid name")
    return {"id": rom["id"], "name": name, "file": file_name,
            "platform": platform, "size": size,
            "folder": not rom.get("has_simple_single_file", True),
            **{k: str(rom.get(f"{k}_hash") or "").lower() for k in ("sha1", "md5", "crc")}}


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


PER_FILE_MAX = 500   # more files than this come as one zip (a request each)


class _GameProgress:
    """A job seen by one file's download: its progress counted over the game."""

    def __init__(self, job, base: int, total: int) -> None:
        object.__setattr__(self, "_job", job)
        object.__setattr__(self, "_base", base)
        object.__setattr__(self, "_total", total)

    @property
    def total(self) -> int:
        return 0   # the file's own length comes from the server

    def update(self, *, force: bool = False, **fields) -> None:
        if "downloaded" in fields:
            done = self._base + fields["downloaded"]
            fields.update(downloaded=done, total=self._total or fields.get("total", 0),
                          progress=done / self._total if self._total else -1)
        self._job.update(force=force, **fields)

    def __getattr__(self, name):
        return getattr(self._job, name)

    def __setattr__(self, name, value) -> None:
        setattr(self._job, name, value)


def _clear_except(folder: Path, keep: set) -> None:
    """Every file in the folder not in keep goes, then the folders left empty."""
    for item in sorted(folder.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if item.is_symlink() or item.is_file():
            if item not in keep:
                item.unlink(missing_ok=True)
        elif item.is_dir() and not any(item.iterdir()):
            item.rmdir()


def _usable(rom: Any) -> bool:
    """Whether a row names one ROM and a plain file: the name becomes a path
    here, so one with folders in it could be written anywhere."""
    if not isinstance(rom, dict) or isinstance(rom.get("id"), bool) or not isinstance(rom.get("id"), int):
        return False
    name = rom.get("fs_name")
    return name is None and bool(rom.get("missing_from_fs")) or _plain(name)


def _plain(name: Any) -> bool:
    """A file name, with no folder in it."""
    return isinstance(name, str) and name not in ("", ".", "..") and not re.search(r"[/\0]", name)


def _unzip(archive: Path, folder: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        for member in zf.namelist():   # no paths outside the game folder
            target = (folder / member).resolve()
            if not target.is_relative_to(folder.resolve()):
                raise ProviderError("RomM sent an unsafe archive.")
        zf.extractall(folder)
    archive.unlink()


def _version_key(name: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", name)) or (0,)


def _info(rom: dict) -> dict:
    """The IGDB facts RomM already matched for a ROM (no key needed on our side)."""
    meta = rom.get("metadatum") or {}
    igdb = rom.get("igdb_metadata") or {}
    released = meta.get("first_release_date") or igdb.get("first_release_date")
    try:
        # RomM gives seconds or milliseconds depending on the source.
        stamp = float(released)
        year = time.gmtime(stamp / 1000 if stamp > 1e11 else stamp).tm_year
    except (TypeError, ValueError, OverflowError):
        year = 0
    try:
        rating = round(float(igdb.get("total_rating") or meta.get("average_rating") or 0))
    except (TypeError, ValueError):
        rating = 0
    return {"genres": list(meta.get("genres") or igdb.get("genres") or [])[:6],
            "year": year,
            "developer": ", ".join((meta.get("developers") or [])[:2]),
            "publisher": ", ".join((meta.get("publishers") or [])[:2]),
            "rating": rating,
            "igdbId": rom.get("igdb_id") or 0, "sgdbId": rom.get("sgdb_id") or 0}
