"""Centralised URLs, micro-instructions, and browser-open helpers for obtaining keys & accounts."""

from __future__ import annotations

import webbrowser
from dataclasses import dataclass

from gi.repository import Gtk


@dataclass(frozen=True)
class KeyGuide:
    id: str
    title: str
    url: str
    button_label: str
    steps: str


KEY_GUIDES: dict[str, KeyGuide] = {
    "steam_apikey": KeyGuide(
        id="steam_apikey",
        title="Steam Web API Key",
        url="https://steamcommunity.com/dev/apikey",
        button_label="Get Steam API Key",
        steps="Sign in at Steam, enter any domain name (for example localhost), and copy the generated key. "
              "Only needed to browse your uninstalled Steam backlog — installed games already appear automatically.",
    ),
    "steam_privacy": KeyGuide(
        id="steam_privacy",
        title="Steam Game Details Privacy",
        url="https://steamcommunity.com/my/edit/settings",
        button_label="Steam Privacy Settings",
        steps="Set 'Game details' to Public so Steam's Web API can return your owned games list.",
    ),
    "sgdb": KeyGuide(
        id="sgdb",
        title="SteamGridDB API Key",
        url="https://www.steamgriddb.com/profile/preferences/api",
        button_label="Open SteamGridDB API",
        steps="Sign in with Steam on steamgriddb.com, open Preferences › API, click Generate API Key, and paste it here. "
              "Provides high-resolution 2:3 box art, hero banners, and logos for every store and emulator.",
    ),
    "igdb": KeyGuide(
        id="igdb",
        title="IGDB (via Twitch Developer Console)",
        url="https://dev.twitch.tv/console/apps",
        button_label="Open Twitch Dev Console",
        steps="Sign in with Twitch › Register Your Application (any name, OAuth Redirect URL http://localhost, "
              "Category: Application Integration) › open Manage › copy the Client ID and click New Secret.",
    ),
    "retroachievements": KeyGuide(
        id="retroachievements",
        title="RetroAchievements Web API Key",
        url="https://retroachievements.org/settings",
        button_label="Open RetroAchievements Settings",
        steps="Open retroachievements.org › Settings › Keys and copy your Web API Key. "
              "Your password is only used once to sign emulators in and is never stored.",
    ),
    "romm": KeyGuide(
        id="romm",
        title="RomM Client API Token",
        url="https://docs.romm.app/",
        button_label="RomM Documentation",
        steps="In your RomM web interface, open Administration › Client API Tokens, create a token, "
              "and click Pair to get an 8-digit pairing code (or paste the rmm_ token directly).",
    ),
    "lossless_scaling": KeyGuide(
        id="lossless_scaling",
        title="Lossless Scaling (LSFG-VK)",
        url="https://store.steampowered.com/app/993090/Lossless_Scaling/",
        button_label="Open on Steam Store",
        steps="Install Lossless Scaling in Steam, then right-click it › Properties › Betas and select the 'lsfg-vk' branch. "
              "Mudos automatically finds lsfg-vk.dll across all your Steam library drives.",
    ),
}


def open_url(url: str, parent: Gtk.Window | None = None) -> None:
    """Open an external HTTPS URL in the user's default desktop browser."""
    if not url:
        return
    try:
        launcher = Gtk.UriLauncher(uri=url)
        launcher.launch(parent, None, None)
    except Exception:  # noqa: BLE001
        webbrowser.open(url)


def make_link_button(guide_id: str, parent: Gtk.Window | None = None, *, label: str = "") -> Gtk.Button:
    """Create a compact flat/pill button that opens the key/account page in the browser."""
    guide = KEY_GUIDES[guide_id]
    btn = Gtk.Button(valign=Gtk.Align.CENTER, tooltip_text=guide.url)
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    box.append(Gtk.Label(label=label or guide.button_label))
    box.append(Gtk.Image.new_from_icon_name("adw-external-link-symbolic"))
    btn.set_child(box)
    btn.connect("clicked", lambda *_: open_url(guide.url, parent))
    return btn
