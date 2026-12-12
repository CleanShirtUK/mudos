"""Desktop Settings view: accounts, Desktop Steam Web API, metadata keys, LSFG-VK, MangoHud, Home Saves."""

from __future__ import annotations

import json
import webbrowser
from typing import Any, Callable

from gi.repository import Adw, Gtk

from ..daemon import DaemonClient

PERF_NAMES = ["Off", "FPS", "Compact", "Detailed", "Full"]


class SettingsView(Gtk.ScrolledWindow):
    def __init__(
        self,
        parent_win: Gtk.Window,
        daemon: DaemonClient,
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.parent_win = parent_win
        self.daemon = daemon
        self.on_toast = on_toast
        self._guard = False

        self.page = Adw.PreferencesPage()
        self.set_child(self.page)

        # ---- 1. Desktop Steam ---------------------------------------------
        steam_grp = Adw.PreferencesGroup(
            title="Desktop Steam",
            description="Installed Steam games are discovered automatically from your local Steam client. "
                        "Add a free Steam Web API key to also browse and install your uninstalled Steam backlog.",
        )
        self.steam_status_row = Adw.ActionRow(title="Steam Client", subtitle="Checking…")
        steam_grp.add(self.steam_status_row)

        self.steam_id_row = Adw.EntryRow(title="SteamID64 (auto-detected)")
        steam_grp.add(self.steam_id_row)

        self.steam_key_row = Adw.PasswordEntryRow(title="Steam Web API Key (optional)")
        save_steam = Gtk.Button(label="Save", valign=Gtk.Align.CENTER)
        save_steam.add_css_class("suggested-action")
        save_steam.connect("clicked", lambda *_: self._save_steam())
        self.steam_key_row.add_suffix(save_steam)
        steam_grp.add(self.steam_key_row)
        self.page.add(steam_grp)

        # ---- 2. Other Store & ROM Accounts --------------------------------
        self.accounts_grp = Adw.PreferencesGroup(
            title="Game Sources & Accounts",
            description="Connect Epic Games, GOG, RomM, and RetroAchievements.",
        )
        self._account_rows: dict[str, Adw.ActionRow] = {}
        for pid, title in (("epic", "Epic Games"), ("gog", "GOG"), ("romm", "RomM Server")):
            row = Adw.ActionRow(title=title, subtitle="Checking…")
            btn = Gtk.Button(label="Configure", valign=Gtk.Align.CENTER)
            btn.connect("clicked", lambda *_, p=pid: self._configure_provider(p))
            row.add_suffix(btn)
            self._account_rows[pid] = row
            self.accounts_grp.add(row)

        self.ra_row = Adw.ActionRow(title="RetroAchievements", subtitle="Checking…")
        ra_btn = Gtk.Button(label="Configure", valign=Gtk.Align.CENTER)
        ra_btn.connect("clicked", lambda *_: self._configure_ra())
        self.ra_row.add_suffix(ra_btn)
        self.accounts_grp.add(self.ra_row)
        self.page.add(self.accounts_grp)

        # ---- 3. Frame Generation (LSFG-VK) --------------------------------
        fg_grp = Adw.PreferencesGroup(
            title="Frame Generation (LSFG-VK)",
            description="Lossless Scaling Vulkan frame generation applied globally or per game.",
        )
        self.fg_status = Adw.ActionRow(title="LSFG-VK Status", subtitle="Checking…")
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
            title="Game Info & Artwork Keys",
            description="Free keys for rich metadata (IGDB) and 2:3 cover/hero artwork (SteamGridDB). "
                        "These can also be exported to a Mudos OS USB stick.",
        )
        self.igdb_id = Adw.EntryRow(title="IGDB Client ID")
        self.igdb_secret = Adw.PasswordEntryRow(title="IGDB Client Secret")
        self.sgdb_key = Adw.PasswordEntryRow(title="SteamGridDB API Key")
        save_meta_row = Adw.ActionRow(title="Save Metadata Keys", subtitle="Checking…")
        self.meta_status_row = save_meta_row
        save_meta_btn = Gtk.Button(label="Save Keys", valign=Gtk.Align.CENTER)
        save_meta_btn.add_css_class("suggested-action")
        save_meta_btn.connect("clicked", lambda *_: self._save_metadata())
        save_meta_row.add_suffix(save_meta_btn)
        meta_grp.add(self.igdb_id)
        meta_grp.add(self.igdb_secret)
        meta_grp.add(self.sgdb_key)
        meta_grp.add(save_meta_row)
        self.page.add(meta_grp)

        # ---- 6. Home Save Backups (SFTP / Ludusavi) -----------------------
        hs_grp = Adw.PreferencesGroup(
            title="Home Server Save Backups",
            description="Sync PC and emulator saves to your home server over SFTP using Ludusavi.",
        )
        self.hs_status = Adw.ActionRow(title="Save Sync Status", subtitle="Checking…")
        hs_btn = Gtk.Button(label="Configure", valign=Gtk.Align.CENTER)
        hs_btn.connect("clicked", lambda *_: self._configure_homesaves())
        self.hs_status.add_suffix(hs_btn)
        hs_grp.add(self.hs_status)
        self.page.add(hs_grp)

    def refresh(self) -> None:
        self.daemon.call("steamDesktop.status", {}, self._on_steam_status)
        self.daemon.call("library.providers", {}, self._on_providers)
        self.daemon.call("achievements.retroStatus", {}, self._on_ra_status)
        self.daemon.call("framegen.status", {}, self._on_fg_status)
        self.daemon.call("perfoverlay.status", {}, self._on_po_status)
        self.daemon.call("metadata.status", {}, self._on_meta_status)
        self.daemon.call("saves.homeStatus", {}, self._on_hs_status)

    def _on_steam_status(self, r, err) -> None:
        if err or not r:
            return
        libs = r.get("libraries") or []
        if r.get("installed"):
            who = r.get("personaName") or r.get("steamId") or "Detected"
            key_str = " · Web API key saved" if r.get("hasApiKey") else " · Installed games only"
            self.steam_status_row.set_subtitle(f"{who} · {len(libs)} Steam library folder(s){key_str}")
        else:
            self.steam_status_row.set_subtitle("Desktop Steam not found — install Steam to manage Steam games")
        if r.get("steamId") and not self.steam_id_row.get_text():
            self.steam_id_row.set_text(str(r["steamId"]))

    def _save_steam(self) -> None:
        self.daemon.call(
            "steamDesktop.configure",
            {"apiKey": self.steam_key_row.get_text().strip(), "steamId": self.steam_id_row.get_text().strip()},
            lambda r, err: (self.on_toast(err or "Desktop Steam settings saved — refreshing library"), self._on_steam_status(r, err)),
        )

    def _on_providers(self, r, err) -> None:
        if err or not isinstance(r, list):
            return
        for p in r:
            pid = p.get("id")
            if pid in self._account_rows:
                acc = p.get("account")
                if not p.get("available"):
                    self._account_rows[pid].set_subtitle(str(p.get("reason") or "Unavailable"))
                elif acc:
                    self._account_rows[pid].set_subtitle(f"Signed in as {acc.get('name', 'Connected')}")
                else:
                    self._account_rows[pid].set_subtitle("Not signed in")

    def _on_ra_status(self, r, err) -> None:
        if err or not r:
            return
        user = r.get("username") or ""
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
        self.daemon.call("perfoverlay.set", {"level": lvl, "liveOnly": False},
                         lambda r, err: self.on_toast(err or f"Performance overlay default: {PERF_NAMES[lvl]}"))

    def _on_meta_status(self, r, err) -> None:
        if err or not r:
            return
        igdb = "IGDB saved" if r.get("igdb") else "IGDB not set"
        sgdb = "SteamGridDB saved" if r.get("sgdb") else "SteamGridDB not set"
        self.meta_status_row.set_subtitle(f"{igdb} · {sgdb}")

    def _save_metadata(self) -> None:
        params = {}
        if v := self.igdb_id.get_text().strip():
            params["igdbClientId"] = v
        if v := self.igdb_secret.get_text().strip():
            params["igdbClientSecret"] = v
        if v := self.sgdb_key.get_text().strip():
            params["sgdbKey"] = v
        if not params:
            self.on_toast("Enter at least one key first")
            return
        self.daemon.call("metadata.setKeys", params, lambda r, err: (
            self.on_toast(err or "Metadata keys saved"),
            self._on_meta_status(r, err),
        ))

    def _on_hs_status(self, r, err) -> None:
        if err or not r:
            return
        if r.get("on"):
            self.hs_status.set_subtitle(f"Connected to {r.get('host', '')} ({r.get('path', '')})")
        else:
            self.hs_status.set_subtitle("Not configured")

    def _configure_provider(self, provider_id: str) -> None:
        self.daemon.call("library.signInStart", {"provider": provider_id},
                         lambda r, err: self._open_signin_dialog(provider_id, r, err))

    def _open_signin_dialog(self, provider_id: str, info: dict | None, err: str | None) -> None:
        if err or not info:
            self.on_toast(err or f"Cannot start sign-in for {provider_id}")
            return
        dlg = Adw.Dialog(title=f"Sign in to {provider_id.title()}", content_width=480, content_height=380)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      margin_top=16, margin_bottom=20, margin_start=20, margin_end=20)
        method = info.get("method")
        if method == "form":
            entries: dict[str, Gtk.Widget] = {}
            grp = Adw.PreferencesGroup()
            for f in info.get("fields") or []:
                row = Adw.PasswordEntryRow(title=f["label"]) if f.get("kind") == "password" else Adw.EntryRow(title=f["label"])
                if f.get("value"):
                    row.set_text(str(f["value"]))
                entries[f["id"]] = row
                grp.add(row)
            box.append(grp)
            btn = Gtk.Button(label="Sign In")
            btn.add_css_class("suggested-action")
            btn.add_css_class("pill")

            def submit(*_) -> None:
                payload = json.dumps({k: e.get_text() for k, e in entries.items()})
                self.daemon.call("library.signInComplete", {"provider": provider_id, "captured": payload},
                                 lambda r, e: (self.on_toast(e or f"Signed in to {provider_id}"), self.refresh(), dlg.close() if not e else None))

            btn.connect("clicked", submit)
            box.append(btn)
        else:
            url = str(info.get("url") or "")
            lbl = Gtk.Label(
                label=f"Open the login page in your browser, sign in, and paste the final redirect URL or authorization code below.",
                wrap=True, xalign=0,
            )
            box.append(lbl)
            if url:
                open_btn = Gtk.Button(label="Open Sign-In Page in Browser")
                open_btn.add_css_class("pill")
                open_btn.connect("clicked", lambda *_: webbrowser.open(url))
                box.append(open_btn)
            code_row = Adw.EntryRow(title="Redirect URL or Auth Code")
            grp = Adw.PreferencesGroup()
            grp.add(code_row)
            box.append(grp)
            done_btn = Gtk.Button(label="Complete Sign-In")
            done_btn.add_css_class("suggested-action")
            done_btn.add_css_class("pill")
            done_btn.connect("clicked", lambda *_: self.daemon.call(
                "library.signInComplete",
                {"provider": provider_id, "captured": code_row.get_text().strip(), "session": info.get("session", "")},
                lambda r, e: (self.on_toast(e or f"Signed in to {provider_id}"), self.refresh(), dlg.close() if not e else None),
            ))
            box.append(done_btn)

        tv.set_content(box)
        dlg.set_child(tv)
        dlg.present(self.parent_win)

    def _configure_ra(self) -> None:
        dlg = Adw.Dialog(title="RetroAchievements", content_width=460, content_height=320)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      margin_top=16, margin_bottom=20, margin_start=20, margin_end=20)
        grp = Adw.PreferencesGroup()
        u = Adw.EntryRow(title="Username")
        p = Adw.PasswordEntryRow(title="Password (optional if API key set)")
        k = Adw.PasswordEntryRow(title="Web API Key")
        grp.add(u)
        grp.add(p)
        grp.add(k)
        box.append(grp)
        btn = Gtk.Button(label="Save")
        btn.add_css_class("suggested-action")
        btn.add_css_class("pill")
        btn.connect("clicked", lambda *_: self.daemon.call(
            "achievements.retroSignIn",
            {"username": u.get_text().strip(), "password": p.get_text(), "apiKey": k.get_text().strip()},
            lambda r, e: (self.on_toast(e or "RetroAchievements saved"), self.refresh(), dlg.close() if not e else None),
        ))
        box.append(btn)
        tv.set_content(box)
        dlg.set_child(tv)
        dlg.present(self.parent_win)

    def _configure_homesaves(self) -> None:
        dlg = Adw.Dialog(title="Home Server Save Backups", content_width=480, content_height=420)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                      margin_top=16, margin_bottom=20, margin_start=20, margin_end=20)
        grp = Adw.PreferencesGroup()
        host = Adw.EntryRow(title="Server Host / IP")
        user = Adw.EntryRow(title="SSH Username")
        pwd = Adw.PasswordEntryRow(title="SSH Password (used once to install key)")
        path = Adw.EntryRow(title="Remote Folder", text="mudos-saves")
        port = Adw.EntryRow(title="SSH Port", text="22")
        for w in (host, user, pwd, path, port):
            grp.add(w)
        box.append(grp)
        btn = Gtk.Button(label="Connect & Set Up")
        btn.add_css_class("suggested-action")
        btn.add_css_class("pill")
        btn.connect("clicked", lambda *_: self.daemon.call(
            "saves.homeSetup",
            {"host": host.get_text().strip(), "user": user.get_text().strip(),
             "password": pwd.get_text(), "path": path.get_text().strip(),
             "port": int(port.get_text().strip() or 22)},
            lambda r, e: (self.on_toast(e or "Home save backups configured"), self.refresh(), dlg.close() if not e else None),
        ))
        box.append(btn)
        tv.set_content(box)
        dlg.set_child(tv)
        dlg.present(self.parent_win)
