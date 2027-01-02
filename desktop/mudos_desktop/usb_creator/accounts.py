"""Accounts to pre-seed: sign a new console in to the player's stores from here.

Each sign-in happens in a staging home of its own (a second `mudosd` with
`MUDOS_HOME` pointed at ~/.cache/mudos/usb-staging), never in this desktop's
own accounts: a store that rotates its refresh token on use would otherwise
sign one of the two out. When the stick is written, the staging daemon is
stopped, its sign-ins are collected and encrypted with a 6-digit PIN into
`mudos-accounts.enc`, and the staging home is deleted, so the console holds
the only copy. On first start the console asks for the PIN once.

Xbox is the exception: xodus-cli keeps its sign-in in the Secret Service
keyring, which a second home does not separate. Phase 0 (2026-12-21) found
the full keyring set works on two machines at once, so it is shared.
"""

from __future__ import annotations

import os
import shutil
import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gi.repository import Adw, GLib, Gtk

from .. import install_paths
from ..daemon import DaemonClient
from ..dialogs import (
    open_provider_signin_dialog,
    open_social_signin_dialog,
    watch_game_links,
)
from ..signin_logic import runtime_row_state
from .seed_rows import SOCIAL, social_row

STORES = (
    ("epic", "Epic Games"),
    ("gog", "GOG"),
    ("itchio", "itch.io"),
    ("amazon", "Amazon Games"),
    ("ea", "EA"),
    ("ubisoft", "Ubisoft"),
    ("battlenet", "Battle.net"),
    ("xodus", "Xbox / Game Pass"),
)
# A launcher's own runtime, signed in on this PC in the staging home (its
# Windows client is installed there: about 1 GB each).
RUNTIMES = (("ubisoft", "Ubisoft Connect app"), ("battlenet", "Battle.net app"))


def _seed_accounts():
    install_paths.add_daemon_to_path("seed_accounts")
    from mudosd import seed_accounts
    return seed_accounts


def staging_home() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "mudos" / "usb-staging"


def _share_wine_downloads(home: Path) -> None:
    """Proton and the Steam runtime umu-run needs are large: the staging home
    uses this PC's copies instead of downloading them again."""
    real = Path.home() / ".local/share"
    for rel in ("Steam/compatibilitytools.d", "umu"):
        src, dst = real / rel, home / ".local/share" / rel
        if src.is_dir() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                dst.symlink_to(src, target_is_directory=True)
            except OSError:
                pass


_LIVE: weakref.WeakSet[StagingAccounts] = weakref.WeakSet()
# Whether this app has started a staging daemon on the staging home yet: a
# home found before that was left by an app that crashed; after it, the home
# is this app's own, and starting again (after a write that did not take the
# sign-ins) must keep them (B28, UAT 2026-12-22: it wiped them).
_home_claimed = False

# UAT only: keep the staged sign-ins across writes and app restarts, so a
# tester who hits a USB bug can write again without signing in to every store
# (a copy of the staging home can be put back while the app is closed). They
# stay on this PC unencrypted: never set it outside testing.
KEEP_ENV = "MUDOS_UAT_KEEP_STAGED_SIGNINS"


def keep_staged() -> bool:
    return os.environ.get(KEEP_ENV) == "1"


def wipe_all() -> None:
    """App shutdown: no staging daemon or staged sign-in outlives the app
    (v1 review P1-18: "this PC keeps none")."""
    for staging in list(_LIVE):
        staging.wipe()
    if not keep_staged():
        shutil.rmtree(staging_home(), ignore_errors=True)


