"""The console's web browser: its bookmarks, and which sites to sign out of.

Every web page on the console shares one set of cookies, kept by the shell
(shell/qml/Web.qml), so a store signed in to once is signed in everywhere.
Signing out of a store therefore has to forget its sites too, or the next
person would be signed straight back in. The shell does that when told; what
it has not done yet (it was not running) waits here for it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .providers.base import ProviderError
from .providers.flatpak import FlatpakProvider
from .rpc import RpcError

WIDEVINE_PATHS = (
    Path("/usr/lib/qt6/plugins/ppapi/libwidevinecdm.so"),
    Path("/usr/lib/chromium/WidevineCdm"),
    Path("/opt/google/chrome/WidevineCdm"),
)

MEDIA_APPS: list[dict[str, Any]] = [
    {"id": "youtube", "title": "YouTube", "url": "https://www.youtube.com/tv", "icon": "video", "drm": False, "needsUrl": False},
    {"id": "twitch", "title": "Twitch", "url": "https://www.twitch.tv/", "icon": "video", "drm": False, "needsUrl": False},
    {"id": "plex", "title": "Plex", "url": "https://app.plex.tv/desktop/", "icon": "video", "drm": False, "needsUrl": False},
    {"id": "jellyfin", "title": "Jellyfin", "url": "", "icon": "video", "drm": False, "needsUrl": True},
    {"id": "spotify", "title": "Spotify", "url": "https://open.spotify.com/", "icon": "music", "drm": True, "needsUrl": False},
    {"id": "archive", "title": "Internet Archive", "url": "https://archive.org/", "icon": "video", "drm": False, "needsUrl": False},
]


def widevine_available() -> bool:
    return any(p.exists() for p in WIDEVINE_PATHS)

BOOKMARKS = [
    {"url": "https://www.youtube.com/", "title": "YouTube"},
    {"url": "https://www.twitch.tv/", "title": "Twitch"},
    {"url": "https://gamefaqs.gamespot.com/", "title": "GameFAQs"},
    {"url": "https://www.pcgamingwiki.com/", "title": "PCGamingWiki"},
    {"url": "https://www.protondb.com/", "title": "ProtonDB"},
]
MOST_BOOKMARKS = 100

# The sites each store signs in on.
SITES: dict[str, tuple[str, ...]] = {
    "epic": ("epicgames.com",),
    "gog": ("gog.com",),
    "xodus": ("live.com", "microsoft.com", "microsoftonline.com", "xbox.com", "xboxlive.com"),
    "battlenet": ("battle.net", "blizzard.com"),
    "ubisoft": ("ubisoft.com", "ubi.com"),
    "ea": ("ea.com",),
    "itchio": ("itch.io",),
    "amazon": ("amazon.com", "amazon.co.uk", "gaming.amazon.com", "primegaming.com"),
}


class Web:
    def __init__(self, ctx: Any) -> None:
        self.ctx = ctx

    def _bookmarks(self) -> list[dict]:
        saved = self.ctx.db.setting("webBookmarks", None)
        return list(saved) if isinstance(saved, list) else [dict(b) for b in BOOKMARKS]

    def _waiting(self) -> list[str]:
        return list(self.ctx.db.setting("webForget", []) or [])

    def rpc_status(self) -> dict:
        return {"bookmarks": self._bookmarks(), "forget": self._waiting()}

    def rpc_set_bookmark(self, url: str, title: str = "", on: bool = True) -> dict:
        url = str(url).strip()
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
            raise RpcError("Only web pages can be bookmarked")
        marks = [b for b in self._bookmarks() if b.get("url") != url]
        if on:
            if len(marks) >= MOST_BOOKMARKS:
                raise RpcError("There is no room for more bookmarks. Remove one first.")
            marks.append({"url": url[:2000], "title": " ".join(str(title).split())[:120] or urlsplit(url).hostname})
        self.ctx.db.set_setting("webBookmarks", marks)
        return self.rpc_status()

    def forget(self, provider: str) -> None:
        """Signed out of a store: out of its sites as well."""
        sites = SITES.get(provider)
        if not sites:
            return
        waiting = self._waiting()
        self.ctx.db.set_setting("webForget", waiting + [s for s in sites if s not in waiting])
        self.ctx.rpc.notify("web.forget", {"sites": list(sites)})

    def rpc_forgotten(self, sites: list[str]) -> None:
        """The shell has done it."""
        self.ctx.db.set_setting("webForget", [s for s in self._waiting() if s not in sites])

    def _saved_media(self) -> dict[str, dict[str, Any]]:
        saved = self.ctx.db.setting("webMedia", None)
        return dict(saved) if isinstance(saved, dict) else {}

    def rpc_media(self) -> dict[str, Any]:
        saved = self._saved_media()
        apps: list[dict[str, Any]] = []
        seen: set[str] = set()
        for base in MEDIA_APPS:
            aid = base["id"]
            seen.add(aid)
            over = saved.get(aid) or {}
            if over.get("enabled") is False:
                continue
            apps.append({
                **base,
                "url": str(over.get("url") if over.get("url") is not None else base["url"]),
                "title": str(over.get("title") or base["title"]),
            })
        for aid, over in saved.items():
            if aid in seen or not isinstance(over, dict) or over.get("enabled") is False:
                continue
            url = str(over.get("url") or "")
            if not url:
                continue
            apps.append({
                "id": aid,
                "title": str(over.get("title") or urlsplit(url).hostname or aid),
                "url": url,
                "icon": str(over.get("icon") or "globe"),
                "drm": bool(over.get("drm", False)),
                "needsUrl": False,
            })
        return {"apps": apps, "widevine": widevine_available()}

    def rpc_set_media(self, app_id: str, url: str = "", title: str = "", enabled: bool = True) -> dict[str, Any]:
        aid = str(app_id or "").strip()
        if not aid:
            raise RpcError("Media app ID is required.")
        clean_url = str(url or "").strip()
        if enabled and clean_url:
            parts = urlsplit(clean_url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise RpcError("Enter a valid http:// or https:// address.")
        saved = self._saved_media()
        base = next((b for b in MEDIA_APPS if b["id"] == aid), None)
        entry: dict[str, Any] = dict(saved.get(aid) or {})
        entry["enabled"] = bool(enabled)
        if clean_url or not (base and base["url"]):
            entry["url"] = clean_url[:2000]
        if title:
            entry["title"] = " ".join(str(title).split())[:120]
        elif base and not entry.get("title"):
            entry["title"] = base["title"]
        saved[aid] = entry
        self.ctx.db.set_setting("webMedia", saved)
        self._notify_apps_changed("web")
        return self.rpc_media()

    def _notify_apps_changed(self, provider: str = "") -> None:
        rpc = getattr(self.ctx, "rpc", None)
        notify = getattr(rpc, "notify", None)
        if callable(notify):
            notify("apps.changed", {"provider": provider} if provider else {})

    def _flatpak(self) -> FlatpakProvider:
        library = getattr(self.ctx, "library", None)
        providers = getattr(library, "providers", None) or {}
        prov = providers.get("flatpak")
        if isinstance(prov, FlatpakProvider):
            return prov
        cached = getattr(self, "_flatpak_provider", None)
        if cached is None:
            cached = FlatpakProvider(self.ctx)
            self._flatpak_provider = cached
        return cached

    async def rpc_apps(self) -> dict[str, Any]:
        """Return web apps and Flatpak utility/media apps for the Apps tab."""
        media = self.rpc_media()
        fp = await self._flatpak().list_apps()
        return {
            "webApps": media["apps"],
            "widevine": media["widevine"],
            "flatpakAvailable": fp["available"],
            "flatpakReason": fp["reason"],
            "flatpakApps": fp["apps"],
        }

    async def rpc_install_flatpak(self, app_id: str) -> dict[str, Any]:
        fp = self._flatpak()
        try:
            res = await fp.install_app(app_id)
        except ProviderError as err:
            raise RpcError(str(err)) from None
        self._notify_apps_changed("flatpak")
        listed = await fp.list_apps()
        return {**res, "flatpakAvailable": listed["available"], "flatpakApps": listed["apps"]}

    async def rpc_uninstall_flatpak(self, app_id: str) -> dict[str, Any]:
        fp = self._flatpak()
        try:
            res = await fp.uninstall_app(app_id)
        except ProviderError as err:
            raise RpcError(str(err)) from None
        self._notify_apps_changed("flatpak")
        listed = await fp.list_apps()
        return {**res, "flatpakAvailable": listed["available"], "flatpakApps": listed["apps"]}

    async def rpc_launch_flatpak(self, app_id: str) -> dict[str, Any]:
        try:
            return await self._flatpak().launch_app(app_id)
        except ProviderError as err:
            raise RpcError(str(err)) from None
