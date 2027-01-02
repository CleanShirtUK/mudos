"""Desktop Settings view: accounts, Desktop Steam Web API, metadata keys, LSFG-VK, MangoHud, Home Saves."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from gi.repository import Adw, Gio, GLib, Gtk

from ..config import load_prefs, save_prefs
from ..daemon import DaemonClient
from ..dialogs import (
    open_homesaves_dialog,
    open_provider_signin_dialog,
    open_retroachievements_dialog,
    open_social_signin_dialog,
)
from ..feedback import Setting, press
from ..guides import KEY_GUIDES, make_link_button
from ..signin_logic import (
    DESKTOP_STORES,
    RUNTIME_STORES,
    SOCIAL_NETWORKS,
    runtime_row_state,
    social_row_state,
    store_row_state,
)
from .guide_overlay import suppress_steam_guide_hijack

PERF_NAMES = ["Off", "FPS", "Compact", "Detailed", "Full"]
MASK_SENTINEL = "••••••••••••••••"


class SettingsView(Gtk.ScrolledWindow):
    def __init__(
        self,
        parent_win: Gtk.Window,
        daemon: DaemonClient,
        on_toast: Callable[[str], None],
        on_run_onboarding: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.parent_win = parent_win
        self.daemon = daemon
        self.on_toast = on_toast
        self._on_run_onboarding = on_run_onboarding
        self._guard = False
        self._opening: set[str] = set()      # launchers being prepared
        self._ra_user = ""
        self._hs_info: dict[str, Any] = {}
        self._saved_flags = {"steam_key": False, "sgdb": False, "igdb": False}
        self._dirty_keys: set[str] = set()
        self._aurelia_signed_in = False

        self.page = Adw.PreferencesPage()
        self.set_child(self.page)

        # ---- 0. Guided Setup Wizard shortcut ------------------------------
        if self._on_run_onboarding:
            wiz_grp = Adw.PreferencesGroup(title="Guided Setup")
            wiz_row = Adw.ActionRow(
                title="Setup &amp; Keys Walkthrough",
                subtitle="Step-by-step wizard with direct links to obtain Steam, SteamGridDB, IGDB, and RetroAchievements keys.",
            )
            wiz_btn = Gtk.Button(label="Run Setup Wizard", valign=Gtk.Align.CENTER)
            wiz_btn.add_css_class("suggested-action")
            wiz_btn.connect("clicked", lambda *_: self._on_run_onboarding())
            wiz_row.add_suffix(wiz_btn)
            wiz_grp.add(wiz_row)
            self.page.add(wiz_grp)

        # ---- 1. Desktop Steam ---------------------------------------------
        steam_grp = Adw.PreferencesGroup(
            title="Desktop Steam",
            description="Installed Steam games are discovered automatically from your local Steam client. "
                        "Add a free Steam Web API key to also browse and install your uninstalled Steam backlog.",
        )
        self.steam_status_row = Adw.ActionRow(title="Steam Client", subtitle="Checking…")
        open_steam_btn = Gtk.Button(label="Open Steam Client", valign=Gtk.Align.CENTER)
        open_steam_btn.connect("clicked", lambda *_: self._open_steam_client())
        self.steam_status_row.add_suffix(open_steam_btn)
        steam_grp.add(self.steam_status_row)

        self.steam_aurelia_row = Adw.ActionRow(
            title="Steam (Aurelia QR Sign-In)",
            subtitle="Checking…",
        )
        self.steam_aurelia_btn = Gtk.Button(label="Sign In (QR)", valign=Gtk.Align.CENTER, sensitive=False)
        self.steam_aurelia_btn.connect("clicked", lambda *_: self._toggle_aurelia_signin())
        self.steam_aurelia_row.add_suffix(self.steam_aurelia_btn)
        steam_grp.add(self.steam_aurelia_row)

        steam_help = Adw.ActionRow(
            title="Get a free Steam Web API Key",
            subtitle=KEY_GUIDES["steam_apikey"].steps,
        )
        steam_links = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        steam_links.append(make_link_button("steam_apikey", self.parent_win, label="Get API Key"))
        steam_links.append(make_link_button("steam_privacy", self.parent_win, label="Privacy"))
        steam_help.add_suffix(steam_links)
        steam_grp.add(steam_help)

        self.steam_id_row = Adw.EntryRow(title="SteamID64 (auto-detected)")
        steam_grp.add(self.steam_id_row)

        self.steam_key_row = Adw.PasswordEntryRow(title="Steam Web API Key (optional)")
        self.steam_key_row.connect("changed", lambda *_: self._mark_dirty("steam_key"))
        clear_steam = Gtk.Button(icon_name="edit-clear-symbolic", valign=Gtk.Align.CENTER,
                                 tooltip_text="Clear saved Steam Web API key")
        clear_steam.connect("clicked", lambda b: self._clear_steam_key(b))
        save_steam = Gtk.Button(label="Save", valign=Gtk.Align.CENTER)
        save_steam.add_css_class("suggested-action")
        save_steam.connect("clicked", lambda b: self._save_steam(b))
        self.steam_key_row.add_suffix(clear_steam)
        self.steam_key_row.add_suffix(save_steam)
        steam_grp.add(self.steam_key_row)

        self.guide_suppress_row = Adw.SwitchRow(
            title="Suppress Steam Guide &amp; Big Picture Hijack",
            subtitle="Disable Steam's 'Guide Button Focuses Steam' so Mudos Desktop's Guide Overlay handles it instead",
        )
        self.guide_suppress_row.set_active(bool(load_prefs().get("suppress_steam_guide", True)))
        self.guide_suppress_row.connect("notify::active", self._on_toggle_steam_guide_suppress)
        steam_grp.add(self.guide_suppress_row)
        self.page.add(steam_grp)

        # ---- 2. Other Store & ROM Accounts --------------------------------
        self.accounts_grp = Adw.PreferencesGroup(
            title="Game Sources &amp; Accounts",
            description="Connect Epic Games, GOG, itch.io, Amazon Games, Xbox / Game Pass, EA, Ubisoft Connect, "
                        "Battle.net, RomM, and RetroAchievements.",
        )
        self._account_rows: dict[str, Adw.ActionRow] = {}
        self._account_btns: dict[str, Gtk.Button] = {}
        for pid, title, _desc in (*DESKTOP_STORES, ("romm", "RomM Server", "")):
            row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle="Checking…")
            if pid == "romm":
                row.add_suffix(make_link_button("romm", self.parent_win, label="Docs"))
            btn = Gtk.Button(label="Configure", valign=Gtk.Align.CENTER)
            btn.connect(
                "clicked",
                lambda *_, p=pid: open_provider_signin_dialog(
                    self.parent_win, self.daemon, p, self.on_toast, on_done=self.refresh
                ),
            )
            row.add_suffix(btn)
            self._account_rows[pid] = row
            self._account_btns[pid] = btn
            self.accounts_grp.add(row)
        # Ubisoft Connect's and Battle.net's Windows clients sign in once too
        # (Battle.net's page opens in Mudos's own window: watch_game_links).
        self._runtime_rows: dict[str, tuple[Adw.ActionRow, Gtk.Button]] = {}
        for pid, title in RUNTIME_STORES:
            row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle="Checking…")
            btn = Gtk.Button(label="Sign In", valign=Gtk.Align.CENTER, sensitive=False)
            btn.connect("clicked", lambda *_, p=pid: self._client_sign_in(p))
            row.add_suffix(btn)
            self._runtime_rows[pid] = row, btn
            self.accounts_grp.add(row)

        self.ra_row = Adw.ActionRow(title="RetroAchievements", subtitle="Checking…")
        self.ra_row.add_suffix(make_link_button("retroachievements", self.parent_win, label="Get API Key"))
        ra_btn = Gtk.Button(label="Configure", valign=Gtk.Align.CENTER)
        ra_btn.connect(
            "clicked",
            lambda *_: open_retroachievements_dialog(
                self.parent_win, self.daemon, self.on_toast, on_done=self.refresh, initial_user=self._ra_user
            ),
        )
        self.ra_row.add_suffix(ra_btn)
        self.accounts_grp.add(self.ra_row)
        self.page.add(self.accounts_grp)

        # ---- 2b. Friends & Social (Discord, Fluxer) -----------------------
        self.social_grp = Adw.PreferencesGroup(
            title="Friends &amp; Social",
            description="Connect Discord or Fluxer to see friends online and show what you are playing.",
            visible=False,
        )
        self._social: dict[str, Any] = {}
        self._social_rows: dict[str, tuple[Adw.ActionRow, Gtk.Button]] = {}
        for nid, title, desc in SOCIAL_NETWORKS:
            row = Adw.ActionRow(title=GLib.markup_escape_text(title), subtitle=GLib.markup_escape_text(desc),
                                visible=False)
            btn = Gtk.Button(label="Sign In", valign=Gtk.Align.CENTER)
            btn.connect("clicked", lambda *_, n=nid: self._connect_social(n))
            row.add_suffix(btn)
            self._social_rows[nid] = row, btn
            self.social_grp.add(row)
        self.page.add(self.social_grp)
        self.daemon.on_notification(self._on_notification)

        self.launchers_grp = Adw.PreferencesGroup(
            title="Game Launchers",
            description="Manage games in their launcher. Installed games appear in the library after it closes.",
            visible=False,
        )
        self._launcher_rows = {}
        self.page.add(self.launchers_grp)

        # ---- 2c. Android Apps (Waydroid) ----------------------------------
        android_grp = Adw.PreferencesGroup(
            title="Android Apps (Waydroid)",
            description="Run installed Android apps and games via Waydroid and sideload APK / XAPK packages.",
        )
        self.android_enabled_row = Adw.SwitchRow(
            title="Enable Android Apps",
            subtitle="Checking Waydroid…",
        )
        self._android_enabled = Setting(self.android_enabled_row, "active", self._send_android_enabled)
        android_grp.add(self.android_enabled_row)

        apk_row = Adw.ActionRow(
            title="Sideload Android Package",
            subtitle="Install an APK or XAPK file into Waydroid",
        )
        apk_btn = Gtk.Button(label="Install APK / XAPK…", valign=Gtk.Align.CENTER)
        apk_btn.connect("clicked", lambda *_: self._install_apk_dialog())
        apk_row.add_suffix(apk_btn)
        android_grp.add(apk_row)
        self.page.add(android_grp)

        # ---- 3. Post-processing (MAKO & LSFG-VK) --------------------------
        fg_grp = Adw.PreferencesGroup(
            title="Post-processing (MAKO &amp; LSFG-VK)",
            description=KEY_GUIDES["lossless_scaling"].steps,
        )
        self.fg_status = Adw.ActionRow(title="Post-processing Status", subtitle="Checking…")
        self.fg_status.add_suffix(make_link_button("lossless_scaling", self.parent_win, label="Steam Page"))
        fg_grp.add(self.fg_status)

        # No "for all games" (B34): it is turned on per game, from the game's page.
        self.fg_enabled = Adw.SwitchRow(
            title="Frame Generation",
            subtitle="Enable frame interpolation when post-processing is turned on for a game",
        )
        self._fg_enabled = Setting(self.fg_enabled, "active", self._send_fg)
        fg_grp.add(self.fg_enabled)

        self.fg_mult = Adw.ComboRow(title="Multiplier", model=Gtk.StringList.new(["2×", "3×", "4×"]))
        self._fg_mult = Setting(self.fg_mult, "selected", self._send_fg)
        fg_grp.add(self.fg_mult)

        self.fg_scaling = Adw.SwitchRow(
            title="Spatial Scaling",
            subtitle="Upscale lower-resolution games to match your display",
        )
        self._fg_scaling = Setting(self.fg_scaling, "active", self._send_fg)
        fg_grp.add(self.fg_scaling)

        self.fg_perf = Adw.SwitchRow(title="Performance mode", subtitle="Lower GPU overhead (recommended)")
        self._fg_perf = Setting(self.fg_perf, "active", self._send_fg)
        fg_grp.add(self.fg_perf)
        self.page.add(fg_grp)

        # ---- 4. Performance Overlay (MangoHud) ----------------------------
        po_grp = Adw.PreferencesGroup(
            title="Performance Overlay (MangoHud)",
            description="Default overlay detail view for launched games.",
        )
        self.po_combo = Adw.ComboRow(title="Default detail view", model=Gtk.StringList.new(PERF_NAMES))
        self._po = Setting(self.po_combo, "selected", self._send_po)
        po_grp.add(self.po_combo)
        self.page.add(po_grp)

        # ---- 5. Metadata & Artwork Keys -----------------------------------
        meta_grp = Adw.PreferencesGroup(
            title="Game Info &amp; Artwork Keys (Optional)",
            description="Games get artwork from their stores without any keys. Recommended for enhanced artwork &amp; richer descriptions, but not required — skip anytime. "
                        "Free IGDB keys add rich descriptions; SteamGridDB adds 2:3 cover and hero art. "
                        "Keys can also be exported to a Mudos OS USB stick.",
        )
        sgdb_help = Adw.ActionRow(title="SteamGridDB API Key", subtitle=KEY_GUIDES["sgdb"].steps)
        sgdb_help.add_suffix(make_link_button("sgdb", self.parent_win))
        meta_grp.add(sgdb_help)

        self.sgdb_key = Adw.PasswordEntryRow(title="SteamGridDB API Key")
        self.sgdb_key.connect("changed", lambda *_: self._mark_dirty("sgdb"))
        meta_grp.add(self.sgdb_key)

        igdb_help = Adw.ActionRow(title="IGDB Client ID &amp; Secret (via Twitch)", subtitle=KEY_GUIDES["igdb"].steps)
        igdb_help.add_suffix(make_link_button("igdb", self.parent_win))
        meta_grp.add(igdb_help)

        self.igdb_id = Adw.EntryRow(title="IGDB Client ID")
        self.igdb_id.connect("changed", lambda *_: self._mark_dirty("igdb_id"))
        self.igdb_secret = Adw.PasswordEntryRow(title="IGDB Client Secret")
        self.igdb_secret.connect("changed", lambda *_: self._mark_dirty("igdb_secret"))
        meta_grp.add(self.igdb_id)
        meta_grp.add(self.igdb_secret)

        save_meta_row = Adw.ActionRow(title="Save Metadata Keys", subtitle="Checking…")
        self.meta_status_row = save_meta_row
        save_meta_btn = Gtk.Button(label="Verify & Save Keys", valign=Gtk.Align.CENTER)
        save_meta_btn.add_css_class("suggested-action")
        save_meta_btn.connect("clicked", lambda b: self._save_metadata(b))
        save_meta_row.add_suffix(save_meta_btn)
        meta_grp.add(save_meta_row)
        self.page.add(meta_grp)

        # ---- 6. Home Save Backups (SFTP / Ludusavi) -----------------------
        hs_grp = Adw.PreferencesGroup(
            title="Home Server Save Backups",
            description="Sync PC and emulator saves to your home server over SFTP using Ludusavi.",
        )
        self.hs_status = Adw.ActionRow(title="Save Sync Status", subtitle="Checking…")
        hs_btn = Gtk.Button(label="Configure", valign=Gtk.Align.CENTER)
        hs_btn.connect(
            "clicked",
            lambda *_: open_homesaves_dialog(
                self.parent_win, self.daemon, self.on_toast, on_done=self.refresh, initial=self._hs_info
            ),
        )
        self.hs_status.add_suffix(hs_btn)
        hs_grp.add(self.hs_status)
        self.page.add(hs_grp)

        # ---- 7. Storage Locations (Multi-Drive & microSD) -----------------
        self.storage_grp = Adw.PreferencesGroup(
            title="Storage Locations",
            description="Manage game install drives, removable cards, and custom library folders.",
        )
        self.always_ask_row = Adw.SwitchRow(
            title="Ask where to install games",
            subtitle="Prompt for a target drive when more than one storage location is available",
        )
        self._always_ask = Setting(self.always_ask_row, "active", self._send_always_ask)
        self.storage_grp.add(self.always_ask_row)

        add_folder_row = Adw.ActionRow(
            title="Add Custom Library Folder",
            subtitle="Use another drive or mount point for installing games",
        )
        add_folder_btn = Gtk.Button(label="Add Folder…", valign=Gtk.Align.CENTER)
        add_folder_btn.connect("clicked", lambda *_: self._add_storage_folder())
        add_folder_row.add_suffix(add_folder_btn)
        self.storage_grp.add(add_folder_row)
        self._drive_rows: list[Gtk.Widget] = []
        self.page.add(self.storage_grp)

        # ---- 8. Proton & Runners (F4) --------------------------------------
        self.runners_grp = Adw.PreferencesGroup(
            title="Proton &amp; Compatibility Tools",
            description="Choose the default Proton version for PC games or download latest GE-Proton / Proton-CachyOS / Proton-XO builds.",
        )
        self._runner_settings_ids: list[str] = [""]
        self.default_proton_row = Adw.ComboRow(
            title="Global Default Proton",
            subtitle="Used for Epic, GOG, Xodus, and Steam games unless overridden per game",
            model=Gtk.StringList.new(["Auto"]),
        )
        self._default_proton = Setting(self.default_proton_row, "selected", self._send_default_proton)
        self.runners_grp.add(self.default_proton_row)

        dl_proton_row = Adw.ActionRow(
            title="Download Latest Proton Builds",
            subtitle="Install latest release directly into compatibilitytools.d",
        )
        dl_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for fam, lbl in (("ge-proton", "GE-Proton"), ("proton-cachyos", "CachyOS"), ("proton-xo", "Proton-XO")):
            b = Gtk.Button(label=lbl)
            b.connect("clicked", lambda btn, f=fam, n=lbl: self._install_latest_runner(btn, f, n))
            dl_box.append(b)
        dl_proton_row.add_suffix(dl_box)
        self.runners_grp.add(dl_proton_row)
        self.page.add(self.runners_grp)

    def refresh(self) -> None:
        self.daemon.call("steamDesktop.status", {}, self._on_steam_status)
        self.daemon.call("library.providers", {}, self._on_providers)
        self.daemon.call("android.status", {}, self._on_android_status)
        self.daemon.call("achievements.retroStatus", {}, self._on_ra_status)
        self.daemon.call("framegen.status", {}, self._on_fg_status)
        self.daemon.call("perfoverlay.status", {}, self._on_po_status)
        self.daemon.call("metadata.status", {}, self._on_meta_status)
        self.daemon.call("saves.homeStatus", {}, self._on_hs_status)
        self.daemon.call("storage.list", {}, self._on_storage_list)
        self.daemon.call("runners.list", {}, self._on_runners_list)
        self.daemon.call("social.overview", {}, self._on_social)

    def _on_notification(self, method: str, params) -> bool:
        if method == "social.changed":
            self._on_social(params, None)
        elif method in ("game.authConfirmed",) or (method == "game.state" and params is None):
            self.daemon.call("library.providers", {}, self._on_providers)
        return False        # called through GLib.idle_add: once

    def _on_social(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._social = r
        shown = False
        for nid, (row, btn) in self._social_rows.items():
            st = social_row_state(r, nid)
            row.set_visible(st["visible"])
            shown = shown or st["visible"]
            if st["visible"]:
                row.set_subtitle(GLib.markup_escape_text(st["subtitle"]))
                btn.set_label(st["label"])
                btn.set_sensitive(st["sensitive"])
        self.social_grp.set_visible(shown)

    def _connect_social(self, network: str) -> None:
        def refresh() -> None:
            self.daemon.call("social.overview", {}, self._on_social)

        if network == "fluxer" and social_row_state(self._social, "fluxer")["signed_in"]:
            self.daemon.call("social.signOut", {"network": "fluxer"},
                             lambda _r, err: (self.on_toast(err) if err else None, refresh()))
            return
        open_social_signin_dialog(self.parent_win, self.daemon, network, self.on_toast, on_done=refresh)

    def _client_sign_in(self, provider: str) -> None:
        _row, btn = self._runtime_rows[provider]
        back = press(btn, "Opening…")
        self.on_toast("Opening the launcher's sign-in window… It closes by itself once you are signed in.")

        def done(_r, err) -> None:
            back()
            if err:
                self.on_toast(str(err))
            self.daemon.call("library.providers", {}, self._on_providers)

        self.daemon.call("library.clientSignIn", {"provider": provider}, done)

    def _mark_dirty(self, field: str) -> None:
        if not self._guard:
            self._dirty_keys.add(field)

    def _set_masked_if_saved(self, row: Adw.EntryRow, saved: bool, field: str, base_title: str) -> None:
        self._guard = True
        row.set_title(f"{base_title} (Saved ✓)" if saved else base_title)
        if saved and field not in self._dirty_keys:
            row.set_text(MASK_SENTINEL)
        elif not saved and row.get_text() == MASK_SENTINEL:
            row.set_text("")
        self._guard = False

    def _open_steam_client(self) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri("steam://open/main", None)
        except GLib.Error as err:
            self.on_toast(f"Could not open Steam: {err}")

    def _toggle_aurelia_signin(self) -> None:
        if self._aurelia_signed_in:
            def done(_r, err) -> None:
                self.on_toast(err or "Signed out of Aurelia Steam session")
                self.daemon.call("steamDesktop.status", {}, self._on_steam_status)
            self.daemon.call("library.signOut", {"provider": "steam"}, done)
            return
        open_provider_signin_dialog(
            self.parent_win, self.daemon, "steam", self.on_toast, on_done=self.refresh
        )

    def _on_toggle_steam_guide_suppress(self, row: Adw.SwitchRow, _pspec) -> None:
        active = bool(row.get_active())
        prefs = load_prefs()
        prefs["suppress_steam_guide"] = active
        save_prefs(prefs)
        n = suppress_steam_guide_hijack(active)
        if active:
            if n > 0:
                self.on_toast(f"Disabled Steam Guide hijack in {n} Steam config file(s) — restart Steam to take effect")
            else:
                self.on_toast("Steam Guide hijack suppression enabled")
        else:
            if n > 0:
                self.on_toast(f"Re-enabled Steam Guide button in {n} Steam config file(s)")
            else:
                self.on_toast("Steam Guide hijack suppression disabled")

    def _on_steam_status(self, r, err) -> None:
        if err or not r:
            return
        libs = r.get("libraries") or []
        has_key = bool(r.get("hasApiKey"))
        self._saved_flags["steam_key"] = has_key
        if r.get("installed"):
            who = r.get("personaName") or r.get("steamId") or "Detected"
            key_str = ", Web API key saved ✓" if has_key else ", Installed games only"
            self.steam_status_row.set_subtitle(f"{who}, {len(libs)} Steam library folder(s){key_str}")
        else:
            self.steam_status_row.set_subtitle("Desktop Steam not found — install Steam to manage Steam games")
        aurelia_inst = bool(r.get("aureliaInstalled"))
        aurelia_in = bool(r.get("aureliaSignedIn"))
        self._aurelia_signed_in = aurelia_in
        if not aurelia_inst:
            self.steam_aurelia_row.set_subtitle(
                "Run desktop/install-desktop.sh (or install Aurelia in Setup) for full owned library &amp; achievements"
            )
            self.steam_aurelia_btn.set_label("Not Installed")
            self.steam_aurelia_btn.set_sensitive(False)
        elif aurelia_in:
            self.steam_aurelia_row.set_subtitle("Signed in via Aurelia ✓ (owned catalogue &amp; achievements active)")
            self.steam_aurelia_btn.set_label("Sign Out")
            self.steam_aurelia_btn.set_sensitive(True)
        else:
            self.steam_aurelia_row.set_subtitle("Aurelia detected — sign in via Steam mobile app QR code")
            self.steam_aurelia_btn.set_label("Sign In (QR)")
            self.steam_aurelia_btn.set_sensitive(True)
        if r.get("steamId") and not self.steam_id_row.get_text():
            self.steam_id_row.set_text(str(r["steamId"]))
        self._set_masked_if_saved(self.steam_key_row, has_key, "steam_key", "Steam Web API Key (optional)")

    def _clear_steam_key(self, btn: Gtk.Button) -> None:
        back = press(btn, "Clearing…")

        def done(r, err) -> None:
            back()
            self.on_toast(err or "Cleared Steam Web API key")
            if err:      # still saved
                return
            self._dirty_keys.discard("steam_key")
            self._guard = True
            self.steam_key_row.set_text("")
            self._guard = False
            self._on_steam_status(r, None)
        self.daemon.call("steamDesktop.configure", {"apiKey": "", "steamId": self.steam_id_row.get_text().strip()}, done)

    def _save_steam(self, btn: Gtk.Button) -> None:
        raw_key = self.steam_key_row.get_text().strip()
        params: dict[str, str] = {"steamId": self.steam_id_row.get_text().strip()}
        if raw_key != MASK_SENTINEL:
            params["apiKey"] = raw_key
        back = press(btn, "Saving…")

        def done(r, err) -> None:
            back()
            self.on_toast(err or "Desktop Steam settings saved — refreshing library")
            if not err:      # else what was typed stays typed
                self._dirty_keys.discard("steam_key")
                self._on_steam_status(r, None)
        self.daemon.call("steamDesktop.configure", params, done)

    def _on_providers(self, r, err) -> None:
        if err or not isinstance(r, list):
            return
        for p in r:
            pid = p.get("id")
            if isinstance(p.get("managedLauncher"), dict):
                self.set_launcher_status(p)
            if pid in self._account_rows:
                st = store_row_state(p)
                self._account_rows[pid].set_subtitle(GLib.markup_escape_text(st["subtitle"]))
                self._account_btns[pid].set_sensitive(st["sensitive"])
            if pid in self._runtime_rows:
                st = runtime_row_state(p)
                row, btn = self._runtime_rows[pid]
                row.set_subtitle(GLib.markup_escape_text(st["subtitle"]))
                btn.set_label(st["label"])
                btn.set_sensitive(st["sensitive"])

    def set_launcher_status(self, provider: dict) -> None:
        state = provider.get("managedLauncher")
        if not isinstance(state, dict):
            return
        pid = provider["id"]
        if pid not in self._launcher_rows:
            row = Adw.ActionRow(title=provider["name"])
            button = Gtk.Button(valign=Gtk.Align.CENTER)
            button.connect("clicked", lambda *_: self._open_launcher(pid))
            row.add_suffix(button)
            self._launcher_rows[pid] = row, button
            self.launchers_grp.add(row)
            self.launchers_grp.set_visible(True)
        row, button = self._launcher_rows[pid]
        installed = state.get("installed")
        available = provider.get("available")
        count = int(provider.get("games") or 0)
        subtitle = f"{count} installed {'game' if count == 1 else 'games'}" if installed else "Setup required"
        row.set_subtitle(subtitle if available else str(provider.get("reason") or "Unavailable"))
        if pid in self._opening:        # its own button says so until it is done
            return
        button.set_label("Open" if installed else "Install")
        button.set_sensitive(bool(available))

    def _open_launcher(self, provider: str) -> None:
        _row, button = self._launcher_rows[provider]
        back = press(button, "Preparing…")
        self._opening.add(provider)

        def finished(_result, error) -> None:
            self._opening.discard(provider)
            back()
            if error:
                self.on_toast(error)
            self.daemon.call("library.providers", {}, self._on_providers)

        self.daemon.call("library.openLauncher", {"provider": provider}, finished)

    def _on_ra_status(self, r, err) -> None:
        if err or not r:
            return
        user = str(r.get("username") or "")
        self._ra_user = user
        self.ra_row.set_subtitle(f"Signed in as {user}" if user else "Not configured")

    def _on_android_status(self, r, err) -> None:
        if err or not isinstance(r, dict):
            return
        self._android_enabled.show(bool(r.get("enabled")))
        sub = str(r.get("reason") or r.get("setupHint") or ("Waydroid ready" if r.get("ready") else "Unavailable"))
        self.android_enabled_row.set_subtitle(GLib.markup_escape_text(sub))

    def _send_android_enabled(self, on: bool, answered) -> None:
        self.daemon.call(
            "android.setEnabled",
            {"enabled": bool(on)},
            lambda r, err: (
                answered(err),
                self.on_toast(err or ("Android apps enabled" if on else "Android apps disabled")),
                None if err else self._on_android_status(r, None),
            ),
        )

    def _install_apk_dialog(self) -> None:
        dlg = Gtk.FileDialog(title="Select Android Package (APK / XAPK)")
        filt = Gtk.FileFilter()
        filt.set_name("Android packages (*.apk, *.xapk)")
        filt.add_pattern("*.apk")
        filt.add_pattern("*.xapk")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(filt)
        dlg.set_filters(filters)

        def _done(d, res) -> None:
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            path = f.get_path() if f else ""
            if not path:
                return
            self.on_toast("Installing Android package…")
            self.daemon.call(
                "android.installApk",
                {"path": path},
                lambda _r, err: self.on_toast(err or "Android package installed"),
            )

        dlg.open(self.parent_win, None, _done)

    def _on_fg_status(self, r, err) -> None:
        if err or not r:
            return
        s = r.get("settings") or {}
        parts = []
        parts.append("MAKO ready" if r.get("makoInstalled") else "MAKO not installed")
        parts.append("LSFG-VK ready" if r.get("lsfgInstalled") else "LSFG-VK not installed")
        reason = str(r.get("reason") or "").strip()
        sub = f"{', '.join(parts)}" + (f" — {reason}" if reason else "")
        self.fg_status.set_subtitle(GLib.markup_escape_text(sub))
        self._fg_enabled.show(bool(s.get("frameGenEnabled", True)))
        mult = int(s.get("multiplier") or 2)
        self._fg_mult.show({2: 0, 3: 1, 4: 2}.get(mult, 0))
        self._fg_scaling.show(bool(s.get("scaling", False)))
        self._fg_perf.show(bool(s.get("performance", True)))

    def _send_fg(self, _value, answered) -> None:
        mult = (2, 3, 4)[self.fg_mult.get_selected()]
        self.daemon.call(
            "framegen.set",
            {
                "frameGenEnabled": self.fg_enabled.get_active(),
                "multiplier": mult,
                "scaling": self.fg_scaling.get_active(),
                "performance": self.fg_perf.get_active(),
            },
            lambda r, err: (answered(err), self.on_toast(err or f"Post-processing updated ({mult}×)")),
        )

    def _on_po_status(self, r, err) -> None:
        if err or not r:
            return
        self._po.show(max(0, min(4, int(r.get("level") or 0))))

    def _send_po(self, lvl: int, answered) -> None:
        self.daemon.call(
            "perfoverlay.set",
            {"level": lvl, "liveOnly": False},
            lambda r, err: (answered(err), self.on_toast(err or f"Performance overlay default: {PERF_NAMES[lvl]}")),
        )

    def _on_meta_status(self, r, err) -> None:
        if err or not r:
            return
        has_igdb = bool(r.get("igdb"))
        has_sgdb = bool(r.get("sgdb"))
        self._saved_flags["igdb"] = has_igdb
        self._saved_flags["sgdb"] = has_sgdb
        igdb = "IGDB saved ✓" if has_igdb else "IGDB not set"
        sgdb = "SteamGridDB saved ✓" if has_sgdb else "SteamGridDB not set"
        self.meta_status_row.set_subtitle(f"{sgdb}, {igdb}")
        self._set_masked_if_saved(self.sgdb_key, has_sgdb, "sgdb", "SteamGridDB API Key")
        self._set_masked_if_saved(self.igdb_id, has_igdb, "igdb_id", "IGDB Client ID")
        self._set_masked_if_saved(self.igdb_secret, has_igdb, "igdb_secret", "IGDB Client Secret")

    def _save_metadata(self, btn: Gtk.Button) -> None:
        params = {}
        v_id = self.igdb_id.get_text().strip()
        v_sec = self.igdb_secret.get_text().strip()
        v_sgdb = self.sgdb_key.get_text().strip()
        if v_id and v_id != MASK_SENTINEL:
            params["igdbClientId"] = v_id
        if v_sec and v_sec != MASK_SENTINEL:
            params["igdbClientSecret"] = v_sec
        if v_sgdb and v_sgdb != MASK_SENTINEL:
            params["sgdbKey"] = v_sgdb
        if not params:
            self.on_toast("Saved keys are already up to date (edit a field to replace it)")
            return
        back = press(btn, "Verifying…")

        def done(r, err) -> None:
            back()
            self.on_toast(err or "Metadata keys verified and saved")
            if not err:      # else what was typed stays typed
                self._dirty_keys.difference_update({"sgdb", "igdb_id", "igdb_secret"})
                self._on_meta_status(r, None)
        self.daemon.call("metadata.setKeys", params, done)

    def _on_hs_status(self, r, err) -> None:
        if err or not r:
            return
        self._hs_info = r
        if r.get("on"):
            self.hs_status.set_subtitle(f"Connected to {r.get('host', '')} ({r.get('folder', '')})")
        else:
            self.hs_status.set_subtitle("Not configured")

    def _send_always_ask(self, on: bool, answered) -> None:
        self.daemon.call("storage.setAlwaysAsk", {"alwaysAsk": on},
                         lambda _r, err: (answered(err), self.on_toast(err) if err else None))

    def _drive_call(self, btn: Gtk.Button, words: str, method: str, sid: str, said: str) -> None:
        back = press(btn, words)

        def done(r, err) -> None:
            back()
            self.on_toast(err or said)
            self._on_storage_list(r, err)
        self.daemon.call(method, {"storageId": sid}, done)

    def _on_storage_list(self, r, err) -> None:
        if err or not r:
            return
        self._always_ask.show(bool(r.get("alwaysAsk", True)))
        for row in self._drive_rows:
            self.storage_grp.remove(row)
        self._drive_rows.clear()

        def _fmt_gb(n: int) -> str:
            if not n:
                return "0 B"
            for unit in ("B", "KB", "MB", "GB", "TB"):
                if n < 1024 or unit == "TB":
                    return f"{n:.1f} {unit}" if unit in ("GB", "TB") else f"{int(n)} {unit}"
                n /= 1024
            return ""

        for d in r.get("drives") or []:
            title = str(d.get("name") or d.get("id"))
            if d.get("default"):
                title += " ★ Default"
            if d.get("needsFormat"):
                sub = f"{d.get('device', '')}, {_fmt_gb(d.get('total') or 0)}, Needs Linux formatting ({d.get('fstype', '')})"
            elif d.get("ready"):
                sub = f"{_fmt_gb(d.get('free') or 0)} free of {_fmt_gb(d.get('total') or 0)}, {d.get('gameCount', 0)} game(s), {d.get('gamesRoot', '')}"
            else:
                sub = f"Not mounted ({d.get('device', '')})"
            row = Adw.ActionRow(title=title, subtitle=sub)
            sid = d["id"]
            if d.get("ready") and not d.get("default"):
                def_btn = Gtk.Button(label="Set Default", valign=Gtk.Align.CENTER)
                def_btn.connect("clicked", lambda b, s=sid: self._drive_call(
                    b, "Changing…", "storage.setDefault", s, "Default install drive updated"))
                row.add_suffix(def_btn)
            if d.get("custom"):
                rm_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Remove folder")
                rm_btn.connect("clicked", lambda b, s=sid: self._drive_call(
                    b, "", "storage.removeFolder", s, "Removed storage folder"))
                row.add_suffix(rm_btn)
            elif d.get("removable") and d.get("mounted"):
                ej_btn = Gtk.Button(label="Eject", valign=Gtk.Align.CENTER)
                ej_btn.connect("clicked", lambda b, s=sid: self._drive_call(
                    b, "Ejecting…", "storage.eject", s, "Drive safely ejected"))
                row.add_suffix(ej_btn)
            self.storage_grp.add(row)
            self._drive_rows.append(row)

    def _add_storage_folder(self) -> None:
        dlg = Gtk.FileDialog(title="Choose Game Library Folder")

        def _done(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:      # dismissed
                return
            if not folder:
                return
            path = folder.get_path()
            if path:
                self.daemon.call("storage.addFolder", {"path": path},
                                 lambda r, err: (self.on_toast(err or f"Added {path}"), self._on_storage_list(r, err)))

        dlg.select_folder(self.parent_win, None, _done)

    def _on_runners_list(self, r, err) -> None:
        if err or not r:
            return
        installed = r.get("installed") or []
        labels = [x["name"] for x in installed] or ["No Proton builds detected"]
        self._runner_settings_ids = [x["id"] for x in installed]
        cur = r.get("defaultProton") or ""
        idx = self._runner_settings_ids.index(cur) if cur in self._runner_settings_ids else 0
        self._default_proton.show(idx, model=Gtk.StringList.new(labels))

    def _send_default_proton(self, idx: int, answered) -> None:
        if idx < len(self._runner_settings_ids):
            rid = self._runner_settings_ids[idx]
            self.daemon.call("runners.setDefault", {"runnerId": rid},
                             lambda _r, err: (answered(err), self.on_toast(err or f"Default Proton set to {rid}")))

    def _install_latest_runner(self, btn: Gtk.Button, family: str, name: str) -> None:
        back = press(btn, "Fetching…")
        self.daemon.call("runners.install", {"tag": "", "family": family},
                         lambda _r, err: (back(), self.on_toast(err or f"Downloading latest {name} (see Downloads)…")))
