"""Main GTK4 + libadwaita unified game launcher window."""

from __future__ import annotations

import time
import webbrowser
from typing import Any, Callable

from gi.repository import Adw, Gio, Gtk

from ..daemon import DaemonClient
from ..usb_creator.view import UsbCreatorView
from .cards import GameCardWidget, PROVIDER_NAMES, format_bytes
from .detail import GameDetailDialog
from .ports_dialog import PortDetailDialog
from .settings import SettingsView

NAV_ITEMS = [
    ("home", "Home", "go-home-symbolic"),
    ("library", "Library", "applications-games-symbolic"),
    ("available", "Available", "folder-download-symbolic"),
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

        # App menu (Refresh, Setup Wizard, Switch to USB Creator Only)
        menu = Gio.Menu()
        menu.append("Refresh All Stores", "win.refresh")
        if self._on_run_onboarding:
            menu.append("Run Setup Wizard…", "win.onboarding")
        menu.append("Switch to USB Creator Only Mode", "win.usb_only")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        self.header.pack_end(menu_btn)

        act_refresh = Gio.SimpleAction.new("refresh", None)
        act_refresh.connect("activate", lambda *_: self._refresh_all())
        self.add_action(act_refresh)
        if self._on_run_onboarding:
            act_onboard = Gio.SimpleAction.new("onboarding", None)
            act_onboard.connect("activate", lambda *_: self._on_run_onboarding())
            self.add_action(act_onboard)
        act_usb = Gio.SimpleAction.new("usb_only", None)
        act_usb.connect("activate", lambda *_: self._on_switch_usb_only())
        self.add_action(act_usb)

        content_toolbar.add_top_bar(self.header)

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
        lib_outer.append(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self.lib_flow))
        self.stack.add_named(lib_outer, "library")

        # Available page (refresh banner + grouped shelves)
        self.avail_box, self.avail_scroll = self._make_scroll_box()
        self.stack.add_named(self.avail_scroll, "available")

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
        self.toast_overlay.add_toast(Adw.Toast(title=text, timeout=4))

    def _clear(self, container: Gtk.Box | Gtk.FlowBox) -> None:
        while child := container.get_first_child():
            container.remove(child)

    def _on_connected(self, connected: bool) -> None:
        if connected:
            self._reload_all()
        else:
            self.page_title.set_subtitle("Connecting to mudosd…")

    def _reload_all(self) -> None:
        self.daemon.call("library.list", {}, self._on_games_list)
        self.daemon.call("library.providers", {}, self._on_providers_list)
        self.daemon.call("jobs.list", {}, self._on_jobs_list)

    def _refresh_all(self) -> None:
        self.daemon.call("library.refresh", {})
        self.toast("Refreshing your game stores…")
        if self.active_page == "store":
            self._load_store()

    def _on_games_list(self, r, err) -> None:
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
            self._rebuild_source_dropdown()
            if self.active_page in ("home", "library", "available"):
                self._render_active_view()
        elif method == "job.changed" and isinstance(params, dict):
            jid = params.get("id")
            self.jobs = [j for j in self.jobs if j.get("id") != jid] + [params]
            if params.get("state") == "done" and params.get("kind") == "install":
                self.toast(f"{params.get('title', 'Game')} is ready to play")
            elif params.get("state") == "failed":
                self.toast(f"{params.get('title', 'Job')} failed: {params.get('error', '')}")
            if self.active_page == "downloads":
                self._render_downloads()
        elif method == "provider.changed" and isinstance(params, dict):
            pid = params.get("id")
            self.providers = [p for p in self.providers if p.get("id") != pid] + [params]
            if self.active_page == "available":
                self._render_available()

    def _rebuild_source_dropdown(self) -> None:
        seen = sorted({str(g.get("provider") or "") for g in self.games if g.get("installed")})
        self._lib_sources = [""] + seen
        labels = ["All Sources"] + [PROVIDER_NAMES.get(p, p.title()) for p in seen]
        prev = self.lib_source_filter
        self.lib_source_dd.set_model(Gtk.StringList.new(labels))
        idx = self._lib_sources.index(prev) if prev in self._lib_sources else 0
        self.lib_source_dd.set_selected(idx)

    def _on_lib_filter_changed(self) -> None:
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
        elif self.active_page == "settings":
            self.settings_view.refresh()

    def _open_game(self, game: dict[str, Any]) -> None:
        dlg = GameDetailDialog(self.daemon, game, self.toast)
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
        self.page_title.set_subtitle(f"{len(installed)} installed · {len(available)} available")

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

        # Shelf 2: Recently Added to Available ("New" badge)
        newest = sorted(available, key=lambda g: (-(g.get("addedAt") or 0), g.get("sortTitle", "")))[:12]
        if newest:
            cards = [GameCardWidget(g, self._open_game, badge="New", badge_tone="accent") for g in newest]
            self.home_box.append(self._make_shelf("Recently Added to Available", "Ready to install from your connected libraries", cards))

        if not recent and not newest:
            status = Adw.StatusPage(
                icon_name="applications-games-symbolic",
                title="No Games Found Yet",
                description="Connect Steam, Epic, GOG, RomM, or drop ROMs in ~/Games/Inbox, then click Refresh.",
            )
            self.home_box.append(status)

    # ---- Library ----------------------------------------------------------
    def _render_library(self) -> None:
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

    # ---- Available --------------------------------------------------------
    def _render_available(self) -> None:
        self._clear(self.avail_box)
        q = self.search_entry.get_text().strip().casefold()
        avail = [g for g in self.games if not g.get("installed")]
        if q:
            avail = [g for g in avail if q in str(g.get("title") or "").casefold()]
        self.page_title.set_subtitle(f"{len(avail)} available to install")

        # Group by provider
        by_prov: dict[str, list[dict[str, Any]]] = {}
        for g in avail:
            by_prov.setdefault(str(g.get("provider") or "other"), []).append(g)

        for pid, rows in sorted(by_prov.items()):
            rows.sort(key=lambda g: str(g.get("sortTitle") or g.get("title") or "").casefold())
            title = PROVIDER_NAMES.get(pid, pid.title())
            cards = [GameCardWidget(g, self._open_game) for g in rows[:40]]
            sub = f"{len(rows)} games" + (" (showing first 40 — use search to filter)" if len(rows) > 40 else "")
            self.avail_box.append(self._make_shelf(title, sub, cards))

        if not by_prov:
            status = Adw.StatusPage(
                icon_name="folder-download-symbolic",
                title="Nothing Available to Install",
                description="Sign in to Epic, GOG, RomM, or add a Steam Web API key in Settings to browse your full backlog.",
            )
            self.avail_box.append(status)

    # ---- Store & Ports ----------------------------------------------------
    def _load_store(self) -> None:
        self._clear(self.store_box)
        self.page_title.set_subtitle("Loading stores & ports…")
        self.store_box.append(Adw.StatusPage(title="Loading Store & PC Ports…",
                                             description="Fetching Ready to Play ports, recomps, and PC store deals"))
        self.daemon.call("store.home", {}, self._on_store_loaded)

    def _on_store_loaded(self, r, err) -> None:
        self.store_loaded = True
        if err or not r:
            self._clear(self.store_box)
            self.store_box.append(Adw.StatusPage(title="Store unavailable", description=err or "Could not reach stores"))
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
        for job in reversed(self.jobs):
            stage = str(job.get("stage") or job.get("state") or "")
            prog = float(job.get("progress") if job.get("progress") is not None else -1)
            pct = f" · {int(prog * 100)}%" if prog >= 0 else ""
            rate = f" · {format_bytes(job['rate'])}/s" if (job.get("rate") or 0) > 0 else ""
            row = Adw.ActionRow(title=str(job.get("title") or "Job"), subtitle=f"{stage}{pct}{rate}")
            if job.get("state") in ("queued", "running"):
                cancel = Gtk.Button(label="Cancel", valign=Gtk.Align.CENTER)
                jid = job["id"]
                cancel.connect("clicked", lambda *_, j=jid: self.daemon.call("jobs.cancel", {"jobId": j}))
                row.add_suffix(cancel)
            grp.add(row)
        self.dl_box.append(grp)
