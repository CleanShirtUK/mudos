"""First-run welcome chooser: Full Mudos Launcher vs. USB Stick Creator Only."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from gi.repository import Adw, Gtk

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _brand_icon(filename: str, fallback: str, size: int) -> Gtk.Image:
    path = ASSETS_DIR / filename
    if path.is_file():
        img = Gtk.Image.new_from_file(str(path))
    else:
        img = Gtk.Image.new_from_icon_name(fallback)
        img.add_css_class("accent")
    img.set_pixel_size(size)
    return img


class WelcomeWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, on_choice: Callable[[str], None]) -> None:
        super().__init__(application=app, title="Welcome to Mudos")
        self.set_default_size(680, 500)
        self.set_resizable(False)
        self._on_choice = on_choice

        root = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_title(False)
        root.add_top_bar(header)

        clamp = Adw.Clamp(maximum_size=560)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                      margin_top=16, margin_bottom=36, margin_start=24, margin_end=24)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        icon = _brand_icon("welcome-mark.svg", "input-gaming-symbolic", 72)
        title = Gtk.Label(label="Welcome to Mudos")
        title.add_css_class("title-1")
        subtitle = Gtk.Label(
            label="Use Mudos as your unified Linux game launcher, or skip straight to creating "
                  "a bootable Mudos OS USB stick for a PC, BC-250, or Handheld.",
            wrap=True, justify=Gtk.Justification.CENTER,
        )
        subtitle.add_css_class("dim-label")
        hero.append(icon)
        hero.append(title)
        hero.append(subtitle)
        box.append(hero)

        group = Adw.PreferencesGroup()

        row_launcher = Adw.ActionRow(
            title="Set Up Mudos Game Launcher",
            subtitle="Guided setup for Steam, Epic, GOG, artwork keys, RomM, Emulators, PC Ports/Recomps, and LSFG-VK "
                     "(includes USB Stick Creator inside Tools).",
            activatable=True,
        )
        row_launcher.add_prefix(_brand_icon("welcome-mark.svg", "applications-games-symbolic", 28))
        row_launcher.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row_launcher.connect("activated", lambda *_: self._pick("launcher"))
        group.add(row_launcher)

        row_usb = Adw.ActionRow(
            title="USB Stick Creator Only",
            subtitle="Skip setting up the desktop launcher — go straight to choosing a Mudos OS build, "
                     "entering optional setup keys, and flashing a bootable USB drive.",
            activatable=True,
        )
        row_usb.add_prefix(_brand_icon("usb-creator-mark.svg", "drive-removable-media-symbolic", 28))
        row_usb.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row_usb.connect("activated", lambda *_: self._pick("usb-only"))
        group.add(row_usb)

        box.append(group)

        note = Gtk.Label(
            label="You can switch modes at any time from the menu or run `mudos-desktop --usb-creator` directly.",
            wrap=True, justify=Gtk.Justification.CENTER,
        )
        note.add_css_class("caption")
        note.add_css_class("dim-label")
        box.append(note)

        clamp.set_child(box)
        root.set_content(clamp)
        self.set_content(root)

    def _pick(self, mode: str) -> None:
        self._on_choice(mode)
