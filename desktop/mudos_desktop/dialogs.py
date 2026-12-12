"""Shared Adw.Dialog helpers for provider sign-in, RetroAchievements, and Home Save Backups."""

from __future__ import annotations

import json
from typing import Any, Callable

from gi.repository import Adw, Gtk

from .daemon import DaemonClient
from .guides import KEY_GUIDES, make_link_button, open_url


def open_provider_signin_dialog(
    parent_win: Gtk.Window,
    daemon: DaemonClient,
    provider_id: str,
    on_toast: Callable[[str], None],
    on_done: Callable[[], None] | None = None,
) -> None:
    """Start provider sign-in via daemon and present a guided Adw.Dialog."""
    daemon.call(
        "library.signIn",
        {"provider": provider_id},
        lambda r, err: _present_provider_dialog(parent_win, daemon, provider_id, r, err, on_toast, on_done),
    )


def _present_provider_dialog(
    parent_win: Gtk.Window,
    daemon: DaemonClient,
    provider_id: str,
    info: dict[str, Any] | None,
    err: str | None,
    on_toast: Callable[[str], None],
    on_done: Callable[[], None] | None,
) -> None:
    if err or not info:
        on_toast(err or f"Cannot start sign-in for {provider_id}")
        return

    names = {"epic": "Epic Games", "gog": "GOG", "romm": "RomM Server"}
    title = names.get(provider_id, provider_id.title())

    dlg = Adw.Dialog(title=f"Sign in to {title}", content_width=520, content_height=420)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=14,
        margin_top=16,
        margin_bottom=20,
        margin_start=20,
        margin_end=20,
    )

    method = info.get("method")
    if method == "form":
        msg = str(info.get("message") or "")
        if msg:
            lbl = Gtk.Label(label=msg, wrap=True, xalign=0)
            lbl.add_css_class("dim-label")
            box.append(lbl)
        if provider_id == "romm":
            link_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            link_box.append(make_link_button("romm", parent_win))
            box.append(link_box)

        entries: dict[str, Gtk.Widget] = {}
        grp = Adw.PreferencesGroup()
        for f in info.get("fields") or []:
            row = (
                Adw.PasswordEntryRow(title=f["label"])
                if f.get("kind") == "password"
                else Adw.EntryRow(title=f["label"])
            )
            if f.get("value"):
                row.set_text(str(f["value"]))
            entries[f["id"]] = row
            grp.add(row)
        box.append(grp)

        btn = Gtk.Button(label=f"Connect {title}")
        btn.add_css_class("suggested-action")
        btn.add_css_class("pill")

        def submit(*_) -> None:
            btn.set_sensitive(False)
            payload = json.dumps({k: e.get_text() for k, e in entries.items()})

            def finished(_r, e):
                btn.set_sensitive(True)
                if e:
                    on_toast(e)
                    return
                on_toast(f"Connected {title}")
                if on_done:
                    on_done()
                dlg.close()

            daemon.call("library.completeSignIn", {"provider": provider_id, "captured": payload}, finished)

        btn.connect("clicked", submit)
        box.append(btn)
    else:
        url = str(info.get("url") or "")
        if provider_id == "epic":
            instructions = (
                "1. Click the button below to open Epic Games in your browser and sign in.\n"
                "2. After signing in, your browser will show a small JSON page containing \"authorizationCode\".\n"
                "3. Copy either the entire JSON text or just the authorizationCode value and paste it below."
            )
            placeholder = "JSON response or authorizationCode"
        elif provider_id == "gog":
            instructions = (
                "1. Click the button below to open GOG in your browser and sign in.\n"
                "2. After signing in, you'll land on a blank page whose address starts with embed.gog.com/on_login_success?code=…\n"
                "3. Copy the full address from your browser's URL bar and paste it below."
            )
            placeholder = "Full redirect URL (or code value)"
        else:
            instructions = (
                "Open the login page in your browser, sign in, and paste the final redirect URL or authorization code below."
            )
            placeholder = "Redirect URL or Auth Code"

        lbl = Gtk.Label(label=instructions, wrap=True, xalign=0)
        lbl.add_css_class("dim-label")
        box.append(lbl)

        if url:
            open_btn = Gtk.Button()
            btn_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER)
            btn_inner.append(Gtk.Label(label=f"Open {title} Sign-In Page"))
            btn_inner.append(Gtk.Image.new_from_icon_name("adw-external-link-symbolic"))
            open_btn.set_child(btn_inner)
            open_btn.add_css_class("pill")
            open_btn.connect("clicked", lambda *_: open_url(url, parent_win))
            box.append(open_btn)

        code_row = Adw.EntryRow(title=placeholder)
        grp = Adw.PreferencesGroup()
        grp.add(code_row)
        box.append(grp)

        done_btn = Gtk.Button(label="Complete Sign-In")
        done_btn.add_css_class("suggested-action")
        done_btn.add_css_class("pill")

        def finish_oauth(*_) -> None:
            captured = code_row.get_text().strip()
            if not captured:
                on_toast("Paste the redirect URL or authorization code first")
                return
            done_btn.set_sensitive(False)

            def finished(_r, e):
                done_btn.set_sensitive(True)
                if e:
                    on_toast(e)
                    return
                on_toast(f"Signed in to {title}")
                if on_done:
                    on_done()
                dlg.close()

            daemon.call(
                "library.completeSignIn",
                {"provider": provider_id, "captured": captured, "session": info.get("session", "")},
                finished,
            )

        done_btn.connect("clicked", finish_oauth)
        box.append(done_btn)

    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent_win)


