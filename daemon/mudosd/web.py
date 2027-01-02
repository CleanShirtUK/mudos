"""The console's web browser: its bookmarks, and which sites to sign out of.

Every web page on the console shares one set of cookies, kept by the shell
(shell/qml/Web.qml), so a store signed in to once is signed in everywhere.
Signing out of a store therefore has to forget its sites too, or the next
person would be signed straight back in. The shell does that when told; what
it has not done yet (it was not running) waits here for it.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from .rpc import RpcError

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
