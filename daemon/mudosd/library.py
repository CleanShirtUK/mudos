"""The catalogue across all providers, and the RPC surface for games and providers."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
import unicodedata
from collections.abc import Awaitable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import anticheat, emulator_settings
from .jobs import BUSY
from .launcher import LaunchCancelled
from .mods import supported as mods_supported
from .providers.base import Provider, ProviderError
from .providers.managed_launchers import CLIENTS, XBOX_LINK_URLS, partner_title
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.library")
CANCEL_SIGN_IN_TIMEOUT = 8.0   # seconds one provider may take to drop its sign-in as the daemon stops


def busy_message(current: dict | None) -> str:
    """Why a launcher's sign-in can't open now, naming what is open (P10:
    "Close the current game or launcher first" while Ubisoft Connect was
    silently installing read as if a launcher had been left open)."""
    title = str((current or {}).get("title") or "")
    if not title:
        return "Close the current game or launcher first."
    if str((current or {}).get("gameId") or "").startswith("system:"):
        return f"Wait for the {title} to finish first."
    return f"Close {title} first."


# A launcher's own sign-in window (Battle.net, Ubisoft Connect) must never see
# the controller: the shell grabs its evdev node for the on-screen keyboard,
# but Wine also reads pads through hidraw (winebus, SDL's HIDAPI driver), and
# a B press there cancels the sign-in.
CLIENT_SIGN_IN_PAD_ENV = {
    "PROTON_ENABLE_HIDRAW": "0",
    "SDL_JOYSTICK_HIDAPI": "0",
    "PROTON_USE_XALIA": "0",
}


def merged_info(game: dict) -> dict:
    """What is known about a game: the store's own facts first, then IGDB's."""
    own = game["extra"].get("info") or {}
    meta = game.get("meta") or {}
    info = {k: own.get(k) or meta.get(k)
            for k in ("genres", "year", "developer", "publisher", "rating", "series", "modes")}
    info["genres"] = list(info["genres"] or [])
    info["modes"] = list(info["modes"] or [])
    own_text = (game["extra"].get("description") or "").strip()
    # Some stores' "description" is only the title again: that says nothing.
    if len(own_text) < 40 or own_text.casefold() == game["title"].casefold():
        own_text = ""
    info["description"] = own_text or meta.get("summary", "")
    return info


# Free artwork for games whose store gave none (metadata.FreeArt): game id → art.
FREE_ART: dict[str, dict] = {}


def merged_art(game: dict) -> dict:
    """Each kind from the best source that has it: the player's pick, then
    SteamGridDB (made to look right in a library), the store's, IGDB's, and
    last Steam's public art found by title (no keys needed)."""
    meta = game.get("meta") or {}
    art: dict = {}
    for layer in (FREE_ART.get(game["id"]) or {}, meta.get("art") or {}, game["art"] or {}, meta.get("sgdbArt") or {},
                  (game.get("user") or {}).get("art") or {}):
        art.update({k: v for k, v in layer.items() if v})
    return art


TOOLS = {"steam:993090"}   # Lossless Scaling (see framegen.py)

# Ports that play a game in the library (R.E.L.I.V.E. on Steam's Oddworld
# games, a recompilation of a RomM ROM): the game is shown once, playable
# when either it or one of its ports is installed, and played the way the
# player chose (Library.play_with). Kept here for public_game; see
# Library.update_via.
PLAYS: dict[str, str] = {}             # port game id → the game it plays
VIA: dict[str, list[str]] = {}         # game id → its installed ports' game ids
PLAY_WITH: dict[str, str] = {}         # game id → "game" or a port's game id

# Derived from both catalogues, so a publisher install keeps its existing ID,
# play history, saves and per-game Controls. The Game Pass listing links to it.
PARTNER_STATES: dict[str, dict] = {}

# ROM game IDs that share the same (platform, normalized title) with another ROM.
DUPLICATE_ROMS: set[str] = set()

# Community clients (community_clients.CommunityClients), once the daemon has
# them: which a game can use, and whether one plays it when its own client
# cannot (EA Javelin). Set by use_community_clients().
COMMUNITY: list = [None]


def use_community_clients(clients) -> None:
    COMMUNITY[0] = clients


def community_info(game: dict) -> list[dict]:
    clients = COMMUNITY[0]
    return clients.info(game) if clients is not None else []


def rescued(game: dict) -> bool:
    """Its own client cannot run here, but a community client plays it."""
    clients = COMMUNITY[0]
    return clients is not None and clients.rescues(game)


def play_via(game: dict) -> str:
    """The port Play starts for this game, or "" for the game itself: the
    player's choice when it is installed; else a port, when only that is."""
    ports = VIA.get(game["id"], [])
    choice = PLAY_WITH.get(game["id"], "")
    if choice in ports:
        return choice
    if choice == "game" and game["installed"]:
        return ""
    return ports[0] if ports and (choice or not game["installed"]) else ""


def _undotted(text: str) -> str:
    """Entries stored before facts were told apart by commas have "RomM · Arcade",
    and keep it until their store is read again (never, while it can't be reached)."""
    return text.replace(" \u00b7 ", ", ")


_ROM_TAG_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")


def _rom_title_words(text: str) -> set[str]:
    stripped = _ROM_TAG_RE.sub("", text)
    folded = unicodedata.normalize("NFKD", stripped).encode("ascii", "ignore").decode("ascii")
    return set(re.findall(r"[a-z0-9]+", folded.lower()))


def _rom_file_hint(game: dict, duplicate: bool = False) -> tuple[str, str]:
    provider = game.get("provider")
    if provider not in ("romm", "emulation"):
        return "", ""
    fs_name = (game.get("extra") or {}).get("fs_name") or ""
    if not fs_name and provider == "emulation" and game.get("install_path"):
        fs_name = Path(game["install_path"]).name
    if not fs_name:
        return "", ""
    stem = Path(fs_name).stem
    if stem.lower().endswith(".nkit"):
        stem = stem[:-5]
    title_words = _rom_title_words(game.get("title") or "")
    stem_words = _rom_title_words(stem)
    mismatched = bool(title_words and stem_words and not (title_words <= stem_words or stem_words <= title_words))
    if duplicate or mismatched:
        return fs_name, stem
    return "", ""


def public_game(game: dict, storage=None, compat=None, *, duplicate_title: bool | None = None) -> dict:
    """The fields the UI needs; provider-private ``extra`` stays in the daemon."""
    info = merged_info(game)
    user = game.get("user") or {}
    storage_id = game.get("storage_id") or "internal"
    drive_disconnected = bool(
        game.get("installed") and storage_id not in ("", "internal")
        and storage is not None and not storage.is_mounted(storage_id)
    )
    storage_name = storage.drive_name(storage_id) if storage is not None else ("Internal Storage" if storage_id == "internal" else storage_id)
    compat_badge = compat.cached_for(game) if compat is not None else {}
    partner = PARTNER_STATES.get(game["id"], {})
    clients = community_info(game)
    blocked = partner.get("unsupported", game["extra"].get("unsupported", ""))
    # Not dead when a community client plays it: the card says so, the page
    # explains why the original cannot run and offers the client.
    saved_by = next((c for c in clients if c["replacesVanilla"]), None) if blocked else None
    if saved_by:
        compat_badge = {"tier": "community", "source": "community", "label": saved_by["name"],
                        "plain": f"Plays with {saved_by['name']}", "plainTone": "good",
                        "upstream": blocked}
    linked = partner.get("partnerGameId", "")
    # A Game Pass title that Battle.net, Ubisoft Connect or the EA app installs
    # and launches is that publisher's game, included with Game Pass: it is
    # listed under the publisher (its id stays xodus:<key>, so installing and
    # playing go the Game Pass way), and when the publisher already lists the
    # same game it is that entry, marked Game Pass, never a second card.
    publisher = game["extra"].get("partnerLauncher", "") if game["provider"] == "xodus" else ""
    publisher = publisher if publisher in CLIENTS else ""
    entitled = bool(publisher or partner.get("gamePass"))
    managed = (
        bool(game["extra"].get("managedInstall"))
        or (
            bool(game["extra"].get("partnerLauncher"))
            and not partner.get("partnerNativeInstall")
            and not partner.get("partnerGuidedInstall")
        )
    )
    from .storage import move_block_reason
    move_reason = ""
    if not game["installed"]:
        move_reason = "Not installed"
    elif managed:
        move_reason = "Its store decides where it is kept"
    elif drive_disconnected:
        move_reason = f"Reconnect {storage_name} first"
    else:
        is_console = True if storage is None else (getattr(getattr(storage, "ctx", None), "mode", "console") == "console")
        move_reason = move_block_reason(game, is_console=is_console)
    is_dup = (game["id"] in DUPLICATE_ROMS) if duplicate_title is None else duplicate_title
    file_hint, file_subheading = _rom_file_hint(game, duplicate=is_dup)
    system = emulator = ""
    if game["provider"] in ("romm", "emulation"):
        from .providers.emulation import played_with
        system, emulator = played_with().get(game["platform"], ("", ""))
    return {
        "id": game["id"], "provider": publisher or game["provider"], "title": game["title"],
        # Where the entry comes from, when it is shown under another provider.
        "catalogProvider": game["provider"],
        "sortTitle": game.get("sort_title") or game["title"].casefold(),
        "platform": game["platform"], "installed": game["installed"] or bool(VIA.get(game["id"])) or bool(linked),
        # Installed ports that play it, and which way Play goes ("game" or a
        # port's id; "" not chosen: see Library.play_with).
        "ports": VIA.get(game["id"], []), "playWith": PLAY_WITH.get(game["id"], ""),
        "playVia": play_via(game), "installedOwn": game["installed"],
        # An alternate entry for a game in the library: shown as that game.
        "playsFor": linked or partner.get("publisherGameId", "") or PLAYS.get(game["id"], ""),
        "installSize": game["install_size"], "downloadSize": game["download_size"],
        "installPath": game.get("install_path") or "",
        "storageId": storage_id,
        "storageName": storage_name,
        "driveDisconnected": drive_disconnected,
        "canMove": not move_reason,
        "moveReason": move_reason,
        "compat": compat_badge,
        "art": merged_art(game), "lastPlayed": game["last_played"], "playtime": game["playtime"],
        "addedAt": game["added_at"], "installedAt": game.get("installed_at", 0.0),
        "description": info["description"],
        "genres": info["genres"], "year": info["year"] or 0,
        "developer": info["developer"] or "", "publisher": info["publisher"] or "",
        "rating": info["rating"] or 0,
        "series": info["series"] or "", "modes": info["modes"],
        "favourite": bool(user.get("favourite")), "hidden": bool(user.get("hidden")),
        "customArt": sorted(k for k, v in (user.get("art") or {}).items() if v),
        # BIOS files an emulated game still needs.
        "needs": game["extra"].get("missing", []),
        # Why it can never run here (anti-cheat), or "". With a community
        # client that plays it, "" here and the reason in vanillaUnsupported.
        "unsupported": "" if saved_by else blocked,
        "vanillaUnsupported": blocked if saved_by else "",
        "anticheat": game["extra"].get("anticheat", "") if blocked else "",
        # [{id, name, summary, kind, installed, enabled, version, ...}]
        "communityClients": clients,
        "managedInstall": managed,
        "partnerLauncher": game["extra"].get("partnerLauncher", ""),
        "partnerAccountFlow": partner.get("partnerAccountFlow", False),
        "partnerNativeInstall": partner.get("partnerNativeInstall", False),
        "partnerGuidedInstall": partner.get("partnerGuidedInstall", False),
        "partnerAccountSignedIn": partner.get("partnerAccountSignedIn", False),
        "partnerXboxLinked": partner.get("partnerXboxLinked", False),
        "partnerClientReady": partner.get("partnerClientReady", False),
        "partnerReady": partner.get("partnerReady", False),
        "partnerSignedIn": partner.get("partnerSignedIn", False),
        "partnerNeedsSetup": partner.get("partnerNeedsSetup", False),
        "partnerLinkUrl": partner.get("partnerLinkUrl", ""),
        "partnerGameId": linked,
        "gamePass": entitled,
        # How the player has it: "gamepass" (included with Game Pass), else "".
        "entitlement": "gamepass" if entitled else "",
        "supportsMods": mods_supported(game),
        "warning": game["extra"].get("warning", ""),
        # What to call where the game comes from, when not just the provider
        # (emulation: the system, e.g. "Game Boy Color").
        "source": _undotted(game["extra"].get("source", "")),
        # An emulated game's system for short, and what plays it ("PS2", "PCSX2").
        "system": system, "emulator": emulator,
        "designation": game["extra"].get("designation", ""),
        "subheading": _undotted(game["extra"].get("subheading", "")) or _undotted(file_subheading),
        "fileHint": file_hint,
        # Not a game: a tool the console uses (Lossless Scaling, for frame
        # generation). Kept out of Library and Available.
        "tool": game["id"] in TOOLS,
    }