class StagingAccounts:
    """The staging home and its daemon."""

    def __init__(self) -> None:
        self.home = staging_home()
        self.client: DaemonClient | None = None
        _LIVE.add(self)

    def start(self) -> DaemonClient:
        global _home_claimed
        if self.client is not None:
            return self.client
        if not _home_claimed and not keep_staged():
            # Left by an app that crashed: never sign in on top of old tokens.
            shutil.rmtree(self.home, ignore_errors=True)
        _home_claimed = True
        self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.home, 0o700)
        _share_wine_downloads(self.home)
        h = str(self.home)
        self.client = DaemonClient(self.home / "mudosd.sock", env={
            "MUDOS_HOME": h, "HOME": h,
            "XDG_CONFIG_HOME": f"{h}/.config", "XDG_DATA_HOME": f"{h}/.local/share",
            "XDG_CACHE_HOME": f"{h}/.cache", "XDG_STATE_HOME": f"{h}/.local/state",
        }, die_with_parent=True)
        self.client.start()
        return self.client

    def stop(self) -> None:
        if self.client is not None:
            self.client.stop()
            self.client = None

    def collect(self, settings: dict[str, Any] | None, *, runtimes: bool) -> dict[str, Any]:
        """Stop the staging daemon (no refresh may race the copy) and collect its sign-ins."""
        self.stop()
        sa = _seed_accounts()
        payload = sa.collect_accounts(sa.Roots.for_home(self.home), runtimes=runtimes)
        if settings:
            payload["settings"] = settings
        return payload

    def wipe(self) -> None:
        """After the stick is written: the console holds the only copy of these sign-ins."""
        self.stop()
        if not keep_staged():
            shutil.rmtree(self.home, ignore_errors=True)


