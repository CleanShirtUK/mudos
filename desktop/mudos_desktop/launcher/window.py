"""Main GTK4 + libadwaita unified game launcher window."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import threading
import time
import webbrowser
from typing import Any, Callable

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..config import load_prefs
from ..daemon import DaemonClient
from ..feedback import press
from ..usb_creator.view import UsbCreatorView
from .add_game import AddGameDialog
from .big_picture import BigPictureSession
from .cards import GameCardWidget, PROVIDER_NAMES, format_bytes
from .detail import GameDetailDialog
from .guide_overlay import GuideOverlayWindow, suppress_steam_guide_hijack
from .ports_dialog import PortDetailDialog
from .settings import SettingsView

# Available shows this many cards at first, and this many more each time the
# list is scrolled to its end (or Load More is pressed): the whole catalogue
# is reachable without building thousands of cards at once.
AVAIL_PAGE = 120
# Bursts of library.changed (a store syncing its catalogue sends hundreds)
# rebuild the grids once, this long after the last one.
REFRESH_DEBOUNCE_MS = 600

NAV_ITEMS = [
    ("home", "Home", "go-home-symbolic"),
    ("library", "Library", "applications-games-symbolic"),
    ("available", "Ready to Install", "folder-download-symbolic"),
    ("store", "Store & Ports", "system-software-install-symbolic"),
    ("downloads", "Downloads", "emblem-synchronizing-symbolic"),
    ("usb", "USB Creator", "drive-removable-media-symbolic"),
    ("settings", "Settings", "emblem-system-symbolic"),
]


class LauncherWindow(Adw.ApplicationWindow):
    def __init__(
        self,
        app: Adw.Application,
        daemon: DaemonClient,
        on_switch_usb_only: Callable[[], None],
        on_run_onboarding: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(application=app, title="Mudos")
        self.set_default_size(1240, 820)
        self.daemon = daemon
        self._on_switch_usb_only = on_switch_usb_only
        self._on_run_onboarding = on_run_onboarding

        self.games: list[dict[str, Any]] = []
        self.games_by_id: dict[str, dict[str, Any]] = {}
        self.providers: list[dict[str, Any]] = []
        self.jobs: list[dict[str, Any]] = []
        self.store_sections: list[dict[str, Any]] = []
        self.store_loaded = False
        self.active_page = "home"
        self.lib_source_filter = ""
        self.lib_sort = "title"
        self.lib_fav_only = False
        self.avail_source_filter = ""
        self.avail_platform_filter = ""
        self.avail_compat_filter = ""
        self.avail_sort = "title"
        self.avail_limit = AVAIL_PAGE
        self._refresh_source = 0     # GLib source of a pending (debounced) refresh
        self._avail_sources: list[str] = [""]
        self._avail_platforms: list[str] = [""]
        self.running_game: dict[str, Any] | None = None
        self._launch_timer_id: int = 0
        self._guide_win: GuideOverlayWindow | None = None
        self._detail: GameDetailDialog | None = None
        self._stop_back: Callable[[], None] | None = None   # puts Force Stop back
        self._cancelling: set[Any] = set()                  # jobs asked to stop

        # Suppress Steam's Big Picture Guide-button hijack by default (R2-14).
        if load_prefs().get("suppress_steam_guide", True):
            threading.Thread(
                target=suppress_steam_guide_hijack,
                args=(True,),
                daemon=True,
                name="mudos-steam-guide-suppress",
            ).start()

        self.toast_overlay = Adw.ToastOverlay()
        self.split = Adw.NavigationSplitView(min_sidebar_width=210, max_sidebar_width=260)

        # ---- Sidebar ------------------------------------------------------
        sb_toolbar = Adw.ToolbarView()
        sb_header = Adw.HeaderBar()
        sb_header.set_title_widget(Adw.WindowTitle(title="Mudos", subtitle="Desktop"))
        sb_toolbar.add_top_bar(sb_header)

        self.nav_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.nav_list.add_css_class("navigation-sidebar")
        self._nav_rows: dict[str, Gtk.ListBoxRow] = {}
        for key, title, icon in NAV_ITEMS:
            row = Gtk.ListBoxRow()
            row.set_name(key)
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12,
                          margin_top=8, margin_bottom=8, margin_start=10, margin_end=10)
            box.append(Gtk.Image.new_from_icon_name(icon))
            box.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            row.set_child(box)
            self._nav_rows[key] = row
            self.nav_list.append(row)
        self.nav_list.connect("row-selected", self._on_nav_selected)
        sb_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.nav_list)
        sb_toolbar.set_content(sb_scroll)
        self.split.set_sidebar(Adw.NavigationPage(title="Mudos", child=sb_toolbar))

        # ---- Main Content Area --------------------------------------------
        content_toolbar = Adw.ToolbarView()
        self.header = Adw.HeaderBar()
        self.page_title = Adw.WindowTitle(title="Home", subtitle="")
        self.header.set_title_widget(self.page_title)

        self.search_entry = Gtk.SearchEntry(placeholder_text="Search games…", width_chars=24)
        self.search_entry.connect("search-changed", lambda *_: self._render_active_view())
        self.header.pack_end(self.search_entry)

        self.refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh all game stores")
        self.refresh_btn.connect("clicked", lambda *_: self._refresh_all())
        self.header.pack_end(self.refresh_btn)

        self.guide_btn = Gtk.Button(icon_name="input-gaming-symbolic", tooltip_text="Open Mudos Guide Overlay (Ctrl+Shift+G)")
        self.guide_btn.connect("clicked", lambda *_: self._open_guide_overlay())
        self.header.pack_end(self.guide_btn)

        self.big_picture_btn = Gtk.Button(icon_name="view-fullscreen-symbolic", tooltip_text="Open Big Picture Mode")
        self.big_picture_btn.connect("clicked", lambda *_: self._open_big_picture())
        self.header.pack_end(self.big_picture_btn)

        self.add_game_btn = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add a non-Steam game… (Ctrl+N)")
        self.add_game_btn.connect("clicked", lambda *_: self._open_add_game())
        self.header.pack_end(self.add_game_btn)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_window_key)
        self.add_controller(key_ctrl)

        # App menu (Refresh, Setup Wizard, Switch to USB Creator Only)
        menu = Gio.Menu()
        menu.append("Add a Non-Steam Game…", "win.add-game")
        menu.append("Big Picture Mode", "win.big-picture")
        menu.append("Open Steam", "win.open-steam")
        menu.append("Refresh All Stores", "win.refresh")
        if self._on_run_onboarding:
            menu.append("Run Setup Wizard…", "win.onboarding")
        menu.append("Switch to USB Creator Only Mode", "win.usb-only")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        self.header.pack_end(menu_btn)

        act_add = Gio.SimpleAction.new("add-game", None)
        act_add.connect("activate", lambda *_: self._open_add_game())
        self.add_action(act_add)
        self.get_application().set_accels_for_action("win.add-game", ["<Primary>n"])
        act_bp = Gio.SimpleAction.new("big-picture", None)
        act_bp.connect("activate", lambda *_: self._open_big_picture())
        self.add_action(act_bp)
        act_steam = Gio.SimpleAction.new("open-steam", None)
        act_steam.connect("activate", lambda *_: self._open_steam())
        self.add_action(act_steam)
        act_refresh = Gio.SimpleAction.new("refresh", None)
        act_refresh.connect("activate", lambda *_: self._refresh_all())
        self.add_action(act_refresh)
        if self._on_run_onboarding:
            act_onboard = Gio.SimpleAction.new("onboarding", None)
            act_onboard.connect("activate", lambda *_: self._on_run_onboarding())
            self.add_action(act_onboard)
        act_usb = Gio.SimpleAction.new("usb-only", None)
        act_usb.connect("activate", lambda *_: self._on_switch_usb_only())
        self.add_action(act_usb)

        content_toolbar.add_top_bar(self.header)

        # Live launch / running progress banner (#12)
        self.launch_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=12,
            visible=False,
            margin_top=8, margin_bottom=8, margin_start=16, margin_end=16,
        )
        self.launch_bar.add_css_class("card")
        self.launch_spinner = Gtk.Spinner(spinning=True, valign=Gtk.Align.CENTER)
        self.launch_text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        self.launch_stage_lbl = Gtk.Label(label="Launching…", xalign=0)
        self.launch_stage_lbl.add_css_class("heading")
        self.launch_detail_lbl = Gtk.Label(label="", xalign=0)
        self.launch_detail_lbl.add_css_class("dim-label")
        self.launch_text_box.append(self.launch_stage_lbl)
        self.launch_text_box.append(self.launch_detail_lbl)
        self.launch_guide_btn = Gtk.Button(label="Guide", valign=Gtk.Align.CENTER)
        self.launch_guide_btn.connect("clicked", lambda *_: self._open_guide_overlay())
        self.launch_stop_btn = Gtk.Button(label="Force Stop", valign=Gtk.Align.CENTER)
        self.launch_stop_btn.add_css_class("destructive-action")
        self.launch_stop_btn.connect("clicked", lambda *_: self._force_stop())
        self.launch_bar.append(self.launch_spinner)
        self.launch_bar.append(self.launch_text_box)
        self.launch_bar.append(self.launch_guide_btn)
        self.launch_bar.append(self.launch_stop_btn)
        content_toolbar.add_top_bar(self.launch_bar)

        # A store syncing its catalogue (a newly added Game Pass, say): a
        # banner, not a blocking dialog; the grids stay usable meanwhile.
        self.sync_banner = Adw.Banner(revealed=False)
        content_toolbar.add_top_bar(self.sync_banner)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)

        # Build each page container
        self.home_box, self.home_scroll = self._make_scroll_box()
        self.stack.add_named(self.home_scroll, "home")

        # Library page (filter bar + flow grid)
        lib_outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        lib_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10,
                          margin_top=12, margin_bottom=8, margin_start=20, margin_end=20)
        self.lib_source_dd = Gtk.DropDown.new_from_strings(["All Sources"])
        self.lib_source_dd.connect("notify::selected", lambda *_: self._on_lib_filter_changed())
        self.lib_sort_dd = Gtk.DropDown.new_from_strings(["Title", "Recently Played", "Recently Installed", "Playtime", "Size"])
        self.lib_sort_dd.connect("notify::selected", lambda *_: self._on_lib_filter_changed())
        self.lib_fav_btn = Gtk.ToggleButton(label="★ Favourites")
        self.lib_fav_btn.connect("toggled", lambda *_: self._on_lib_filter_changed())
        lib_bar.append(self.lib_source_dd)
        lib_bar.append(self.lib_sort_dd)
        lib_bar.append(self.lib_fav_btn)
        lib_outer.append(lib_bar)
        self.lib_flow = self._make_flow_grid()
        self.lib_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self.lib_flow)
        lib_outer.append(self.lib_scroll)
        self.stack.add_named(lib_outer, "library")

        # Available page (#7): Source + Platform + Sort filter bar + full paged grid (no 40-item cap!)
        avail_outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        avail_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10,
                            margin_top=12, margin_bottom=8, margin_start=20, margin_end=20)
        self.avail_source_dd = Gtk.DropDown.new_from_strings(["All Sources"])
        self.avail_source_dd.connect("notify::selected", lambda *_: self._on_avail_filter_changed(reset_limit=True))
        self.avail_platform_dd = Gtk.DropDown.new_from_strings(["All Platforms"])
        self.avail_platform_dd.connect("notify::selected", lambda *_: self._on_avail_filter_changed(reset_limit=True))
        self.avail_compat_dd = Gtk.DropDown.new_from_strings(
            ["Any compatibility", "Should run great", "Should run well or better", "Hide \u201cWon\u2019t run\u201d"]
        )
        self.avail_compat_dd.connect("notify::selected", lambda *_: self._on_avail_filter_changed(reset_limit=True))
        self.avail_sort_dd = Gtk.DropDown.new_from_strings(["Title", "Recently Added", "Release Year", "Size"])
        self.avail_sort_dd.connect("notify::selected", lambda *_: self._on_avail_filter_changed(reset_limit=False))
        avail_bar.append(self.avail_source_dd)
        avail_bar.append(self.avail_platform_dd)
        avail_bar.append(self.avail_compat_dd)
        avail_bar.append(self.avail_sort_dd)
        avail_outer.append(avail_bar)
        avail_scroll_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.avail_flow = self._make_flow_grid()
        avail_scroll_inner.append(self.avail_flow)
        self.avail_more_btn = Gtk.Button(label="Load More Games", halign=Gtk.Align.CENTER, visible=False, margin_bottom=24)
        self.avail_more_btn.add_css_class("pill")
        self.avail_more_btn.connect("clicked", lambda *_: self._load_more_available())
        avail_scroll_inner.append(self.avail_more_btn)
        self.avail_empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=False)
        avail_scroll_inner.append(self.avail_empty_box)
        self.avail_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=avail_scroll_inner)
        avail_outer.append(self.avail_scroll)
        # Reaching the end loads the next page by itself.
        self.avail_scroll.connect("edge-reached", self._on_avail_edge)
        self.stack.add_named(avail_outer, "available")

        # Store & Ports page
        self.store_box, self.store_scroll = self._make_scroll_box()
        self.stack.add_named(self.store_scroll, "store")

        # Downloads page
        self.dl_box, self.dl_scroll = self._make_scroll_box()
        self.stack.add_named(self.dl_scroll, "downloads")

        # USB Creator page (embedded!)
        self.usb_view = UsbCreatorView(self, self.daemon, self.toast)
        self.stack.add_named(self.usb_view, "usb")

        # Settings page
        self.settings_view = SettingsView(self, self.daemon, self.toast, on_run_onboarding=self._on_run_onboarding)
        self.stack.add_named(self.settings_view, "settings")

        content_toolbar.set_content(self.stack)
        self.split.set_content(Adw.NavigationPage(title="Home", child=content_toolbar))
        self.toast_overlay.set_child(self.split)
        self.set_content(self.toast_overlay)

        # Subscribe to daemon events
        self.daemon.on_connected(self._on_connected)
        self.daemon.on_notification(self._on_notification)

        self.nav_list.select_row(self._nav_rows["home"])
        if self.daemon.connected:
            self._reload_all()

    def _make_scroll_box(self) -> tuple[Gtk.Box, Gtk.ScrolledWindow]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                      margin_top=20, margin_bottom=32, margin_start=24, margin_end=24)
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=box)
        return box, sc

    def _make_flow_grid(self) -> Gtk.FlowBox:
        fb = Gtk.FlowBox(
            valign=Gtk.Align.START,
            selection_mode=Gtk.SelectionMode.NONE,
            row_spacing=18,
            column_spacing=18,
            homogeneous=False,
            margin_top=12, margin_bottom=28, margin_start=20, margin_end=20,
        )
        return fb

    def toast(self, text: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=str(text), timeout=4, use_markup=False))

    def _clear(self, container: Gtk.Box | Gtk.FlowBox) -> None:
        while child := container.get_first_child():
            container.remove(child)

    def _on_connected(self, connected: bool) -> None:
        if connected:
            self._reload_all()
        else:
            self.page_title.set_subtitle("Starting Mudos…")

    def _reload_all(self) -> None:
        self.daemon.call("library.list", {}, self._on_games_list)
        self.daemon.call("library.providers", {}, self._on_providers_list)
        self.daemon.call("jobs.list", {}, self._on_jobs_list)
        self.daemon.call("library.running", {}, lambda r, _e: self._update_running_banner(r))

    def _on_window_key(self, _ctrl, keyval: int, _keycode: int, state) -> bool:
        ctrl_shift = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
        if (state & ctrl_shift) == ctrl_shift and keyval in (Gdk.KEY_g, Gdk.KEY_G):
            self._open_guide_overlay()
            return True
        return False

    def _open_guide_overlay(self) -> None:
        if self._guide_win is not None:
            self._guide_win.present()
            return
        win = GuideOverlayWindow(self, self.daemon, self.running_game, self.toast)
        win.connect("close-request", lambda *_: setattr(self, "_guide_win", None) or False)
        self._guide_win = win
        win.present()

    def _update_running_banner(self, state: dict[str, Any] | None) -> None:
        self.running_game = state if isinstance(state, dict) and state.get("gameId") else None
        if not self.running_game:
            self._stop_ready()
            self.launch_bar.set_visible(False)
            if self._launch_timer_id:
                GLib.source_remove(self._launch_timer_id)
                self._launch_timer_id = 0
            return
        self.launch_bar.set_visible(True)
        gid = str(self.running_game.get("gameId") or "")
        title = str((self.games_by_id.get(gid) or {}).get("title") or gid)
        stage = str(self.running_game.get("stage") or f"Running {title}")
        detail = str(self.running_game.get("detail") or "")
        started = float(self.running_game.get("started") or time.time())
        elapsed = max(0, int(time.time() - started))
        mins, secs = divmod(elapsed, 60)
        elapsed_str = f"{mins}m {secs:02d}s" if mins else f"{secs}s"
        self.launch_stage_lbl.set_text(f"{stage}  ({elapsed_str})")
        self.launch_detail_lbl.set_text(detail or title)
        if not self._launch_timer_id:
            self._launch_timer_id = GLib.timeout_add(1000, self._tick_launch_banner)

    def _launch(self, game: dict[str, Any]) -> None:
        """The banner shows on the press; the daemon's own stages follow, and a
        failure takes it down again (or back to what is really running)."""
        gid = str(game.get("id") or "")
        if not self.running_game:
            self._update_running_banner({"gameId": gid, "stage": f"Starting {game.get('title')}…",
                                         "detail": "Getting it ready", "started": time.time()})

        def done(_r, err) -> None:
            if err:
                self.toast(err)
                self._update_running_banner(None)
                self.daemon.call("library.running", {}, lambda r, e: None if e else self._update_running_banner(r))
        self.daemon.call("library.launch", {"gameId": gid}, done)

    def _force_stop(self) -> None:
        self._stop_back = press(self.launch_stop_btn, "Stopping…")

        def done(_r, err) -> None:
            if err:
                self.toast(err)
                self._stop_ready()
            else:   # the banner goes when the game does; if it will not, let it be pressed again
                GLib.timeout_add_seconds(15, lambda: self._stop_ready() or False)
        self.daemon.call("library.quit", {}, done)

    def _stop_ready(self) -> None:
        if self._stop_back:
            self._stop_back()
            self._stop_back = None

    def _tick_launch_banner(self) -> bool:
        if not self.running_game:
            self._launch_timer_id = 0
            return False
        self._update_running_banner(self.running_game)
        return True

    def _refresh_all(self) -> None:
        self.daemon.call("library.refresh", {},
                         lambda _r, err: self.toast(err or "Refreshing your game stores…"))
        if self.active_page == "store":
            self._load_store()

    def _on_games_list(self, r, err) -> None:
        if err and self.daemon.connected:     # (not connected: the title says so)
            self.toast(f"Couldn't read your games: {err}")
        if err or not isinstance(r, list):
            return
        self.games = [g for g in r if not g.get("tool") and not g.get("playsFor") and not g.get("hidden")]
        self.games_by_id = {g["id"]: g for g in self.games}
        self._rebuild_source_dropdown()
        self._render_active_view()

    def _on_providers_list(self, r, err) -> None:
        if err or not isinstance(r, list):
            return
        self.providers = r
        self._update_sync_banner()
        if self.active_page in ("available", "settings"):
            self._render_active_view()

    def _on_jobs_list(self, r, err) -> None:
        if err or not isinstance(r, list):
            return
        self.jobs = r
        if self.active_page == "downloads":
            self._render_downloads()

    def _on_notification(self, method: str, params: Any) -> None:
        if method == "library.changed" and isinstance(params, dict):
            removed = set(params.get("removed") or [])
            for gid in removed:
                self.games_by_id.pop(gid, None)
            for g in params.get("games") or []:
                if g.get("tool") or g.get("playsFor") or g.get("hidden"):
                    self.games_by_id.pop(g["id"], None)
                else:
                    self.games_by_id[g["id"]] = g
            self.games = list(self.games_by_id.values())
            self._schedule_refresh()
        elif method == "job.changed" and isinstance(params, dict):
            jid = params.get("id")
            self.jobs = [j for j in self.jobs if j.get("id") != jid] + [params]
            if params.get("state") not in ("queued", "running"):
                self._cancelling.discard(jid)
            if self._detail and self._detail.game_id == params.get("gameId"):
                self._detail.set_job(params)
            if params.get("state") == "done" and params.get("kind") == "install":
                self.toast(f"{params.get('title', 'Game')} is ready to play")
            elif params.get("state") == "failed":
                self.toast(f"{params.get('title', 'Job')} failed: {params.get('error', '')}")
            if self.active_page == "downloads":
                self._render_downloads()
        elif method == "job.cleared":
            self.jobs = [j for j in self.jobs if j.get("state") in ("queued", "running")]
            if self.active_page == "downloads":
                self._render_downloads()
        elif method in ("game.state", "game.changed"):
            self._update_running_banner(params if isinstance(params, dict) else None)
        elif method == "game.failed" and isinstance(params, dict):
            self._update_running_banner(None)
            self.toast(str(params.get("error") or "Game failed to start"))
        elif method == "saves.synced" and isinstance(params, dict):
            if params.get("ok"):
                self.toast("Game saves synced to Home Server ✓")
            elif params.get("error"):
                self.toast(f"Save sync warning: {params['error']}")
        elif method == "provider.changed" and isinstance(params, dict):
            pid = params.get("id")
            self.providers = [p for p in self.providers if p.get("id") != pid] + [params]
            self.settings_view.set_launcher_status(params)
            self._update_sync_banner()
            if self.active_page == "available":
                self._schedule_refresh()

    def _schedule_refresh(self) -> None:
        """Rebuild the visible grid once a burst of changes has settled."""
        if self._refresh_source:
            GLib.source_remove(self._refresh_source)
        self._refresh_source = GLib.timeout_add(REFRESH_DEBOUNCE_MS, self._refresh_now)

    def _refresh_now(self) -> bool:
        self._refresh_source = 0
        self._rebuild_source_dropdown()
        if self.active_page in ("home", "library", "available"):
            self._render_active_view()
        return False

    def _update_sync_banner(self) -> None:
        syncing = [p for p in self.providers if p.get("refreshing")]
        if not syncing:
            self.sync_banner.set_revealed(False)
            return
        names = ", ".join(str(p.get("name") or p.get("id")) for p in syncing)
        counts = sum(int(p.get("games") or 0) for p in syncing)
        self.sync_banner.set_title(f"Syncing {names}… {counts} games so far. You can keep browsing."
                                   if counts else f"Syncing {names}… You can keep browsing.")
        self.sync_banner.set_revealed(True)

    @staticmethod
    def _keep_scroll(scroll: Gtk.ScrolledWindow):
        """Where a grid was scrolled to, and a function putting it back after a rebuild."""
        adj = scroll.get_vadjustment()
        value = adj.get_value()
        if value <= 0:
            return lambda: None

        # The rebuilt grid grows over the next layouts: put the place back
        # as soon as it is tall enough (or as far as it goes, after a second).
        def restore() -> None:
            state = {"handler": 0, "timeout": 0}

            def done() -> None:
                if state["handler"]:
                    adj.disconnect(state["handler"]); state["handler"] = 0
                if state["timeout"]:
                    GLib.source_remove(state["timeout"]); state["timeout"] = 0

            def try_set(*_a) -> None:
                if adj.get_upper() - adj.get_page_size() >= value:
                    adj.set_value(value); done()

            def give_up() -> bool:
                state["timeout"] = 0
                adj.set_value(min(value, max(0.0, adj.get_upper() - adj.get_page_size())))
                done()
                return False
            state["handler"] = adj.connect("changed", try_set)
            state["timeout"] = GLib.timeout_add(1000, give_up)
            try_set()
        return restore

    def _on_avail_edge(self, _sc, pos) -> None:
        if pos == Gtk.PositionType.BOTTOM and self.avail_more_btn.get_visible():
            self._load_more_available()

    def _rebuild_source_dropdown(self) -> None:
        # Setting a dropdown's model fires notify::selected: that is the code
        # choosing again, not the player choosing a filter, so it must not
        # reset Available to its first page and its top (the jump of #38).
        self._quiet_dropdowns = True
        try:
            self._rebuild_dropdowns()
        finally:
            self._quiet_dropdowns = False

    def _rebuild_dropdowns(self) -> None:
        seen = sorted({str(g.get("provider") or "") for g in self.games if g.get("installed")})
        self._lib_sources = [""] + seen
        labels = ["All Sources"] + [PROVIDER_NAMES.get(p, p.title()) for p in seen]
        prev = self.lib_source_filter
        self.lib_source_dd.set_model(Gtk.StringList.new(labels))
        idx = self._lib_sources.index(prev) if prev in self._lib_sources else 0
        self.lib_source_dd.set_selected(idx)

        # Available sources & platforms dropdowns (#7)
        avail = [g for g in self.games if not g.get("installed")]
        a_seen = sorted({str(g.get("provider") or "") for g in avail if g.get("provider")})
        self._avail_sources = [""] + a_seen
        a_labels = ["All Sources"] + [PROVIDER_NAMES.get(p, p.title()) for p in a_seen]
        prev_a = self.avail_source_filter
        self.avail_source_dd.set_model(Gtk.StringList.new(a_labels))
        self.avail_source_dd.set_selected(self._avail_sources.index(prev_a) if prev_a in self._avail_sources else 0)
        self._rebuild_avail_platforms()

    def _rebuild_avail_platforms(self) -> None:
        avail = [g for g in self.games if not g.get("installed")]
        if self.avail_source_filter:
            avail = [g for g in avail if g.get("provider") == self.avail_source_filter]
        plats = sorted({str(g.get("platform") or "") for g in avail if g.get("platform")})
        self._avail_platforms = [""] + plats
        labels = ["All Platforms"] + [p.upper() if len(p) <= 4 else p.replace("-", " ").title() for p in plats]
        prev_p = self.avail_platform_filter
        self.avail_platform_dd.set_model(Gtk.StringList.new(labels))
        self.avail_platform_dd.set_selected(self._avail_platforms.index(prev_p) if prev_p in self._avail_platforms else 0)
        self.avail_platform_dd.set_visible(len(plats) > 1)

    def _on_avail_filter_changed(self, *, reset_limit: bool = False) -> None:
        if getattr(self, "_quiet_dropdowns", False):
            return
        sel_s = self.avail_source_dd.get_selected()
        new_src = self._avail_sources[sel_s] if 0 <= sel_s < len(self._avail_sources) else ""
        src_changed = new_src != self.avail_source_filter
        self.avail_source_filter = new_src
        if src_changed:
            self.avail_platform_filter = ""
            self._rebuild_avail_platforms()
        sel_p = self.avail_platform_dd.get_selected()
        self.avail_platform_filter = self._avail_platforms[sel_p] if 0 <= sel_p < len(self._avail_platforms) else ""
        self.avail_compat_filter = ("", "great", "well", "runs")[self.avail_compat_dd.get_selected()]
        self.avail_sort = ("title", "added", "year", "size")[self.avail_sort_dd.get_selected()]
        if reset_limit:     # a new filter starts at the top
            self.avail_limit = AVAIL_PAGE
            self.avail_scroll.get_vadjustment().set_value(0)
        self._render_available()

    def _load_more_available(self) -> None:
        self.avail_limit += AVAIL_PAGE
        self._render_available()

    def _on_lib_filter_changed(self) -> None:
        if getattr(self, "_quiet_dropdowns", False):
            return
        sel = self.lib_source_dd.get_selected()
        self.lib_source_filter = self._lib_sources[sel] if 0 <= sel < len(getattr(self, "_lib_sources", [])) else ""
        self.lib_sort = ("title", "recent", "installed", "playtime", "size")[self.lib_sort_dd.get_selected()]
        self.lib_fav_only = self.lib_fav_btn.get_active()
        self._render_library()

    def _on_nav_selected(self, _lb, row: Gtk.ListBoxRow | None) -> None:
        if not row:
            return
        key = row.get_name()
        self.active_page = key
        self.stack.set_visible_child_name(key)
        title = next((t for k, t, _ in NAV_ITEMS if k == key), "Mudos")
        self.page_title.set_title(title)
        self.search_entry.set_visible(key in ("library", "available", "store"))
        self._render_active_view()

    def _render_active_view(self) -> None:
        if self.active_page == "home":
            self._render_home()
        elif self.active_page == "library":
            self._render_library()
        elif self.active_page == "available":
            self._render_available()
        elif self.active_page == "store":
            if not self.store_loaded:
                self._load_store()
            else:
                self._render_store()
        elif self.active_page == "downloads":
            self._render_downloads()
        elif self.active_page == "usb":
            self.usb_view.refresh_drives()
            self.usb_view.ensure_auto_imported()
        elif self.active_page == "settings":
            self.settings_view.refresh()

    def _open_game(self, game: dict[str, Any]) -> None:
        dlg = GameDetailDialog(self.daemon, game, self.toast, self._launch, self.jobs)
        self._detail = dlg
        dlg.connect("closed", lambda d: setattr(self, "_detail", None) if self._detail is d else None)
        dlg.present(self)

    def _open_store_item(self, item: dict[str, Any]) -> None:
        if item.get("port"):
            dlg = PortDetailDialog(self, self.daemon, item, self.toast)
            dlg.present(self)
            return
        offers = item.get("offers") or []
        best = next((o for o in offers if o.get("store") == item.get("best")), offers[0] if offers else None)
        if best and best.get("url"):
            webbrowser.open(str(best["url"]))
            self.toast(f"Opened {item.get('title', 'game')} in browser")

    def _make_shelf(self, title: str, subtitle: str, cards: list[Gtk.Widget]) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label=title, xalign=0)
        t.add_css_class("title-3")
        head.append(t)
        if subtitle:
            s = Gtk.Label(label=subtitle, xalign=0)
            s.add_css_class("dim-label")
            head.append(s)
        box.append(head)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        for c in cards:
            row.append(c)
        sc = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                child=row)
        sc.set_min_content_height(280)
        box.append(sc)
        return box

    # ---- Home -------------------------------------------------------------
    def _render_home(self) -> None:
        self._clear(self.home_box)
        installed = [g for g in self.games if g.get("installed")]
        available = [g for g in self.games if not g.get("installed") and not g.get("unsupported")]
        self.page_title.set_subtitle(f"{len(installed)} installed, {len(available)} ready to install")

        now = time.time()
        window = 14 * 86400

        # Shelf 1: Jump Back In (recently played + freshly installed with "Installed" badge)
        recent = sorted(installed, key=lambda g: (-(g.get("lastPlayed") or 0), -(g.get("installedAt") or 0), g.get("sortTitle", "")))[:16]
        if recent:
            cards = []
            for g in recent:
                ins_at = g.get("installedAt") or 0
                fresh = ins_at > 0 and (now - ins_at) <= window and not g.get("lastPlayed")
                cards.append(GameCardWidget(g, self._open_game, badge="Installed" if fresh else "", badge_tone="good"))
            self.home_box.append(self._make_shelf("Jump Back In", "Recently played and recently installed games", cards))

        # Shelf 2: recently added and ready to install ("New" badge)
        newest = sorted(available, key=lambda g: (-(g.get("addedAt") or 0), g.get("sortTitle", "")))[:12]
        if newest:
            cards = [GameCardWidget(g, self._open_game, badge="New", badge_tone="accent") for g in newest]
            self.home_box.append(self._make_shelf("Recently Added, Ready to Install", "New games from the stores you signed in to", cards))

        if not recent and not newest:
            status = Adw.StatusPage(
                icon_name="applications-games-symbolic",
                title="No Games Found Yet",
                description="Connect Steam, Epic, GOG, RomM, or drop ROMs in ~/Games/Inbox, then click Refresh.",
            )
            self.home_box.append(status)

    # ---- Library ----------------------------------------------------------
    def _render_library(self) -> None:
        restore = self._keep_scroll(self.lib_scroll)    # a refresh keeps the place
        self._clear(self.lib_flow)
        q = self.search_entry.get_text().strip().casefold()
        items = [g for g in self.games if g.get("installed")]
        if self.lib_source_filter:
            items = [g for g in items if g.get("provider") == self.lib_source_filter]
        if self.lib_fav_only:
            items = [g for g in items if g.get("favourite")]
        if q:
            items = [g for g in items if q in str(g.get("title") or "").casefold()]

        if self.lib_sort == "recent":
            items.sort(key=lambda g: (-(g.get("lastPlayed") or 0), g.get("sortTitle", "")))
        elif self.lib_sort == "installed":
            items.sort(key=lambda g: (-(g.get("installedAt") or 0), g.get("sortTitle", "")))
        elif self.lib_sort == "playtime":
            items.sort(key=lambda g: (-(g.get("playtime") or 0), g.get("sortTitle", "")))
        elif self.lib_sort == "size":
            items.sort(key=lambda g: (-(g.get("installSize") or 0), g.get("sortTitle", "")))
        else:
            items.sort(key=lambda g: str(g.get("sortTitle") or g.get("title") or "").casefold())

        self.page_title.set_subtitle(f"{len(items)} installed")
        for g in items:
            self.lib_flow.append(GameCardWidget(g, self._open_game))
        restore()

    # ---- Available --------------------------------------------------------
    def _render_available(self) -> None:
        restore = self._keep_scroll(self.avail_scroll)  # a refresh keeps the place
        self._clear(self.avail_flow)
        self._clear(self.avail_empty_box)
        q = self.search_entry.get_text().strip().casefold()
        avail = [g for g in self.games if not g.get("installed")]
        if self.avail_source_filter:
            avail = [g for g in avail if g.get("provider") == self.avail_source_filter]
        if self.avail_platform_filter:
            avail = [g for g in avail if str(g.get("platform") or "") == self.avail_platform_filter]
        # The same four plain answers the cards show (compat.plain).
        if self.avail_compat_filter == "great":
            avail = [g for g in avail if (g.get("compat") or {}).get("plain") == "Should run great"]
        elif self.avail_compat_filter == "well":
            avail = [g for g in avail if (g.get("compat") or {}).get("plain") in ("Should run great", "Should run well")]
        elif self.avail_compat_filter == "runs":
            avail = [g for g in avail if (g.get("compat") or {}).get("plain") != "Won't run"]
        if q:
            avail = [
                g for g in avail
                if q in str(g.get("title") or "").casefold()
                or q in str(g.get("platform") or "").casefold()
                or q in str(g.get("provider") or "").casefold()
            ]

        if self.avail_sort == "added":
            avail.sort(key=lambda g: (-(g.get("addedAt") or 0), str(g.get("sortTitle") or g.get("title") or "").casefold()))
        elif self.avail_sort == "year":
            avail.sort(key=lambda g: (-(g.get("releaseYear") or 0), str(g.get("sortTitle") or g.get("title") or "").casefold()))
        elif self.avail_sort == "size":
            avail.sort(key=lambda g: (-(g.get("downloadSize") or g.get("installSize") or 0), str(g.get("sortTitle") or g.get("title") or "").casefold()))
        else:
            avail.sort(key=lambda g: str(g.get("sortTitle") or g.get("title") or "").casefold())

        total = len(avail)
        shown = avail[:self.avail_limit]
        self.page_title.set_subtitle(
            f"Showing {len(shown)} of {total} ready to install" if total > len(shown) else f"{total} ready to install"
        )
        for g in shown:
            prov_lbl = PROVIDER_NAMES.get(str(g.get("provider") or ""), str(g.get("provider") or "").title())
            plat = str(g.get("platform") or "")
            sub = f"{prov_lbl}, {plat.upper()}" if plat and g.get("provider") in ("romm", "emulation") else prov_lbl
            self.avail_flow.append(GameCardWidget(g, self._open_game, subheading=sub))

        if total > len(shown):
            rem = total - len(shown)
            self.avail_more_btn.set_label(f"Load More ({rem} remaining)")
            self.avail_more_btn.set_visible(True)
        else:
            self.avail_more_btn.set_visible(False)

        if not total:
            self.avail_empty_box.set_visible(True)
            status = Adw.StatusPage(
                icon_name="folder-download-symbolic",
                title="Nothing Ready to Install",
                description="Sign in to Epic, GOG, RomM, or add a Steam Web API key in Settings — or clear your current filter.",
            )
            self.avail_empty_box.append(status)
        else:
            self.avail_empty_box.set_visible(False)
        restore()

    # ---- Store & Ports ----------------------------------------------------
    def _load_store(self) -> None:
        self._clear(self.store_box)
        self.page_title.set_subtitle("Loading stores & ports…")
        self.store_box.append(Adw.StatusPage(title="Loading Store &amp; PC Ports…",
                                             description="Fetching Ready to Play ports, recomps, and PC store deals"))
        self.daemon.call("store.home", {}, self._on_store_loaded)

    def _on_store_loaded(self, r, err) -> None:
        self.store_loaded = bool(r) and not err     # failed: read again on the next visit
        if err or not r:
            self._clear(self.store_box)
            self.store_box.append(Adw.StatusPage(title="Store unavailable", description=GLib.markup_escape_text(err or "Could not reach stores")))
            return
        self.store_sections = r.get("sections") or []
        self._render_store()

    def _render_store(self) -> None:
        self._clear(self.store_box)
        q = self.search_entry.get_text().strip().casefold()
        self.page_title.set_subtitle("Native Ports, Console Recomps & Deals")
        shown = 0
        for sec in self.store_sections:
            items = sec.get("items") or []
            if q:
                items = [it for it in items if q in str(it.get("title") or "").casefold()
                         or q in str((it.get("port") or {}).get("subheading") or "").casefold()]
            if not items:
                continue
            cards = []
            for it in items[:30]:
                port = it.get("port")
                badge = (port.get("designation") or "Port") if port else (f"-{it['discount']}%" if it.get("discount") else "")
                tone = "accent" if port else "good"
                sub = (port.get("subheading") if port else "") or str(it.get("subheading") or "")
                price = ""
                if port:
                    price = "Installed" if port.get("installed") else ("Ready" if port.get("rom") not in ("missing", "unowned") else "Needs copy")
                elif it.get("offers"):
                    best = next((o for o in it["offers"] if o.get("store") == it.get("best")), it["offers"][0])
                    price = str(best.get("price") or "")
                cards.append(GameCardWidget(it, self._open_store_item, badge=badge, badge_tone=tone,
                                            subheading=sub, footer_right=price))
            self.store_box.append(self._make_shelf(str(sec.get("title") or ""), str(sec.get("subtitle") or ""), cards))
            shown += 1
        if not shown:
            self.store_box.append(Adw.StatusPage(title="No matching store items", description="Try clearing the search bar."))

    # ---- Downloads --------------------------------------------------------
    def _render_downloads(self) -> None:
        self._clear(self.dl_box)
        self.page_title.set_subtitle(f"{len(self.jobs)} job(s)")
        if not self.jobs:
            self.dl_box.append(Adw.StatusPage(icon_name="folder-download-symbolic", title="No Downloads",
                                              description="Active installs and updates appear here."))
            return
        grp = Adw.PreferencesGroup(title="Downloads &amp; Installs")
        has_finished = any(j.get("state") not in ("queued", "running") for j in self.jobs)
        if has_finished:
            clear_btn = Gtk.Button(label="Clear Finished", valign=Gtk.Align.CENTER)
            clear_btn.connect("clicked", lambda b: self._clear_finished(b))
            grp.set_header_suffix(clear_btn)
        for job in reversed(self.jobs):
            state = str(job.get("state") or "")
            stage = str(job.get("stage") or state)
            prog = float(job.get("progress") if job.get("progress") is not None else -1)
            pct = f", {int(prog * 100)}%" if prog >= 0 and state in ("queued", "running") else ""
            rate = f", {format_bytes(job['rate'])}/s" if (job.get("rate") or 0) > 0 and state == "running" else ""
            if state == "done":
                sub = "Installed ✓" if job.get("kind") == "install" else "Completed ✓"
            elif state == "failed":
                err_txt = str(job.get("error") or "Unknown error")
                sub = f"Failed: {err_txt}"
            else:
                sub = f"{stage}{pct}{rate}"
            row = Adw.ActionRow(
                title=GLib.markup_escape_text(str(job.get("title") or "Job")),
                subtitle=GLib.markup_escape_text(sub),
            )
            if state in ("queued", "running"):
                jid = job["id"]
                stopping = jid in self._cancelling      # (the rows are rebuilt as progress comes)
                cancel = Gtk.Button(label="Cancelling…" if stopping else "Cancel", valign=Gtk.Align.CENTER,
                                    sensitive=not stopping)
                cancel.connect("clicked", lambda *_, j=jid: self._cancel_job(j))
                row.add_suffix(cancel)
            elif state == "done":
                ic = Gtk.Image.new_from_icon_name("emblem-ok-symbolic")
                ic.add_css_class("success")
                row.add_suffix(ic)
            elif state == "failed":
                ic = Gtk.Image.new_from_icon_name("dialog-error-symbolic")
                ic.add_css_class("error")
                row.add_suffix(ic)
            grp.add(row)
        self.dl_box.append(grp)

    def _clear_finished(self, btn: Gtk.Button) -> None:
        back = press(btn, "Clearing…")
        self.daemon.call("jobs.clearFinished", {}, lambda _r, err: (back(), self.toast(err) if err else None))

    def _cancel_job(self, job_id: Any) -> None:
        self._cancelling.add(job_id)
        self._render_downloads()

        def done(stopped, err) -> None:
            if err or not stopped:       # not stopped: it had just ended, so read where it is
                self._cancelling.discard(job_id)
                if err:
                    self.toast(err)
                self._render_downloads_if_shown()
                self.daemon.call("jobs.list", {}, self._on_jobs_list)
        self.daemon.call("jobs.cancel", {"jobId": job_id}, done)

    def _render_downloads_if_shown(self) -> None:
        if self.active_page == "downloads":
            self._render_downloads()

    def _open_add_game(self) -> None:
        dlg = AddGameDialog(
            self,
            self.daemon,
            on_added=lambda _count: self._refresh_all(),
            on_toast=self.toast,
        )
        dlg.present()

    def _open_steam(self) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri("steam://open/main", None)
        except GLib.Error as err:
            self.toast(f"Could not open Steam: {err}")

    @staticmethod
    def _find_mudos_shell() -> str | None:
        # The desktop entry uses an absolute path, even when ~/.local/bin
        # is missing from the graphical session's PATH.
        sibling = Path(__file__).resolve().parents[5] / "bin/mudos-shell"
        if sibling.is_file() and os.access(sibling, os.X_OK):
            return str(sibling)
        if found := shutil.which("mudos-shell"):
            return found
        for cand in (
            Path.home() / ".local/bin/mudos-shell",
            Path("/usr/bin/mudos-shell"),
            Path(__file__).resolve().parents[3] / "shell" / "build" / "mudos-shell",
        ):
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
        return None

    def _open_big_picture(self) -> None:
        shell_bin = self._find_mudos_shell()
        if not shell_bin:
            self.toast("Big Picture Mode requires mudos-shell to be installed.")
            return
        session = BigPictureSession(self.daemon, shell_bin, parent_window=self)
        try:
            proc, _nested = session.start()
        except OSError as err:
            self.toast(f"Could not start Big Picture Mode: {err}")
            return
        self.set_visible(False)

        def _poll() -> bool:
            if proc.poll() is None:
                return True
            session.restore_host_session()
            self.set_visible(True)
            self.present()
            self._refresh_all()
            return False

        GLib.timeout_add(300, _poll)
