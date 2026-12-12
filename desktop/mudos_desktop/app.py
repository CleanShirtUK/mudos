"""Main Adw.Application managing LauncherWindow, standalone UsbCreatorWindow, and WelcomeWindow."""

from __future__ import annotations

import argparse
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk

from .config import load_prefs, save_prefs
from .daemon import DaemonClient
from .launcher.cards import install_css
from .launcher.window import LauncherWindow
from .usb_creator.view import UsbCreatorView
from .welcome import WelcomeWindow


class UsbCreatorWindow(Adw.ApplicationWindow):
    """Standalone USB Stick Creator window (zero launcher setup required)."""

    def __init__(self, app: Adw.Application, on_open_launcher) -> None:
        super().__init__(application=app, title="Mudos USB Stick Creator")
        self.set_default_size(840, 760)
        self._on_open_launcher = on_open_launcher

        self.toast_overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title="Mudos USB Stick Creator",
                                                subtitle="PC · BC-250 · Handheld OS Installer"))
        menu = Gio.Menu()
        menu.append("Open Mudos Game Launcher", "win.open_launcher")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu))
        act = Gio.SimpleAction.new("open_launcher", None)
        act.connect("activate", lambda *_: self._on_open_launcher())
        self.add_action(act)
        toolbar.add_top_bar(header)

        view = UsbCreatorView(self, daemon=None, on_toast=self.toast)
        toolbar.set_content(view)
        self.toast_overlay.set_child(toolbar)
        self.set_content(self.toast_overlay)

    def toast(self, text: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=text, timeout=4))


class MudosDesktopApp(Adw.Application):
    def __init__(self, force_mode: str = "") -> None:
        super().__init__(application_id="uk.cleanshirt.MudosDesktop",
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.force_mode = force_mode
        self.daemon: DaemonClient | None = None
        self.main_win: Gtk.Window | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        install_css()

    def do_activate(self) -> None:
        if self.main_win and self.main_win.get_visible():
            self.main_win.present()
            return
        prefs = load_prefs()
        mode = self.force_mode or str(prefs.get("mode") or "")
        if not mode:
            win = WelcomeWindow(self, self._on_welcome_choice)
            self.main_win = win
            win.present()
        elif mode == "usb-only":
            self._open_usb_only()
        else:
            self._open_launcher()

    def _on_welcome_choice(self, mode: str) -> None:
        prefs = load_prefs()
        prefs["mode"] = mode
        save_prefs(prefs)
        if mode == "usb-only":
            self._open_usb_only()
        else:
            self._open_launcher()

    def _open_launcher(self) -> None:
        old = self.main_win
        prefs = load_prefs()
        if not self.force_mode:
            prefs["mode"] = "launcher"
            save_prefs(prefs)
        if self.daemon is None:
            self.daemon = DaemonClient()
            self.daemon.start()
        win = LauncherWindow(self, self.daemon, on_switch_usb_only=self._switch_to_usb_only)
        self.main_win = win
        win.present()
        if old and old is not win:
            old.close()

    def _open_usb_only(self) -> None:
        old = self.main_win
        win = UsbCreatorWindow(self, on_open_launcher=self._open_launcher)
        self.main_win = win
        win.present()
        if old and old is not win:
            old.close()

    def _switch_to_usb_only(self) -> None:
        prefs = load_prefs()
        prefs["mode"] = "usb-only"
        save_prefs(prefs)
        self._open_usb_only()

    def do_shutdown(self) -> None:
        if self.daemon is not None:
            self.daemon.stop()
        Adw.Application.do_shutdown(self)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mudos-desktop")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--usb-creator", action="store_true",
                       help="Open directly in standalone USB Stick Creator mode")
    group.add_argument("--launcher", action="store_true",
                       help="Open directly in Mudos Game Launcher mode")
    args, remaining = parser.parse_known_args(argv)
    force = "usb-only" if args.usb_creator else ("launcher" if args.launcher else "")
    app = MudosDesktopApp(force_mode=force)
    return app.run([sys.argv[0], *remaining])