class AccountsGroup(Adw.PreferencesGroup):
    """USB creator section: which accounts the console starts signed in to, and the PIN."""

    def __init__(self, parent_win: Gtk.Window, on_toast: Callable[[str], None]) -> None:
        super().__init__(
            title="3. Accounts to Pre-Seed (Optional)",
            description="Due to provider security requirements, Mudos cannot reuse your PC's sign-ins for "
                        "your console build. This step is optional, but it will make your console's setup "
                        "process easier: sign in to your stores below and, on its first start, the console asks "
                        "only for the PIN (and Steam's two QR codes). These sign-ins are encrypted on the USB "
                        "stick and leave this PC once the stick is written.",
        )
        self.parent_win = parent_win
        self.on_toast = on_toast
        self.staging = StagingAccounts()
        self.pin = _seed_accounts().new_pin()
        self._rows: dict[str, tuple[Adw.ActionRow, Gtk.Button]] = {}
        self._providers: dict[str, dict] = {}
        self._busy: dict | None = None      # the staging daemon's launcher state (P10)
        self._social: dict[str, Any] = {}
        self.connect_left_off = ""          # why the last bundle has no Connect sign-in

        self.enable = Adw.SwitchRow(title="Pre-seed my accounts",
                                    subtitle="Sign in again below: your PC's own sign-ins can't be copied")
        self.enable.connect("notify::active", lambda *_: self._on_enabled())
        self.add(self.enable)

        self.pin_row = Adw.ActionRow(title="Console PIN", subtitle=self._pin_text())
        self.pin_row.add_css_class("property")
        new_pin = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER,
                             tooltip_text="Make a new PIN")
        new_pin.connect("clicked", lambda *_: self._new_pin())
        self.pin_row.add_suffix(new_pin)
        self.add(self.pin_row)

        self.one_time = Adw.SwitchRow(
            title="One-time stick",
            subtitle="The installer erases the accounts from the stick after it copies them",
            active=True)
        self.add(self.one_time)

        for pid, name in STORES:
            self._add_row(pid, name, lambda p=pid: self._sign_in(p))
        self._add_row("discord", "Discord", self._sign_in_discord)
        self._add_row("fluxer", "Fluxer", self._sign_in_fluxer)
        self.runtimes = Adw.SwitchRow(
            title="Also sign in to launcher runtimes",
            subtitle="Ubisoft Connect and Battle.net start signed in too. Installs each Windows client "
                     "on this PC first (about 1 GB each).")
        self.add(self.runtimes)
        for pid, name in RUNTIMES:
            self._add_row(f"{pid}-runtime", name, lambda p=pid: self._sign_in_runtime(p))
        self.runtimes.connect("notify::active", lambda *_: self._sync_sensitive())
        self._sync_sensitive()

    # ---- state ------------------------------------------------------------
    def _pin_text(self) -> str:
        return f"<b><tt>{self.pin[:3]} {self.pin[3:]}</tt></b>, type it on the console with the controller"

    def _new_pin(self) -> None:
        self.pin = _seed_accounts().new_pin()
        self.pin_row.set_subtitle(self._pin_text())

    @property
    def active(self) -> bool:
        return self.enable.get_active()

    def _add_row(self, key: str, title: str, action: Callable[[], None]) -> None:
        row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle="Not signed in")
        btn = Gtk.Button(label="Sign In", valign=Gtk.Align.CENTER)
        btn.connect("clicked", lambda *_: action())
        row.add_suffix(btn)
        self._rows[key] = (row, btn)
        self.add(row)

    def _sync_sensitive(self) -> None:
        on = self.active
        for w in (self.pin_row, self.one_time, self.runtimes):
            w.set_sensitive(on)
        for key, (row, _btn) in self._rows.items():
            row.set_sensitive(on and (not key.endswith("-runtime") or self.runtimes.get_active()))

    def _on_enabled(self) -> None:
        self._sync_sensitive()
        if not self.active:
            # Switched off: the staged sign-ins are not kept (P1-18).
            self.staging.wipe()
            return
        if self.active:
            client = self.staging.start()
            if not getattr(client, "_mudos_accounts_watched", False):
                # Once per staging daemon: toggling the switch keeps the same one.
                client._mudos_accounts_watched = True  # type: ignore[attr-defined]
                client.on_connected(lambda ok: ok and self.refresh())
                client.on_notification(self._on_notification)
                # The Battle.net app's sign-in page comes back as game.openUrl.
                watch_game_links(client, lambda: self.parent_win, self.on_toast)
            if client.connected:
                self.refresh()

    def _on_notification(self, method: str, _params) -> bool:
        if method in ("provider.changed", "library.changed", "social.changed", "signin.failed",
                      "game.authConfirmed"):
            self.refresh()
        elif method == "game.state":
            # A runtime signing in: its stage (P10); None once it has closed.
            self._busy = _params if isinstance(_params, dict) else None
            self._show_runtimes()
            if _params is None:
                self.refresh()
        return False        # called through GLib.idle_add: once

    def refresh(self) -> None:
        client = self.staging.client
        if client is None:
            return
        client.call("library.providers", {}, self._on_providers)
        client.call("social.overview", {}, self._on_social)

    def _on_providers(self, r, err) -> None:
        if err or not isinstance(r, list):
            return
        self._providers = {p.get("id"): p for p in r if isinstance(p, dict)}
        left_out = self._uncarried()
        for pid, _name in STORES:
            p = self._providers.get(pid) or {}
            row, btn = self._rows[pid]
            account = p.get("account") or {}
            if not p:
                row.set_subtitle("Not available on this PC")
                btn.set_sensitive(False)
            elif not p.get("available", True):
                row.set_subtitle(GLib.markup_escape_text(str(p.get("reason") or "Not available on this PC")))
                btn.set_sensitive(False)
            elif account:
                said = f"Signed in as {account.get('name') or 'you'} ✓"
                if pid in left_out:
                    said = f"Signed in as {account.get('name') or 'you'}. {left_out[pid]}"
                row.set_subtitle(GLib.markup_escape_text(said))
                btn.set_label("Sign Out")
                btn.set_sensitive(True)
            else:
                row.set_subtitle("Not signed in")
                btn.set_label("Sign In")
                btn.set_sensitive(True)
        self._show_runtimes()

    def _show_runtimes(self) -> None:
        for pid, _name in RUNTIMES:
            p = {"id": pid, **(self._providers.get(pid) or {})}
            row, btn = self._rows[f"{pid}-runtime"]
            st = runtime_row_state(p, self._busy)
            if st["signed_in"] and (why := self._uncarried().get(f"{pid}-runtime")):
                st = {**st, "subtitle": f"Signed in. {why}"}
            row.set_subtitle(GLib.markup_escape_text(st["subtitle"]))
            btn.set_label(st["label"])
            btn.set_sensitive(st["sensitive"])

    def _on_social(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        nets = {n.get("id"): n for n in r.get("networks") or [] if isinstance(n, dict)}
        self._social = nets
        for nid, _name in SOCIAL:
            state = social_row(nets.get(nid))
            row, btn = self._rows[nid]
            row.set_visible(state["visible"])
            if state["visible"]:
                row.set_subtitle(GLib.markup_escape_text(state["subtitle"]))
                btn.set_label(state["label"])
                btn.set_sensitive(state["sensitive"])

    # ---- sign-ins -----------------------------------------------------------
    def _sign_in(self, pid: str) -> None:
        client = self.staging.client
        if client is None:
            return
        if (self._providers.get(pid) or {}).get("account"):
            client.call("library.signOut", {"provider": pid}, lambda *_: self.refresh())
            return
        open_provider_signin_dialog(self.parent_win, client, pid, self.on_toast, self.refresh)

    def _sign_in_runtime(self, pid: str) -> None:
        client = self.staging.client
        if client is None:
            return
        self.on_toast("Opening the launcher's sign-in window on this PC… It closes by itself once you are signed in.")

        def done(_r, err) -> None:
            if err:
                self.on_toast(str(err))
            self.refresh()

        client.call("library.clientSignIn", {"provider": pid}, done)

    def _sign_in_discord(self) -> None:
        """Discord's device flow on the staging daemon, in a dialog that shows
        the code and closes once Discord is connected (social.changed)."""
        client = self.staging.client
        if client is None:
            return
        open_social_signin_dialog(self.parent_win, client, "discord", self.on_toast, self.refresh)

    def _sign_in_fluxer(self) -> None:
        """Fluxer's device handoff, on the staging daemon: a browser page
        approves the code, the staging daemon's poll saves the session, and
        the stick carries it (seed_accounts collects providers/fluxer)."""
        client = self.staging.client
        if client is None:
            return
        if (self._social.get("fluxer") or {}).get("signedIn"):
            client.call("social.signOut", {"network": "fluxer"}, lambda *_: self.refresh())
            return
        open_social_signin_dialog(self.parent_win, client, "fluxer", self.on_toast, self.refresh)

    def _uncarried(self) -> dict[str, str]:
        """B29: accounts signed in here that the stick cannot carry (Xbox
        without its full keyring set, Connect without its whole session),
        with what to do instead."""
        try:
            sa = _seed_accounts()
            out = sa.uncarried(sa.Roots.for_home(self.staging.home))
        except Exception:  # noqa: BLE001 - only a warning
            return {}
        if not (self._providers.get("xodus") or {}).get("account"):
            out.pop("xodus", None)
        return out

    # ---- writing the stick ----------------------------------------------------
    def signed_in(self) -> list[str]:
        """What the stick carries (an account it cannot is left out, and its
        row says so)."""
        left_out = self._uncarried()
        names = [name for pid, name in STORES if (self._providers.get(pid) or {}).get("account") and pid not in left_out]
        names += [name for nid, name in SOCIAL if social_row(self._social.get(nid))["signed_in"]]
        return names

    def build_bundle(self, settings: dict[str, Any] | None, *, pin: str, runtimes: bool) -> bytes | None:
        """mudos-accounts.enc for the stick (None: nothing to carry). Called off
        the main loop, with the choices read on it."""
        self.connect_left_off = ""
        payload = self.staging.collect(settings, runtimes=runtimes)
        if runtimes and "ubisoft-runtime" not in payload["accounts"]:
            # Said once the stick is written: its staging copy is gone by then.
            self.connect_left_off = self._uncarried().get("ubisoft-runtime", "")
        if not payload.get("accounts") and not payload.get("settings"):
            return None
        return _seed_accounts().encrypt_bundle(payload, pin)

    def resume(self) -> None:
        """After a flash that did not take the sign-ins (failed, cancelled, or
        no bundle): collect() stopped the staging daemon, and with the switch
        still on every Sign In button did nothing (P2-37). Start it again;
        what was signed in is still in its home."""
        if self.active and self.staging.client is None:
            self._on_enabled()

    def written(self) -> None:
        """The stick holds the sign-ins: this PC keeps none of them."""
        self.staging.wipe()
        GLib.idle_add(lambda: (self.enable.set_active(False), False)[1])
