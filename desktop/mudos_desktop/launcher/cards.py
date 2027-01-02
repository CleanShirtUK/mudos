"""Unified 2:3 portrait game cards and formatting helpers for Mudos Desktop."""

from __future__ import annotations

import time
from typing import Any, Callable

from gi.repository import Gdk, Gtk, Pango

from ..artwork import load_texture

PROVIDER_NAMES = {
    "steam": "Steam",
    "epic": "Epic Games",
    "gog": "GOG",
    "itchio": "itch.io",
    "amazon": "Amazon Games",
    "android": "Android",
    "ea": "EA app",
    "ubisoft": "Ubisoft Connect",
    "battlenet": "Battle.net",
    "xodus": "Xbox / Game Pass",
    "flatpak": "Flathub",
    "ports": "PC Port",
    "romm": "RomM",
    "emulation": "Emulated",
    "kyty_ps5": "PS5 (Native)",
}

CARD_CSS = """
.mudos-card {
    border-radius: 14px;
    background-color: alpha(@card_bg_color, 0.92);
    border: 1px solid alpha(@borders, 0.7);
    transition: transform 150ms ease, border-color 150ms ease, box-shadow 150ms ease;
}
.mudos-card:hover {
    border-color: @accent_bg_color;
    box-shadow: 0 6px 20px alpha(black, 0.35);
}
.mudos-badge {
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
    color: white;
    background-color: @accent_bg_color;
}
.mudos-badge-good {
    background-color: #26a269;
}
.mudos-badge-warn {
    background-color: #e5a50a;
    color: #1c1c1c;
}
.mudos-badge-bad {
    background-color: #c01c28;
}
.mudos-card-caption {
    background: linear-gradient(to top, rgba(0,0,0,0.88) 0%, rgba(0,0,0,0.52) 60%, rgba(0,0,0,0.0) 100%);
    padding: 28px 10px 10px 10px;
    border-bottom-left-radius: 13px;
    border-bottom-right-radius: 13px;
}
.mudos-card-title {
    color: white;
    font-weight: 600;
    font-size: 13px;
}
.mudos-card-sub {
    color: rgba(255, 255, 255, 0.76);
    font-size: 11px;
}
.mudos-dl-pill {
    border-radius: 999px;
    min-width: 26px;
    min-height: 26px;
    background-color: rgba(12, 14, 20, 0.78);
    color: white;
    font-weight: 700;
}
.mudos-hero-scrim {
    background: linear-gradient(to top, @window_bg_color 0%, alpha(@window_bg_color, 0.45) 55%, alpha(black, 0.25) 100%);
}
"""


def install_css() -> None:
    provider = Gtk.CssProvider()
    provider.load_from_string(CARD_CSS)
    display = Gdk.Display.get_default()
    if display:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def format_source(game: dict[str, Any]) -> str:
    src = str(game.get("source") or "").strip()
    prov = PROVIDER_NAMES.get(str(game.get("provider") or ""), str(game.get("provider") or "").title())
    if src and src.lower() != prov.lower():
        return f"{prov}, {src}"
    return prov or src


def format_bytes(n: int | float) -> str:
    val = float(n or 0)
    if val <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024 or unit == "TB":
            return f"{val:.1f} {unit}" if unit in ("GB", "TB") else f"{int(val)} {unit}"
        val /= 1024.0
    return ""


