"""Add a Non-Steam Game dialog for Mudos Desktop (installed apps + file browser)."""

from __future__ import annotations

import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gi.repository import Adw, Gio, GLib, Gtk

from ..daemon import DaemonClient

_ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".7z")


def _is_archive(path_str: str) -> bool:
    low = path_str.lower()
    return any(low.endswith(ext) for ext in _ARCHIVE_SUFFIXES)


class AddGameDialog(Adw.Window):
    def __init__(
        self,
        parent: Gtk.Window,
        daemon: DaemonClient,
        on_added: Callable[[int], None],
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__(
            title="Add a Non-Steam Game",
            transient_for=parent,
            modal=True,
            default_width=640,
            default_height=580,
        )
        self.daemon = daemon
        self._on_added = on_added
        self._on_toast = on_toast
        self._apps: list[dict[str, Any]] = []
        self._checks: list[tuple[Gtk.CheckButton, dict[str, Any]]] = []
        self._rows: list[Adw.ActionRow] = []

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        toolbar.add_top_bar(header)

        # ---- Tab 1: Installed Apps ----------------------------------------
        apps_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                           margin_top=14, margin_bottom=14, margin_start=16, margin_end=16)
        self.app_search = Gtk.SearchEntry(placeholder_text="Filter installed applications…")
        self.app_search.connect("search-changed", lambda *_: self._filter_apps())
        apps_box.append(self.app_search)

        self.app_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.app_status = Gtk.Label(label="Loading installed applications…", wrap=True)
        apps_box.append(self.app_status)
        self.app_list.add_css_class("boxed-list")
        app_scroll = Gtk.ScrolledWindow(vexpand=True, child=self.app_list)
        apps_box.append(app_scroll)

        app_footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())
        browse_btn = Gtk.Button(label="Browse Executable…")
        browse_btn.connect("clicked", lambda *_: self.stack.set_visible_child_name("browse"))
        app_footer.append(browse_btn)
        self.add_selected_btn = Gtk.Button(label="Add Selected")
        self.add_selected_btn.add_css_class("suggested-action")
        self.add_selected_btn.set_sensitive(False)
        self.add_selected_btn.connect("clicked", lambda *_: self._add_selected_apps())
        app_footer.append(cancel_btn)
        app_footer.append(self.add_selected_btn)
        apps_box.append(app_footer)

        self.stack.add_titled(apps_box, "apps", "Installed Apps")

        # ---- Tab 2: Browse Executable -------------------------------------
        browse_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                             margin_top=18, margin_bottom=18, margin_start=20, margin_end=20)
        browse_group = Adw.PreferencesGroup(
            title="Executable or Installer",
            description="Choose a Linux binary, AppImage, script, Windows .exe, or archive.",
        )
        self.path_entry = Adw.EntryRow(title="File path")
        pick_btn = Gtk.Button(label="Browse…", valign=Gtk.Align.CENTER)
        pick_btn.connect("clicked", lambda *_: self._choose_file())
        self.path_entry.add_suffix(pick_btn)
        browse_group.add(self.path_entry)

        self.title_entry = Adw.EntryRow(title="Title")
        browse_group.add(self.title_entry)

        self.platform_row = Adw.ComboRow(
            title="Platform",
            model=Gtk.StringList.new(["Auto-detect", "Linux", "Windows (Proton)"]),
        )
        browse_group.add(self.platform_row)

        self.args_entry = Adw.EntryRow(title="Launch arguments")
        browse_group.add(self.args_entry)

        self.cwd_entry = Adw.EntryRow(title="Working directory")
        browse_group.add(self.cwd_entry)

        self.link_switch = Adw.SwitchRow(
            title="Link in place (don't copy files)",
            subtitle="Runs the executable from its current folder. Turn off to import/copy into Mudos.",
            active=True,
        )
        browse_group.add(self.link_switch)
        browse_box.append(browse_group)

        spacer = Gtk.Box(vexpand=True)
        browse_box.append(spacer)

        browse_footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn2 = Gtk.Button(label="Cancel")
        cancel_btn2.connect("clicked", lambda *_: self.close())
        self.add_browse_btn = Gtk.Button(label="Add to Library")
        self.add_browse_btn.add_css_class("suggested-action")
        self.add_browse_btn.set_sensitive(False)
        self.add_browse_btn.connect("clicked", lambda *_: self._add_browsed())
        browse_footer.append(cancel_btn2)
        browse_footer.append(self.add_browse_btn)
        browse_box.append(browse_footer)

        self.path_entry.connect("changed", self._path_changed)
        self.stack.add_titled(browse_box, "browse", "Browse Executable")
        toolbar.set_content(self.stack)
        self.set_content(toolbar)

        self._load_apps()

    def _load_apps(self) -> None:
        self.daemon.call(
            "local.desktopApps",
            {},
            self._on_apps_loaded,
        )

    def _on_apps_loaded(self, res: Any, err: str | None) -> bool:
        if err:
            self.app_status.set_text(f"Could not list installed apps: {err}. Browse for an executable instead.")
            return False
        self._apps = list(res or [])
        if not self._apps:
            self.app_status.set_text("No installed applications found. Browse for an executable instead.")
            return False
        self.app_list.set_filter_func(self._matches_search)
        for app in self._apps:
            name = str(app.get("name") or "")
            exe = str(app.get("exe") or "")
            row = Adw.ActionRow(
                title=name, use_markup=False,
                subtitle=f"Game · {exe}" if app.get("isGame") else exe,
            )
            chk = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            chk.connect("toggled", lambda *_: self._update_selected_count())
            row.add_prefix(chk)
            row.set_activatable_widget(chk)
            self._checks.append((chk, app))
            self._rows.append(row)
            self.app_list.append(row)
        self._filter_apps()
        return False

    def _filter_apps(self) -> None:
        if self._rows:
            self.app_list.invalidate_filter()
            self.app_status.set_text("No applications match your search.")
            self.app_status.set_visible(not any(self._matches_search(row) for row in self._rows))

    def _matches_search(self, row: Adw.ActionRow) -> bool:
        needle = self.app_search.get_text().strip().casefold()
        return needle in row.get_title().casefold() or needle in row.get_subtitle().casefold()

    def _update_selected_count(self) -> None:
        count = sum(1 for chk, _ in self._checks if chk.get_active())
        self.add_selected_btn.set_sensitive(count > 0)
        self.add_selected_btn.set_label(f"Add Selected ({count})" if count else "Add Selected")

    def _add_selected_apps(self) -> None:
        chosen = [app for chk, app in self._checks if chk.get_active()]
        if not chosen:
            return
        self.add_selected_btn.set_sensitive(False)
        pending = len(chosen)
        added = 0

        def _done(_res: Any, err: str | None) -> bool:
            nonlocal pending, added
            pending -= 1
            if err:
                self._on_toast(f"Could not add shortcut: {err}")
            else:
                added += 1
            if pending <= 0:
                if added:
                    self._on_added(added)
                    self._on_toast(f"Added {added} game{'s' if added != 1 else ''} to Library.")
                self.close()
            return False

        for app in chosen:
            params = {
                "title": str(app.get("name") or ""),
                "exe": str(app.get("exe") or ""),
                "args": list(app.get("args") or []),
                "workingDir": str(app.get("workingDir") or ""),
                "icon": str(app.get("icon") or ""),
            }
            self.daemon.call("local.addShortcut", params, _done)

    def _choose_file(self) -> None:
        dialog = Gtk.FileDialog(title="Choose Game Executable or Installer")

        def _on_open(dlg: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
            try:
                gfile = dlg.open_finish(result)
            except GLib.Error:
                return
            path = gfile.get_path() if gfile else None
            if not path:
                return
            self.path_entry.set_text(path)

        dialog.open(self, None, _on_open)

    def _path_changed(self, entry: Adw.EntryRow) -> None:
        path = Path(entry.get_text().strip()).expanduser()
        valid = path.is_absolute() and path.is_file()
        self.add_browse_btn.set_sensitive(valid)
        if valid:
            self.link_switch.set_active(not _is_archive(str(path)))

    def _add_browsed(self) -> None:
        path = Path(self.path_entry.get_text().strip()).expanduser()
        if not path.is_absolute() or not path.is_file():
            self.add_browse_btn.set_sensitive(False)
            return
        title = self.title_entry.get_text().strip() or path.stem
        self.add_browse_btn.set_sensitive(False)
        if self.link_switch.get_active():
            plat_idx = self.platform_row.get_selected()
            platform = "" if plat_idx == 0 else ("linux" if plat_idx == 1 else "windows")
            raw_args = self.args_entry.get_text().strip()
            try:
                args = shlex.split(raw_args) if raw_args else []
            except ValueError as err:
                self._on_toast(f"Invalid launch arguments: {err}")
                self.add_browse_btn.set_sensitive(True)
                return
            params = {
                "title": title,
                "exe": str(path),
                "platform": platform,
                "args": args,
                "workingDir": self.cwd_entry.get_text().strip(),
            }
            self.daemon.call(
                "local.addShortcut",
                params,
                self._on_added_one,
            )
        else:
            try:
                rel = str(path.resolve().relative_to(Path.home().resolve()))
            except ValueError:
                self._on_toast("To copy a file, choose one in your home folder or link it in place.")
                self.add_browse_btn.set_sensitive(True)
                return
            self.daemon.call(
                "local.importPath",
                {"source": "home", "path": rel, "title": title},
                self._on_added_one,
            )

    def _on_added_one(self, _res: Any, err: str | None) -> bool:
        if err:
            self._on_toast(f"Could not add game: {err}")
            self.add_browse_btn.set_sensitive(True)
            return False
        self._on_added(1)
        self._on_toast("Added game to Library.")
        self.close()
        return False
