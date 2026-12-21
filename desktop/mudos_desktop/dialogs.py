"""Shared Adw.Dialog helpers for provider sign-in, RetroAchievements, and Home Save Backups."""

from __future__ import annotations

import json
import re
from typing import Any, Callable

import gi
from gi.repository import Adw, Gtk

try:
    gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit  # type: ignore[attr-defined]
    HAS_WEBKIT = True
except (ImportError, ValueError):
    WebKit = None
    HAS_WEBKIT = False

from .daemon import DaemonClient
from .guides import KEY_GUIDES, make_link_button, open_url


# No passkeys: Microsoft's sign-in asks for "Face, fingerprint, PIN or security
# key" whenever the page sees WebAuthn, and WebKitGTK cannot answer it here.
# Without the API the page falls back to a password, a code or the
# Authenticator app (Xbox UAT 2026-12-21). Same script as the console's.
NO_PASSKEY_JS = "(()=>{const no=()=>Promise.reject(new DOMException('Passkeys are not available here','NotAllowedError'));try{Object.defineProperty(window,'PublicKeyCredential',{value:undefined,configurable:false});}catch(_){}const c=navigator.credentials;if(c){const g=c.get&&c.get.bind(c),m=c.create&&c.create.bind(c);try{c.get=function(o){return o&&o.publicKey?no():g(o);};}catch(_){}try{c.create=function(o){return o&&o.publicKey?no():m(o);};}catch(_){}}})();"