def format_duration(seconds: float) -> str:
    mins = int((seconds or 0) // 60)
    if mins < 60:
        return f"{mins}m"
    hrs = mins // 60
    rem = mins % 60
    return f"{hrs}h {rem}m" if rem else f"{hrs}h"


def format_ago(ts: float) -> str:
    if not ts:
        return ""
    diff = max(0, int(time.time() - ts))
    if diff < 60:
        return "just now"
    if diff < 3600:
        return f"{diff // 60}m ago"
    if diff < 86400:
        return f"{diff // 3600}h ago"
    days = diff // 86400
    return f"{days}d ago"


class GameCardWidget(Gtk.Button):
    """Uniform 2:3 portrait game tile shared across Home, Library, Ready to Install, and Store/Ports."""

    def __init__(
        self,
        game: dict[str, Any],
        on_activate: Callable[[dict[str, Any]], None],
        *,
        badge: str = "",
        badge_tone: str = "accent",
        subheading: str = "",
        footer_right: str = "",
        width: int = 176,
        height: int = 264,
    ) -> None:
        super().__init__()
        self.game = game
        self.set_has_frame(False)
        self.add_css_class("flat")
        self.set_size_request(width, height)
        self.connect("clicked", lambda *_: on_activate(self.game))

        overlay = Gtk.Overlay()
        overlay.set_size_request(width, height)
        overlay.add_css_class("mudos-card")
        overlay.set_overflow(Gtk.Overflow.HIDDEN)

        # Fallback background box + title while cover loads
        bg = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER,
                     margin_start=12, margin_end=12)
        bg.set_size_request(width, height)
        fallback = Gtk.Label(label=str(game.get("title") or ""), wrap=True,
                             wrap_mode=Pango.WrapMode.WORD_CHAR,    # one long word widened the window
                             justify=Gtk.Justification.CENTER, max_width_chars=18)
        fallback.add_css_class("heading")
        fallback.add_css_class("dim-label")
        bg.append(fallback)

        pic = Gtk.Picture()
        pic.set_content_fit(Gtk.ContentFit.COVER)
        pic.set_can_shrink(True)
        pic.set_size_request(width, height)

        art_stack = Gtk.Overlay()
        art_stack.set_child(bg)
        art_stack.add_overlay(pic)
        overlay.set_child(art_stack)

        art = game.get("art") or {}
        url = art.get("cover") or art.get("wide") or art.get("landscape") or art.get("hero") or ""
        if url:
            def _apply_tex(tex, _pic=pic, _fb=fallback) -> bool:
                if tex is not None:
                    _pic.set_paintable(tex)
                    _fb.set_visible(False)
                return False
            load_texture(url, _apply_tex)

        # Top-left status badge ("Installed", "New", "Playing", "Drive unplugged", or Compatibility)
        compat = game.get("compat") or {}
        eff_badge = badge
        eff_tone = badge_tone
        if not eff_badge and game.get("driveDisconnected"):
            eff_badge, eff_tone = "Unplugged", "warn"
        elif not eff_badge and compat.get("label"):
            eff_badge = str(compat.get("plain") or compat["label"])   # exact rating: on the detail page
            eff_tone = str(compat.get("plainTone") or compat.get("tone") or "accent")
        if eff_badge:
            lbl = Gtk.Label(label=eff_badge, halign=Gtk.Align.START, valign=Gtk.Align.START,
                            margin_top=8, margin_start=8)
            lbl.add_css_class("mudos-badge")
            if eff_tone == "good":
                lbl.add_css_class("mudos-badge-good")
            elif eff_tone == "warn":
                lbl.add_css_class("mudos-badge-warn")
            elif eff_tone == "bad":
                lbl.add_css_class("mudos-badge-bad")
            overlay.add_overlay(lbl)

        # Top-right download indicator when not installed (library/available games)
        if game.get("installed") is False and not game.get("port"):
            dl = Gtk.Label(label="↓", halign=Gtk.Align.END, valign=Gtk.Align.START,
                           margin_top=8, margin_end=8)
            dl.add_css_class("mudos-dl-pill")
            overlay.add_overlay(dl)

        # Bottom caption gradient with title + subheading/source
        caption = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                          valign=Gtk.Align.END, hexpand=True)
        caption.add_css_class("mudos-card-caption")
        title_lbl = Gtk.Label(
            label=str(game.get("title") or ""),
            xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=20,
        )
        title_lbl.add_css_class("mudos-card-title")
        caption.append(title_lbl)

        sub_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sub_text = subheading or str(game.get("subheading") or "") or format_source(game)
        if sub_text:
            sub_lbl = Gtk.Label(
                label=sub_text, xalign=0, hexpand=True,
                ellipsize=Pango.EllipsizeMode.END, max_width_chars=20,
            )
            sub_lbl.add_css_class("mudos-card-sub")
            sub_row.append(sub_lbl)
        if footer_right:
            fr = Gtk.Label(label=footer_right, xalign=1)
            fr.add_css_class("mudos-card-sub")
            sub_row.append(fr)
        caption.append(sub_row)
        overlay.add_overlay(caption)

        self.set_child(overlay)