def open_retroachievements_dialog(
    parent_win: Gtk.Window,
    daemon: DaemonClient,
    on_toast: Callable[[str], None],
    on_done: Callable[[], None] | None = None,
    initial_user: str = "",
) -> None:
    """Present the RetroAchievements configuration dialog with a direct keys page link."""
    guide = KEY_GUIDES["retroachievements"]
    dlg = Adw.Dialog(title="RetroAchievements", content_width=500, content_height=420)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=14,
        margin_top=16,
        margin_bottom=20,
        margin_start=20,
        margin_end=20,
    )
    info = Gtk.Label(label=guide.steps, wrap=True, xalign=0)
    info.add_css_class("dim-label")
    box.append(info)

    link_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    link_row.append(make_link_button("retroachievements", parent_win))
    box.append(link_row)

    grp = Adw.PreferencesGroup()
    u = Adw.EntryRow(title="Username", text=initial_user)
    p = Adw.PasswordEntryRow(title="Password (optional if API key set)")
    k = Adw.PasswordEntryRow(title="Web API Key")
    grp.add(u)
    grp.add(p)
    grp.add(k)
    box.append(grp)

    btn = Gtk.Button(label="Sign In & Save")
    btn.add_css_class("suggested-action")
    btn.add_css_class("pill")

    def submit(*_) -> None:
        btn.set_sensitive(False)

        def finished(_r, e):
            btn.set_sensitive(True)
            if e:
                on_toast(e)
                return
            on_toast("RetroAchievements saved")
            if on_done:
                on_done()
            dlg.close()

        daemon.call(
            "achievements.retroSignIn",
            {"username": u.get_text().strip(), "password": p.get_text(), "apiKey": k.get_text().strip()},
            finished,
        )

    btn.connect("clicked", submit)
    box.append(btn)
    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent_win)


def open_homesaves_dialog(
    parent_win: Gtk.Window,
    daemon: DaemonClient,
    on_toast: Callable[[str], None],
    on_done: Callable[[], None] | None = None,
    initial: dict[str, Any] | None = None,
) -> None:
    """Present the Home Server Save Backups (SFTP / Ludusavi) dialog."""
    init = initial or {}
    dlg = Adw.Dialog(title="Home Server Save Backups", content_width=500, content_height=460)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=14,
        margin_top=16,
        margin_bottom=20,
        margin_start=20,
        margin_end=20,
    )
    info = Gtk.Label(
        label="Backs up PC and emulator saves to your own NAS or Linux server over SFTP using Ludusavi & rclone. "
              "Your SSH password is only used once to install a dedicated key and is never stored.",
        wrap=True,
        xalign=0,
    )
    info.add_css_class("dim-label")
    box.append(info)

    grp = Adw.PreferencesGroup()
    host = Adw.EntryRow(title="Server Host / IP (e.g. 192.168.0.10)", text=str(init.get("host") or ""))
    user = Adw.EntryRow(title="SSH Username", text=str(init.get("user") or ""))
    pwd = Adw.PasswordEntryRow(title="SSH Password (used once to install key)")
    folder = Adw.EntryRow(title="Remote Folder", text=str(init.get("folder") or "mudos-saves"))
    port = Adw.EntryRow(title="SSH Port", text=str(init.get("port") or 22))
    for w in (host, user, pwd, folder, port):
        grp.add(w)
    box.append(grp)

    btn = Gtk.Button(label="Connect & Set Up")
    btn.add_css_class("suggested-action")
    btn.add_css_class("pill")

    def submit(*_) -> None:
        h = host.get_text().strip()
        p_txt = port.get_text().strip() or "22"
        host_arg = f"{h}:{p_txt}" if p_txt != "22" and ":" not in h else h
        btn.set_sensitive(False)

        def finished(_r, e):
            btn.set_sensitive(True)
            if e:
                on_toast(e)
                return
            on_toast("Home save backups configured")
            if on_done:
                on_done()
            dlg.close()

        daemon.call(
            "saves.homeSetUp",
            {
                "host": host_arg,
                "user": user.get_text().strip(),
                "password": pwd.get_text(),
                "folder": folder.get_text().strip() or "mudos-saves",
            },
            finished,
        )

    btn.connect("clicked", submit)
    box.append(btn)
    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent_win)
