"""Desktop Settings view: accounts, Desktop Steam Web API, metadata keys, LSFG-VK, MangoHud, Home Saves."""

from __future__ import annotations

from typing import Any, Callable

from gi.repository import Adw, Gtk

from ..daemon import DaemonClient
from ..dialogs import (
    open_homesaves_dialog,
    open_provider_signin_dialog,
    open_retroachievements_dialog,
)
from ..guides import KEY_GUIDES, make_link_button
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
        self._ra_user = ""
        self._hs_info: dict[str, Any] = {}
        self._saved_flags = {"steam_key": False, "sgdb": False, "igdb": False}
        self._dirty_keys: set[str] = set()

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
        steam_grp.add(self.steam_status_row)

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
        clear_steam.connect("clicked", lambda *_: self._clear_steam_key())
        save_steam = Gtk.Button(label="Save", valign=Gtk.Align.CENTER)
        save_steam.add_css_class("suggested-action")
        save_steam.connect("clicked", lambda *_: self._save_steam())
        self.steam_key_row.add_suffix(clear_steam)
        self.steam_key_row.add_suffix(save_steam)
        steam_grp.add(self.steam_key_row)

        guide_row = Adw.ActionRow(
            title="Prevent Steam Big Picture Guide Hijack",
            subtitle="Disable Steam's 'Guide Button Focuses Steam' so Mudos Desktop's Guide Overlay handles it instead",
        )
        guide_btn = Gtk.Button(label="Apply to Steam", valign=Gtk.Align.CENTER)
        guide_btn.connect("clicked", lambda *_: self._apply_steam_guide_block())
        guide_row.add_suffix(guide_btn)
        steam_grp.add(guide_row)
        self.page.add(steam_grp)

        # ---- 2. Other Store & ROM Accounts --------------------------------
        self.accounts_grp = Adw.PreferencesGroup(
            title="Game Sources &amp; Accounts",
            description="Connect Epic Games, GOG, Xbox / Game Pass, RomM, and RetroAchievements.",
        )
        self._account_rows: dict[str, Adw.ActionRow] = {}
        for pid, title in (("epic", "Epic Games"), ("gog", "GOG"), ("xodus", "Xbox / Game Pass (Xodus)"), ("romm", "RomM Server")):
            row = Adw.ActionRow(title=title, subtitle="Checking…")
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

        self.launchers_grp = Adw.PreferencesGroup(
            title="Game Launchers",
            description="Manage games in their launcher. Installed games appear in the library after it closes.",
            visible=False,
        )
        self._launcher_rows = {}
        self.page.add(self.launchers_grp)

        # ---- 3. Frame Generation (LSFG-VK) --------------------------------
        fg_grp = Adw.PreferencesGroup(
            title="Frame Generation (LSFG-VK)",
            description=KEY_GUIDES["lossless_scaling"].steps,
        )
        self.fg_status = Adw.ActionRow(title="LSFG-VK Status", subtitle="Checking…")
        self.fg_status.add_suffix(make_link_button("lossless_scaling", self.parent_win, label="Steam Page"))
        fg_grp.add(self.fg_status)

        self.fg_switch = Adw.SwitchRow(title="Enable by default for all games")
        self.fg_switch.connect("notify::active", self._on_fg_change)
        fg_grp.add(self.fg_switch)

        self.fg_mult = Adw.ComboRow(title="Multiplier", model=Gtk.StringList.new(["2×", "3×", "4×"]))
        self.fg_mult.connect("notify::selected", self._on_fg_change)
        fg_grp.add(self.fg_mult)

        self.fg_perf = Adw.SwitchRow(title="Performance mode", subtitle="Lower GPU overhead (recommended)")
        self.fg_perf.connect("notify::active", self._on_fg_change)
        fg_grp.add(self.fg_perf)
        self.page.add(fg_grp)

        # ---- 4. Performance Overlay (MangoHud) ----------------------------
        po_grp = Adw.PreferencesGroup(
            title="Performance Overlay (MangoHud)",
            description="Default overlay detail view for launched games.",
        )
        self.po_combo = Adw.ComboRow(title="Default detail view", model=Gtk.StringList.new(PERF_NAMES))
        self.po_combo.connect("notify::selected", self._on_po_change)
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
        save_meta_btn.connect("clicked", lambda *_: self._save_metadata())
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
        self._storage_guard = False
        self.always_ask_row.connect("notify::active", self._on_always_ask_toggled)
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
        self._runner_settings_guard = True
        self._runner_settings_ids: list[str] = [""]
        self.default_proton_row = Adw.ComboRow(
            title="Global Default Proton",
            subtitle="Used for Epic, GOG, Xodus, and Steam games unless overridden per game",
            model=Gtk.StringList.new(["Auto"]),
        )
        self.default_proton_row.connect("notify::selected", self._on_default_proton_changed)
        self.runners_grp.add(self.default_proton_row)

        dl_proton_row = Adw.ActionRow(
            title="Download Latest Proton Builds",
            subtitle="Install latest release directly into compatibilitytools.d",
        )
        dl_box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for fam, lbl in (("ge-proton", "GE-Proton"), ("proton-cachyos", "CachyOS"), ("proton-xo", "Proton-XO")):
            b = Gtk.Button(label=lbl)
            b.connect("clicked", lambda *_, f=fam, n=lbl: self._install_latest_runner(f, n))
            dl_box.append(b)
        dl_proton_row.add_suffix(dl_box)
        self.runners_grp.add(dl_proton_row)
        self.page.add(self.runners_grp)

    def refresh(self) -> None:
        self.daemon.call("steamDesktop.status", {}, self._on_steam_status)
        self.daemon.call("library.providers", {}, self._on_providers)
        self.daemon.call("achievements.retroStatus", {}, self._on_ra_status)
        self.daemon.call("framegen.status", {}, self._on_fg_status)
        self.daemon.call("perfoverlay.status", {}, self._on_po_status)
        self.daemon.call("metadata.status", {}, self._on_meta_status)
        self.daemon.call("saves.homeStatus", {}, self._on_hs_status)
        self.daemon.call("storage.list", {}, self._on_storage_list)
        self.daemon.call("runners.list", {}, self._on_runners_list)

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

    def _apply_steam_guide_block(self) -> None:
        n = suppress_steam_guide_hijack(True)
        if n > 0:
            self.on_toast(f"Disabled Steam Guide hijack in {n} Steam config file(s) — restart Steam to take effect")
        else:
            self.on_toast("Steam Guide hijack is already disabled (or Steam config not found)")

    def _on_steam_status(self, r, err) -> None:
        if err or not r:
            return
        libs = r.get("libraries") or []
        has_key = bool(r.get("hasApiKey"))
        self._saved_flags["steam_key"] = has_key
        if r.get("installed"):
            who = r.get("personaName") or r.get("steamId") or "Detected"
            key_str = " · Web API key saved ✓" if has_key else " · Installed games only"
            self.steam_status_row.set_subtitle(f"{who} · {len(libs)} Steam library folder(s){key_str}")
        else:
            self.steam_status_row.set_subtitle("Desktop Steam not found — install Steam to manage Steam games")
        if r.get("steamId") and not self.steam_id_row.get_text():
            self.steam_id_row.set_text(str(r["steamId"]))
        self._set_masked_if_saved(self.steam_key_row, has_key, "steam_key", "Steam Web API Key (optional)")

    def _clear_steam_key(self) -> None:
        self._dirty_keys.discard("steam_key")
        self._guard = True
        self.steam_key_row.set_text("")
        self._guard = False
        self.daemon.call(
            "steamDesktop.configure",
            {"apiKey": "", "steamId": self.steam_id_row.get_text().strip()},
            lambda r, err: (self.on_toast(err or "Cleared Steam Web API key"), self._on_steam_status(r, err)),
        )

    def _save_steam(self) -> None:
        raw_key = self.steam_key_row.get_text().strip()
        params: dict[str, str] = {"steamId": self.steam_id_row.get_text().strip()}
        if raw_key != MASK_SENTINEL:
            params["apiKey"] = raw_key
        self._dirty_keys.discard("steam_key")
        self.daemon.call(
            "steamDesktop.configure",
            params,
            lambda r, err: (
                self.on_toast(err or "Desktop Steam settings saved — refreshing library"),
                self._on_steam_status(r, err),
            ),
        )

    def _on_providers(self, r, err) -> None:
        if err or not isinstance(r, list):
            return
        for p in r:
            pid = p.get("id")
            if isinstance(p.get("managedLauncher"), dict):
                self.set_launcher_status(p)
            if pid in self._account_rows:
                acc = p.get("account")
                if not p.get("available"):
                    self._account_rows[pid].set_subtitle(str(p.get("reason") or "Unavailable"))
                elif acc:
                    self._account_rows[pid].set_subtitle(f"Signed in as {acc.get('name', 'Connected')}")
                else:
                    self._account_rows[pid].set_subtitle("Not signed in")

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
        button.set_label("Open" if installed else "Install")
        button.set_sensitive(bool(available))

    def _open_launcher(self, provider: str) -> None:
        row, button = self._launcher_rows[provider]
        button.set_sensitive(False)

        def finished(_result, error) -> None:
            if error:
                self.on_toast(error)
            self.daemon.call("library.providers", {}, self._on_providers)

        self.on_toast(f"Preparing {row.get_title()}…")
        self.daemon.call("library.openLauncher", {"provider": provider}, finished)

    def _on_ra_status(self, r, err) -> None:
        if err or not r:
            return
        user = str(r.get("username") or "")
        self._ra_user = user
        self.ra_row.set_subtitle(f"Signed in as {user}" if user else "Not configured")

    def _on_fg_status(self, r, err) -> None:
        if err or not r:
            return
        self._guard = True
        s = r.get("settings") or {}
        self.fg_status.set_subtitle(r.get("reason") or "Ready (lsfg-vk layer + lsfg-vk.dll detected)")
        self.fg_switch.set_active(bool(s.get("enabled")))
        mult = int(s.get("multiplier") or 2)
        self.fg_mult.set_selected({2: 0, 3: 1, 4: 2}.get(mult, 0))
        self.fg_perf.set_active(bool(s.get("performance", True)))
        self._guard = False

    def _on_fg_change(self, *_args) -> None:
        if self._guard:
            return
        mult = (2, 3, 4)[self.fg_mult.get_selected()]
        self.daemon.call(
            "framegen.set",
            {"enabled": self.fg_switch.get_active(), "multiplier": mult, "performance": self.fg_perf.get_active()},
            lambda r, err: self.on_toast(err or f"Frame generation updated ({mult}×)"),
        )

    def _on_po_status(self, r, err) -> None:
        if err or not r:
            return
        self._guard = True
        lvl = max(0, min(4, int(r.get("level") or 0)))
        self.po_combo.set_selected(lvl)
        self._guard = False

    def _on_po_change(self, row, _pspec) -> None:
        if self._guard:
            return
        lvl = row.get_selected()
        self.daemon.call(
            "perfoverlay.set",
            {"level": lvl, "liveOnly": False},
            lambda r, err: self.on_toast(err or f"Performance overlay default: {PERF_NAMES[lvl]}"),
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
        self.meta_status_row.set_subtitle(f"{sgdb} · {igdb}")
        self._set_masked_if_saved(self.sgdb_key, has_sgdb, "sgdb", "SteamGridDB API Key")
        self._set_masked_if_saved(self.igdb_id, has_igdb, "igdb_id", "IGDB Client ID")
        self._set_masked_if_saved(self.igdb_secret, has_igdb, "igdb_secret", "IGDB Client Secret")

    def _save_metadata(self) -> None:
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
        self._dirty_keys.difference_update({"sgdb", "igdb_id", "igdb_secret"})
        self.daemon.call(
            "metadata.setKeys",
            params,
            lambda r, err: (
                self.on_toast(err or "Metadata keys verified and saved"),
                self._on_meta_status(r, err),
            ),
        )

    def _on_hs_status(self, r, err) -> None:
        if err or not r:
            return
        self._hs_info = r
        if r.get("on"):
            self.hs_status.set_subtitle(f"Connected to {r.get('host', '')} ({r.get('folder', '')})")
        else:
            self.hs_status.set_subtitle("Not configured")

    def _on_always_ask_toggled(self, row: Adw.SwitchRow, _pspec) -> None:
        if self._storage_guard:
            return
        self.daemon.call("storage.setAlwaysAsk", {"alwaysAsk": row.get_active()},
                         lambda _r, err: self.on_toast(err) if err else None)

    def _on_storage_list(self, r, err) -> None:
        if err or not r:
            return
        self._storage_guard = True
        self.always_ask_row.set_active(bool(r.get("alwaysAsk", True)))
        self._storage_guard = False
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
                sub = f"{d.get('device', '')} · {_fmt_gb(d.get('total') or 0)} · Needs Linux formatting ({d.get('fstype', '')})"
            elif d.get("ready"):
                sub = f"{_fmt_gb(d.get('free') or 0)} free of {_fmt_gb(d.get('total') or 0)} · {d.get('gameCount', 0)} game(s) · {d.get('gamesRoot', '')}"
            else:
                sub = f"Not mounted ({d.get('device', '')})"
            row = Adw.ActionRow(title=title, subtitle=sub)
            sid = d["id"]
            if d.get("ready") and not d.get("default"):
                def_btn = Gtk.Button(label="Set Default", valign=Gtk.Align.CENTER)
                def_btn.connect("clicked", lambda *_, s=sid: self.daemon.call(
                    "storage.setDefault", {"storageId": s},
                    lambda res, e: (self.on_toast(e or "Default install drive updated"), self._on_storage_list(res, e))))
                row.add_suffix(def_btn)
            if d.get("custom"):
                rm_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Remove folder")
                rm_btn.connect("clicked", lambda *_, s=sid: self.daemon.call(
                    "storage.removeFolder", {"storageId": s},
                    lambda res, e: (self.on_toast(e or "Removed storage folder"), self._on_storage_list(res, e))))
                row.add_suffix(rm_btn)
            elif d.get("removable") and d.get("mounted"):
                ej_btn = Gtk.Button(label="Eject", valign=Gtk.Align.CENTER)
                ej_btn.connect("clicked", lambda *_, s=sid: self.daemon.call(
                    "storage.eject", {"storageId": s},
                    lambda res, e: (self.on_toast(e or "Drive safely ejected"), self._on_storage_list(res, e))))
                row.add_suffix(ej_btn)
            self.storage_grp.add(row)
            self._drive_rows.append(row)

    def _add_storage_folder(self) -> None:
        dlg = Gtk.FileDialog(title="Choose Game Library Folder")

        def _done(d, res):
            try:
                folder = d.select_folder_finish(res)
            except Exception:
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
        self._runner_settings_guard = True
        installed = r.get("installed") or []
        labels = [x["name"] for x in installed] or ["No Proton builds detected"]
        self._runner_settings_ids = [x["id"] for x in installed]
        self.default_proton_row.set_model(Gtk.StringList.new(labels))
        cur = r.get("defaultProton") or ""
        idx = self._runner_settings_ids.index(cur) if cur in self._runner_settings_ids else 0
        self.default_proton_row.set_selected(idx)
        self._runner_settings_guard = False

    def _on_default_proton_changed(self, row, _pspec) -> None:
        if self._runner_settings_guard or not self._runner_settings_ids:
            return
        idx = row.get_selected()
        if idx < len(self._runner_settings_ids):
            rid = self._runner_settings_ids[idx]
            self.daemon.call("runners.setDefault", {"runnerId": rid},
                             lambda _r, err: self.on_toast(err or f"Default Proton set to {rid}"))

    def _install_latest_runner(self, family: str, name: str) -> None:
        self.on_toast(f"Fetching latest {name} release…")
        self.daemon.call("runners.install", {"tag": "", "family": family},
                         lambda _r, err: self.on_toast(err or f"Downloading latest {name} (see Downloads)…"))
