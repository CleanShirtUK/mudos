"""Games and utility apps from Flathub.

Games are described by recipes (``recipes/flatpak/*.toml``): installed per-user
with ``flatpak install --user``, started with ``flatpak run``, and listed beside
the other PC stores as "Flathub". Utility and media apps are surfaced in the
Apps tab alongside any other installed non-game Flatpaks."""

from __future__ import annotations

import logging
import re
import shutil
from typing import Any

from .. import flatpak_layers, procutil, recipes
from ..recipes import Recipe
from ..rpc import RpcError
from .base import LaunchSpec, Provider, ProviderError

log = logging.getLogger("mudosd.flatpak")

FLATHUB_ICON = "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/{}.png"
FLATPAK_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*){2,}")

# Curated Flathub utility and media apps offered in the Apps tab.
UTILITY_APPS: tuple[dict[str, str], ...] = (
    {
        "appId": "com.discordapp.Discord",
        "title": "Discord",
        "description": "Voice, video, and text chat with friends and communities.",
        "category": "Social",
        "glyph": "chat",
    },
    {
        "appId": "com.spotify.Client",
        "title": "Spotify",
        "description": "Stream music, playlists, and podcasts on your console.",
        "category": "Media",
        "glyph": "volume",
    },
    {
        "appId": "com.github.iwalton3.jellyfin-media-player",
        "title": "Jellyfin Media Player",
        "description": "Native client for your Jellyfin media server.",
        "category": "Media",
        "glyph": "play",
    },
    {
        "appId": "tv.plex.PlexDesktop",
        "title": "Plex",
        "description": "Stream movies, shows, and personal media from Plex.",
        "category": "Media",
        "glyph": "play",
    },
    {
        "appId": "com.moonlight_stream.Moonlight",
        "title": "Moonlight",
        "description": "Stream PC games from Sunshine or GeForce Experience.",
        "category": "Streaming",
        "glyph": "stream",
    },
    {
        "appId": "org.mozilla.firefox",
        "title": "Firefox",
        "description": "Fast, privacy-focused desktop web browser.",
        "category": "Browser",
        "glyph": "globe",
    },
    {
        "appId": "org.chromium.Chromium",
        "title": "Chromium",
        "description": "Open-source web browser with broad web app support.",
        "category": "Browser",
        "glyph": "globe",
    },
    {
        "appId": "org.videolan.VLC",
        "title": "VLC",
        "description": "Play local video and audio files in almost any format.",
        "category": "Media",
        "glyph": "play",
    },
    {
        "appId": "com.obsproject.Studio",
        "title": "OBS Studio",
        "description": "Record gameplay and stream live video.",
        "category": "Tools",
        "glyph": "display",
    },
    {
        "appId": "tv.kodi.Kodi",
        "title": "Kodi",
        "description": "Home theatre media centre for movies, TV, and music.",
        "category": "Media",
        "glyph": "play",
    },
    {
        "appId": "com.github.tchx84.Flatseal",
        "title": "Flatseal",
        "description": "Review and manage permissions for installed Flatpak apps.",
        "category": "Tools",
        "glyph": "tools",
    },
)


def _validate_app_id(app_id: str) -> str:
    clean = str(app_id or "").strip()
    if not FLATPAK_ID.fullmatch(clean):
        raise ProviderError("Invalid Flatpak application ID.")
    return clean


