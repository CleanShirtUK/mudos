"""Browse the mod store and manage an installed game's profile."""

from gi.repository import Adw, Gio, GLib, Gtk

from ..feedback import press


class ModsDialog(Adw.Dialog):
    def __init__(self, daemon, game: dict, toast) -> None:
        super().__init__(title="Mod store", content_width=600, content_height=550)
        self.daemon = daemon
        self.game = game
        self.toast = toast

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        self.page = Adw.PreferencesPage()
        toolbar.set_content(self.page)
        self.set_child(toolbar)

        self.catalogue = Adw.PreferencesGroup(title=game["title"])
        self.search = Gtk.SearchEntry(placeholder_text="Search mods…", width_chars=24)
        self.search.connect("search-changed", lambda *_: self._browse())
        self.catalogue.set_header_suffix(self.search)
        self.page.add(self.catalogue)
        self.results = []

        self.profile = Adw.PreferencesGroup(
            title="Installed mods",
            description="When mods replace the same file, the one lower in the list takes priority.",
        )
        self.page.add(self.profile)

        self.actions = Adw.PreferencesGroup(
            description="Enable an imported mod to use it on the next launch.",
        )
        self.import_row = Adw.ButtonRow(title="Import mod file…")
        self.import_row.connect("activated", self._pick_archive)
        self.actions.add(self.import_row)
        self.page.add(self.actions)
        self.rows = []
        self.extensions = [".zip"]
        self.daemon.on_notification(self._notification)
        self.connect("closed", lambda *_: self.daemon.off_notification(self._notification))
        self._call("status")
        self._browse()

    def _notification(self, method, params) -> None:
        if (method == "job.changed" and params.get("gameId") == "mods:" + self.game["id"]
                and params.get("state") in {"done", "failed", "cancelled"}):
            self._call("status")
            self._browse()

    def _browse(self) -> None:
        query = self.search.get_text()
        self._replace_results([Adw.ActionRow(title="Looking for mods…")])

        def ready(results, error):
            if self.search.get_text() != query:
                return
            if error:
                row = Adw.ButtonRow(title="Retry catalogue")
                row.connect("activated", lambda *_: self._browse())
                self._replace_results([row])
                self.toast(error)
                return
            rows = [self._catalogue_row(mod) for mod in results]
            self._replace_results(rows or [Adw.ActionRow(title="No catalogue mods found")])

        self.daemon.call("mods.catalogue", {"gameId": self.game["id"], "query": query}, ready)

    def _replace_results(self, rows) -> None:
        for row in self.results:
            self.catalogue.remove(row)
        self.results = rows
        for row in rows:
            self.catalogue.add(row)

    def _catalogue_row(self, mod):
        subtitle = ", ".join(text for text in (mod.get("author"), mod.get("source")) if text)
        row = Adw.ActionRow(title=mod["name"], subtitle=subtitle, use_markup=False)
        ready = mod.get("installed") and (not mod["version"] or mod["installed"] == mod["version"])
        if mod.get("chooseFile"):
            label = "Choose file"
        elif ready:
            label = "Installed"
        else:
            label = "Update" if mod.get("installed") else "Install"
        button = Gtk.Button(label=label, valign=Gtk.Align.CENTER, sensitive=not ready)
        button.connect("clicked", lambda b: self._pick_mod_file(mod, b))
        row.add_suffix(button)
        return row

    def _pick_mod_file(self, mod, button) -> None:
        if not mod.get("chooseFile"):
            self._confirm_install(mod, button)
            return
        back = press(button, "Looking…")

        def ready(files, error):
            back()
            if error or not files:
                self.toast(error or "This mod has no compatible downloads.")
                return
            selector = Adw.ComboRow(title="Download", model=Gtk.StringList.new([file["name"] for file in files]))
            group = Adw.PreferencesGroup()
            group.add(selector)
            dialog = Adw.AlertDialog(heading=mod["name"], body="Choose the file for your game version.",
                                     extra_child=group)
            dialog.add_response("cancel", "Cancel")
            dialog.add_response("install", "Install")
            dialog.set_response_appearance("install", Adw.ResponseAppearance.SUGGESTED)
            dialog.connect("response::install", lambda *_: self._install(mod, files[selector.get_selected()]["id"], button))
            dialog.present(self)

        self.daemon.call("mods.files", {"gameId": self.game["id"], "package": mod["id"]}, ready)

    def _confirm_install(self, mod, button) -> None:
        dialog = Adw.AlertDialog(heading=mod["name"], body="Download and enable this mod and its dependencies?")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("install", "Install")
        dialog.set_response_appearance("install", Adw.ResponseAppearance.SUGGESTED)
        dialog.connect("response::install", lambda *_: self._install(mod, "", button))
        dialog.present(self)

    def _install(self, mod, file_id: str, button) -> None:
        back = press(button, "Installing…")     # the list is read again when the download ends

        def queued(_data, error):
            self.toast(error or "Mod download queued")
            if error:
                back()

        self.daemon.call("mods.installPackage", {"gameId": self.game["id"], "package": mod["id"],
                                                "fileId": file_id}, queued)

    def _call(self, method: str, **args) -> None:
        self.page.set_sensitive(False)

        def ready(data, error):
            self.page.set_sensitive(True)
            if error:
                self.toast(error)
                if method == "edit":
                    self._call("status")
                return
            self._rebuild(data)

        self.daemon.call("mods." + method, {"gameId": self.game["id"], **args}, ready)

    def _pick_archive(self, _row) -> None:
        dialog = Gtk.FileDialog(title="Choose a mod file")
        mod_filter = Gtk.FileFilter()
        mod_filter.set_name("Mod files")
        for suffix in self.extensions:
            mod_filter.add_suffix(suffix.removeprefix("."))
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(mod_filter)
        dialog.set_filters(filters)

        def chosen(picker, result):
            try:
                file = picker.open_finish(result)
            except GLib.Error:
                return
            if file and file.get_path():
                self._call("import", localPath=file.get_path())

        dialog.open(self.get_root(), None, chosen)

    def _rebuild(self, state: dict) -> None:
        self.extensions = state.get("extensions", [".zip"])
        for row in self.rows:
            self.profile.remove(row)
        self.rows.clear()
        mods = state.get("mods", [])
        if not mods:
            self._add(Adw.ActionRow(title="No mods imported"))
        for index, mod in enumerate(mods):
            row = Adw.ActionRow(title=mod["name"], use_markup=False)
            enable = Gtk.Switch(active=mod["enabled"], valign=Gtk.Align.CENTER)
            enable.set_tooltip_text("Enable mod")
            enable.connect("notify::active", lambda *_args, key=mod["id"]: self._call("edit", modId=key, action="toggle"))
            row.add_suffix(enable)
            for icon, label, action, available in (
                ("go-up-symbolic", "Move up", "earlier", index > 0),
                ("go-down-symbolic", "Move down", "later", index + 1 < len(mods)),
                ("user-trash-symbolic", "Remove", "remove", True),
            ):
                button = Gtk.Button(icon_name=icon, valign=Gtk.Align.CENTER, tooltip_text=label, sensitive=available)
                button.add_css_class("flat")
                button.connect("clicked", lambda *_args, key=mod["id"], op=action: self._call("edit", modId=key, action=op))
                row.add_suffix(button)
            self._add(row)

    def _add(self, row) -> None:
        self.profile.add(row)
        self.rows.append(row)
