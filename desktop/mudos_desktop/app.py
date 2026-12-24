"""Main Adw.Application managing WelcomeWindow, OnboardingWindow, LauncherWindow, and UsbCreatorWindow."""

from __future__ import annotations

import argparse
import gc
import logging
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from .config import load_prefs, save_prefs
from .daemon import DaemonClient
from .dialogs import watch_game_links
from .launcher.cards import install_css
from .launcher.window import LauncherWindow
from .onboarding import OnboardingWindow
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
        header.set_title_widget(
            Adw.WindowTitle(title="Mudos USB Stick Creator", subtitle="PC, BC-250, Handheld OS Installer")
        )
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
        self.toast_overlay.add_toast(Adw.Toast(title=str(text), timeout=4, use_markup=False))


class MudosDesktopApp(Adw.Application):
    def __init__(self, force_mode: str = "") -> None:
        super().__init__(
            application_id="uk.cleanshirt.MudosDesktop",
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self.force_mode = force_mode
        self.daemon: DaemonClient | None = None
        self.main_win: Gtk.Window | None = None

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        install_css()

    def _ensure_daemon(self) -> DaemonClient:
        if self.daemon is None:
            self.daemon = DaemonClient()
            # Battle.net's runtime sign-in (its Wine browser is Mudos's on
            # Desktop) opens in Mudos's own window; other links in the browser.
            watch_game_links(self.daemon, lambda: self.get_active_window() or self.main_win, self._toast)
            self.daemon.start()
        return self.daemon

    def _toast(self, text: str) -> None:
        win = self.get_active_window() or self.main_win
        if win is not None and hasattr(win, "toast"):
            win.toast(text)

    def do_activate(self) -> None:
        if self.main_win and self.main_win.get_visible():
            self.main_win.present()
            return
        prefs = load_prefs()
        if self.force_mode == "onboarding":
            self._open_onboarding()
            return
        mode = self.force_mode or str(prefs.get("mode") or "")
        if not mode:
            win = WelcomeWindow(self, self._on_welcome_choice)
            self.main_win = win
            win.present()
        elif mode == "usb-only":
            self._open_usb_only()
        elif not prefs.get("onboarding_done") and self.force_mode != "launcher":
            self._open_onboarding()
        else:
            self._open_launcher()

    def _on_welcome_choice(self, mode: str) -> None:
        prefs = load_prefs()
        prefs["mode"] = mode
        save_prefs(prefs)
        if mode == "usb-only":
            self._open_usb_only()
        elif not prefs.get("onboarding_done"):
            self._open_onboarding()
        else:
            self._open_launcher()

    def _open_onboarding(self) -> None:
        old = self.main_win
        daemon = self._ensure_daemon()
        win = OnboardingWindow(self, daemon, on_finish=self._finish_onboarding)
        self.main_win = win
        win.present()
        if old and old is not win:
            old.close()

    def _finish_onboarding(self) -> None:
        prefs = load_prefs()
        prefs["mode"] = "launcher"
        prefs["onboarding_done"] = True
        save_prefs(prefs)
        self._open_launcher()

    def _open_launcher(self) -> None:
        old = self.main_win
        prefs = load_prefs()
        if not self.force_mode:
            prefs["mode"] = "launcher"
            save_prefs(prefs)
        daemon = self._ensure_daemon()
        win = LauncherWindow(
            self,
            daemon,
            on_switch_usb_only=self._switch_to_usb_only,
            on_run_onboarding=self._open_onboarding,
        )
        self.main_win = win
        win.present()
        if old and old is not win:
            old.close()

    def _open_usb_only(self) -> None:
        old = self.main_win
        prefs = load_prefs()
        open_target = self._open_launcher if prefs.get("onboarding_done") else self._open_onboarding
        win = UsbCreatorWindow(self, on_open_launcher=open_target)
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
        from .usb_creator.accounts import wipe_all
        wipe_all()
        Adw.Application.do_shutdown(self)


GC_INTERVAL_S = 5


def collect_cycles_on_main_thread() -> None:
    """Python's automatic cycle collector runs on whichever thread happens to
    allocate. Run on a worker (the USB stick's account encryption, a drive
    scan), it freed a closed sign-in window's WebKit view, and WebKit aborts
    when an object of its main thread is destroyed on another (UAT
    2026-12-22: Mudos Desktop died at "Encrypting your accounts…"). So the
    automatic collector is off and cycles are collected here, on the main
    loop, every few seconds."""
    gc.disable()

    def collect() -> bool:
        gc.collect()
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add_seconds(GC_INTERVAL_S, collect)


def main(argv: list[str] | None = None) -> int:
    # MUDOS_DESKTOP_DEBUG=1: the app's own INFO logs (sign-in windows, links)
    # on stderr, for UAT. URLs are logged without their query (it holds tokens).
    logging.basicConfig(
        level=logging.INFO if os.environ.get("MUDOS_DESKTOP_DEBUG") else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(prog="mudos-desktop")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--usb-creator",
        action="store_true",
        help="Open directly in standalone USB Stick Creator mode",
    )
    group.add_argument(
        "--launcher",
        action="store_true",
        help="Open directly in Mudos Game Launcher mode",
    )
    group.add_argument(
        "--onboarding",
        action="store_true",
        help="Open the guided Mudos Desktop setup wizard",
    )
    args, remaining = parser.parse_known_args(argv)
    force = (
        "usb-only"
        if args.usb_creator
        else ("onboarding" if args.onboarding else ("launcher" if args.launcher else ""))
    )
    app = MudosDesktopApp(force_mode=force)
    collect_cycles_on_main_thread()
    return app.run([sys.argv[0], *remaining])