RETRY_DELAYS = (15, 45, 120, 480)   # seconds before retrying a failed catalogue refresh
QUIET_TRIES = 2                      # unreachable this many times (~1 min) before it shows as an error

# How long a client's sign-in may take to be saved before it is closed: from the
# client saying it is logged in (two of wineserver's 30 s saves), or from its
# account name alone, which it can also write with its login page still open.
LOGIN_SAVE_WAIT = 75.0
LOGIN_NAME_WAIT = 300.0
# How long Battle.net's callback certificate may take to be made and saved (B40).
CALLBACK_CERT_WAIT = 90.0


class Library:
    def __init__(self, ctx: Context, providers: list[Provider]) -> None:
        self._launching = ""
        self._builds: dict[str, tuple[float, list[str]]] = {}     # rpc_builds, kept an hour
        self._launching_via = ""        # the port it is played through
        self._launch_task: asyncio.Task | None = None
        self.ctx = ctx
        self.providers = {p.id: p for p in providers}
        self._refreshing: dict[str, asyncio.Task] = {}
        self._settled: set[str] = set()     # first refresh pass over (boot splash)
        self.anticheat = anticheat.AntiCheat(ctx.paths.data / "anticheat.json")
        self._again: set[str] = set()   # asked for while refreshing: run once more after
        self._gen: dict[str, int] = {}  # bumps on install/uninstall to discard stale snapshots
        self._launcher_setup: asyncio.Task | None = None
        self._sign_in_turn: dict[str, int] = {}   # bumps on each start and cancel (_start_sign_in)
        self._sign_in_locks: dict[str, asyncio.Lock] = {}
        self._failures: dict[str, int] = {}   # refreshes failed in a row, for the retry delay
        self._provider_state: dict[str, dict] = {}
        # First setup (LibrarySetupPage): until onboarding is over nothing costly
        # runs: no catalogues read, no artwork looked up, sign-ins only noted.
        # build() then does it all in one pass, quietly (no library.changed per
        # batch: the shell reloads once, at the end).
        self.held = False
        self.quiet = False
        self._build_task: asyncio.Task | None = None
        self.setup: dict[str, Any] = {"state": "done"}

    # ---- providers ---------------------------------------------------------
    def provider(self, provider_id: str) -> Provider:
        try:
            return self.providers[provider_id]
        except KeyError:
            raise RpcError(f"unknown provider: {provider_id}", code=404) from None

    async def signed_in(self, provider: Provider) -> tuple[dict | None, bool]:
        """(account, verified). A sign-in saved on the console stays signed in
        when it cannot be checked (no network yet at boot, a backend still
        starting): the last account seen, unverified. Only a missing sign-in
        is "signed out", so credentials are entered once and games never
        leave the library because a check failed."""
        account = await provider.account()
        known = dict(self.ctx.db.setting("accounts", {}) or {})
        if account:
            if known.get(provider.id) != account:
                known[provider.id] = account
                self.ctx.db.set_setting("accounts", known)
            return account, True
        if provider.has_credentials():
            return {**(known.get(provider.id) or {"name": provider.name}), "unverified": True}, False
        return None, True

    async def provider_state(self, provider: Provider) -> dict:
        ok, reason = await provider.available()
        account = (await self.signed_in(provider))[0] if ok and provider.needs_account else None
        games = self.ctx.db.games(provider.id)
        state = {"id": provider.id, "name": provider.name, "kind": provider.kind,
                 "needsAccount": provider.needs_account, "available": ok, "reason": reason,
                 "account": account,
                 # A backend still starting (boot) reads as updating, not as an error.
                 # For the boot splash: its first pass is over (whatever came of
                 # it), and whether a pass is running right now.
                 # Before first setup there is none to wait for.
                 "settled": self.held or provider.id in self._settled,
                 "busy": provider.id in self._refreshing,
                 "refreshing": provider.id in self._refreshing
                               or bool(self._provider_state.get(provider.id, {}).get("waiting")),
                 "games": len(games),
                 "platforms": _platforms(games),
                 "client": await provider.client() if ok else None,
                 "xboxLink": await provider.xbox_link_status() if ok else None,
                 "supportsNativeInstall": bool(provider.supports_native_install),
                 "supportsGuidedInstall": bool(provider.supports_guided_install),
                 "error": self._provider_state.get(provider.id, {}).get("error", "")}
        if provider.managed_launcher:
            state["managedLauncher"] = {
                "installed": provider.client_installed(),
                "signedIn": provider.client_signed_in(),
                "xboxLinkUrl": getattr(provider, "xbox_link_url", ""),
            }
        return state

    async def push_provider(self, provider: Provider) -> None:
        self.ctx.rpc.notify("provider.changed", await self.provider_state(provider))

    def hold(self) -> None:
        """First start: wait for build() (after onboarding) before any catalogue."""
        self.held = True
        self.setup = {"state": "waiting"}

    def refresh(self, provider_id: str | None = None) -> None:
        """Re-read catalogues in the background; changes arrive as notifications."""
        if self.held:
            # Onboarding: only the account state (a sign-in just finished) is wanted.
            for provider in ([self.provider(provider_id)] if provider_id else self.providers.values()):
                asyncio.get_running_loop().create_task(self.push_provider(provider))
            return
        for provider in ([self.provider(provider_id)] if provider_id else self.providers.values()):
            if provider.id in self._refreshing:
                # The running pass may have read the disk before this change.
                self._again.add(provider.id)
            else:
                self._refreshing[provider.id] = asyncio.create_task(self._refresh(provider))

    async def refresh_now(self, provider_id: str) -> None:
        """Re-read one provider's catalogue and wait for it (after a change
        the caller needs to see, such as a game just added)."""
        if task := self._refreshing.get(provider_id):
            await asyncio.shield(task)
        self.refresh(provider_id)
        if task := self._refreshing.get(provider_id):
            await asyncio.shield(task)

    async def _refresh(self, provider: Provider) -> None:
        error = ""
        start_gen = self._gen.get(provider.id, 0)
        try:
            await self.push_provider(provider)
            ok, _ = await provider.available()
            if not ok:
                return
            if provider.needs_account:
                account, verified = await self.signed_in(provider)
                if account and not verified:
                    # Keep its games; the retry asks the provider afresh.
                    provider.recheck_account()
                    raise ProviderError(provider.refused() or f"Could not reach {provider.name} yet")
            else:
                account = None
            if not provider.needs_account or account:
                entries = await provider.catalogue()
                anticheat.annotate(provider.id, entries, await self.anticheat.table())
            else:
                entries = []  # signed out (no sign-in saved): its games leave the library
            # If an install or uninstall mutated this provider while catalogue()
            # was in flight, this snapshot is stale — skip syncing it and let
            # the queued _again pass write the fresh state instead.
            if self._gen.get(provider.id, 0) != start_gen or provider.id in self._again:
                self._again.add(provider.id)
                log.debug("skipping stale %s catalogue snapshot (mutated during fetch)", provider.id)
                return
            storage = getattr(self.ctx, "storage", None)
            compat = getattr(self.ctx, "compat", None)
            changed, removed = self.ctx.db.sync_provider(
                provider.id, entries,
                mounted_storage_ids=storage.mounted_ids() if storage else None,
                resolve_storage_id=storage.storage_id_for_path if storage else None,
            )
            changed = sorted(set(changed) | self.update_via() | self.update_partners() | self.update_duplicate_roms())
            if changed or removed:
                log.info("%s: %d changed, %d removed", provider.id, len(changed), len(removed))
                if not self.quiet:
                    self.ctx.rpc.notify("library.changed", {
                        "games": [public_game(g, storage, compat) for g in map(self.ctx.db.game, changed) if g],
                        "removed": sorted(removed)})
                if changed and not self.quiet:   # build() looks them all up once, after every store
                    self.ctx.metadata.schedule()     # look the new games up
                    if compat is not None:
                        compat.schedule()
        except ProviderError as err:
            error = str(err)
            log.warning("%s refresh failed: %s", provider.id, err)
        except Exception as err:
            error = f"{type(err).__name__}: {err}"
            log.exception("%s refresh failed", provider.id)
        finally:
            # Its first misses in a row (the network or its backend still
            # starting, as after boot) are retried quietly; an error shows if
            # it persists.
            waiting = bool(error) and self._failures.get(provider.id, 0) < QUIET_TRIES
            self._provider_state[provider.id] = {"error": "" if waiting else error, "waiting": waiting}
            self._refreshing.pop(provider.id, None)
            self._settled.add(provider.id)
            await self.push_provider(provider)
            if provider.id in self._again:
                self._again.discard(provider.id)
                self.refresh(provider.id)
            elif error:
                # Often passing (a backend restarting, the network coming up):
                # try again after 15 s, 45 s, 2 min, 8 min, then leave it to the player.
                tries = self._failures[provider.id] = self._failures.get(provider.id, 0) + 1
                if tries <= len(RETRY_DELAYS):
                    asyncio.get_running_loop().call_later(RETRY_DELAYS[tries - 1], self.refresh, provider.id)
            if not error:
                self._failures.pop(provider.id, None)

    def touch(self, game_id: str, enrichment: bool = False) -> None:
        if enrichment and self.quiet:
            return          # the setup pass reloads the shell's list once, at the end
        game = self.ctx.db.game(game_id)
        if game:
            storage = getattr(self.ctx, "storage", None)
            compat = getattr(self.ctx, "compat", None)
            self.ctx.rpc.notify("library.changed", {"games": [public_game(game, storage, compat)], "removed": []})

    def game(self, game_id: str) -> dict:
        game = self.ctx.db.game(game_id)
        if not game:
            raise RpcError(f"unknown game: {game_id}", code=404)
        return game

    # ---- first setup -------------------------------------------------------
    def start_build(self) -> None:
        if self._build_task is None or self._build_task.done():
            self._build_task = asyncio.get_running_loop().create_task(self.build())

    def _push_setup(self, **change: Any) -> None:
        self.setup.update(change)
        self.ctx.rpc.notify("library.setup", dict(self.setup))

    async def build(self) -> None:
        """The one-time library build after onboarding: every store's games,
        then their artwork and details, then compatibility, with progress for
        LibrarySetupPage. The shell gets one library.reset at the end instead
        of hundreds of library.changed (which once ran it out of memory)."""
        self.held = False
        self.quiet = True
        stores = {p.id: {"name": p.name, "state": "waiting", "games": 0} for p in self.providers.values()}
        self.setup = {"state": "building", "stage": "stores", "stores": stores,
                      "artwork": {"done": 0, "total": 0}, "games": 0}
        self._push_setup()
        try:
            async def one(provider: Provider) -> None:
                stores[provider.id]["state"] = "reading"
                self._push_setup()
                self.refresh(provider.id)
                if task := self._refreshing.get(provider.id):
                    await asyncio.shield(task)
                err = self._provider_state.get(provider.id, {}).get("error", "")
                stores[provider.id].update(
                    state="error" if err else "done", error=err,
                    games=sum(1 for g in self.ctx.db.games() if g.get("provider") == provider.id))
                self._push_setup(games=len(self.ctx.db.games()))
            await asyncio.gather(*(one(p) for p in self.providers.values()))

            self._push_setup(stage="artwork")
            md = self.ctx.metadata
            md.schedule()
            while md.busy():
                prog = md.progress
                self._push_setup(artwork={"done": prog.get("done", 0), "total": prog.get("total", 0),
                                          "matched": prog.get("matched", 0)})
                await asyncio.sleep(1)

            compat = getattr(self.ctx, "compat", None)
            if compat is not None:
                self._push_setup(stage="compat")
                compat.schedule()
                await compat.wait()
        except Exception:
            log.exception("library setup failed part-way")
        finally:
            self.quiet = False
            self.ctx.db.set_setting("library_built", True)
            log.info("library setup done: %d games", len(self.ctx.db.games()))
            self.ctx.rpc.notify("library.reset", {})
            self._push_setup(state="done", stage="done")
            if (prefetch := getattr(self.ctx, "prefetch", None)) and getattr(self.ctx, "mode", "") == "console":
                prefetch.schedule()       # what games share, before any needs it (F17)

    def rpc_setup_status(self) -> dict:
        return dict(self.setup)

    def rpc_setup_continue(self) -> dict:
        """Leave the setup screen once every store is read: the artwork carries
        on, its changes arriving as usual (the shell coalesces them)."""
        if self.setup.get("state") == "building" and self.setup.get("stage") != "stores":
            self.quiet = False
            self.ctx.rpc.notify("library.reset", {})
            self._push_setup(background=True)
        return dict(self.setup)

    # ---- RPC: library ------------------------------------------------------
    def rpc_list(self) -> list[dict]:
        # Hidden games too: the shell leaves them out unless asked to show them.
        self.update_via()
        self.update_partners()
        self.update_duplicate_roms()
        storage = getattr(self.ctx, "storage", None)
        compat = getattr(self.ctx, "compat", None)
        return [public_game(g, storage, compat) for g in self.ctx.db.games()]

    def update_duplicate_roms(self) -> set[str]:
        """Track ROM entries sharing the same (platform, normalized title)."""
        before = set(DUPLICATE_ROMS)
        groups: dict[tuple[str, str], list[str]] = {}
        for g in self.ctx.db.games():
            if g.get("provider") not in ("romm", "emulation"):
                continue
            key = (g.get("platform") or "", (g.get("title") or "").strip().casefold())
            groups.setdefault(key, []).append(g["id"])
        DUPLICATE_ROMS.clear()
        for ids in groups.values():
            if len(ids) > 1:
                DUPLICATE_ROMS.update(ids)
        return {gid for gid in before ^ DUPLICATE_ROMS if self.ctx.db.game(gid)}

    def update_partners(self) -> set[str]:
        """Link Game Pass entries to unambiguous installed publisher games."""
        before = dict(PARTNER_STATES)
        PARTNER_STATES.clear()
        ready = {}
        signed_in = {}
        client_ready_map = {}
        native_install = {}
        guided_install = {}
        account_flow = {}
        account_signed_in = {}
        xbox_linked = {}
        setup_seen = set(self.ctx.db.setting("partner_setup_seen", []) or [])
        installed: dict[tuple[str, str], list[dict]] = {}
        # Every game the publisher lists (installed or not), for one card per
        # game: a Game Pass entry the publisher also lists is that entry.
        listed: dict[tuple[str, str], list[dict]] = {}
        for client_id in CLIENTS:
            client = self.providers.get(client_id)
            is_native = bool(client and client.supports_native_install)
            is_guided = bool(client and client.supports_guided_install)
            is_account_flow = is_native or is_guided
            native_install[client_id] = is_native
            guided_install[client_id] = is_guided
            account_flow[client_id] = is_account_flow
            is_installed = bool(client and (client.managed_launcher or is_account_flow) and client.client_installed())
            is_client_signed_in = bool(
                client and (client.managed_launcher or is_account_flow)
                and hasattr(client, "client_signed_in") and client.client_signed_in()
            )
            ready[client_id] = is_installed
            signed_in[client_id] = is_client_signed_in
            if is_account_flow and client and hasattr(client, "client_ready"):
                client_ready_map[client_id] = bool(client.client_ready())
            else:
                client_ready_map[client_id] = is_installed and is_client_signed_in
            account_signed_in[client_id] = bool(client and client.has_credentials()) if is_account_flow else is_client_signed_in
            if is_account_flow and client and hasattr(client, "_auth"):
                auth_data = client._auth()
                xbox_linked[client_id] = bool(auth_data.get("xboxLinked"))
            else:
                xbox_linked[client_id] = False
            for game in self.ctx.db.games(client_id):
                titles = {partner_title(title) for title in
                          [game["title"], *game["extra"].get("partnerTitles", [])]}
                for title in titles - {""}:
                    listed.setdefault((client_id, title), []).append(game)
            if is_installed or is_native:
                for game in self.ctx.db.games(client_id):
                    if game["installed"]:
                        titles = {partner_title(title) for title in
                                  [game["title"], *game["extra"].get("partnerTitles", [])]}
                        for title in titles - {""}:
                            installed.setdefault((client_id, title), []).append(game)
        for game in self.ctx.db.games("xodus"):
            if game["installed"]:
                continue
            client_id = game["extra"].get("partnerLauncher")
            title_key = partner_title(game["title"])
            if client_id not in CLIENTS:
                # Xodus GDK stubs without partnerLauncher can still match a
                # publisher catalogue entry (e.g. Ubisoft Connect / EA / Battle.net).
                if not title_key:
                    continue
                matches = {
                    g["id"]: g
                    for cid in CLIENTS
                    for g in listed.get((cid, title_key), [])
                }
                if len(matches) == 1:
                    target = next(iter(matches.values()))
                    PARTNER_STATES[game["id"]] = {"publisherGameId": target["id"]}
                    t_state = PARTNER_STATES.setdefault(target["id"], {})
                    t_state["gamePass"] = True
                    if game["extra"].get("unsupported") and not target["extra"].get("unsupported"):
                        t_state["unsupported"] = game["extra"]["unsupported"]
                continue
            is_native = native_install[client_id]
            is_guided = guided_install[client_id]
            is_account_flow = account_flow[client_id]
            client_ready = client_ready_map[client_id]
            needs_setup = (
                not (account_signed_in[client_id] and xbox_linked[client_id] and client_ready)
                if is_account_flow
                else not (ready[client_id] and (signed_in[client_id] or client_id in setup_seen))
            )
            state = PARTNER_STATES[game["id"]] = {
                "partnerAccountFlow": is_account_flow,
                "partnerNativeInstall": is_native,
                "partnerGuidedInstall": is_guided,
                "partnerAccountSignedIn": account_signed_in[client_id],
                "partnerXboxLinked": xbox_linked[client_id],
                "partnerClientReady": client_ready,
                "partnerReady": ready[client_id],
                "partnerSignedIn": signed_in[client_id],
                "partnerNeedsSetup": needs_setup,
                "partnerLinkUrl": XBOX_LINK_URLS.get(client_id, ""),
            }
            matches = installed.get((client_id, partner_title(game["title"])), [])
            if len(matches) == 1:
                target = matches[0]
                state["partnerGameId"] = target["id"]
                state["unsupported"] = game["extra"].get("unsupported") or target["extra"].get("unsupported", "")
                PARTNER_STATES[target["id"]] = {"gamePass": True}
                continue
            # Not installed, but the publisher lists it (signed in, Xbox
            # linked: its catalogue has the Game Pass titles): the publisher's
            # entry is the card, marked Game Pass; this one stays out of lists.
            same = {g["id"]: g for g in listed.get((client_id, partner_title(game["title"])), [])}
            if len(same) == 1:
                target = next(iter(same.values()))
                state["publisherGameId"] = target["id"]
                PARTNER_STATES[target["id"]] = {"gamePass": True}
                # The card shown says why it cannot run, whichever entry knew.
                if game["extra"].get("unsupported") and not target["extra"].get("unsupported"):
                    PARTNER_STATES[target["id"]]["unsupported"] = game["extra"]["unsupported"]
        return {gid for gid in before.keys() | PARTNER_STATES.keys()
                if before.get(gid) != PARTNER_STATES.get(gid) and self.ctx.db.game(gid)}

    def _notify_partner_changes(self) -> None:
        changed = sorted(self.update_partners())
        if changed and not self.quiet:
            storage = getattr(self.ctx, "storage", None)
            compat = getattr(self.ctx, "compat", None)
            self.ctx.rpc.notify("library.changed", {
                "games": [public_game(g, storage, compat) for g in map(self.ctx.db.game, changed) if g],
                "removed": [],
            })

    def _remember_partner_setup(self, client_id: str) -> None:
        if client_id not in CLIENTS:
            return
        seen = list(self.ctx.db.setting("partner_setup_seen", []) or [])
        if client_id not in seen:
            seen.append(client_id)
            self.ctx.db.set_setting("partner_setup_seen", seen)
            self._notify_partner_changes()

    def rpc_mark_partner_setup(self, provider: str) -> dict:
        client = self.provider(provider)
        if not client.managed_launcher and not client.supports_native_install:
            raise RpcError("This source has no managed launcher.", code=404)
        self._remember_partner_setup(provider)
        return {"ok": True}

    async def rpc_complete_xbox_link(self, provider: str, captured: str = "") -> dict:
        p = self.provider(provider)
        try:
            status = await p.complete_xbox_link(captured)
        except ProviderError as err:
            raise RpcError(str(err)) from err
        await self.push_provider(p)
        self._notify_partner_changes()
        return status

    # ---- ports that play a library game ----------------------------------------
    def update_via(self) -> set[str]:
        """Read which ports play which games again; the ids whose view changed."""
        before = (dict(PLAYS), {k: list(v) for k, v in VIA.items()}, dict(PLAY_WITH))
        PLAYS.clear()
        VIA.clear()
        for g in self.ctx.db.games("ports"):
            base = g["extra"].get("plays") or ""
            if base and base != g["id"] and self.ctx.db.game(base):
                PLAYS[g["id"]] = base
                if g["installed"]:
                    VIA.setdefault(base, []).append(g["id"])
        PLAY_WITH.clear()
        PLAY_WITH.update(self.ctx.db.setting("playWith", {}) or {})
        changed = {k for k in set(PLAYS) | set(before[0]) if PLAYS.get(k) != before[0].get(k)}
        changed |= {k for k in set(VIA) | set(before[1]) if VIA.get(k) != before[1].get(k)}
        changed |= {k for k in set(PLAY_WITH) | set(before[2]) if PLAY_WITH.get(k) != before[2].get(k)}
        return {k for k in changed if self.ctx.db.game(k)}

    def play_with(self, game: dict) -> str:
        return play_via(game)

    def set_play_with(self, game_id: str, via: str) -> None:
        choices = dict(self.ctx.db.setting("playWith", {}) or {})
        choices[game_id] = via
        self.ctx.db.set_setting("playWith", choices)
        for changed in self.update_via() | {game_id}:
            self.touch(changed)

    def rpc_set_play_with(self, game_id: str, via: str) -> None:
        """How Play starts the game: "game" (itself: its emulator, or the PC
        game) or one of its ports' game ids."""
        self.game(game_id)
        if via != "game" and PLAYS.get(via) != game_id:
            raise RpcError("That port does not play this game.")
        self.set_play_with(game_id, via)

    def rpc_refresh(self, provider: str | None = None) -> None:
        self.refresh(provider)

    # ---- RPC: the player's choices -------------------------------------------
    def rpc_emulator_settings(self, game_id: str, action: str = "", scope: str = "game",
                              value: str | None = None) -> list:
        system = emulator_settings.system_for(self.game(game_id))
        running = self.ctx.launcher.current or {}
        if running.get("gameId") == game_id and running.get("via"):
            if action:
                raise RpcError("Game settings are unavailable for this launch.", code=412)
            return []
        rows = emulator_settings.settings(self.ctx.paths, system, game_id, action, scope, value)
        same_game = running.get("gameId") == game_id and running.get("optionSystem") == system
        active = running.get("activeOptions", {}) if same_game else {}
        live = running.get("resumeOptions", set()) if same_game else set()
        uncertain = running.get("uncertainOptions", set()) if same_game else set()
        overrides = (emulator_settings.read_profile(emulator_settings.profile_path(self.ctx.paths, game_id), system)
                     if scope == "system" else {})
        for row in rows:
            key = row["key"]
            selected = overrides.get(key, row["value"])
            row["timing"] = "resume" if key in live else "restart"
            row["overridden"] = key in overrides
            row["activeValue"] = active.get(key)
            row["pending"] = key in uncertain or (key in active and selected != active[key])
        return rows

    def rpc_set_favourite(self, game_id: str, favourite: bool) -> None:
        self.game(game_id)
        self.ctx.db.set_user(game_id, favourite=favourite)
        self.touch(game_id)

    def rpc_set_hidden(self, game_id: str, hidden: bool) -> None:
        self.game(game_id)
        self.ctx.db.set_user(game_id, hidden=hidden)
        self.touch(game_id)

    def rpc_set_art(self, game_id: str, kind: str, url: str = "") -> None:
        """The player's pick for one kind of art ("" goes back to the default)."""
        if kind not in ("cover", "hero", "logo", "icon"):
            raise RpcError(f"unknown art kind: {kind}")
        if url and not url.startswith("https://"):
            raise RpcError("artwork must be an https address")
        game = self.game(game_id)
        art = dict(game["user"]["art"])
        if url:
            art[kind] = url
        else:
            art.pop(kind, None)
        self.ctx.db.set_user(game_id, art=art)
        self.touch(game_id)

    # ---- RPC: providers ----------------------------------------------------
    async def rpc_providers(self) -> list[dict]:
        return list(await asyncio.gather(*(self._safe_state(p) for p in self.providers.values())))

    STATE_WAIT = 3.0   # seconds one store may take before the list goes without it

    def _placeholder(self, provider: Provider, reason: str, error: str = "") -> dict:
        return {"id": provider.id, "name": provider.name, "kind": provider.kind,
                "needsAccount": provider.needs_account, "available": False, "reason": reason,
                "account": None, "settled": False, "busy": True, "refreshing": True, "games": 0,
                "platforms": [], "client": None, "error": error}

    async def _safe_state(self, provider: Provider) -> dict:
        """One store's state, without holding up the others. On a console's
        first boot a store can take minutes to answer (or fail) while it sets
        itself up; the whole list used to wait for the slowest, so setup's
        Accounts step showed no stores at all. A store slower than STATE_WAIT
        is listed as still checking, and its real state follows as
        provider.changed once it has one."""
        task = asyncio.ensure_future(self.provider_state(provider))
        try:
            return await asyncio.wait_for(asyncio.shield(task), self.STATE_WAIT)
        except TimeoutError:
            log.info("%s: state slow, listed as checking", provider.id)

            def done(t: asyncio.Future) -> None:
                if not t.cancelled() and t.exception() is None:
                    self.ctx.rpc.notify("provider.changed", t.result())
                elif not t.cancelled():
                    log.warning("%s: state unavailable: %s", provider.id, t.exception())
            task.add_done_callback(done)
            return self._placeholder(provider, "Checking…")
        except Exception as err:  # noqa: BLE001
            log.warning("%s: state unavailable: %s", provider.id, err)
            return self._placeholder(provider, "Still starting. Try again in a moment.", str(err))

    async def _start_sign_in(self, key: str, start, cancel) -> dict[str, Any]:
        """Start a sign-in unless it is cancelled, or started again, while it
        gets going: calls run side by side, and a cancel that came first ended
        nothing, leaving a code nobody saw being asked about for minutes."""
        mine = self._sign_in_turn[key] = self._sign_in_turn.get(key, 0) + 1
        async with self._sign_in_locks.setdefault(key, asyncio.Lock()):
            if self._sign_in_turn[key] == mine:
                try:
                    result = await start()
                except ProviderError as err:
                    raise RpcError(str(err)) from err
                if self._sign_in_turn[key] == mine:
                    return result.as_dict()
                await cancel()
        raise RpcError("This sign-in was cancelled.")

    def _end_sign_in(self, key: str) -> None:
        self._sign_in_turn[key] = self._sign_in_turn.get(key, 0) + 1

    async def rpc_sign_in(self, provider: str) -> dict[str, Any]:
        p = self.provider(provider)
        return await self._start_sign_in(provider, p.sign_in_start, p.sign_in_cancel)

    async def rpc_complete_sign_in(self, provider: str, captured: str, session: str = "") -> None:
        p = self.provider(provider)
        try:
            await p.sign_in_complete(captured, session)
        except ProviderError as err:
            raise RpcError(str(err)) from err
        await self.push_provider(p)
        self._notify_partner_changes()
        self.refresh(provider)
        if provider == "xodus":
            # P17: a store's Xbox link (EA's, Battle.net's) is worth checking
            # again now, not at its next recheck.
            self._xbox_recheck = asyncio.get_running_loop().create_task(self._recheck_xbox_links())

    async def _recheck_xbox_links(self) -> None:
        for other in list(self.providers.values()):
            check = getattr(other, "xbox_link_status", None)
            # Only a check that can be made to look again (EA's); the others
            # read what their own sign-in saw.
            if other.id == "xodus" or check is None or "refresh" not in inspect.signature(check).parameters:
                continue
            try:
                await check(refresh=True)
                await self.push_provider(other)
            except Exception as err:  # noqa: BLE001 - only a status
                log.info("%s: Xbox link recheck: %s", other.id, err)

    async def rpc_sign_in_message(self, provider: str, message: dict) -> None:
        try:
            await self.provider(provider).sign_in_message(message)
        except ProviderError as err:
            raise RpcError(str(err)) from err

    async def cancel_sign_ins(self) -> None:
        """The daemon is stopping (B25): end every pending store sign-in, so
        no helper (EA's maxima-cli holding its login port) outlives it."""
        async def one(provider) -> None:
            try:
                await asyncio.wait_for(provider.sign_in_cancel(), CANCEL_SIGN_IN_TIMEOUT)
            except Exception as err:  # noqa: BLE001 - stopping goes on
                log.warning("cancelling %s sign-in: %s", provider.id, err)
        await asyncio.gather(*(one(p) for p in self.providers.values()))

    async def rpc_cancel_sign_in(self, provider: str) -> None:
        self._end_sign_in(provider)
        await self.provider(provider).sign_in_cancel()

    async def rpc_client_sign_in_qr(self, provider: str) -> dict[str, Any]:
        """A provider's own client (Valve's Steam client) signed in by a code
        in the console's interface: a SignIn (qr) whose approval arrives as
        ``signin.client``; the client then starts out of sight by itself."""
        p = self.provider(provider)
        start = getattr(p, "client_qr_start", None)
        if start is None:
            raise RpcError(f"{p.name} has no code sign-in for its client.", code=404)
        return await self._start_sign_in(f"{provider}:client", start, p.client_qr_cancel)

    async def rpc_cancel_client_sign_in(self, provider: str) -> None:
        cancel = getattr(self.provider(provider), "client_qr_cancel", None)
        if cancel is not None:
            self._end_sign_in(f"{provider}:client")
            await cancel()

    async def rpc_client_next_field(self, provider: str, backwards: bool = False) -> bool:
        """The on-screen keyboard's Tab during a launcher's own sign-in: True
        if the provider moved to its next login field itself (Ubisoft
        Connect's password field takes no keys when reached by Tab), False
        to send a real Tab."""
        step = getattr(self.provider(provider), "client_next_field", None)
        return bool(step and await step(backwards))

    async def rpc_sign_out(self, provider: str) -> None:
        p = self.provider(provider)
        await p.sign_out()
        if web := getattr(self.ctx, "web", None):
            web.forget(provider)
        known = dict(self.ctx.db.setting("accounts", {}) or {})
        if known.pop(provider, None) is not None:
            self.ctx.db.set_setting("accounts", known)
        if provider == "xodus":
            self.ctx.db.set_setting("partner_setup_seen", [])
        await self.push_provider(p)
        self._notify_partner_changes()
        self.refresh(provider)

    async def rpc_client_sign_in(self, provider: str) -> dict:
        """Open a provider's own client (Steam, Battle.net app) for its one-time
        sign-in, like a game: in front, controller as mouse. Closed by itself once signed in."""
        p = self.provider(provider)
        launcher = self.ctx.launcher
        if self._launching or launcher.current:
            raise RpcError(busy_message(launcher.current), code=409)
        pseudo = {"id": f"system:{p.id}-client", "title": f"{p.name} sign-in"}
        if hasattr(launcher, "begin_starting"):
            launcher.begin_starting(pseudo, f"Preparing {p.name}…", pointer=True)

        def on_stage(step_stage: str, step_detail: str = "") -> None:
            if hasattr(launcher, "set_stage"):
                launcher.set_stage(step_stage, step_detail)

        try:
            sig = inspect.signature(p.client_sign_in).parameters
            if "on_stage" in sig:
                spec = await p.client_sign_in(on_stage=on_stage)
            else:
                spec = await p.client_sign_in()
            spec.pointer = True
            spec.env = {**(spec.env or {}), **CLIENT_SIGN_IN_PAD_ENV}
            if hasattr(launcher, "set_stage"):
                launcher.set_stage(f"Opening {p.name}…", "Sign in once; Mudos will close it automatically.")
            state = await launcher.launch(pseudo, spec)
        except LaunchCancelled:
            return {"cancelled": True}
        except ProviderError as err:
            if hasattr(launcher, "abort_starting"):
                launcher.abort_starting(pseudo["id"])
            raise RpcError(str(err)) from err
        except BaseException:
            if hasattr(launcher, "abort_starting"):
                launcher.abort_starting(pseudo["id"])
            raise
        if getattr(p, "making_callback_cert", False) is True:
            asyncio.create_task(self._make_callback_cert(p, pseudo["id"]))
        else:
            asyncio.create_task(self._watch_client(p, pseudo["id"]))
        return state

    async def _make_callback_cert(self, provider: Provider, game_id: str) -> None:
        """B40: Battle.net was started out of sight to have its callback
        certificate made. Once it is saved, start it again for the sign-in."""
        launcher = self.ctx.launcher
        log.info("%s has no callback certificate: starting it once to have it made", provider.id)
        deadline = time.monotonic() + CALLBACK_CERT_WAIT
        saved = False
        while not saved and time.monotonic() < deadline:
            await asyncio.sleep(2)
            if (launcher.current or {}).get("gameId") != game_id:
                await self.push_provider(provider)     # the player closed it
                return
            launcher.set_stage(f"Preparing {provider.name}…", "One-time setup. The sign-in opens in about a minute.")
            saved = await asyncio.to_thread(provider.callback_cert_saved)
        if saved:
            log.info("%s callback certificate saved; starting the sign-in", provider.id)
        else:
            log.warning("%s made no callback certificate in %.0f s", provider.id, CALLBACK_CERT_WAIT)
        await launcher.quit()
        for _ in range(30):
            if not launcher.current:
                break
            await asyncio.sleep(0.5)
        try:
            await self.rpc_client_sign_in(provider.id)
        except RpcError as err:
            log.warning("%s sign-in did not start again: %s", provider.id, err)
            self.ctx.rpc.notify("notice", {"title": f"{provider.name} sign-in did not open",
                                           "text": "Try again in System › Accounts."})

    async def _watch_client(self, provider: Provider, game_id: str) -> None:
        started = time.time()
        seen_at = logged_in_at = cert_from = 0.0
        while (self.ctx.launcher.current or {}).get("gameId") == game_id:
            await asyncio.sleep(3)
            client = await provider.client()
            signed_in = bool(client and client.get("signedIn"))
            timed_out = False
            # B39: Battle.net's token reaches user.reg only on wineserver's
            # 30 s save. The signs of a login that come before it start the
            # clock; only the token itself says it was saved.
            if not signed_in and hasattr(provider, "client_login_signs"):
                name, logged_in = await asyncio.to_thread(provider.client_login_signs, started)
                now = time.monotonic()
                if (name or logged_in) and not seen_at:
                    seen_at = now
                    log.info("%s client login seen; waiting for it to be saved", provider.id)
                if logged_in and not logged_in_at:
                    logged_in_at = now
                timed_out = bool(now - logged_in_at >= LOGIN_SAVE_WAIT if logged_in_at
                                 else seen_at and now - seen_at >= LOGIN_NAME_WAIT)
            # B40: signed in from the USB stick, Battle.net was closed in the
            # middle of its Setup, before its callback certificate was made.
            if (signed_in and hasattr(provider, "callback_cert_saved")
                    and not await asyncio.to_thread(provider.callback_cert_saved)):
                if not cert_from:
                    cert_from = time.monotonic()
                    log.info("%s client signed in; waiting for its callback certificate", provider.id)
                if time.monotonic() - cert_from < CALLBACK_CERT_WAIT:
                    continue
                log.warning("%s made no callback certificate in %.0f s", provider.id, CALLBACK_CERT_WAIT)
            if signed_in or timed_out:
                log.info("%s client %s", provider.id, "signed in" if signed_in else "login not saved in time")
                await asyncio.sleep(3)   # let it write its login before it stops
                await provider.client_close()
                await self.ctx.launcher.quit()
                if timed_out:
                    # Closing makes wineserver save the registry once more.
                    client = await provider.client()
                    if client and not client.get("signedIn"):
                        log.warning("%s login seen, but no sign-in was saved", provider.id)
                        self.ctx.rpc.notify("notice", {
                            "title": f"{client.get('name') or provider.name} is not signed in",
                            "text": "Its sign-in wasn't saved. Try again in System › Accounts."})
                break
        else:
            # Its window closed by itself. Signed in (a login it already had,
            # or one from the USB stick) is done; otherwise say so plainly
            # (the launcher says nothing for a client sign-in that exits 0).
            await asyncio.sleep(1)   # after_exit (a restored login) has run
            client = await provider.client()
            if client and not client.get("signedIn"):
                text = "Its window closed before a sign-in was saved. Try again in System › Accounts."
                if hint := getattr(provider, "client_sign_in_hint", ""):
                    text = f"{text} {hint}"
                self.ctx.rpc.notify("notice", {
                    "title": f"{client.get('name') or provider.name} is not signed in", "text": text})
        await self.push_provider(provider)
        self._notify_partner_changes()

    async def rpc_open_launcher(self, provider: str, target_game: dict | None = None) -> dict:
        client = self.provider(provider)
        if not client.managed_launcher:
            raise RpcError("This source has no managed launcher.", code=404)
        launcher = self.ctx.launcher
        if self._launching or launcher.current:
            raise RpcError("Close the current game or launcher first.", code=409)
        game = {"id": f"system:{client.id}-launcher", "title": client.name}
        target_title = str(target_game.get("title") or "").strip() if target_game else ""
        if client.client_installed():
            stage = f"Opening {client.name} for {target_title}…" if target_title else f"Opening {client.name}…"
        else:
            stage = f"Downloading {client.name}…"
        launcher.begin_starting(game, stage, pointer=True)

        async def refresh_client() -> None:
            await self.refresh_now(client.id)

        def on_stage(step_stage: str, step_detail: str = "") -> None:
            if hasattr(launcher, "set_stage"):
                launcher.set_stage(step_stage, step_detail)

        try:
            open_kwargs = {"target_game": target_game, "on_stage": on_stage}
            sig = inspect.signature(client.open_client).parameters
            filtered = {k: v for k, v in open_kwargs.items() if k in sig}
            setup = self._launcher_setup = asyncio.create_task(client.open_client(**filtered))
            try:
                spec = await setup
            except asyncio.CancelledError:
                launcher.abort_starting(game["id"])
                return {"cancelled": True}
            finally:
                self._launcher_setup = None
            spec.after_exit = refresh_client
            if target_title:
                open_stage = f"Opening {client.name} for {target_title}…"
                open_detail = (f"Sign in with your Xbox account if prompted, then install {target_title}."
                               if client.client_installed()
                               else f"Finish installing {client.name}, sign in with Xbox, then install {target_title}.")
            else:
                open_stage = f"Opening {client.name}…"
                open_detail = "Follow the instructions in the launcher window."
            launcher.set_stage(open_stage, open_detail)
            return await launcher.launch(game, spec)
        except LaunchCancelled:
            return {"cancelled": True}
        except ProviderError as err:
            launcher.abort_starting(game["id"])
            raise RpcError(str(err)) from err
        except BaseException:
            launcher.abort_starting(game["id"])
            raise

    # ---- RPC: games --------------------------------------------------------
    async def rpc_launch(self, game_id: str) -> dict:
        # One at a time: a second request while the first is still getting
        # ready (saves, prefixes) would otherwise start the game twice over.
        if self._launching or self.ctx.launcher.current:
            raise RpcError("A game is already starting.", code=409)
        game = self.game(game_id)
        self._check_not_changing(game)
        if client_id := game["extra"].get("partnerLauncher"):
            if game["extra"].get("unsupported") and not rescued(game):
                raise RpcError(game["extra"]["unsupported"], code=412)
            self.update_partners()
            state = PARTNER_STATES.get(game_id, {})
            if not state.get("partnerGameId"):
                raise RpcError(f"Install this game through {CLIENTS[client_id][0]} first.", code=412)
            game_id = state["partnerGameId"]
        self._launching = game_id
        task = self._launch_task = asyncio.ensure_future(self._launch(game_id))
        try:
            return await task
        except LaunchCancelled:
            return {"gameId": game_id, "state": "cancelled"}
        except asyncio.CancelledError:
            # A Quit cancelled the preparation (P0-2); a cancel of this RPC
            # itself still propagates.
            current = asyncio.current_task()
            if task.cancelled() and not (current and current.cancelling()):
                return {"gameId": game_id, "state": "cancelled"}
            raise
        finally:
            self._launching = self._launching_via = ""
            self._launch_task = None

    def _check_not_changing(self, game: dict) -> None:
        """Not started while its files are being removed, moved or updated."""
        for game_id in {game["id"], play_via(game) or game["id"]}:
            jobs = getattr(self.ctx, "jobs", None)
            job = jobs.pending(game_id) if jobs is not None and hasattr(jobs, "pending") else None
            if job and (job.kind in ("uninstall", "move") or job.state == "running" and (
                    job.kind == "update" or job.kind == "install" and game.get("installed"))):
                raise RpcError(BUSY[job.kind].format(game["title"]), code=409)

    def check_not_running(self, game: dict) -> None:
        """Its files are not removed or moved from under it while it runs."""
        current = getattr(getattr(self.ctx, "launcher", None), "current", None) or {}
        if game["id"] in (self._launching, self._launching_via, current.get("gameId"), current.get("via")):
            raise RpcError(f"{game['title']} is running. Quit it first.", code=409)

    async def _launch(self, game_id: str) -> dict:
        game = self.game(game_id)
        if game["extra"].get("unsupported"):
            clients = COMMUNITY[0]
            if clients is None or not clients.active(game):
                if rescued(game):
                    names = " or ".join(c.name for c in clients.for_game(game) if c.replaces_vanilla)
                    raise RpcError(f"{game['extra']['unsupported']} Install {names} from its page to play it.",
                                   code=412)
                raise RpcError(game["extra"]["unsupported"], code=412)
        via = self.play_with(game)
        if not game["installed"] and not via:
            raise RpcError(f"{game['title']} is not installed", code=412)
        storage = getattr(self.ctx, "storage", None)
        sid = game.get("storage_id") or "internal"
        if not via and storage is not None and sid not in ("", "internal") and not storage.is_mounted(sid):
            raise RpcError(f"Reconnect {storage.drive_name(sid)} to play {game['title']}.", code=412)
        self._launching_via = via or ""
        self.ctx.launcher.begin_starting(game, "Preparing game…", "Checking files and runtime")
        spec = None
        try:
            try:
                # Played through a port, it is still this game that is running
                # (its play time, the shell's Resume).
                port = self.game(via) if via else None
                target = port or game
                prov = self.provider(target["provider"])
                self.ctx.launcher.set_stage(f"Preparing {prov.name}…", target.get("title") or game["title"])
                if not port and emulator_settings.system_for(target) in emulator_settings.OPTIONS:
                    await self.ctx.saves.sync_profile(game, upload=False)
                if prefetch := getattr(self.ctx, "prefetch", None):
                    await prefetch.before_launch(target)
                spec = await prov.launch(target)
            except ProviderError as err:
                raise RpcError(str(err)) from err
            if not port:
                # The cloud's saves first (a port keeps its own saves).
                self.ctx.launcher.set_stage("Syncing saves…", "Checking cloud & home server backups")
                try:
                    await asyncio.wait_for(self.ctx.saves.before(game_id), 180)
                except TimeoutError:
                    log.warning("saves of %s took too long to come down; starting anyway", game_id)
                    if self.ctx.saves.busy(game_id):    # another sync of them, still going
                        raise RpcError("Its saves are still syncing. Try again in a moment.", code=409) from None
                if self.ctx.saves.in_conflict(game_id):
                    # Not started over saves the player may not want: the
                    # shell asks which to keep, then starts it.
                    raise RpcError("Its saves changed in two places: choose which to keep.", code=409)
            if hasattr(self.ctx, "perfoverlay"):
                spec.env.update(self.ctx.perfoverlay.env_for(game))
            fg_env = self.ctx.framegen.env_for(game)
            spec.env.update(fg_env)
            if fg_env.get("DISABLE_MANGOHUD") == "1":
                spec.env.pop("MANGOHUD", None)
                spec.env.pop("MANGOHUD_CONFIG", None)
            if hasattr(self.ctx, "runners"):
                tuning_env = self.ctx.tuning.env_for(target) if hasattr(self.ctx, "tuning") else None
                self.ctx.runners.apply_to_spec(target, spec, extra_env=tuning_env)
            if not port and COMMUNITY[0] is not None:
                COMMUNITY[0].apply(target, spec)       # its community client, when Play uses one
            if hasattr(self.ctx, "mods"):
                self.ctx.mods.prepare(target, spec)
            if hasattr(self.ctx, "tuning"):
                self.ctx.tuning.wrap_spec(target, spec)    # outermost: the others read the command
            self.ctx.launcher.set_stage(f"Starting {game['title']}…", "Launching process")
            try:
                result = await self.ctx.launcher.launch(game, spec)
            except Exception as err:
                if spec.port_identity:
                    message = f"{spec.port_identity} — launch: {err}"
                    log.exception("%s", message)
                    raise RpcError(message) from err
                raise
            if port and self.ctx.launcher.current:
                self.ctx.launcher.current["via"] = port["id"]    # its saves are the port's own
            return result
        except Exception:
            self.ctx.launcher.abort_starting(game_id)
            raise
        finally:
            if spec and getattr(spec, "session", None) and not spec.session.started.done():
                await spec.session.abort()

    async def rpc_quit(self) -> None:
        if self._launcher_setup and not self._launcher_setup.done():
            self._launcher_setup.cancel()
            return
        starting = (self.ctx.launcher.current or {}).get("state") == "starting"
        task = self._launch_task
        if starting and task and not task.done():
            # Still getting ready: stop the preparation (saves, prefix,
            # sign-in) so the next Play is not held up behind it (P0-2).
            task.cancel()
        await self.ctx.launcher.quit()

    async def rpc_restart(self, game_id: str) -> dict:
        launcher = self.ctx.launcher
        running = launcher.current
        if (self._launching or not running or running["state"] != "running"
                or running["gameId"] != game_id or game_id.startswith("system:")):
            raise RpcError("The game is no longer ready to restart.", code=409)
        self._launching = game_id
        try:
            await launcher.quit()
            for _ in range(150):
                if launcher.current is None:
                    break
                await asyncio.sleep(0.1)
            else:
                raise RpcError("The game did not close.", code=504)
            if tasks := running.get("exitTasks"):
                done, pending = await asyncio.wait(tasks, timeout=90)
                if pending:
                    raise RpcError("The game is still finishing its save sync. Start it again from Home.", code=504)
                for task in done:
                    task.result()
            return await self._launch(game_id)
        finally:
            self._launching = ""

    async def rpc_set_frozen(self, frozen: bool) -> None:
        await self.ctx.launcher.set_frozen(frozen)

    def rpc_running(self) -> dict | None:
        return self.ctx.launcher.state()

    async def install_now(self, game_id: str, job, storage_id: str = "") -> None:
        """Install a game inside a job that is already running: its own
        install job, or another's that needs it first (a port installing the
        store game it plays, as one download)."""
        game = self.game(game_id)
        if game["extra"].get("unsupported") and not rescued(game):
            raise RpcError(game["extra"]["unsupported"], code=412)
        if client_id := game["extra"].get("partnerLauncher"):
            partner = self.providers.get(client_id)
            if not partner or not partner.supports_native_install:
                raise RpcError(f"Install this game through {CLIENTS[client_id][0]} first.", code=412)
            storage = getattr(self.ctx, "storage", None)
            target_sid = storage_id or (storage.default_id() if storage else "internal")
            install_root = storage.install_root_for(partner.id, target_sid) if storage else None
            await partner.install(game, job, install_root=install_root)
            self._gen[partner.id] = self._gen.get(partner.id, 0) + 1
            await self.refresh_now(partner.id)
            return
        provider = self.provider(game["provider"])
        storage = getattr(self.ctx, "storage", None)
        target_sid = storage_id or (storage.default_id() if storage else "internal")
        install_root = storage.install_root_for(provider.id, target_sid) if storage else None
        # Only providers whose install() takes install_root get one (a broad
        # `except TypeError` retry here once hid real errors behind a chained
        # "unexpected keyword argument" traceback, and ran installs twice).
        takes_root = "install_root" in inspect.signature(provider.install).parameters
        try:
            if install_root is not None and takes_root:
                await provider.install(game, job, install_root=install_root)
            else:
                await provider.install(game, job)
        except Exception as err:
            # Some store CLIs (legendary/gogdl) can exit non-zero on a benign
            # post-install warning even after installing all files cleanly.
            # Check if the provider already reports the game installed before failing.
            installed_now = False
            try:
                refreshed = await provider.catalogue()
                match = next((g for g in refreshed if g.get("key") == game["key"]), None)
                installed_now = bool(match and match.get("installed"))
            except Exception:  # noqa: BLE001
                installed_now = False
            if not installed_now:
                raise
            log.warning("install of %s returned error after files landed cleanly: %s", game_id, err)
        # Playable now; the refresh after fills in the exact size and path.
        self._gen[provider.id] = self._gen.get(provider.id, 0) + 1
        self.ctx.db.update_game(game_id, installed=True, installed_at=time.time(),
                                storage_id=target_sid or "internal",
                                install_size=game.get("install_size") or game.get("download_size") or 0)
        self.touch(game_id)
        self.refresh(provider.id)

    async def rpc_builds(self, game_id: str) -> dict:
        """The builds a game can be installed as, when there is a choice (a
        Linux and a Windows version): the install screen asks, the one to
        suggest first, and Change version lists them. An empty list: nothing
        to ask. ``current``: the one that is installed."""
        game = self.game(game_id)
        provider = self.providers.get(game["provider"])
        builds: list[str] = []
        if provider is not None and hasattr(provider, "builds"):
            known = self._builds.get(game_id)
            if known and time.monotonic() - known[0] < 3600:
                builds = known[1]
            else:
                try:
                    builds = await provider.builds(game)
                    self._builds[game_id] = (time.monotonic(), builds)
                except ProviderError as err:
                    log.info("%s: builds unknown: %s", game_id, err)
        return {"builds": builds if len(builds) > 1 else [],
                "current": game.get("platform") or "" if game["installed"] else "",
                "chosen": (self.ctx.db.setting("install_platform", {}) or {}).get(game_id, "")}

    async def _install_partner(self, game: dict, client_id: str) -> dict:
        client = self.providers.get(client_id)
        if not client or not client.managed_launcher:
            raise RpcError(f"{CLIENTS[client_id][0]} is not available on this console.", code=412)
        self.update_partners()
        if PARTNER_STATES.get(game["id"], {}).get("partnerGameId"):
            raise RpcError(f"{game['title']} is already installed.", code=409)
        self._remember_partner_setup(client_id)
        return await self.rpc_open_launcher(client_id, target_game=game)

    async def _watch_guided_install(self, partner: Provider, game_id: str, product_code: str) -> None:
        while (self.ctx.launcher.current or {}).get("gameId") == game_id:
            await asyncio.sleep(3)
            try:
                entries = await partner.catalogue()
            except Exception as err:  # noqa: BLE001
                log.debug("%s guided install check skipped: %s", partner.id, err)
                continue
            if any(item.get("key") == product_code and item.get("installed") for item in entries):
                log.info("%s guided install finished for %s; closing client", partner.id, product_code)
                await asyncio.sleep(2)
                await partner.client_close()
                await self.ctx.launcher.quit()
                break

    async def _install_partner_guided(self, game: dict, partner: Provider, storage_id: str = "") -> dict:
        launcher = self.ctx.launcher
        if self._launching or launcher.current:
            raise RpcError("Close the current game or launcher first.", code=409)
        self.update_partners()
        if PARTNER_STATES.get(game["id"], {}).get("partnerGameId"):
            raise RpcError(f"{game['title']} is already installed.", code=409)
        storage = getattr(self.ctx, "storage", None)
        target_sid = storage_id or (storage.default_id() if storage else "internal")
        install_root = storage.install_root_for(partner.id, target_sid) if storage else None
        pseudo = {"id": f"system:{partner.id}-install", "title": f"Install {game['title']}"}
        if hasattr(launcher, "begin_starting"):
            launcher.begin_starting(pseudo, f"Opening {partner.name} for {game['title']}…", pointer=True)

        async def refresh_partner() -> None:
            await self.refresh_now(partner.id)

        try:
            spec, product_code = await partner.install_spec(game, install_root=install_root)
            spec.pointer = True
            spec.after_exit = refresh_partner
            if hasattr(launcher, "set_stage"):
                launcher.set_stage(
                    f"Installing {game['title']}…",
                    f"Click Start Install in {partner.name}. Mudos returns automatically when done.",
                )
            state = await launcher.launch(pseudo, spec)
        except LaunchCancelled:
            return {"cancelled": True}
        except ProviderError as err:
            if hasattr(launcher, "abort_starting"):
                launcher.abort_starting(pseudo["id"])
            raise RpcError(str(err)) from err
        except BaseException:
            if hasattr(launcher, "abort_starting"):
                launcher.abort_starting(pseudo["id"])
            raise
        asyncio.create_task(self._watch_guided_install(partner, pseudo["id"], product_code))
        return state

    def rpc_install(self, game_id: str, storage_id: str = "", platform: str = "") -> dict | Awaitable[dict]:
        # Not in queue_install: the service the update restarts puts the paused
        # downloads back with that.
        if updates := getattr(self.ctx, "updates", None):
            updates.check_not_running()
        game = self.game(game_id)
        if client_id := game["extra"].get("partnerLauncher"):
            if game["extra"].get("unsupported") and not rescued(game):
                raise RpcError(game["extra"]["unsupported"], code=412)
            partner = self.providers.get(client_id)
            if partner and partner.supports_native_install:
                self.update_partners()
                if PARTNER_STATES.get(game["id"], {}).get("partnerGameId"):
                    raise RpcError(f"{game['title']} is already installed.", code=409)
                return self.queue_install(game_id, storage_id, platform)
            if partner and partner.supports_guided_install:
                return self._install_partner_guided(game, partner, storage_id)
            # The RPC dispatcher awaits this interactive session launch. Regular
            # store installs continue to return a download job synchronously.
            return self._install_partner(game, client_id)
        return self.queue_install(game_id, storage_id, platform)

    def queue_install(self, game_id: str, storage_id: str = "", platform: str = "") -> dict:
        game = self.game(game_id)
        if client_id := game["extra"].get("partnerLauncher"):
            partner = self.providers.get(client_id)
            if not partner or not partner.supports_native_install:
                raise RpcError("Open the game's publisher launcher to install it.", code=412)
        if game["extra"].get("unsupported") and not rescued(game):
            raise RpcError(game["extra"]["unsupported"], code=412)
        if platform:
            # The build the player picked on the install screen (see
            # rpc_builds): the provider installs that one, this time and
            # when it is installed again.
            if platform not in ("linux", "windows"):
                raise RpcError("platform must be linux or windows")
            chosen = dict(self.ctx.db.setting("install_platform", {}) or {})
            chosen[game_id] = platform
            self.ctx.db.set_setting("install_platform", chosen)

        other = ""
        if game.get("installed"):
            self.check_not_running(game)
            want = platform
            if not want and game.get("platform"):        # an install carried on after a restart
                want = (self.ctx.db.setting("install_platform", {}) or {}).get(game_id, "")
            if want and want != game.get("platform") and hasattr(self.providers.get(game["provider"]), "builds"):
                other = {"linux": "Linux", "windows": "Windows"}.get(game.get("platform") or "", "other")
                storage_id = storage_id or game.get("storage_id") or ""      # where it was

        async def work(job):
            await self._wait_for_drive(job, storage_id)
            if other:
                # One build at a time, in the same folder: the old one goes first.
                # (Its saves stay, as after any uninstall.)
                job.update(stage=f"Removing the {other} version", progress=-1, force=True)
                now = self.game(game_id)
                if now["installed"]:
                    await self.providers[now["provider"]].uninstall(now)
            await self.install_now(game_id, job, storage_id)

        job = self.ctx.jobs.submit(game_id, game["title"], "install", work)
        if (provider := self.providers.get(game["provider"])) and hasattr(provider, "discard_partial"):
            job.discard = lambda: provider.discard_partial(game)
        if getattr(job, "storage_id", "") is None:
            job.storage_id = storage_id     # the drive the player chose: kept over a restart
            if storage_id:
                job.update(force=True)
        if not job.total:   # the size known before it starts, for the Downloads list
            job.update(total=game.get("download_size") or game.get("install_size") or 0, force=True)
        return job.public()

    async def _wait_for_drive(self, job, storage_id: str, limit: float = 60) -> None:
        """After a restart the drive chosen for an install is mounted some
        seconds after the service starts. Still away after that, the install
        waits in Downloads, paused."""
        storage = getattr(self.ctx, "storage", None)
        if not storage_id or storage is None or storage.is_mounted(storage_id):
            return
        job.update(stage=f"Waiting for {storage.drive_name(storage_id)}", progress=-1, force=True)
        for _ in range(int(limit)):
            await asyncio.sleep(1)
            if storage.is_mounted(storage_id):
                return
        self.ctx.jobs.pause(job.id)
        await asyncio.sleep(0)          # stops here
        raise RpcError(f"Reconnect {storage.drive_name(storage_id)}, then try again.", code=412)

    def rpc_update(self, game_id: str) -> dict:
        """Bring an installed game up to date (System › Updates does this by
        itself when no game is running). Saves are left as they are."""
        game = self.game(game_id)
        if not game["installed"]:
            raise RpcError(f"{game['title']} is not installed", code=409)
        provider = self.provider(game["provider"])

        async def work(job):
            # Never under a running game, nor before its saves are uploaded.
            current = getattr(self.ctx.launcher, "current", None) or {}
            if game_id in (current.get("gameId"), current.get("via"), self._launching_via):
                raise RpcError(f"{game['title']} is running: it updates after you quit")
            if hasattr(self.ctx, "saves"):
                await self.ctx.saves.wait_pending(game_id)
            await provider.update(game, job)
            self._gen[provider.id] = self._gen.get(provider.id, 0) + 1
            self.touch(game_id)
            self.refresh(provider.id)

        return self.ctx.jobs.submit(game_id, game["title"], "update", work).public()

    def rpc_install_state(self, game_id: str) -> dict:
        """Whether an install the shell heard nothing back about did start: the
        game is there, has a job, or its publisher's launcher is open for it."""
        game = self.game(game_id)
        job = next((j for j in self.ctx.jobs.active()
                    if j["gameId"] == game_id and j["state"] in ("queued", "running", "paused")), None)
        client = game["extra"].get("partnerLauncher")
        current = (self.ctx.launcher.current or {}).get("gameId") or ""
        return {"installed": bool(game["installed"]), "job": job,
                "opening": bool(client) and current.startswith(f"system:{client}")}

    def rpc_uninstall_parts(self, game_id: str) -> list[dict]:
        """What is installed for a game, each of which can go or stay:
        [{id, kind: version | client | game, title, size, needsGame (it reads
        the game's files where they are), onlyCopy (nothing to download it
        from again)}], in the order they are removed."""
        game, out = self.game(game_id), []
        # The same chooser opens from the ROM and from a version's own card.
        # Read the current installs even between a download and update_via().
        if game["provider"] == "ports" and (base_id := game["extra"].get("plays")):
            base = self.ctx.db.game(base_id)
            if base and base["installed"] and base["provider"] != "ports":
                game, game_id = base, base_id
        own = game["installed"] and not game["extra"].get("managedInstall")
        ports = self.providers.get("ports")
        if game["provider"] in ("romm", "emulation"):
            versions = {p["id"]: p for p in self.ctx.db.games("ports") if p["extra"].get("plays") == game_id}
        else:
            versions = {pid: self.ctx.db.game(pid) for pid in VIA.get(game_id, [])}
        for pid, port in versions.items():
            if port and port["installed"]:
                out.append({"id": pid, "kind": "version", "size": port.get("install_size") or 0, "onlyCopy": False,
                            "title": port["extra"].get("project") or port["title"],
                            "needsGame": bool(own and ports and ports.reads(port, game))})
        if clients := COMMUNITY[0]:
            for c in clients.info(game):
                if c.get("installed"):
                    out.append({"id": "client:" + c["id"], "kind": "client", "title": c["name"], "size": 0,
                                "onlyCopy": False, "needsGame": c.get("layout") == "overlay"})
        if own:
            out.append({"id": game_id, "kind": "game", "title": game["title"], "size": game.get("install_size") or 0,
                        "onlyCopy": game["provider"] in ("emulation", "local"), "needsGame": False})
        return out

    def _uninstall_these(self, game: dict, parts: list[str]) -> dict:
        """One job for the parts picked: versions and clients first, the game
        last, so that one that can't go leaves nothing half removed."""
        chosen = [p for p in self.rpc_uninstall_parts(game["id"]) if p["id"] in parts]
        if not chosen or len(chosen) != len(set(parts)):
            raise RpcError("Something to uninstall is no longer there. Open this screen again.", code=409)
        works = []
        for part in chosen:
            if part["kind"] == "client":
                base = game
                if game["provider"] == "ports" and (base_id := game["extra"].get("plays")):
                    base = self.game(base_id)
                works.append(COMMUNITY[0].removal(base, part["id"].partition(":")[2]))
                continue
            one = self.game(part["id"])
            if one["id"] != game["id"] and any(j["gameId"] == one["id"] and j["state"] in ("queued", "running", "paused")
                                               for j in self.ctx.jobs.active()):
                raise RpcError(f"{part['title']} is busy. Wait for it to finish.", code=409)
            works.append(self._removal(one))

        async def work(job):
            for one in works:
                await one(job)
        return self.ctx.jobs.submit(game["id"], game["title"], "uninstall", work).public()

    def rpc_uninstall(self, game_id: str, parts: list[str] | None = None) -> dict:
        """``parts``: ids from uninstallParts; without them, the game alone."""
        game = self.game(game_id)
        if parts is not None:
            return self._uninstall_these(game, parts)
        if game["extra"].get("managedInstall"):
            raise RpcError("Uninstall this game in its launcher from Accounts.", code=412)
        if not game["installed"] and VIA.get(game_id):
            # Only played through ports: uninstalling it is uninstalling them.
            jobs = [self.rpc_uninstall(p) for p in VIA[game_id]]
            return jobs[-1]
        return self.ctx.jobs.submit(game_id, game["title"], "uninstall", self._removal(game)).public()

    def _removal(self, game: dict):
        """The work of removing one game's files; RpcError when it can't be now."""
        game_id = game["id"]
        self.check_not_running(game)
        storage = getattr(self.ctx, "storage", None)
        sid = game.get("storage_id") or "internal"
        if storage is not None and sid not in ("", "internal") and not storage.is_mounted(sid):
            raise RpcError(f"Reconnect {storage.drive_name(sid)} before uninstalling {game['title']}.", code=412)
        provider = self.provider(game["provider"])

        async def work(job):
            if storage is not None and sid not in ("", "internal") and not storage.is_mounted(sid):
                raise RpcError(f"Reconnect {storage.drive_name(sid)} before uninstalling {game['title']}.", code=412)
            # Let any post-exit save upload finish before removing the game's files.
            copy, saves = None, getattr(self.ctx, "saves", None)
            if saves:
                await saves.wait_pending(game_id)
                copy = await asyncio.to_thread(saves.put_aside, game_id, saves.saves_in_game(game_id))
            job.update(stage="Removing", progress=-1, force=True)
            try:
                await provider.uninstall(game)
            except BaseException:       # still there: with its saves
                if copy:
                    await asyncio.to_thread(saves._undo, copy)
                    saves.aside_done(game_id)
                raise
            if hasattr(self.ctx, "saves"):
                await self.ctx.saves.after_uninstall(game)
            self._gen[provider.id] = self._gen.get(provider.id, 0) + 1
            self.ctx.db.update_game(game_id, installed=False)
            if saves:
                saves.aside_done(game_id)
            self.touch(game_id)
            self.refresh(provider.id)

        return work


def _platforms(games: list[dict]) -> list[dict]:
    """The emulated systems among a provider's games, for per-system shelves
    and filters: [{id, name, released, games, installed}], newest system
    first (by first launch; unknown dates last, by name)."""
    from .providers.emulation import load_systems
    systems = load_systems()
    counts: dict[str, list[int]] = {}
    for game in games:
        if game.get("platform") in systems:
            c = counts.setdefault(game["platform"], [0, 0])
            c[0] += 1
            c[1] += bool(game.get("installed"))
    found = sorted(({"id": sid, "name": systems[sid].title, "released": systems[sid].released,
                     "games": n, "installed": i} for sid, (n, i) in counts.items()),
                   key=lambda p: p["name"].lower())
    return sorted(found, key=lambda p: p["released"] or "0000", reverse=True)
