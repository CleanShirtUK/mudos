"""Manage an installed game's mod profile."""

from gi.repository import Adw, Gio, GLib, Gtk


class ModsDialog(Adw.Dialog):
    def __init__(self, daemon, game: dict, toast) -> None:
        super().__init__(title="Mods", content_width=550, content_height=470)
        self.daemon = daemon
        self.game = game
        self.toast = toast

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        self.page = Adw.PreferencesPage()
        toolbar.set_content(self.page)
        self.set_child(toolbar)

        self.profile = Adw.PreferencesGroup(
            title=game["title"],
            description="When mods replace the same file, the one lower in the list takes priority.",
        )
        self.page.add(self.profile)

        self.actions = Adw.PreferencesGroup(
            description="Choose a ZIP with paths relative to the game folder. Enable it to use it on the next launch.",
        )
        self.import_row = Adw.ButtonRow(title="Import ZIP…")
        self.import_row.connect("activated", self._pick_archive)
        self.actions.add(self.import_row)
        self.page.add(self.actions)
        self.rows = []
        self._call("status")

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
        dialog = Gtk.FileDialog(title="Choose a mod ZIP")
        zip_filter = Gtk.FileFilter()
        zip_filter.set_name("ZIP archives")
        zip_filter.add_suffix("zip")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(zip_filter)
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