def _no_passkeys(ucm) -> None:
    ucm.add_script(WebKit.UserScript.new(
        NO_PASSKEY_JS, WebKit.UserContentInjectedFrames.ALL_FRAMES,
        WebKit.UserScriptInjectionTime.START, None, None))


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

    names = {"epic": "Epic Games", "gog": "GOG", "xodus": "Xbox / Game Pass", "romm": "RomM Server"}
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
    if method == "form" and provider_id == "romm":
        # Clean 2-step RomM flow (#5): ask for Server Address first, then link straight
        # to <server>/settings/control-panel so the user can generate/copy a pairing code.
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        fields_by_id = {f["id"]: f for f in (info.get("fields") or [])}
        init_url = str((fields_by_id.get("url") or {}).get("value") or "")

        # Step 1: Server Address
        step1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        s1_lbl = Gtk.Label(
            label="Step 1 of 2: Enter the address of your self-hosted RomM server (for example http://192.168.0.10:8080).",
            wrap=True, xalign=0,
        )
        s1_lbl.add_css_class("dim-label")
        step1.append(s1_lbl)
        url_entry = Adw.EntryRow(title="RomM Server Address", text=init_url)
        local_entry = Adw.EntryRow(
            title="Address at home (optional, e.g. http://192.168.0.10:8080)",
            text=str((fields_by_id.get("localUrl") or {}).get("value") or ""),
        )
        g1 = Adw.PreferencesGroup()
        g1.add(url_entry)
        g1.add(local_entry)
        step1.append(g1)
        next_btn = Gtk.Button(label="Continue to Pairing Code")
        next_btn.add_css_class("suggested-action")
        next_btn.add_css_class("pill")
        step1.append(next_btn)
        stack.add_named(step1, "step1")

        # Step 2: Direct link to user's RomM Control Panel + Pairing Code / Token
        step2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        s2_lbl = Gtk.Label(
            label="Step 2 of 2: Open your RomM server's API Tokens page below, click Create Token › Pair, and paste the 8-digit pairing code (or rmm_ token).",
            wrap=True, xalign=0,
        )
        s2_lbl.add_css_class("dim-label")
        step2.append(s2_lbl)

        open_romm_btn = Gtk.Button()
        open_romm_btn.add_css_class("pill")
        orb_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.CENTER)
        orb_inner.append(Gtk.Label(label="Open RomM API Tokens Page"))
        orb_inner.append(Gtk.Image.new_from_icon_name("adw-external-link-symbolic"))
        open_romm_btn.set_child(orb_inner)
        step2.append(open_romm_btn)

        # By id: the daemon's form also carries an optional localUrl (51a24d5)
        # ahead of the code, so "first field that isn't url" sent the code there.
        code_field_id = "code"
        code_entry = Adw.EntryRow(title="Pairing Code or API Token")
        g2 = Adw.PreferencesGroup()
        g2.add(code_entry)
        step2.append(g2)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, halign=Gtk.Align.END)
        back_btn = Gtk.Button(label="Back")
        back_btn.add_css_class("pill")
        back_btn.connect("clicked", lambda *_: stack.set_visible_child_name("step1"))
        conn_btn = Gtk.Button(label="Connect RomM")
        conn_btn.add_css_class("suggested-action")
        conn_btn.add_css_class("pill")
        btn_row.append(back_btn)
        btn_row.append(conn_btn)
        step2.append(btn_row)
        stack.add_named(step2, "step2")

        normalized = {"url": ""}

        def go_step2(*_) -> None:
            raw_u = url_entry.get_text().strip().rstrip("/")
            if not raw_u:
                on_toast("Enter your RomM server address first")
                return
            if not re.match(r"^https?://", raw_u, re.I):
                raw_u = "http://" + raw_u
            normalized["url"] = raw_u
            open_romm_btn.set_tooltip_text(f"{raw_u}/settings/control-panel")
            stack.set_visible_child_name("step2")

        next_btn.connect("clicked", go_step2)
        open_romm_btn.connect("clicked", lambda *_: open_url(f"{normalized['url']}/settings/control-panel", parent_win))

        def submit_romm(*_) -> None:
            code = code_entry.get_text().strip()
            if not code:
                on_toast("Enter the pairing code or token first")
                return
            conn_btn.set_sensitive(False)
            payload = json.dumps({"url": normalized["url"], "localUrl": local_entry.get_text().strip(),
                                  code_field_id: code})

            def finished(_r, e):
                conn_btn.set_sensitive(True)
                if e:
                    on_toast(e)
                    return
                on_toast("Connected RomM Server")
                if on_done:
                    on_done()
                dlg.close()

            daemon.call("library.completeSignIn", {"provider": provider_id, "captured": payload}, finished)

        conn_btn.connect("clicked", submit_romm)
        box.append(stack)
    elif method == "form":
        msg = str(info.get("message") or "")
        if msg:
            lbl = Gtk.Label(label=msg, wrap=True, xalign=0)
            lbl.add_css_class("dim-label")
            box.append(lbl)

        entries: dict[str, Gtk.Widget] = {}
        grp = Adw.PreferencesGroup()
        for f in info.get("fields") or []:
            row = (
                Adw.PasswordEntryRow(title=f["label"])
                if f.get("kind") in ("password", "secret")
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
    elif info.get("host") and not HAS_WEBKIT:
        # A backend-hosted page (Xbox) has no external-browser fallback.
        daemon.call("library.cancelSignIn", {"provider": provider_id}, lambda *_: None)
        msg = Gtk.Label(
            label=(f"{title} sign-in needs WebKitGTK to show Microsoft's sign-in page. "
                   "Install the webkitgtk-6.0 package, then try again."),
            wrap=True, xalign=0,
        )
        box.append(msg)
    elif info.get("host"):
        _hosted_signin(dlg, box, daemon, provider_id, title, info, on_toast, on_done)
    elif HAS_WEBKIT and info.get("url") and info.get("capture"):
        # Embedded WebKitGTK OAuth dialog (#3): automatically captures the redirect
        # and closes itself as soon as Epic/GOG sign-in completes!
        url = str(info.get("url") or "")
        capture_re = re.compile(str(info.get("capture") or ""))
        dlg.set_content_width(680)
        dlg.set_content_height(720)
        box.set_margin_top(0)
        box.set_margin_bottom(0)
        box.set_margin_start(0)
        box.set_margin_end(0)
        box.set_spacing(0)

        banner = Gtk.Label(
            label=f"Sign in to {title} below — this window will close automatically once complete.",
            margin_top=8, margin_bottom=8, margin_start=12, margin_end=12, xalign=0,
        )
        banner.add_css_class("dim-label")
        box.append(banner)

        sso_ucm = WebKit.UserContentManager()
        _no_passkeys(sso_ucm)
        wv = WebKit.WebView(vexpand=True, hexpand=True, user_content_manager=sso_ucm)
        done_flag = {"done": False}

        def complete_captured(captured_text: str) -> None:
            if done_flag["done"]:
                return
            done_flag["done"] = True
            banner.set_text(f"Completing {title} sign-in…")

            def finished(_r, e):
                if e:
                    done_flag["done"] = False
                    banner.set_text(f"Error: {e}")
                    on_toast(e)
                    return
                on_toast(f"Signed in to {title}")
                if on_done:
                    on_done()
                dlg.close()

            daemon.call(
                "library.completeSignIn",
                {"provider": provider_id, "captured": captured_text, "session": info.get("session", "")},
                finished,
            )

        def on_load_changed(view, event) -> None:
            uri = view.get_uri() or ""
            if not uri or not capture_re.search(uri):
                return
            if re.search(r"[?&]code=", uri):
                complete_captured(uri + "\n")
                return
            if event == WebKit.LoadEvent.FINISHED:
                def _js_cb(v, res):
                    body = ""
                    try:
                        val = v.evaluate_javascript_finish(res)
                        body = val.to_string() if val else ""
                    except Exception:  # noqa: BLE001
                        body = ""
                    complete_captured(uri + "\n" + body)

                view.evaluate_javascript("document.body ? document.body.innerText : ''", -1, None, None, None, _js_cb)

        wv.connect("load-changed", on_load_changed)

        # SSO buttons (Google, Apple, Xbox, PlayStation…) open pop-ups. Without a
        # "create" handler WebKit refuses window.open() and Epic/GOG just reload
        # the page (UAT DSK-03). Pop-ups share the view's session and opener, so
        # the provider's postMessage back to the login page still works.
        wv.get_settings().set_javascript_can_open_windows_automatically(True)

        def on_create(view, _action):
            popup = WebKit.WebView(related_view=view, vexpand=True, hexpand=True)
            win = Gtk.Window(title=f"Sign in to {title}", default_width=520, default_height=680,
                             transient_for=parent_win, modal=True, child=popup)
            popup.connect("ready-to-show", lambda *_: win.present())
            popup.connect("close", lambda *_: win.destroy())
            popup.connect("load-changed", on_load_changed)  # a redirect may land in the pop-up
            dlg.connect("closed", lambda *_: win.destroy())
            return popup

        wv.connect("create", on_create)
        wv.load_uri(url)

        stack = Gtk.Stack(vexpand=True, hexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        stack.add_named(wv, "web")
        manual = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                         margin_top=16, margin_bottom=20, margin_start=20, margin_end=20)
        _manual_oauth(manual, dlg, parent_win, daemon, provider_id, title, info, on_toast, on_done)
        stack.add_named(manual, "manual")
        box.append(stack)

        fallback_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, margin_top=6, margin_bottom=8, margin_start=12, margin_end=12)
        ext_btn = Gtk.Button(label="Open in External Browser Instead")
        ext_btn.add_css_class("flat")

        def use_external(*_) -> None:
            # The external browser cannot hand the sign-in back to Mudos: go to the
            # paste step, which has its own button to open the page.
            stack.set_visible_child_name("manual")
            banner.set_text(f"Sign in to {title} in your browser, then paste the result below.")
            fallback_bar.set_visible(False)
            open_url(url, parent_win)

        ext_btn.connect("clicked", use_external)
        fallback_bar.append(ext_btn)
        box.append(fallback_bar)
    else:
        _manual_oauth(box, dlg, parent_win, daemon, provider_id, title, info, on_toast, on_done)

    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent_win)