class FlatpakProvider(Provider):
    id = "flatpak"
    name = "Flathub"
    kind = "store"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.recipes: dict[str, Recipe] = {}

    async def available(self) -> tuple[bool, str]:
        if not shutil.which("flatpak"):
            return False, "Flatpak is not installed"
        return True, ""

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        self.recipes = recipes.load_flatpaks()
        installed = await self._installed()
        return [{
            "key": r.id, "title": r.title, "platform": "linux",
            "installed": r.flatpak in installed,
            "art": {"icon": FLATHUB_ICON.format(r.flatpak), **r.art},
            "extra": {"description": r.description, "flatpak": r.flatpak},
        } for r in self.recipes.values()]

    async def _installed(self) -> set[str]:
        try:
            out = await procutil.run(["flatpak", "list", "--user", "--app", "--columns=application"])
        except (OSError, procutil.CommandError) as err:
            log.warning("flatpak list failed: %s", err)
            return set()
        return {line.strip() for line in out.splitlines() if line.strip()}

    async def _installed_apps(self) -> dict[str, dict[str, str]]:
        """Return installed Flatpak applications mapped by application ID."""
        try:
            out = await procutil.run(["flatpak", "list", "--app", "--columns=application,name,installation"])
        except (OSError, procutil.CommandError) as err:
            log.warning("flatpak list --app failed: %s", err)
            ids = await self._installed()
            return {aid: {"title": aid.rsplit(".", 1)[-1], "installation": "user"} for aid in ids}
        found: dict[str, dict[str, str]] = {}
        for raw in out.splitlines():
            line = raw.strip()
            if not line:
                continue
            parts = line.split("\t")
            aid = parts[0].strip()
            if not aid or not FLATPAK_ID.fullmatch(aid):
                continue
            name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else aid.rsplit(".", 1)[-1]
            inst = parts[2].strip().lower() if len(parts) > 2 and parts[2].strip() else "user"
            # Prefer user installation record if an app is installed in both scopes.
            if aid not in found or inst == "user":
                found[aid] = {"title": name, "installation": inst}
        return found

    def _recipe(self, game: dict) -> Recipe:
        if not self.recipes:
            self.recipes = recipes.load_flatpaks()
        try:
            return self.recipes[game["key"]]
        except KeyError:
            raise ProviderError(f"no recipe for {game['title']}") from None

    # ---- install / uninstall -------------------------------------------------
    async def install(self, game: dict, job) -> None:
        recipe = self._recipe(game)
        job.update(stage="Downloading", progress=-1, force=True)

        def on_line(line: str) -> None:
            if (value := procutil.percent(line)) is not None:
                job.update(progress=value)

        await procutil.stream(["flatpak", "install", "--user", "--noninteractive", "-y",
                               "flathub", recipe.flatpak], on_line)
        await flatpak_layers.ensure_mangohud(recipe.flatpak)   # the performance overlay

    async def uninstall(self, game: dict) -> None:
        await procutil.run(["flatpak", "uninstall", "--user", "--noninteractive", "-y",
                            self._recipe(game).flatpak])

    # ---- launch ------------------------------------------------------------
    async def launch(self, game: dict) -> LaunchSpec:
        if not self.recipes:
            self.recipes = recipes.load_flatpaks()
        key = str(game.get("key") or "")
        recipe = self.recipes.get(key)
        if recipe is not None:
            return LaunchSpec(["flatpak", "run", recipe.flatpak, *recipe.args], {})
        if FLATPAK_ID.fullmatch(key.strip()):
            return LaunchSpec(["flatpak", "run", _validate_app_id(key)], {})
        raise ProviderError(f"no recipe for {game.get('title') or key}")

    def _notify_apps_changed(self, app_id: str = "") -> None:
        rpc = getattr(self.ctx, "rpc", None)
        notify = getattr(rpc, "notify", None)
        if callable(notify):
            payload = {"provider": self.id}
            if app_id:
                payload["appId"] = app_id
            notify("apps.changed", payload)

    def _app_title(self, app_id: str, installed: dict[str, dict[str, str]] | None = None) -> str:
        for item in UTILITY_APPS:
            if item["appId"] == app_id:
                return item["title"]
        if installed and app_id in installed:
            return installed[app_id].get("title") or app_id.rsplit(".", 1)[-1]
        return app_id.rsplit(".", 1)[-1]

    # ---- utility & media apps (Apps tab) -----------------------------------
    async def list_apps(self) -> dict[str, Any]:
        """Return installed non-game Flatpaks plus curated installable Flathub apps."""
        ok, reason = await self.available()
        if not self.recipes:
            self.recipes = recipes.load_flatpaks()
        game_ids = {r.flatpak for r in self.recipes.values() if r.flatpak}
        installed = await self._installed_apps() if ok else {}

        curated_ids = {item["appId"] for item in UTILITY_APPS}
        installed_list: list[dict[str, Any]] = []
        available_list: list[dict[str, Any]] = []

        for item in UTILITY_APPS:
            aid = item["appId"]
            meta = installed.get(aid)
            entry = {
                "id": f"flatpak:{aid}",
                "appId": aid,
                "title": item["title"],
                "description": item["description"],
                "category": item["category"],
                "installed": meta is not None,
                "installation": meta["installation"] if meta else "",
                "icon": FLATHUB_ICON.format(aid),
                "glyph": item["glyph"],
                "isUtility": True,
                "curated": True,
            }
            if meta is not None:
                installed_list.append(entry)
            else:
                available_list.append(entry)

        extras: list[dict[str, Any]] = []
        for aid, meta in installed.items():
            if aid in curated_ids or aid in game_ids:
                continue
            extras.append({
                "id": f"flatpak:{aid}",
                "appId": aid,
                "title": meta["title"],
                "description": "Installed Flatpak app.",
                "category": "Installed",
                "installed": True,
                "installation": meta["installation"],
                "icon": FLATHUB_ICON.format(aid),
                "glyph": "tools",
                "isUtility": True,
                "curated": False,
            })
        extras.sort(key=lambda a: a["title"].casefold())
        return {
            "available": ok,
            "reason": reason,
            "apps": [*installed_list, *extras, *available_list],
        }

    async def install_app(self, app_id: str, job=None) -> dict[str, Any]:
        aid = _validate_app_id(app_id)
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        argv = ["flatpak", "install", "--user", "--noninteractive", "-y", "flathub", aid]
        try:
            if job is not None:
                job.update(stage="Downloading", progress=-1, force=True)

                def on_line(line: str) -> None:
                    if (value := procutil.percent(line)) is not None:
                        job.update(progress=value)

                await procutil.stream(argv, on_line)
            else:
                await procutil.run(argv, timeout=600)
        except (OSError, procutil.CommandError) as err:
            raise ProviderError(f"Could not install {aid}: {err}") from None
        self._notify_apps_changed(aid)
        return {"installed": True, "appId": aid}

    async def uninstall_app(self, app_id: str) -> dict[str, Any]:
        aid = _validate_app_id(app_id)
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        installed = await self._installed_apps()
        if aid in installed and installed[aid].get("installation") == "system":
            raise ProviderError("This app is installed system-wide and cannot be removed here.")
        try:
            await procutil.run(
                ["flatpak", "uninstall", "--user", "--noninteractive", "-y", aid],
                timeout=120,
            )
        except (OSError, procutil.CommandError) as err:
            raise ProviderError(f"Could not uninstall {aid}: {err}") from None
        self._notify_apps_changed(aid)
        return {"uninstalled": True, "appId": aid}

    async def launch_app(self, app_id: str) -> dict[str, Any]:
        aid = _validate_app_id(app_id)
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        installed = await self._installed_apps()
        if aid not in installed:
            raise ProviderError("Install this app before opening it.")
        launcher = getattr(self.ctx, "launcher", None)
        launch_fn = getattr(launcher, "launch", None)
        if not callable(launch_fn):
            raise ProviderError("The console launcher is not ready.")
        title = self._app_title(aid, installed)
        app_game = {
            "id": f"flatpak:{aid}",
            "provider": "flatpak",
            "key": aid,
            "title": title,
            "platform": "linux",
            "installed": True,
            "art": {"icon": FLATHUB_ICON.format(aid)},
        }
        spec = LaunchSpec(["flatpak", "run", aid], {})
        await launch_fn(app_game, spec)
        return {"launched": True, "appId": aid, "gameId": app_game["id"]}

    # ---- optional direct RPC surface ---------------------------------------
    async def rpc_apps(self) -> dict[str, Any]:
        return await self.list_apps()

    async def rpc_install_app(self, app_id: str) -> dict[str, Any]:
        try:
            aid = _validate_app_id(app_id)
            ok, reason = await self.available()
            if not ok:
                raise ProviderError(reason)
        except ProviderError as err:
            raise RpcError(str(err)) from None
        jobs = getattr(self.ctx, "jobs", None)
        if jobs is not None and hasattr(jobs, "submit"):
            title = self._app_title(aid)

            async def work(job) -> None:
                await self.install_app(aid, job=job)

            job = jobs.submit(f"flatpak:{aid}", title, "install", work)
            return {"queued": True, "jobId": job.id, "appId": aid}
        try:
            return await self.install_app(aid)
        except ProviderError as err:
            raise RpcError(str(err)) from None

    async def rpc_uninstall_app(self, app_id: str) -> dict[str, Any]:
        try:
            return await self.uninstall_app(app_id)
        except ProviderError as err:
            raise RpcError(str(err)) from None

    async def rpc_launch_app(self, app_id: str) -> dict[str, Any]:
        try:
            return await self.launch_app(app_id)
        except ProviderError as err:
            raise RpcError(str(err)) from None
