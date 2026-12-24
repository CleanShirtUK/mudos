"""Native Mudos Desktop Guide Overlay & Steam Guide-button hijack suppressor (#11)."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from gi.repository import Adw, Gdk, Gtk

from ..daemon import DaemonClient
from ..feedback import Setting, press

log = logging.getLogger("mudos-desktop.guide")

PERF_NAMES = ["Off", "FPS", "Compact", "Detailed", "Full"]


def suppress_steam_guide_hijack(disable_steam_guide: bool = True) -> int:
    """Set Steam's `GuideButtonFocusesSteam` setting in localconfig.vdf files so pressing
    the controller Guide button doesn't open Steam Big Picture while Mudos Desktop is active.
    Returns the number of VDF files updated."""
    steam_roots = [
        Path.home() / ".local/share/Steam",
        Path.home() / ".steam/steam",
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ]
    val = "0" if disable_steam_guide else "1"
    updated = 0
    for root in steam_roots:
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        for vdf in userdata.glob("*/config/localconfig.vdf"):
            try:
                text = vdf.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if re.search(r'"GuideButtonFocusesSteam"\s+"[01]"', text):
                new_text = re.sub(
                    r'("GuideButtonFocusesSteam"\s+)"[01]"',
                    rf'\1"{val}"',
                    text,
                )
            elif '"system"' in text:
                new_text = text.replace('"system"\n\t{', f'"system"\n\t{{\n\t\t"GuideButtonFocusesSteam"\t\t"{val}"', 1)
            else:
                continue
            if new_text != text:
                try:
                    vdf.write_text(new_text, encoding="utf-8")
                    updated += 1
                except OSError as err:
                    log.warning("could not update %s: %s", vdf, err)
    return updated


class GuideOverlayWindow(Adw.Window):
    """Controller & keyboard-navigable Mudos Desktop Guide Overlay."""

    def __init__(
        self,
        parent_win: Gtk.Window,
        daemon: DaemonClient,
        running_game: dict[str, Any] | None,
        on_toast: Callable[[str], None],
    ) -> None:
        super().__init__(
            transient_for=parent_win,
            modal=True,
            title="Mudos Guide",
            default_width=460,
            default_height=540,
        )
        self.daemon = daemon
        self.running = running_game or {}
        self.on_toast = on_toast

        # Escape closes overlay cleanly
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_key)
        self.add_controller(key_ctrl)

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        tv.add_top_bar(hb)

        page = Adw.PreferencesPage()

        # Game header + Resume / Quit
        title = str(self.running.get("title") or self.running.get("gameId") or "Mudos Desktop")
        game_grp = Adw.PreferencesGroup(title="Quick Controls", description=f"Active: {title}")

        resume_btn = Gtk.Button(label="Resume Game" if self.running else "Close Overlay")
        resume_btn.add_css_class("suggested-action")
        resume_btn.add_css_class("pill")
        resume_btn.connect("clicked", lambda *_: self.close())
        resume_row = Adw.ActionRow(title="Return to Game" if self.running else "Return to Mudos")
        resume_row.add_suffix(resume_btn)
        game_grp.add(resume_row)

        if self.running:
            quit_btn = Gtk.Button(label="Quit Game")
            quit_btn.add_css_class("destructive-action")
            quit_btn.add_css_class("pill")
            quit_btn.connect("clicked", lambda b: self._quit_game(b))
            quit_row = Adw.ActionRow(title="Stop Active Game", subtitle="Ends the game scope cleanly and syncs saves")
            quit_row.add_suffix(quit_btn)
            game_grp.add(quit_row)
        page.add(game_grp)

        # Quick settings (MangoHud, LSFG-VK, Volume)
        qs_grp = Adw.PreferencesGroup(title="In-Game Quick Settings")

        self.po_combo = Adw.ComboRow(title="Performance Overlay (MangoHud)", model=Gtk.StringList.new(PERF_NAMES))
        self._po = Setting(self.po_combo, "selected", self._send_po)
        qs_grp.add(self.po_combo)

        self.fg_switch = Adw.SwitchRow(title="Frame Generation (LSFG-VK) for This Game", subtitle="Applies on next launch")
        self._fg = Setting(self.fg_switch, "active", self._send_fg)
        qs_grp.add(self.fg_switch)

        vol_row = Adw.ActionRow(title="Audio Volume")
        vol_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6, valign=Gtk.Align.CENTER)
        v_down = Gtk.Button(icon_name="audio-volume-low-symbolic", tooltip_text="Volume -10%")
        v_down.connect("clicked", lambda *_: self._adjust_volume("10%-"))
        v_mute = Gtk.Button(icon_name="audio-volume-muted-symbolic", tooltip_text="Toggle Mute")
        v_mute.connect("clicked", lambda *_: self._toggle_mute())
        v_up = Gtk.Button(icon_name="audio-volume-high-symbolic", tooltip_text="Volume +10%")
        v_up.connect("clicked", lambda *_: self._adjust_volume("10%+"))
        for b in (v_down, v_mute, v_up):
            vol_box.append(b)
        vol_row.add_suffix(vol_box)
        qs_grp.add(vol_row)
        page.add(qs_grp)

        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=page)
        tv.set_content(sc)
        self.set_content(tv)

        self._load_state()

    def _on_key(self, _ctrl, keyval: int, _keycode: int, _state) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def _load_state(self) -> None:
        self.daemon.call("perfoverlay.status", {}, self._on_po_status)
        if game_id := str(self.running.get("gameId") or ""):
            self.daemon.call("framegen.game", {"gameId": game_id}, self._on_fg_status)

    def _on_po_status(self, r, err) -> None:
        if err or not r:
            return
        self._po.show(max(0, min(4, int(r.get("level") or 0))))

    def _on_fg_status(self, r, err) -> None:
        if err or not r:
            return
        self._fg.show(bool(r.get("enabled")))

    def _send_po(self, lvl: int, answered) -> None:
        self.daemon.call("perfoverlay.set", {"level": lvl, "liveOnly": True},
                         lambda _r, err: (answered(err), self.on_toast(err or f"MangoHud: {PERF_NAMES[lvl]}")))

    def _send_fg(self, on: bool, answered) -> None:
        # This game only (B34): there is no console-wide on.
        if game_id := str(self.running.get("gameId") or ""):
            self.daemon.call("framegen.setGame", {"gameId": game_id, "mode": "on" if on else "off"},
                             lambda _r, err: (answered(err), self.on_toast(err) if err else None))
        else:
            answered("no game")     # nothing to set it for

    def _adjust_volume(self, delta: str) -> None:
        if shutil.which("wpctl"):
            subprocess.Popen(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", delta],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _toggle_mute(self) -> None:
        if shutil.which("wpctl"):
            subprocess.Popen(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _quit_game(self, btn: Gtk.Button) -> None:
        back = press(btn, "Stopping…")

        def done(_r, err) -> None:
            self.on_toast(err or "Stopping game…")
            if err:
                back()
            else:
                self.close()
        self.daemon.call("library.quit", {}, done)
