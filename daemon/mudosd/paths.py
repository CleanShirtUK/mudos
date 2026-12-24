"""Filesystem layout. Everything derives from the running user's home; nothing is hard-coded."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)


def make_private(path: Path) -> None:
    """Narrow a file with sign-ins to its owner. One that belongs to somebody
    else (a restored backup) cannot be: it is used as it is, and the log says so."""
    try:
        if path.stat().st_mode & 0o077:
            path.chmod(0o600)
    except FileNotFoundError:
        pass
    except OSError as err:
        log.warning("%s can be read by others on this console, and that could not be changed: %s", path, err.strerror)


@dataclass(frozen=True)
class Paths:
    home: Path
    runtime: Path

    @classmethod
    def from_env(cls) -> "Paths":
        home = Path(os.environ.get("MUDOS_HOME") or Path.home())
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        return cls(home=home, runtime=runtime)

    @property
    def games(self) -> Path:
        return self.home / "Games"

    @property
    def inbox(self) -> Path:
        return self.games / "Inbox"

    @property
    def roms(self) -> Path:
        return self.games / "roms"

    @property
    def bios(self) -> Path:
        return self.games / "bios"

    @property
    def prefixes(self) -> Path:
        return self.games / "prefixes"

    def install_root(self, provider: str) -> Path:
        return self.games / provider

    @property
    def data(self) -> Path:
        return Path(os.environ.get("XDG_DATA_HOME") or self.home / ".local/share") / "mudos"

    @property
    def themes(self) -> Path:
        """The player's own themes: the shell watches this folder (see shell/themes/README.md)."""
        return self.data / "themes"

    @property
    def artwork(self) -> Path:
        return self.data / "artwork"

    @property
    def database(self) -> Path:
        return self.data / "library.db"

    @property
    def config(self) -> Path:
        return Path(os.environ.get("XDG_CONFIG_HOME") or self.home / ".config") / "mudos"

    def provider_config(self, provider: str) -> Path:
        return self.config / "providers" / provider

    @property
    def libexec(self) -> Path:
        if env := os.environ.get("MUDOS_LIBEXEC"):
            return Path(env)
        user_lib = self.home / ".local/lib/mudos"
        if not (Path("/usr/lib/mudos/bin").is_dir()) and (user_lib / "bin").is_dir():
            return user_lib
        return Path("/usr/lib/mudos")

    @property
    def game_wrapper(self) -> Path:
        return self.libexec / "mudos-game-wrapper"

    @property
    def game_file(self) -> Path:
        """The running game's scope and environment, for mudos-game-wrapper."""
        return self.runtime / "mudos" / "game.json"

    @property
    def socket(self) -> Path:
        return self.runtime / "mudos.sock"

    def ensure(self) -> None:
        # A disk that is read-only (after errors) or full must not stop the
        # service: the player could then not even be told.
        for path in (self.inbox, self.roms, self.bios, self.prefixes, self.artwork, self.config):
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as err:
                log.error("could not make %s: %s", path, err)
        # Store sign-ins and keys live here: readable by the console user only,
        # whatever mode the tools that write them choose for their files.
        try:
            self.config.chmod(0o700)
        except OSError as err:
            log.error("could not protect %s: %s", self.config, err)
        # PCSX2 keeps the RetroAchievements token in its settings, outside
        # that folder; before 24 Dec 2026 others on the machine could read it.
        pcsx2 = self.home / ".var/app/net.pcsx2.PCSX2/config/PCSX2/inis/PCSX2.ini"
        make_private(pcsx2)
