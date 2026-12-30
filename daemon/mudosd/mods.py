"""Per-game mod catalogues, profiles and launch-time overlays."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import uuid
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from threading import Event

from . import emulator_mods, fusionfix, gamebanana, thunderstore
from .emulator_settings import system_for
from .jobs import Job
from .mod_metadata import https_image, names, plain_text, summary
from .providers.base import ProviderError
from .rpc import RpcError

OVERLAY_PROVIDERS = {"battlenet", "ea", "epic", "gog", "local", "ports", "ubisoft"}
MAX_FILES = 20_000
MAX_BYTES = 2 << 30
WORKSHOP_PACKAGE = re.compile(r"workshop:([1-9][0-9]{0,19})")
CATALOGUE_NAMES = {
    "fusionfix": "Fusion Fix",
    "gamebanana": "GameBanana",
    "thunderstore": "Thunderstore",
    "workshop": "Steam Workshop",
}
CATALOGUE_PAGE_SIZE = 30
log = logging.getLogger(__name__)


def _workshop_app(game: dict) -> str:
    extra = game.get("extra") or {}
    app_id = str(extra.get("appId") or "")
    return app_id if game.get("provider") == "steam" and not extra.get("desktopSteam") and app_id.isdecimal() else ""


def _overlay_target(game: dict) -> Path:
    if game.get("provider") == "local" and (mod_path := (game.get("extra") or {}).get("modPath")):
        return Path(mod_path)
    return Path(game["install_path"])


def supported(game: dict) -> bool:
    if not game.get("installed") or not game.get("install_path"):
        return False
    extra = game.get("extra") or {}
    if game.get("provider") == "local" and extra.get("needsSetup"):
        return False
    system = system_for(game)
    return (bool(_workshop_app(game)) or system in emulator_mods.PATCH_SYSTEMS or system in emulator_mods.TEXTURE_IDS
            or system in emulator_mods.CONTENT_ROOTS or system == "wiiu"
            or (game.get("provider") in OVERLAY_PROVIDERS and game.get("platform") in {"linux", "windows"}))


def _extensions(game: dict) -> set[str]:
    if _workshop_app(game):
        return set()
    system = system_for(game)
    extensions = {".zip"}
    if system in emulator_mods.PATCH_SYSTEMS:
        extensions.update(emulator_mods.PATCH_EXTENSIONS)
    if system == "n64":
        extensions.update(emulator_mods.N64_CACHE_EXTENSIONS)
    return extensions


def _sources(game: dict) -> list[str]:
    if _workshop_app(game):
        return ["workshop"]
    sources: list[str] = []
    if game.get("provider") in OVERLAY_PROVIDERS and game.get("platform") in {"linux", "windows"}:
        sources.append("fusionfix")
    if thunderstore.community_for(game):
        sources.append("thunderstore")
    sources.append("gamebanana")
    return sources


def _workshop_text(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\[(img|previewyoutube)(?:=[^\]]*)?\].*?\[/\1\]", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"\[/?(?:h[1-6]|p|b|i|u|s|spoiler|url|list|olist|quote|code|noparse|table|tr|td|th)(?:=[^\]]*)?\]", "", text, flags=re.IGNORECASE)
    return plain_text(text.replace("[*]", "\n• "))


def _workshop_metadata(item: dict, page: dict | None = None) -> dict:
    tags = names(item.get("tags"))
    thumbnail = https_image(item.get("preview_url"))
    previews = names(item.get("previews"))
    if page:
        previews.extend(media.get("url", "") for media in page.get("media", []) if media.get("kind") == "image")
    screenshots = list(dict.fromkeys(url for value in [thumbnail, *previews] if (url := https_image(value))))
    description = (page or {}).get("description") or item.get("description") or item.get("short_description") or ""
    return {"id": f"workshop:{item['id']}", "name": item.get("title", ""),
            "description": _workshop_text(description), "author": item.get("creator_name") or "",
            "source": "Steam Workshop", "version": item.get("version") or "",
            "category": ", ".join(tags), "categories": tags, "thumbnail": thumbnail or next(iter(screenshots), ""),
            "screenshots": screenshots, "downloads": item.get("lifetime_subscriptions"),
            "subscriptions": item.get("subscriptions"), "likes": item.get("votes_up")}


def _workshop_matches(item: dict, app_id: str) -> bool:
    return (str(item.get("app_id")) == app_id and item.get("kind") == "Item"
            and bool(WORKSHOP_PACKAGE.fullmatch(f"workshop:{item.get('id')}")))


class Mods:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self._importing: set[str] = set()
        self._fetching: dict[str, tuple[Job, str, str]] = {}    # game: its mod download, and which mod
        self.store = thunderstore.Thunderstore(ctx.paths.data / "thunderstore")
        self.fusionfix = fusionfix.FusionFix()
        self.gamebanana = gamebanana.GameBanana()

    def _game(self, game_id: str) -> dict:
        game = self.ctx.library.game(game_id)
        if not supported(game):
            raise RpcError("Mods are unavailable for this game's current installation.", code=412)
        return game

    def _check_idle(self, game_id: str) -> None:
        if game_id in self._importing:
            raise RpcError("Wait for the current mod import to finish.", code=409)
        if (self.ctx.launcher.current or {}).get("gameId") == game_id:
            raise RpcError("Quit the game before changing its mods.", code=409)

    def _dir(self, game_id: str) -> Path:
        slug = hashlib.sha256(game_id.encode()).hexdigest()[:32]
        return self.ctx.paths.games / "mods" / slug

    @property
    def inbox(self) -> Path:
        return self.ctx.paths.inbox / "Mods"

    def _profile(self, game_id: str) -> list[dict]:
        path = self._dir(game_id) / "profile.json"
        try:
            mods = json.loads(path.read_text())
            if not isinstance(mods, list):
                raise ValueError("not a list")  # noqa: TRY004 - handled with the unreadable ones
        except FileNotFoundError:
            return []
        except ValueError as err:
            # Damaged: without its mods the game still plays, and they can
            # be added again. The file is kept beside it.
            log.warning("mod profile of %s set aside: %s", game_id, err)
            try:
                path.replace(path.with_name("profile.json.damaged"))
            except OSError as failed:
                raise RpcError("Could not read this game's mod profile.") from failed
            return []
        except OSError as err:
            raise RpcError("Could not read this game's mod profile.") from err
        return [mod for mod in mods if isinstance(mod, dict) and isinstance(mod.get("id"), str)
                and re.fullmatch(r"\w[\w:-]*", mod["id"]) and "enabled" in mod]

    def _save(self, game_id: str, mods: list[dict]) -> None:
        folder = self._dir(game_id)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as output:
            path = Path(output.name)
            try:
                json.dump(mods, output)
                output.flush()
                os.fsync(output.fileno())
                path.replace(folder / "profile.json")
            finally:
                path.unlink(missing_ok=True)

    def rpc_status(self, game_id: str) -> dict:
        game = self._game(game_id)
        extensions = _extensions(game)
        self.inbox.mkdir(parents=True, exist_ok=True)
        return {
            "mods": self._profile(game_id),
            "archives": sorted(p.name for p in self.inbox.iterdir()
                               if p.suffix.lower() in extensions and p.is_file() and not p.is_symlink()),
            "inbox": str(self.inbox),
            "canApply": bool(_workshop_app(game) or shutil.which("bwrap")) or system_for(game) in emulator_mods.PATCH_SYSTEMS,
            "extensions": sorted(extensions),
            "hasCatalogue": True,
        }

    async def rpc_import(self, game_id: str, archive: str = "", local_path: str = "") -> dict:
        game = self._game(game_id)
        self._check_idle(game_id)
        if local_path and self.ctx.mode == "desktop" and Path(local_path).is_absolute():
            source = Path(local_path)
        elif archive and archive == Path(archive).name:
            source = self.inbox / archive
        else:
            raise RpcError("Choose a file from Inbox/Mods.", code=412)
        if source.suffix.lower() not in _extensions(game):
            raise RpcError("Choose a supported mod file.", code=412)
        if not source.is_file() or source.is_symlink():
            raise RpcError("The mod file is unavailable.", code=404)
        folder = self._dir(game_id)
        folder.mkdir(parents=True, exist_ok=True)
        self._importing.add(game_id)
        try:
            with tempfile.TemporaryDirectory(prefix="import-", dir=folder) as pending:
                staged = Path(pending) / "files"
                try:
                    details = await _stage_in_thread(_stage_payload, game, source, staged)
                except (OSError, NotImplementedError, ValueError, zipfile.BadZipFile, RuntimeError, zlib.error, EOFError) as err:
                    raise RpcError(f"Could not import this mod: {_why(err)}", code=412) from err
                self._publish(game_id, staged, {"name": source.stem, "enabled": False, **details})
        finally:
            self._importing.discard(game_id)
        return self.rpc_status(game_id)

    def _publish(self, game_id: str, staged: Path, entry: dict) -> None:
        profile = self._profile(game_id)
        folder = self._dir(game_id)
        entry["id"] = uuid.uuid4().hex
        previous = next((mod for mod in profile if entry.get("source")
                         and mod.get("source") == entry["source"]), None)
        if entry["enabled"]:
            _select_patch(profile, entry)
        if previous is None:
            profile.append(entry)
        else:
            profile[profile.index(previous)] = entry
        dest = folder / entry["id"]
        staged.replace(dest)
        try:
            self._save(game_id, profile)
        except OSError:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        if previous is not None:
            shutil.rmtree(folder / previous["id"], ignore_errors=True)

    async def rpc_catalogue(self, game_id: str, query: str = "") -> list[dict]:
        """First page for existing clients that expect a list."""
        pages = await self.rpc_catalogue_page(game_id, query)
        items = [mod for page in pages for mod in page["items"]]
        if not items and any(page["state"] == "unavailable" for page in pages):
            raise RpcError("Could not load the mod catalogue. Try again.")
        return items

    async def rpc_categories(self, game_id: str) -> list[dict]:
        game = self._game(game_id)

        async def fetch(source: str) -> list[dict]:
            try:
                if source == "fusionfix":
                    categories = await asyncio.to_thread(
                        self.fusionfix.categories, game["title"], system_for(game) or game["platform"],
                    )
                elif source == "thunderstore":
                    catalogue = await self._catalogue(game_id)
                    categories = await asyncio.to_thread(catalogue.categories)
                elif source == "gamebanana":
                    categories = await asyncio.to_thread(self.gamebanana.categories, game["title"],
                                                         system_for(game) or game["platform"])
                else:
                    # Aurelia exposes item tags, but no game-wide tag facet.
                    # Discover tags in the first browse page; counts are unknown.
                    items, _ = await self._workshop_results(_workshop_app(game), "", "")
                    tags = {tag for item in items for tag in item["categories"]}
                    categories = [{"id": tag, "name": tag, "count": None} for tag in tags]
                return [{**row, "id": f"{source}:{row['id']}", "source": source} for row in categories]
            except Exception as err:
                log.warning("Could not load %s categories for %s: %s", source, game_id, err, exc_info=True)
                return []

        groups = await asyncio.gather(*(fetch(source) for source in _sources(game)))
        return sorted((row for group in groups for row in group),
                      key=lambda row: (-(row.get("count") or 0), row["name"].casefold(), row["id"]))

    def _normalize(self, game_id: str, items: list[dict], *, concise: bool = False) -> list[dict]:
        installed = {mod.get("source"): mod for mod in self._profile(game_id)}
        for mod in items:
            for key, default in (("category", ""), ("categories", []), ("author", ""), ("description", ""),
                                 ("thumbnail", ""), ("screenshots", []), ("version", ""),
                                 ("compatibility", "compatible"), ("chooseFile", False)):
                mod.setdefault(key, default)
            if concise:
                mod["description"] = summary(mod["description"])
            entry = installed.get(mod["id"], {})
            workshop = WORKSHOP_PACKAGE.fullmatch(mod["id"])
            mod["installed"] = ("Workshop" if entry else "") if workshop else entry.get(
                "fileId" if mod["chooseFile"] else "version", "")
            mod["installedId"] = entry.get("id", "")
        return items

    async def rpc_catalogue_page(self, game_id: str, query: str = "", source: str = "",
                                 cursor: str = "", category: str = "") -> list[dict]:
        game = self._game(game_id)
        query = query.strip()[:160]
        app_id = _workshop_app(game)
        sources = _sources(game)
        if not isinstance(category, str) or len(category) > 512 or "\0" in category:
            raise RpcError("Invalid catalogue category.", code=412)
        if category:
            prefix, separator, value = category.partition(":")
            if separator and prefix in CATALOGUE_NAMES:
                if source and source != prefix:
                    raise RpcError("This category belongs to another catalogue.", code=412)
                source, category = prefix, value
            elif not source and len(sources) == 1:
                source = sources[0]
            if not source or not category:
                raise RpcError("Choose a category from this game's catalogue.", code=412)
        if source:
            if source not in sources:
                raise RpcError("This catalogue is unavailable for the game.", code=412)
            sources = [source]
        if (not isinstance(cursor, str) or len(cursor) > 2048 or "\0" in cursor
                or (cursor and (not source or (source != "workshop" and not re.fullmatch(r"[1-9][0-9]{0,6}", cursor))))):
            raise RpcError("Invalid catalogue page.", code=412)
        async def fetch(provider: str) -> dict:
            name = CATALOGUE_NAMES[provider]
            result = {"id": provider, "name": name, "state": "ready", "items": [], "nextCursor": "", "message": ""}
            try:
                if provider == "workshop":
                    items, next_cursor = await self._workshop_results(app_id, query, cursor, category)
                elif provider == "fusionfix":
                    listing = await asyncio.to_thread(
                        self.fusionfix.search, game["title"], system_for(game) or game["platform"],
                        query, int(cursor or 1), _extensions(game), category,
                    )
                    if listing is None:
                        return {**result, "state": "unmapped"}
                    items, _ = listing
                    next_cursor = ""
                elif provider == "thunderstore":
                    items, next_cursor = await self._thunderstore_results(game_id, query, int(cursor or 1), category)
                else:
                    page = int(cursor or 1)
                    listing = await asyncio.to_thread(
                        self.gamebanana.search, game["title"], system_for(game) or game["platform"],
                        query, page, _extensions(game), category,
                    )
                    if listing is None:
                        return {**result, "state": "unmapped"}
                    items, more = listing
                    next_cursor = str(page + 1) if more else ""
            except Exception as err:
                log.warning("Could not load %s catalogue for %s: %s", name, game_id, err, exc_info=True)
                message = str(err) if provider == "workshop" and isinstance(err, (RpcError, ProviderError)) else ""
                return {**result, "state": "unavailable", "message": message}

            return {**result, "items": self._normalize(game_id, items, concise=True), "nextCursor": next_cursor}

        return await asyncio.gather(*(fetch(provider) for provider in sources))

    async def _workshop(self, *args: str, timeout: float = 30):
        workshop = getattr(self.ctx.library.provider("steam"), "workshop", None)
        if workshop is None:
            raise RpcError("Steam Workshop is unavailable on this installation.", code=412)
        try:
            return await workshop(*args, timeout=timeout)
        except ProviderError as err:
            raise RpcError(f"Steam Workshop: {err}") from err

    async def _workshop_results(self, app_id: str, query: str, cursor: str,
                                category: str = "") -> tuple[list[dict], str]:
        browse = getattr(self.ctx.library.provider("steam"), "workshop_browse", None)
        if browse is None:
            raise RpcError("Steam Workshop is unavailable on this installation.", code=412)
        rows, next_cursor = await browse(app_id, query, cursor, category)
        items = [_workshop_metadata(item) for item in rows if _workshop_matches(item, app_id) and item.get("title")]
        return items, next_cursor

    async def _thunderstore_results(self, game_id: str, query: str, page: int, category: str = "") -> tuple[list[dict], str]:
        catalogue = await self._catalogue(game_id)
        try:
            return await asyncio.to_thread(catalogue.page, query, page, CATALOGUE_PAGE_SIZE, category)
        except sqlite3.Error as err:
            raise RpcError("Could not read the Thunderstore catalogue. Try again.") from err

    async def rpc_detail(self, game_id: str, package: str) -> dict:
        game = self._game(game_id)
        app_id = _workshop_app(game)
        try:
            if app_id and (match := WORKSHOP_PACKAGE.fullmatch(package)):
                # `show` includes the full description and additional media.
                # Older Aurelia versions can still provide the item's summary.
                try:
                    page = await self._workshop("show", match[1])
                except RpcError:
                    page = {"item": await self._workshop_item(game, match[1])}
                item = page.get("item", {})
                if not _workshop_matches(item, app_id) or str(item.get("id")) != match[1]:
                    raise ValueError("That Workshop mod belongs to a different game or is unavailable.")
                detail = _workshop_metadata(item, page)
            elif not app_id and fusionfix.PACKAGE.fullmatch(package):
                detail = await asyncio.to_thread(
                    self.fusionfix.detail, game["title"],
                    system_for(game) or game["platform"], package, _extensions(game),
                )
            elif not app_id and gamebanana.PACKAGE.fullmatch(package):
                detail = await asyncio.to_thread(self.gamebanana.detail, game["title"],
                                                 system_for(game) or game["platform"], package, _extensions(game))
                detail["files"] = [{k: file[k] for k in ("id", "name", "size", "version")} for file in detail["files"]]
            elif not app_id and thunderstore.PACKAGE.fullmatch(package):
                catalogue = await self._catalogue(game_id)
                detail = await asyncio.to_thread(catalogue.detail, package)
            else:
                raise ValueError("Choose a mod from this game's catalogue.")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as err:
            raise RpcError(f"Could not load this mod: {err}", code=412) from err
        detail.setdefault("files", [])
        return self._normalize(game_id, [detail])[0]

    async def rpc_files(self, game_id: str, package: str) -> list[dict]:
        game = self._game(game_id)
        _, files = await self._gamebanana_files(game, package)
        return [{k: file[k] for k in ("id", "name", "size", "version")} for file in files]

    async def _gamebanana_files(self, game: dict, package: str, fresh: bool = False) -> tuple[str, list[dict]]:
        if _workshop_app(game):
            raise RpcError("Choose a download from this game's mod catalogue.", code=412)
        try:
            return await asyncio.to_thread(self.gamebanana.files, game["title"], system_for(game) or game["platform"],
                                           package, _extensions(game), fresh)
        except (OSError, ValueError, TypeError, KeyError) as err:
            raise RpcError(f"Could not load files for this mod: {err}", code=412) from err

    async def _catalogue(self, game_id: str) -> thunderstore.Catalogue:
        game = self._game(game_id)
        community = thunderstore.community_for(game)
        if not community:
            raise RpcError("There is no in-app mod catalogue for this game yet.", code=412)
        try:
            return await asyncio.to_thread(self.store.catalogue, community)
        except (OSError, EOFError, ValueError, TypeError, KeyError, sqlite3.Error) as err:
            log.warning("Thunderstore %s catalogue: %s", community, err)
            raise RpcError("Could not load the Thunderstore catalogue. Try again.") from err

    async def rpc_install_package(self, game_id: str, package: str, file_id: str = "") -> dict:
        game = self._game(game_id)
        self._check_idle(game_id)
        from_workshop = WORKSHOP_PACKAGE.fullmatch(package)
        from_fusionfix = bool(fusionfix.PACKAGE.fullmatch(package))
        from_gamebanana = bool(gamebanana.PACKAGE.fullmatch(package))
        if not (from_workshop or from_fusionfix or from_gamebanana or thunderstore.PACKAGE.fullmatch(package)):
            raise RpcError("Choose a mod from the catalogue.", code=412)
        if bool(from_workshop) != bool(_workshop_app(game)):
            raise RpcError("Choose a download from this game's mod catalogue.", code=412)
        if from_gamebanana and not file_id:
            raise RpcError("Choose a file to install.", code=412)
        if not from_workshop and not from_fusionfix and not from_gamebanana and not thunderstore.community_for(game):
            raise RpcError("There is no Thunderstore catalogue for this game.", code=412)

        async def install(job: Job) -> None:
            if from_workshop:
                await self._install_workshop(game_id, package, from_workshop[1], job)
            elif from_fusionfix:
                await self._install_fusionfix(game_id, package, job)
            elif from_gamebanana:
                await self._install_gamebanana(game_id, package, file_id, job)
            else:
                await self._install_package(game_id, package, job)

        name = ("Fusion Fix" if from_fusionfix
                else "Mods" if from_gamebanana or from_workshop
                else package.partition("-")[2].replace("_", " "))
        busy = self._fetching.get(game_id)
        if busy and busy[0].state in ("queued", "running", "paused") and busy[1:] != (package, file_id):
            # One at a time: the second was dropped without a word.
            raise RpcError("Another mod for this game is still installing. Wait for it to finish.", code=409)
        job = self.ctx.jobs.submit(f"mods:{game_id}", f"{name}, {game['title']}", "mod", install)
        self._fetching[game_id] = (job, package, file_id)
        job.update(resumable=False, force=True)
        return job.public()

    async def _workshop_item(self, game: dict, item_id: str) -> dict:
        response = await self._workshop("info", item_id)
        if isinstance(response, list) and len(response) == 1:
            item = response[0]
            if (str(item.get("app_id")) == _workshop_app(game) and str(item.get("id")) == item_id
                    and item.get("kind") == "Item"):
                return item
        raise RpcError("That Workshop mod belongs to a different game or is unavailable.", code=412)

    async def _install_workshop(self, game_id: str, package: str, item_id: str, job: Job) -> None:
        game = self._game(game_id)
        self._check_idle(game_id)
        self._importing.add(game_id)
        try:
            item = await self._workshop_item(game, item_id)
            name = item.get("title") or "Workshop mod"
            job.update(stage=f"Installing {name}", force=True)
            await self._workshop("install", "--no-recurse", item_id, timeout=3600)
            await self._workshop("subscribe", item_id)
            profile = [mod for mod in self._profile(game_id) if mod.get("source") != package]
            profile.append({"id": uuid.uuid4().hex, "name": name, "source": package,
                            "kind": "workshop", "enabled": True})
            self._save(game_id, profile)
        finally:
            self._importing.discard(game_id)

    async def rpc_remove_workshop(self, game_id: str, mod_id: str) -> dict:
        game = self._game(game_id)
        self._check_idle(game_id)
        profile = self._profile(game_id)
        entry = next((mod for mod in profile if mod["id"] == mod_id), None)
        match = WORKSHOP_PACKAGE.fullmatch(entry.get("source", "")) if entry else None
        if not match or not _workshop_app(game):
            raise RpcError("That Workshop mod is no longer available.", code=404)
        self._importing.add(game_id)
        try:
            await self._workshop_item(game, match[1])
            await self._workshop("unsubscribe", match[1])
            await self._workshop("uninstall", "--no-recurse", match[1])
            self._save(game_id, [mod for mod in profile if mod["id"] != mod_id])
        finally:
            self._importing.discard(game_id)
        return self.rpc_status(game_id)

    async def _install_fusionfix(self, game_id: str, package: str, job: Job) -> None:
        self._importing.add(game_id)
        try:
            game = self._game(game_id)
            job.update(stage="Checking Fusion Fix", progress=-1, force=True)
            name, version, artifact = await asyncio.to_thread(
                self.fusionfix.artifact, game["title"], system_for(game) or game["platform"],
                package, _extensions(game), fresh=True,
            )
            root = self._dir(game_id)
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="download-", dir=root) as pending:
                source = Path(pending) / Path(artifact["name"]).name
                job.update(stage=f"Downloading {name}", progress=-1, force=True)
                await _stage_in_thread(fusionfix.download, artifact, source)
                staged = root / uuid.uuid4().hex
                job.update(stage=f"Installing {name}", progress=-1, force=True)
                details = await _stage_in_thread(_stage_payload, game, source, staged)
                self._publish(game_id, staged, {"name": name, "source": package, "version": version,
                                                "enabled": True, **details})
            job.update(stage="Installed", progress=1, force=True)
        except Exception as err:
            raise RpcError(f"Could not install Fusion Fix: {err}") from err
        finally:
            self._importing.discard(game_id)

    async def _install_gamebanana(self, game_id: str, package: str, file_id: str, job: Job) -> None:
        game = self._game(game_id)
        self._check_idle(game_id)
        self._importing.add(game_id)
        try:
            name, files = await self._gamebanana_files(game, package, fresh=True)
            file = next((file for file in files if file["id"] == file_id), None)
            if file is None:
                raise RpcError("That mod file is no longer available.", code=404)
            folder = self._dir(game_id)
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="download-", dir=folder) as pending:
                source = Path(pending) / Path(file["name"]).name
                staged = Path(pending) / "files"
                job.update(stage=f"Downloading {name}", total=file["size"], force=True)
                await _stage_in_thread(gamebanana.download, file, source)
                job.update(stage=f"Preparing {name}", downloaded=file["size"], force=True)
                details = await _stage_in_thread(_stage_payload, game, source, staged)
                self._publish(game_id, staged, {"name": name, "source": package, "fileId": file_id,
                                              "version": file["version"], "enabled": True, **details})
        except (OSError, NotImplementedError, ValueError, zipfile.BadZipFile, RuntimeError, zlib.error, EOFError) as err:
            raise RpcError(f"Could not install this mod: {_why(err)}", code=412) from err
        finally:
            self._importing.discard(game_id)

    async def _install_package(self, game_id: str, package: str, job: Job) -> None:
        self._game(game_id)
        self._check_idle(game_id)
        self._importing.add(game_id)
        try:
            catalogue = await self._catalogue(game_id)
            profile = self._profile(game_id)
            existing = {mod["source"]: mod for mod in profile if "source" in mod}
            plan = thunderstore.resolve(catalogue, package, existing)
            if len(plan) > 24:
                raise ValueError("This mod requires too many separate downloads.")
            folder = self._dir(game_id)
            folder.mkdir(parents=True, exist_ok=True)
            replacements = []
            added = []
            with tempfile.TemporaryDirectory(prefix="download-", dir=folder) as pending:
                for index, (key, version) in enumerate(plan):
                    current = existing.get(key)
                    number = version["version_number"]
                    if current and current["version"] == number and (folder / current["id"]).is_dir():
                        current["enabled"] = True
                        continue
                    mod_id = uuid.uuid4().hex
                    entry = {"id": mod_id, "name": catalogue[key]["name"].replace("_", " "),
                             "source": key, "version": number, "enabled": True,
                             "dependencies": [d.rpartition("-")[0] for d in version.get("dependencies", [])]}
                    job.update(stage=f"Downloading {entry['name']}", progress=index / len(plan))
                    await _stage_in_thread(
                        thunderstore.stage_package, key, version, Path(pending) / mod_id, extract_mod,
                    )
                    if current:
                        profile[profile.index(current)] = entry
                        replacements.append(current["id"])
                    else:
                        profile.append(entry)
                    added.append(mod_id)
                published = []
                try:
                    for mod_id in added:
                        (Path(pending) / mod_id).replace(folder / mod_id)
                        published.append(mod_id)
                    self._save(game_id, profile)
                except OSError:
                    for mod_id in published:
                        shutil.rmtree(folder / mod_id, ignore_errors=True)
                    raise
            for mod_id in replacements:
                shutil.rmtree(folder / mod_id, ignore_errors=True)
        except (OSError, NotImplementedError, ValueError, zipfile.BadZipFile, RuntimeError, sqlite3.Error, zlib.error, EOFError) as err:
            raise RpcError(f"Could not install this mod: {_why(err)}", code=412) from err
        finally:
            self._importing.discard(game_id)

    def rpc_edit(self, game_id: str, mod_id: str, action: str) -> dict:
        self._game(game_id)
        self._check_idle(game_id)
        profile = self._profile(game_id)
        pos = next((idx for idx, mod in enumerate(profile) if mod["id"] == mod_id), None)
        if pos is None:
            raise RpcError("That mod is no longer installed.", code=404)
        mod = profile[pos]
        if mod.get("kind") == "workshop":
            raise RpcError("Manage this mod through Steam Workshop.", code=412)
        if (action == "remove" or (action == "toggle" and mod["enabled"])) and mod.get("source"):
            needed = next((p for p in profile if p["enabled"] and mod["source"] in p.get("dependencies", [])), None)
            if needed:
                raise RpcError(f"Disable {needed['name']} before changing this mod.", code=409)
        if action == "toggle":
            if not mod["enabled"]:
                missing = set(mod.get("dependencies", [])) - {p.get("source") for p in profile if p["enabled"]}
                if missing:
                    raise RpcError("Enable the required mods first, or install them again from the catalogue.", code=412)
                _select_patch(profile, mod)
            mod["enabled"] = not mod["enabled"]
        elif action == "remove":
            profile.pop(pos)
        elif action in ("earlier", "later"):
            other = pos - 1 if action == "earlier" else pos + 1
            if 0 <= other < len(profile):
                profile[pos], profile[other] = profile[other], profile[pos]
        else:
            raise RpcError("Unknown mod action.", code=400)
        self._save(game_id, profile)
        if action == "remove":
            shutil.rmtree(self._dir(game_id) / mod["id"], ignore_errors=True)
        return self.rpc_status(game_id)

    def prepare(self, game: dict, spec) -> None:
        if not supported(game) or system_for(game):
            return
        game_id = game["id"]
        if game_id in self._importing:
            raise RpcError("Wait for the mod installation to finish before playing.", code=409)
        if _workshop_app(game):
            return
        folder = self._dir(game_id)
        active = []
        for mod in self._profile(game_id):
            if not mod["enabled"]:
                continue
            path = folder / mod["id"]
            if path.is_dir():
                active.append(path)
            else:
                log.warning("Skipping missing mod folder for %s: %s (%s)",
                            game_id, mod.get("name") or mod["id"], path)
        runtime = folder / "runtime"
        if not active and not runtime.is_dir():
            return
        bwrap = shutil.which("bwrap")
        install = _overlay_target(game)
        if not bwrap or not install.is_dir():
            raise RpcError("Could not apply this game's mod profile. Check the game files and bubblewrap.", code=412)
        # The writable layer retains any files the game creates in its own
        # installation directory. The game's original files remain the base.
        runtime.mkdir(exist_ok=True)
        work = folder / "work"
        work.mkdir(exist_ok=True)
        argv = [bwrap, "--dev-bind", "/", "/", "--overlay-src", str(install.resolve())]
        for package in active:
            argv.extend(["--overlay-src", str(package)])
        argv.extend(["--overlay", str(runtime), str(work), str(install.resolve()), "--"])
        spec.argv = argv + spec.argv
        if game["platform"] == "windows":
            loaddll = [
                dll for dll in (
                    "binkw32", "d3d8", "d3d9", "d3d11", "ddraw", "dinput8", "dsound",
                    "msacm32", "msvfw32", "version", "vorbisfile", "winhttp", "winmm", "xlive",
                )
                if any(f.is_file() and f.name.lower() == f"{dll}.dll" for p in active for f in p.iterdir())
            ]
            if loaddll:
                overrides = spec.env.get("WINEDLLOVERRIDES", "")
                overrides = ";".join(part for part in overrides.split(";") if part)
                spec.env["WINEDLLOVERRIDES"] = ";".join(filter(None, [overrides, f"{','.join(loaddll)}=native,builtin"]))

    def emulator_profile(self, game_id: str) -> tuple[Path | None, list[Path]]:
        if game_id in self._importing:
            raise RpcError("Wait for the mod installation to finish before playing.", code=409)
        folder = self._dir(game_id)
        patch = None
        overlays = []
        for mod in self._profile(game_id):
            if not mod["enabled"]:
                continue
            directory = folder / mod["id"]
            if mod.get("kind") == "patch":
                patch = directory / Path(str(mod.get("file"))).name
                if not patch.is_file():
                    raise RpcError(f"{mod.get('name') or 'A mod'} is missing its patch file. Remove it on the "
                                   "game's Mods page, then add it again.", code=412)
            elif mod.get("kind") in {"textures", "content"}:
                if directory.is_dir():
                    overlays.append(directory)
                else:
                    log.warning("Skipping missing mod folder for %s: %s (%s)",
                                game_id, mod.get("name") or mod["id"], directory)
        return patch, overlays


def _select_patch(profile: list[dict], entry: dict) -> None:
    if entry.get("kind") == "patch":
        for mod in profile:
            if mod is not entry and mod.get("kind") == "patch":
                mod["enabled"] = False


def _stage_payload(game: dict, source: Path, dest: Path, check) -> dict:
    system = system_for(game)
    if not system:
        dest.mkdir()
        extract_mod(source, dest, check)
        return {}
    with tempfile.TemporaryDirectory(prefix="unpack-", dir=dest.parent) as folder:
        raw = Path(folder)
        suffix = source.suffix.lower()
        if suffix == ".zip":
            extract_mod(source, raw, check)
        else:
            is_cache = suffix in emulator_mods.N64_CACHE_EXTENSIONS
            limit = MAX_BYTES if is_cache else emulator_mods.MAX_PATCH_SIZE
            if source.stat().st_size > limit:
                raise ValueError(f"The mod file is larger than {limit >> 20} MiB.")
            with source.open("rb") as content, (raw / source.name).open("wb") as staged:
                total = 0
                while chunk := content.read(1 << 20):
                    check()
                    total += len(chunk)
                    if total > limit:
                        raise ValueError(f"The mod file is larger than {limit >> 20} MiB.")
                    staged.write(chunk)
        title_id = emulator_mods.title_id_for(system, Path(game["install_path"])) if system in emulator_mods.CONTENT_ROOTS else ""
        return emulator_mods.stage_payload(raw, dest, system, check, title_id)


def _why(err: Exception) -> str:
    """What is wrong with a mod's archive, in words, without the console's paths."""
    if isinstance(err, zipfile.BadZipFile | zlib.error | EOFError):
        return "the file is damaged. Download it again."
    if isinstance(err, OSError) and err.errno in (errno.ENOSPC, errno.EDQUOT):
        return "the console's storage is full."
    if isinstance(err, OSError) and err.filename:
        return "one of its files could not be written."
    return str(err)


async def _stage_in_thread(stage, *args):
    """Let staging stop before its caller removes the temporary directory."""
    stop = Event()

    def check_stop() -> None:
        if stop.is_set():
            raise asyncio.CancelledError

    task = asyncio.create_task(asyncio.to_thread(stage, *args, check_stop))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        stop.set()
        await asyncio.gather(task, return_exceptions=True)
        raise


def extract_mod(archive: Path, dest: Path, check=lambda: None) -> None:
    """Extract a mod's game-relative files without following archive links."""
    if archive.stat().st_size > MAX_BYTES:
        raise ValueError("archive is larger than 2 GiB")
    with zipfile.ZipFile(archive) as source:
        items = source.infolist()
        size = sum(item.file_size for item in items)
        if not items or len(items) > MAX_FILES or size > MAX_BYTES:
            raise ValueError("archive is empty or exceeds the extraction limits")
        seen = set()
        for item in items:
            check()
            raw = item.orig_filename
            path = PurePosixPath(raw)
            if (path.is_absolute() or not path.parts or ".." in path.parts
                    or any(char in raw for char in ("\\", ":", "\x00"))):
                raise ValueError("archive contains a path outside the game")
            kind = stat.S_IFMT(item.external_attr >> 16)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or item.flag_bits & 1:
                raise ValueError("archive contains an unsupported link, device or encrypted file")
            key = path.as_posix().casefold()
            if key in seen:
                raise ValueError("archive contains duplicate paths")
            seen.add(key)
            target = dest.joinpath(*path.parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(item) as infile, target.open("xb") as outfile:
                    while chunk := infile.read(1 << 20):
                        check()
                        outfile.write(chunk)
                if item.external_attr >> 16 & stat.S_IXUSR:
                    target.chmod(0o755)
