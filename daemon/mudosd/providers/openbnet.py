"""Offline Battle.net catalogue experiment. See docs/openbnet.md for the fixture format."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import TYPE_CHECKING

from .base import LaunchSpec, Provider, ProviderError, SignIn

if TYPE_CHECKING:
    from ..jobs import Job

READ_ONLY = "OpenBNet only reads cached game details. Use Battle.net to manage and play games."
MAX_BYTES = 256 * 1024


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError
    return value.strip()


def _size(value: object) -> int:
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError
    return value


def _entry(game: dict, root: Path) -> dict:
    if not isinstance(game, dict):
        raise TypeError
    key = _text(game.get("product")).lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", key):
        raise ValueError

    entry = {
        "key": key, "title": _text(game.get("title")), "platform": "windows",
        "installed": False, "install_path": "", "install_size": 0,
        "download_size": _size(game.get("download_size", 0)),
        "extra": {"unsupported": READ_ONLY},
    }
    if "install" in game:
        install = game["install"]
        if not isinstance(install, dict):
            raise ValueError
        entry["extra"]["build"] = _text(install.get("build"))
        entry.update(installed=True, install_path=str(root / key),
                     install_size=_size(install.get("size")))
    return entry


def _snapshot(path: Path, root: Path) -> list[dict]:
    # Library.sync_provider removes absent games. Only a complete snapshot can replace one.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError
            data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError
        snapshot = json.loads(data.decode("utf-8"))
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("games"), list):
            raise TypeError
        entries = [_entry(game, root) for game in snapshot["games"]]
        if len({entry["key"] for entry in entries}) != len(entries):
            raise ValueError
        return entries
    except OSError:
        raise ProviderError("OpenBNet could not read catalogue.json.") from None
    except (ValueError, TypeError, RecursionError):
        raise ProviderError("OpenBNet needs a valid catalogue.json. See docs/openbnet.md.") from None


class OpenBNetProvider(Provider):
    id = "openbnet"
    name = "OpenBNet (offline preview)"

    @property
    def cache(self) -> Path:
        return self.ctx.paths.data / self.id / "catalogue.json"

    async def available(self) -> tuple[bool, str]:
        try:
            present = stat.S_ISREG(self.cache.lstat().st_mode)
        except OSError:
            present = False
        if present:
            return True, ""
        return False, "OpenBNet needs a local catalogue.json file."

    # Anonymous fixtures only. Never consult another provider's account or prefix.
    async def account(self) -> dict | None:
        return None

    def has_credentials(self) -> bool:
        return False

    async def catalogue(self) -> list[dict]:
        return _snapshot(self.cache, self.ctx.paths.install_root(self.id))

    async def sign_in_start(self) -> SignIn:
        raise ProviderError("OpenBNet is offline. Sign in through Battle.net.")

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        raise ProviderError("OpenBNet cannot finish sign-in. Sign in through Battle.net.")

    async def sign_out(self) -> None:
        raise ProviderError("OpenBNet has no account to sign out of.")

    async def install(self, game: dict, job: Job, install_root=None) -> None:
        raise ProviderError("OpenBNet cannot install games. Use Battle.net.")

    async def uninstall(self, game: dict) -> None:
        raise ProviderError("OpenBNet cannot uninstall games. Use Battle.net.")

    async def update(self, game: dict, job: Job) -> None:
        raise ProviderError("OpenBNet cannot update games. Use Battle.net.")

    async def launch(self, game: dict) -> LaunchSpec:
        raise ProviderError("OpenBNet cannot launch games. Use Battle.net.")
