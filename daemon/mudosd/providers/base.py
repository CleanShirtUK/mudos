"""The single interface every provider implements: stores and emulation alike."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

log = logging.getLogger(__name__)

# "Never checked" for a time.monotonic() cache: monotonic time starts near 0 at
# boot, so 0.0 would read as "just checked" for the first minutes after boot.
NEVER = float("-inf")

if TYPE_CHECKING:
    from ..context import Context
    from ..jobs import Job


@dataclass
class LaunchSession:
    """A store holds the install lock from spawn until the game leaves its scope."""

    started: asyncio.Future[bool]
    crashed: asyncio.Future[bool]
    conversation: asyncio.Task
    private_env: dict[str, str] = field(default_factory=dict, repr=False)

    async def abort(self):
        if not self.started.done():
            self.started.set_result(False)
            await self.finish()

    async def finish(self):
        try:
            await asyncio.wait_for(self.conversation, 5)
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
        except Exception:  # noqa: BLE001 - lost playtime ack cannot block cleanup
            pass


@dataclass
class LaunchSpec:
    """How to start a game. ``argv[0]`` is resolved on PATH by systemd-run."""

    argv: list[str]
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    # Start with the controller driving the mouse (a game's own first-run
    # setup or sign-in that has no controller support).
    pointer: bool = False
    # A quick exit (RETRY_SECONDS) means a dependency was still starting, not
    # that the game failed: start it once more (Steam games while Valve's
    # client was cold-starting for them).
    retry_quick_exit: bool = False
    # Awaited before that second start (Steam: until Valve's client has
    # actually signed in), so the retry does not race the same dependency.
    prepare_retry: Callable[[], Awaitable[Any]] | None = None
    # An emulator that reports a failed start in its log and then waits on a
    # mouse-only error dialog: (process name, regex whose group 1 is the
    # reason). Seen, the game is ended and the player told why.
    fatal_log: tuple[str, str] | None = None
    # Why a start failed, when the game exits at once: (regex on its log,
    # what to tell the player; {0} is the regex's group 1, if any). The
    # first that matches is said instead of the bare exit code.
    failure_reasons: tuple[tuple[str, str], ...] = ()
    # Asked once the game has ended by itself, with the end of its log, when a
    # line alone does not say why: what to tell the player if it never really
    # started, however long that took ("" when it did).
    explain_failure: Callable[[list[str]], Awaitable[str]] | None = None
    # A log file of the game's own (not the journal) searched for those too:
    # only what this start adds to it.
    failure_log: str | None = None
    port_identity: str = ""
    # Awaited once the game has ended, however it was started (a PS5 game
    # from RomM is a romm: game): what its start changed goes back.
    after_exit: Callable[[], Awaitable[Any]] | None = None
    # Handoff to an already-running desktop launcher (e.g. desktop Steam via steam://)
    # rather than owning the process lifetime in a console systemd scope.
    detached: bool = False
    # Quit ends it at once, still frozen under the Guide: no thaw, no grace.
    # For an emulator that does not finish closing when asked (RPCS3 hangs
    # in its shutdown) and has nothing left to write: thawed through the
    # grace, it would play on and read the pad under the Guide.
    end_at_once: bool = False
    # Processes Quit does not ask to close with the game: they finish their
    # own work once the game has gone, and are given QUIT_KEEP_WAIT for it
    # (xodus-cli uploads a Game Pass game's saves after the game exits; asked
    # to close with it, it was killed before the upload, B9).
    quit_keeps: tuple[str, ...] = ()
    # Asked first on Quit, before any signal: the game closing the way it
    # would by itself (a Windows game's WM_CLOSE through taskkill, so the
    # Game Pass runtime drains its save uploads at exit). {argv, env}.
    close_request: dict | None = None
    # The Guide choices used to build this launch, with the system that consumed them.
    option_system: str = ""
    option_values: dict[str, str] = field(default_factory=dict)
    option_driver: str = ""
    # Extra window-title regexes kept behind Mudos's launch cover screen until
    # the real game window appears (e.g. Battle.net booting in the background).
    quiet_windows: tuple[str, ...] = ()
    # Window-title regexes for interactive modals during launch that need
    # pointer/keyboard input (e.g. Nexus Runtime's cloud save conflict dialog).
    # While visible, Mudos switches to SETUP_POINTER without hiding or
    # auto-answering the window, and restores the game's profile once closed.
    pointer_windows: tuple[str, ...] = ()
    # Optional async helper started alongside the game scope (receives a control
    # handle with set_stage, reveal_launcher, stop, is_running) and cancelled on exit.
    background_task: Callable[[Any], Awaitable[Any]] | None = None
    # A community client's change to the game's start (community_clients):
    # {"replace": {exe: path}, "append": {exe: [args]}}. Applied to argv here
    # and, through game.json, by mudos-game-wrapper to a launcher's %command%.
    command_rewrite: dict = field(default_factory=dict)
    # Hand the start to the store after saves sync, or report our own process lifetime to it.
    handoff: Callable[[], Awaitable[Any]] | None = None
    session: LaunchSession | None = None


@dataclass
class SignIn:
    """How the shell should collect a sign-in.

    ``webview``: open ``url`` in the controller-driven web view and hand back the
      first URL matching ``capture`` (a regex) to ``sign_in_complete``.
    ``qr``: show ``url`` as a QR code with ``message``; the provider finishes on its
      own and reports through ``provider.state``.
    ``form``: ask for ``fields`` ({id, label, kind, value}) with the on-screen
      keyboard; ``sign_in_complete`` receives them as a JSON object.

    A ``webview`` with ``host`` is a page the provider's backend drives itself
    (Xbox): the shell opens ``url`` with ``headers`` for ``session``, passes the
    page's messages to ``sign_in_message`` and gets its answers as
    ``signin.host`` notifications; ``{"op": "done"}`` means call
    ``sign_in_complete``.
    """

    method: str
    url: str
    capture: str = ""
    message: str = ""
    session: str = ""
    fields: list[dict] = field(default_factory=list)
    host: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)
    capture_script: str = ""
    capture_cookie_domain: str = ""
    capture_cookie_names: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        out = {"method": self.method, "url": self.url, "capture": self.capture,
               "message": self.message, "session": self.session, "fields": self.fields}
        if self.host:
            out["host"] = self.host
            out["headers"] = self.headers
        if self.capture_script:
            out["captureScript"] = self.capture_script
        if self.capture_cookie_domain:
            out["captureCookieDomain"] = self.capture_cookie_domain
            out["captureCookieNames"] = self.capture_cookie_names
        return out


class ProviderError(Exception):
    """A user-presentable failure from a provider."""


class Provider:
    #: stable id used in game ids, paths and settings
    id: str = ""
    #: name shown to the player
    name: str = ""
    #: "store" (PC games: accounts, downloads) or "system" (emulated platforms)
    kind: str = "store"
    #: whether this provider uses accounts
    needs_account: bool = False
    #: whether installs are managed in the publisher's own client
    managed_launcher: bool = False
    #: whether Mudos can install/uninstall this provider's games natively through Downloads
    supports_native_install: bool = False
    #: whether Mudos launches the publisher's own signed client straight to a game's install confirmation
    supports_guided_install: bool = False

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx

    # ---- status ------------------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        """Whether the provider's backend is present. (ok, reason-if-not)."""
        return True, ""

    async def account(self) -> dict[str, Any] | None:
        """The signed-in account ({"name": ...}) or None."""
        return None

    def has_credentials(self) -> bool:
        """Whether a sign-in is saved on the console, checked without the
        network. An account() of None with credentials saved means "could not
        check" (offline, a backend still starting), never "signed out"."""
        return False

    def recheck_account(self) -> None:
        """Forget a cached account answer, so the next account() asks again."""
        if hasattr(self, "_account"):
            self._account = (NEVER, None)

    # ---- sign in -----------------------------------------------------------
    async def sign_in_start(self) -> SignIn:
        raise ProviderError(f"{self.name} does not use accounts")

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        raise ProviderError(f"{self.name} does not use accounts")

    async def sign_in_message(self, message: dict) -> None:
        """A message from a backend-hosted sign-in page (see SignIn.host)."""
        raise ProviderError(f"{self.name} does not host its sign-in page")

    async def sign_in_cancel(self) -> None:
        """The player left the sign-in screen; drop any pending attempt."""
        return

    async def sign_out(self) -> None:
        raise ProviderError(f"{self.name} does not use accounts")

    # ---- a second, provider-owned client (Steam's, for DRM) -----------------
    async def client(self) -> dict | None:
        """A client some games need besides our sign-in, or None:
        {"name", "why", "signedIn"}."""
        return None

    async def client_sign_in(self) -> LaunchSpec:
        """The client's own sign-in window, run like a game."""
        raise ProviderError(f"{self.name} has no separate client")

    async def client_close(self) -> None:
        """The client has signed in: close it the way it likes to be closed
        (before its scope is stopped)."""

    async def xbox_link_status(self) -> dict[str, Any] | None:
        """Whether this account is linked to Xbox for Game Pass entitlements, if applicable."""
        return None

    async def complete_xbox_link(self, captured: str) -> dict[str, Any]:
        """Update Xbox-link status after the user finishes connecting accounts in the browser."""
        raise ProviderError(f"{self.name} does not use Xbox account linking.")

    def client_installed(self) -> bool:
        return False

    async def open_client(self) -> LaunchSpec:
        raise ProviderError(f"{self.name} has no managed launcher")

    # ---- the console's display ----------------------------------------------
    def refused(self) -> str:
        """What to say when the store itself refused the saved sign-in, ""
        when it has not (or nobody could ask it)."""
        return ""

    async def session_changed(self) -> None:
        """The shell's display environment is now known (or changed) and is in
        the user manager's environment: restart anything long-running that
        must open windows on it."""

    # ---- links a running game opens -----------------------------------------
    async def web_url(self, url: str) -> str | None:
        """For a page this provider owns, a URL that opens it already signed in
        with the session the console holds (or None: not ours)."""
        return None

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        """Every game this provider offers the player (owned or installed).

        Entries: {"key", "title", "platform", "installed", "install_path",
        "install_size", "download_size", "art", "extra"}.
        """
        return []

    # ---- lifecycle ---------------------------------------------------------
    async def install(self, game: dict, job: Job, install_root=None) -> None:
        raise ProviderError(f"{self.name} cannot install games")

    async def uninstall(self, game: dict) -> None:
        raise ProviderError(f"{self.name} cannot uninstall games")

    async def discard_partial(self, game: dict) -> None:
        """Remove what an install that will not go on left behind: a paused
        (or waiting) download the player cancelled, whose own clean-up never
        runs. Never an installed game."""

    # ---- updates (System › Updates; they install by themselves) -----------
    async def updates(self) -> list[str]:
        """Keys of installed games with a newer version from the store."""
        return []

    async def update(self, game: dict, job: Job) -> None:
        raise ProviderError(f"{self.name} cannot update games")

    async def launch(self, game: dict) -> LaunchSpec:
        raise NotImplementedError


def resumes(err: BaseException, job: Any) -> bool:
    """Whether an install that ended with ``err`` goes on later (paused, moved
    aside for another, the console stopping): what arrived is kept. A failed
    or cancelled one is over, and its partial files go."""
    return isinstance(err, asyncio.CancelledError) and (
        bool(getattr(job, "_stop", "")) or not getattr(job, "cancelled_by_player", False))


def remove_partial(root: Path, folder: Path) -> None:
    """Delete one game's unfinished folder, directly inside its store's own."""
    if folder.parent != root or folder.name in ("", ".", "..") or folder.is_symlink() or not folder.is_dir():
        return
    shutil.rmtree(folder, ignore_errors=True)
    log.info("removed the unfinished install in %s", folder)


PORT_ERROR_PATTERN = r"\b(error|fatal|failed|exception|segmentation fault|illegal instruction)\b"


def first_port_error(lines: list[str]) -> str:
    """First diagnostic line from a native port, shortened for a notice."""
    for line in lines:
        if re.search(PORT_ERROR_PATTERN, line, re.IGNORECASE):
            return line.strip()[:500]
    return ""
