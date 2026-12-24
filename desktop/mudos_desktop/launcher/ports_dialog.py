"""PC Port / Recompilation detail dialog with native desktop file/folder picker."""

from __future__ import annotations

from typing import Any, Callable

from gi.repository import Adw, Gio, Gtk

from ..daemon import DaemonClient
from ..feedback import press


class PortDetailDialog(Adw.Dialog):
    def __init__(
        self,
        parent: Gtk.Window,
        daemon: DaemonClient,
        card: dict[str, Any],
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.parent_win = parent
        self.daemon = daemon
        self.card = card
        self.port = card.get("port") or {}
        self.slug = str(self.port.get("slug") or "")
        self.on_toast = on_toast
        self.info: dict[str, Any] | None = None

        self.set_title(str(card.get("title") or "Native Port"))
        self.set_content_width(620)
        self.set_content_height(520)

        root = Adw.ToolbarView()
        root.add_top_bar(Adw.HeaderBar())

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                            margin_top=16, margin_bottom=24, margin_start=24, margin_end=24)

        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        des = str(self.port.get("designation") or "Native Port")
        sub = str(self.port.get("subheading") or "")
        badge = Gtk.Label(label=des.upper(), xalign=0)
        badge.add_css_class("caption-heading")
        badge.add_css_class("accent")
        title = Gtk.Label(label=str(card.get("title") or ""), xalign=0, wrap=True)
        title.add_css_class("title-2")
        head.append(badge)
        head.append(title)
        if sub:
            sub_lbl = Gtk.Label(label=sub, xalign=0, wrap=True)
            sub_lbl.add_css_class("dim-label")
            head.append(sub_lbl)
        self.body.append(head)

        self.desc_lbl = Gtk.Label(label="Loading port details…", xalign=0, wrap=True)
        self.body.append(self.desc_lbl)

        self.action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.body.append(self.action_box)

        self.needs_group = Adw.PreferencesGroup(title="Required Game Copy / Files")
        self.body.append(self.needs_group)

        scroll.set_child(self.body)
        root.set_content(scroll)
        self.set_child(root)

        self._load()

    def _load(self) -> None:
        self.daemon.call("ports.detail", {"slug": self.slug}, self._on_loaded)

    def _clear_box(self, box: Gtk.Box) -> None:
        while child := box.get_first_child():
            box.remove(child)

    def _on_loaded(self, r, err) -> None:
        if err or not r:
            self.desc_lbl.set_label(err or "Could not load port details.")
            return
        self.info = r
        self.desc_lbl.set_label(str(r.get("description") or "Community native port / recompilation."))
        self._clear_box(self.action_box)

        needs = r.get("needs") or []
        missing = [n for n in needs if n.get("state") == "missing"]

        if r.get("noBuild"):
            self.desc_lbl.set_label(f"{self.desc_lbl.get_label()}\n\nNote: {r['noBuild']}")
        elif missing:
            pick_file = Gtk.Button(label="Choose ROM / Game File…")
            pick_file.add_css_class("suggested-action")
            pick_file.add_css_class("pill")
            pick_file.connect("clicked", lambda *_: self._pick_local(folder=False))
            self.action_box.append(pick_file)

            if r.get("how") == "send":
                pick_dir = Gtk.Button(label="Choose Game Folder…")
                pick_dir.add_css_class("pill")
                pick_dir.connect("clicked", lambda *_: self._pick_local(folder=True))
                self.action_box.append(pick_dir)
        else:
            inst = Gtk.Button(label="Install Port")
            inst.add_css_class("suggested-action")
            inst.add_css_class("pill")
            inst.connect("clicked", lambda b: self._install(b))
            self.action_box.append(inst)

        # Rebuild needs group rows cleanly
        new_group = Adw.PreferencesGroup(title="Required Game Copy / Files")
        state_labels = {
            "console": "Ready on this computer",
            "romm": "Available on your RomM server",
            "owned": "Owned in your PC store library",
            "supplied": "Ready",
            "missing": "Not supplied yet — select your copy above",
            "unowned": "Not found in your PC libraries",
        }
        for n in needs:
            row = Adw.ActionRow(
                title=str(n.get("label") or "Game files"),
                subtitle=state_labels.get(str(n.get("state") or ""), str(n.get("state") or "")),
            )
            ok = n.get("state") not in ("missing", "unowned")
            icon = Gtk.Image.new_from_icon_name("emblem-ok-symbolic" if ok else "dialog-warning-symbolic")
            row.add_prefix(icon)
            new_group.add(row)
        self.body.remove(self.needs_group)
        self.needs_group = new_group
        self.body.append(self.needs_group)

    def _pick_local(self, *, folder: bool) -> None:
        dialog = Gtk.FileDialog(title="Select game folder" if folder else "Select game ROM / archive")

        def on_done(dlg, res) -> None:
            try:
                f: Gio.File = dlg.select_folder_finish(res) if folder else dlg.open_finish(res)
            except Exception:  # noqa: BLE001
                return
            path = f.get_path() if f else ""
            if not path:
                return
            self.on_toast("Verifying game copy…")
            self.action_box.set_sensitive(False)
            self.daemon.call("ports.supplyFile", {"slug": self.slug, "path": path}, self._on_supplied)

        if folder:
            dialog.select_folder(self.parent_win, None, on_done)
        else:
            dialog.open(self.parent_win, None, on_done)

    def _on_supplied(self, r, err) -> None:
        self.action_box.set_sensitive(True)
        if err:
            self.on_toast(f"Rejected: {err}")
            return
        self.on_toast(f"Accepted: {(r or {}).get('name', 'file')}")
        self._load()

    def _install(self, btn: Gtk.Button) -> None:
        back = press(btn, "Installing…")

        def done(_r, err) -> None:
            self.on_toast(err or f"Installing {self.card.get('title')}…")
            if err:
                back()
            else:
                self.close()
        self.daemon.call("ports.install", {"slug": self.slug}, done)