def _manual_oauth(
    box: Gtk.Box,
    dlg: Adw.Dialog,
    parent_win: Gtk.Window,
    daemon: DaemonClient,
    provider_id: str,
    title: str,
    info: dict[str, Any],
    on_toast: Callable[[str], None],
    on_done: Callable[[], None] | None,
) -> None:
    """Sign in through the system browser, then paste the redirect/code back.
    Epic and GOG redirect to their own sites, never to Mudos, so this paste step
    is the only way an external-browser sign-in can finish."""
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


# A page the provider's backend drives itself (Xbox: xodus-cli signs in through
# Microsoft's Windows sign-in page, Nexus protocol 1). The page talks to its
# host through window.external.notify; those messages go to the daemon, and its
# answers come back as signin.host / signin.update notifications. Mirrors the
# console's WebSignIn.qml host mode.
HOST_CAPS = '{"PrivatePropertyBag":1,"PasswordlessConnect":1,"PreferAssociate":1,"ChromelessUI":0}'
HOST_TRUSTED = re.compile(r"^https://([^/?#:]+\.)?(live\.com|microsoft\.com|microsoftonline\.com|xboxlive\.com|xbox\.com)([/?#:]|$)")


def _hosted_signin(dlg, box, daemon, provider_id, title, info, on_toast, on_done) -> None:
    dlg.set_content_width(560)
    dlg.set_content_height(760)
    for setter in (box.set_margin_top, box.set_margin_bottom, box.set_margin_start, box.set_margin_end):
        setter(0)
    box.set_spacing(0)
    banner = Gtk.Label(
        label=f"Sign in to {title} below — this window will close automatically once complete.",
        margin_top=8, margin_bottom=8, margin_start=12, margin_end=12, xalign=0, wrap=True,
    )
    banner.add_css_class("dim-label")
    box.append(banner)

    ucm = WebKit.UserContentManager()
    _no_passkeys(ucm)
    ucm.add_script(WebKit.UserScript.new(
        "window.external={notify:function(m){window.webkit.messageHandlers.mudosHost.postMessage(String(m))}};",
        WebKit.UserContentInjectedFrames.TOP_FRAME,
        WebKit.UserScriptInjectionTime.START, None, None))
    ucm.register_script_message_handler("mudosHost", None)
    wv = WebKit.WebView(vexpand=True, hexpand=True, user_content_manager=ucm,
                        network_session=WebKit.NetworkSession.new_ephemeral())
    wv.get_settings().set_user_agent(str(info["host"].get("userAgent") or ""))
    box.append(wv)
    state = {"session": int(info.get("session") or 0), "done": False}

    def open_page(url: str, session: int, headers: dict) -> None:
        state["session"] = session
        req = WebKit.URIRequest.new(url)
        hdrs = req.get_http_headers()
        for k, v in (headers or {}).items():
            hdrs.append(str(k), str(v))
        wv.load_request(req)

    def send(payload: str) -> None:
        daemon.call("library.signInMessage",
                    {"provider": provider_id,
                     "message": {"type": "ipc", "session": state["session"], "payload": payload}},
                    lambda _r, e: e and banner.set_text(f"Error: {e}"))

    def on_message(_ucm, value) -> None:
        if HOST_TRUSTED.match(wv.get_uri() or ""):
            send(value.to_string())

    ucm.connect("script-message-received::mudosHost", on_message)

    def on_load(view, event) -> None:
        uri = view.get_uri() or ""
        if event != WebKit.LoadEvent.FINISHED or not uri.startswith("https://login.live.com/ppsecure/post.srf"):
            return
        session = state["session"]

        def got(v, res):
            try:
                val = v.evaluate_javascript_finish(res)
                data = val.to_string() if val else ""
            except Exception:  # noqa: BLE001
                data = ""
            if data and session == state["session"]:
                send(data)

        view.evaluate_javascript("typeof ServerData === 'undefined' ? '' : JSON.stringify(ServerData)",
                                 -1, None, None, None, got)

    wv.connect("load-changed", on_load)

    def finished(_r, e) -> None:
        if e:
            banner.set_text(f"Error: {e}")
            on_toast(e)
            return
        state["done"] = True
        on_toast(f"Signed in to {title}")
        if on_done:
            on_done()
        dlg.close()

    def on_notify(method: str, params) -> bool:
        if not isinstance(params, dict) or params.get("provider") != provider_id:
            return False
        if method == "signin.update":
            open_page(str(params.get("url") or ""), int(params.get("session") or 0), params.get("headers") or {})
            wv.set_sensitive(True)
        elif method == "signin.host":
            op = params.get("op")
            if op == "context" and int(params.get("session") or -1) == state["session"]:
                msg = {"type": "callback", "value": {"name": "CloudExperienceHost.getContext",
                       "args": ["CloudExperienceHost", "TokenBroker", "TokenBroker", HOST_CAPS],
                       "context": str(params.get("context") or "")}}
                wv.evaluate_javascript(
                    "(function(m){var f=window['CloudExperienceHost.Bridge.dispatchMessage'];if(f)f(m)})("
                    + json.dumps(json.dumps(msg)) + ")", -1, None, None, None, None)
            elif op == "close":
                banner.set_text(f"Checking your {title} sign-in…")
                wv.set_sensitive(False)
            elif op == "done":
                banner.set_text(f"Completing {title} sign-in…")
                daemon.call("library.completeSignIn",
                            {"provider": provider_id, "captured": "hosted", "session": str(state["session"])},
                            finished)
        elif method == "signin.failed":
            banner.set_text(str(params.get("message") or "Sign-in failed."))
            wv.set_sensitive(True)
        return False

    daemon.on_notification(on_notify)

    def on_closed(*_a) -> None:
        daemon.off_notification(on_notify)
        if not state["done"]:
            daemon.call("library.cancelSignIn", {"provider": provider_id}, lambda *_: None)

    dlg.connect("closed", on_closed)
    open_page(str(info.get("url") or ""), state["session"], info.get("headers") or {})
