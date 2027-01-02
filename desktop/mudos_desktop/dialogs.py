"""Shared Adw.Dialog helpers for provider sign-in, RetroAchievements, and Home Save Backups."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

import gi
from gi.repository import Adw, GLib, Gtk

try:
    gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit  # type: ignore[attr-defined]
    HAS_WEBKIT = True
except (ImportError, ValueError):
    WebKit = None
    HAS_WEBKIT = False

from .daemon import DaemonClient
from .guides import KEY_GUIDES, make_link_button, open_url
from .signin_logic import (
    CAPTURE_HANDLER,
    battlenet_cert_host_ok,
    capture_script_source,
    cookie_capture,
    cookie_payload,
    handoff_failure,
    link_target,
    navigation_verdict,
    network_signed_in,
    safe_text,
    safe_url,
    uri_scheme,
)

log = logging.getLogger(__name__)

# No passkeys: Microsoft's sign-in asks for "Face, fingerprint, PIN or security
# key" whenever the page sees WebAuthn, and WebKitGTK cannot answer it here.
# Without the API the page falls back to a password, a code or the
# Authenticator app (Xbox UAT 2026-12-21). Same script as the console's.
NO_PASSKEY_JS = "(()=>{const no=()=>Promise.reject(new DOMException('Passkeys are not available here','NotAllowedError'));try{Object.defineProperty(window,'PublicKeyCredential',{value:undefined,configurable:false});}catch(_){}const c=navigator.credentials;if(c){const g=c.get&&c.get.bind(c),m=c.create&&c.create.bind(c);try{c.get=function(o){return o&&o.publicKey?no():g(o);};}catch(_){}try{c.create=function(o){return o&&o.publicKey?no():m(o);};}catch(_){}}})();"


def _no_passkeys(ucm) -> None:
    ucm.add_script(WebKit.UserScript.new(
        NO_PASSKEY_JS, WebKit.UserContentInjectedFrames.ALL_FRAMES,
        WebKit.UserScriptInjectionTime.START, None, None))


# RomM's "Client API Tokens" page, where a pairing code is made (not
# /settings/control-panel).
ROMM_TOKENS_PATH = "/client-api-tokens"


def _no_media(view) -> None:
    """No <audio>/<video> in sign-in pages (their pop-ups share these settings).
    Without GStreamer's autoaudiosink (gst-plugins-good) WebKitGTK aborts the
    page's process as soon as a page creates a media element: Microsoft's SSO
    after the code step for Ubisoft's Xbox sign-in, which then looked frozen."""
    view.get_settings().set_enable_media(False)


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

    names = {
        "epic": "Epic Games",
        "gog": "GOG",
        "itchio": "itch.io",
        "amazon": "Amazon Games",
        "xodus": "Xbox / Game Pass",
        "ea": "EA app",
        "ubisoft": "Ubisoft Connect",
        "battlenet": "Battle.net",
        "romm": "RomM Server",
    }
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
        # to RomM's Client API Tokens page so the user can generate/copy a pairing code.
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
            if not re.match(r"^https?://", raw_u, re.IGNORECASE):
                raw_u = "http://" + raw_u
            normalized["url"] = raw_u
            open_romm_btn.set_tooltip_text(raw_u + ROMM_TOKENS_PATH)
            stack.set_visible_child_name("step2")

        next_btn.connect("clicked", go_step2)
        open_romm_btn.connect("clicked", lambda *_: open_url(normalized["url"] + ROMM_TOKENS_PATH, parent_win))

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
    elif method == "qr":
        _qr_signin(dlg, box, daemon, provider_id, title, info, on_toast, on_done)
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
        # Embedded WebKitGTK OAuth dialog (#3): captures the redirect (or EA's
        # session cookies) and closes itself as soon as sign-in completes.
        url = str(info.get("url") or "")
        dlg.set_content_width(680)
        dlg.set_content_height(720)
        for setter in (box.set_margin_top, box.set_margin_bottom, box.set_margin_start, box.set_margin_end):
            setter(0)
        box.set_spacing(0)

        banner = Gtk.Label(
            label=f"Sign in to {title} below — this window will close automatically once complete.",
            margin_top=8, margin_bottom=8, margin_start=12, margin_end=12, xalign=0, wrap=True,
        )
        banner.add_css_class("dim-label")
        box.append(banner)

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

        web = SignInWeb(
            parent_win, title,
            capture=str(info.get("capture") or ""),
            capture_script=str(info.get("captureScript") or ""),
            cookie_domain=str(info.get("captureCookieDomain") or ""),
            cookie_names=[str(n) for n in info.get("captureCookieNames") or []],
            on_captured=complete_captured,
            on_status=banner.set_text,
            is_done=lambda: done_flag["done"],
        )
        def on_closed(*_a) -> None:
            web.close()
            # Closed before it finished: stop the backend's sign-in too. EA's
            # maxima-cli otherwise waits forever holding its login port, and
            # every later EA sign-in fails ("Connection lost").
            if not done_flag["done"]:
                daemon.call("library.cancelSignIn", {"provider": provider_id}, lambda *_: None)

        dlg.connect("closed", on_closed)
        web.view.load_uri(url)

        stack = Gtk.Stack(vexpand=True, hexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        stack.add_named(web.view, "web")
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
            web.close_popups()
            open_url(url, parent_win)

        ext_btn.connect("clicked", use_external)
        fallback_bar.append(ext_btn)
        box.append(fallback_bar)
    else:
        _manual_oauth(box, dlg, parent_win, daemon, provider_id, title, info, on_toast, on_done)

    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent_win)


class SignInWeb:
    """A store's sign-in page and the pop-ups it opens (Microsoft, Google,
    Apple… SSO), on one ephemeral network session.

    - Every view gets the same settings and user scripts (``NO_PASSKEY_JS``):
      a pop-up made with only ``related_view`` gets fresh ones, so Microsoft's
      SSO pop-up saw WebAuthn and waited for a passkey forever (EA lock-up).
    - A navigation to the capture URL finishes the sign-in, and one to a
      non-web scheme (EA's ``qrc:///html/login_successful.html``) is stopped
      before WebKit fails it with an error page; with cookie capture
      (EA: ``remid``/``sid`` on ``ea.com``, as the console's WebSignIn.qml)
      the session cookies finish it instead.
    - Pop-ups are plain windows over the app (not modal, so nothing can lock
      the dialog behind them), closed when the page closes them, when the
      sign-in finishes and when the dialog closes.
    """

    COOKIE_TRIES = 6          # × 0.5 s for EA to set its cookies after the redirect

    def __init__(self, parent_win, title: str, *, capture: str, capture_script: str = "", cookie_domain: str = "",
                 cookie_names: list[str] | None = None, on_captured: Callable[[str], None],
                 on_status: Callable[[str], None], is_done: Callable[[], bool]) -> None:
        self.parent_win = parent_win
        self.title = title
        self.capture = re.compile(capture) if capture else None
        self.capture_script = capture_script_source(capture_script) if capture_script else ""
        self.cookie_domain = cookie_domain
        self.cookie_names = list(cookie_names or [])
        self.on_captured = on_captured
        self.on_status = on_status
        self.is_done = is_done
        self.popups: list[Gtk.Window] = []
        self._cookie_source = 0
        self._closed = False
        self.session = WebKit.NetworkSession.new_ephemeral()
        ucm = WebKit.UserContentManager()
        _no_passkeys(ucm)
        if self.capture_script:
            ucm.register_script_message_handler(CAPTURE_HANDLER, None)
            ucm.connect(f"script-message-received::{CAPTURE_HANDLER}", self._on_capture_message)
        self.view = WebKit.WebView(vexpand=True, hexpand=True, user_content_manager=ucm,
                                   network_session=self.session)
        # SSO buttons (Google, Apple, Xbox, PlayStation…) open pop-ups. Without a
        # "create" handler WebKit refuses window.open() and Epic/GOG just reload
        # the page (UAT DSK-03).
        self.view.get_settings().set_javascript_can_open_windows_automatically(True)
        _no_media(self.view)
        self._watch(self.view)

    # ---- every view: the page and its pop-ups -------------------------------
    def _watch(self, view) -> None:
        view.connect("decide-policy", self._on_decide)
        view.connect("load-changed", self._on_load_changed)
        view.connect("load-failed", self._on_load_failed)
        view.connect("create", self._on_create)
        view.connect("web-process-terminated", self._on_process_gone)

    def _on_process_gone(self, view, reason) -> None:
        """WebKit's page process died (it crashes on some sign-in redirects,
        e.g. Microsoft's code page for Ubisoft's Xbox SSO): say so instead of
        leaving a page that looks frozen."""
        if self._closed or self.is_done():
            return
        log.warning("%s sign-in: web process ended (%s) at %s", self.title, reason, safe_url(view.get_uri() or ""))
        for win in list(self.popups):
            if win.get_child() is view:
                self._drop_popup(win)
        self.on_status(f"The {self.title} sign-in page stopped unexpectedly. "
                       "Close this window and try again, or use the external browser below.")

    def _finish(self, captured: str) -> None:
        if self._closed or self.is_done():
            return
        self._stop_cookie_wait()
        self.close_popups()
        self.on_captured(captured)

    def _on_decide(self, _view, decision, dtype) -> bool:
        if dtype not in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
            return False
        try:
            uri = decision.get_navigation_action().get_request().get_uri() or ""
        except (AttributeError, TypeError):
            return False
        verdict = navigation_verdict(uri, self.capture)
        if verdict == "allow":
            return False
        decision.ignore()
        if verdict == "capture":
            self._finish(uri + "\n")
        else:
            self._handoff_blocked(uri)
        return True

    def _handoff_blocked(self, uri: str) -> None:
        """A redirect to an app's own scheme: with cookie capture the sign-in
        is in the cookies by now; otherwise say so instead of an error page."""
        if self.cookie_domain and self.cookie_names:
            self.on_status(f"Completing {self.title} sign-in…")
            self._read_cookies(self.COOKIE_TRIES)
        else:
            scheme = uri_scheme(uri) or "app"
            self.on_status(f"{self.title} tried to open a {scheme}: link this window cannot follow. "
                           "Use the external browser below instead.")

    def _on_load_changed(self, view, event) -> None:
        uri = view.get_uri() or ""
        if not uri or self.capture is None or not self.capture.search(uri):
            return
        if re.search(r"[?&](?:openid\.oa2\.authorization_code|code)=", uri):
            self._finish(uri + "\n")
            return
        if self.capture_script:
            # The script reports the sign-in when it has one (_on_capture_message);
            # the page itself (Ubisoft's login form) is no result.
            if event == WebKit.LoadEvent.FINISHED:
                view.evaluate_javascript(self.capture_script, -1, None, None, None, None)
            return
        if event == WebKit.LoadEvent.FINISHED:
            def _js_cb(v, res):
                body = ""
                try:
                    val = v.evaluate_javascript_finish(res)
                    body = val.to_string() if val else ""
                except Exception:  # noqa: BLE001
                    body = ""
                self._finish(uri + "\n" + body)

            view.evaluate_javascript("document.body ? document.body.innerText : ''", -1, None, None, None, _js_cb)

    def _on_load_failed(self, _view, _event, failing_uri, error) -> bool:
        uri = failing_uri or ""
        verdict = navigation_verdict(uri, self.capture)
        if verdict == "capture":
            self._finish(uri + "\n")      # the landing page may not load; its URL is enough
            return True
        message = str(getattr(error, "message", "") or "")
        log.info("%s sign-in: load failed at %s: %s", self.title, safe_url(uri), safe_text(message))
        if verdict == "block" or (self.cookie_domain and handoff_failure(message)):
            # WebKit refused a redirect to a non-HTTP(S) scheme (EA's qrc://).
            self._handoff_blocked(uri)
            return True
        return False

    def _on_capture_message(self, _ucm, value) -> None:
        """The provider's capture script found the sign-in (Ubisoft's ticket)."""
        payload = value.to_string() if value is not None else ""
        uri = next((u for u in (v.get_uri() or "" for v in self._views())
                    if self.capture is not None and self.capture.search(u)), "")
        if payload and uri:
            self._finish(uri + "\n" + payload)

    def _views(self) -> list:
        return [self.view] + [w.get_child() for w in self.popups]

    # ---- EA: the session cookies --------------------------------------------
    def _read_cookies(self, tries: int) -> None:
        self._stop_cookie_wait()
        mgr = self.session.get_cookie_manager()

        def done(found: dict[str, str]) -> None:
            if self._closed or self.is_done():
                return
            payload = cookie_payload(found, self.cookie_names)
            if payload:
                self._finish(payload)
            elif tries > 1:
                def again() -> bool:
                    self._cookie_source = 0
                    self._read_cookies(tries - 1)
                    return False
                self._cookie_source = GLib.timeout_add(500, again)
            else:
                self.on_status(f"{self.title} sign-in did not finish. Close this window and try again.")

        def triples(cookies) -> list[tuple[str, str, str]]:
            return [(c.get_domain() or "", c.get_name() or "", c.get_value() or "") for c in cookies or []]

        if hasattr(mgr, "get_all_cookies"):
            def got_all(m, res):
                try:
                    cookies = m.get_all_cookies_finish(res)
                except GLib.Error:
                    cookies = []
                done(cookie_capture(triples(cookies), self.cookie_domain, self.cookie_names))

            mgr.get_all_cookies(None, got_all)
            return

        uris = [f"https://{h}{self.cookie_domain}/" for h in ("", "accounts.", "signin.", "www.")]
        found: dict[str, str] = {}

        def got(m, res, rest):
            try:
                found.update(cookie_capture(triples(m.get_cookies_finish(res)), self.cookie_domain, self.cookie_names))
            except GLib.Error:
                pass
            if rest:
                m.get_cookies(rest[0], None, got, rest[1:])
            else:
                done(found)

        mgr.get_cookies(uris[0], None, got, uris[1:])

    def _stop_cookie_wait(self) -> None:
        if self._cookie_source:
            GLib.source_remove(self._cookie_source)
            self._cookie_source = 0

    # ---- pop-ups ------------------------------------------------------------
    def _on_create(self, view, _action):
        if self._closed:
            return None
        # Same settings and user scripts as the page (WebKit gives a view made
        # with only related_view fresh ones: no NO_PASSKEY_JS); related_view
        # shares the network session and the opener, so the provider's
        # postMessage back to the login page still works.
        popup = WebKit.WebView(related_view=view, settings=view.get_settings(),
                               user_content_manager=view.get_user_content_manager(),
                               vexpand=True, hexpand=True)
        win = Gtk.Window(title=f"Sign in to {self.title}", default_width=520, default_height=680,
                         transient_for=self.parent_win, modal=False, destroy_with_parent=True, child=popup)
        self.popups.append(win)
        self._watch(popup)
        popup.connect("ready-to-show", lambda *_: self._closed or win.present())
        popup.connect("close", lambda *_: self._drop_popup(win))
        win.connect("close-request", lambda *_: (self._drop_popup(win), True)[1])
        return popup

    def _drop_popup(self, win: Gtk.Window) -> None:
        if win in self.popups:
            self.popups.remove(win)
            win.destroy()

    def close_popups(self) -> None:
        for win in list(self.popups):
            self._drop_popup(win)

    def close(self) -> None:
        """The dialog closed: nothing of this sign-in stays open."""
        if self._closed:
            return
        self._closed = True
        self._stop_cookie_wait()
        self.close_popups()
        self.view.stop_loading()


def _qr_signin(dlg, box, daemon, provider_id, title, info, on_toast, on_done) -> None:
    """QR-code sign-in dialog (Steam / Aurelia mobile approval)."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    from gi.repository import Gdk, Gio

    state = {"done": False, "url": str(info.get("url") or "")}

    msg_lbl = Gtk.Label(
        label=str(info.get("message") or f"Scan this code to sign in to {title}."),
        wrap=True,
        xalign=0,
    )
    msg_lbl.add_css_class("dim-label")
    box.append(msg_lbl)

    pic = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True)
    pic.set_size_request(240, 240)
    pic.set_halign(Gtk.Align.CENTER)
    box.append(pic)

    status_lbl = Gtk.Label(label="Waiting for approval on your phone…", wrap=True, xalign=0.5)
    status_lbl.add_css_class("caption")
    box.append(status_lbl)

    fallback_lbl = Gtk.Label(label="", selectable=True, wrap=True, xalign=0.5, visible=False)
    fallback_lbl.add_css_class("monospace")
    box.append(fallback_lbl)

    def render_qr(url: str) -> None:
        state["url"] = url
        qrenc = shutil.which("qrencode")
        if not qrenc or not url:
            pic.set_visible(False)
            fallback_lbl.set_text(url or "No QR URL received.")
            fallback_lbl.set_visible(True)
            return
        tmp_path = ""
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                tmp_path = tf.name
            subprocess.run(
                [qrenc, "-t", "PNG", "-s", "8", "-m", "2", "-o", tmp_path, url],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            tex = Gdk.Texture.new_from_file(Gio.File.new_for_path(tmp_path))
            pic.set_paintable(tex)
            pic.set_visible(True)
            fallback_lbl.set_visible(False)
        except Exception:  # noqa: BLE001 - show URL text if QR rendering fails
            pic.set_visible(False)
            fallback_lbl.set_text(url)
            fallback_lbl.set_visible(True)
        finally:
            if tmp_path:
                try:
                    Path(tmp_path).unlink(missing_ok=True)
                except OSError:
                    pass

    render_qr(state["url"])

    def on_notify(method: str, params) -> bool:
        if state["done"] or not isinstance(params, dict):
            return False
        if method == "signin.update" and params.get("provider") == provider_id and params.get("url"):
            render_qr(str(params["url"]))
        elif method == "signin.failed" and params.get("provider") == provider_id:
            status_lbl.set_text(str(params.get("message") or f"{title} sign-in failed."))
        elif method == "provider.changed" and params.get("id") == provider_id and params.get("account"):
            state["done"] = True
            on_toast(f"Signed in to {title}")
            if on_done:
                on_done()
            dlg.close()
        return False

    def on_closed(*_a) -> None:
        daemon.off_notification(on_notify)
        if not state["done"]:
            daemon.call("library.cancelSignIn", {"provider": provider_id}, lambda *_: None)

    daemon.on_notification(on_notify)
    dlg.connect("closed", on_closed)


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
    elif provider_id == "itchio":
        instructions = (
            "1. Click the button below to open itch.io in your browser and authorize Mudos.\n"
            "2. Copy the full mudos://itchio/oauth?code=… redirect address from your browser.\n"
            "3. Paste it below to finish signing in."
        )
        placeholder = "Full mudos://itchio/oauth?code=… URL"
    elif provider_id == "amazon":
        instructions = (
            "1. Click the button below to open Amazon Games in your browser and sign in.\n"
            "2. After signing in, you'll land on a maplanding page containing openid.oa2.authorization_code=…\n"
            "3. Copy the full address from your browser's URL bar and paste it below."
        )
        placeholder = "Full Amazon maplanding URL (or code value)"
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
    _no_media(wv)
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


# ---- Discord & Fluxer: a sign-in approved in the browser --------------------
SOCIAL_NAMES = {"discord": "Discord", "fluxer": "Fluxer"}
SOCIAL_POLL_SECONDS = 3


def open_social_signin_dialog(
    parent_win: Gtk.Window,
    daemon: DaemonClient,
    network: str,
    on_toast: Callable[[str], None],
    on_done: Callable[[], None] | None = None,
) -> None:
    """Start a device sign-in (Discord's device flow, Fluxer's handoff) and
    show its code until the daemon says the network is signed in, then close.

    The daemon finishes these in the background; the dialog follows
    ``social.changed`` and also asks ``social.overview`` every few seconds
    (a notification can be missed), and stops both when it closes."""
    name = SOCIAL_NAMES.get(network, network.title())

    def started(r, err) -> None:
        if err:
            on_toast(str(err))
            return
        _present_social_dialog(parent_win, daemon, network, name, r if isinstance(r, dict) else {},
                               on_toast, on_done)

    daemon.call("social.signIn", {"network": network}, started)


def _present_social_dialog(parent_win, daemon, network, name, start, on_toast, on_done) -> None:
    url = str(start.get("url") or "")
    code = str(start.get("code") or "")
    dlg = Adw.Dialog(title=f"Sign in to {name}", content_width=460, content_height=340)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                  margin_top=16, margin_bottom=20, margin_start=20, margin_end=20)
    intro = Gtk.Label(label=f"Approve Mudos in your browser to sign in to {name}. "
                            "This window closes by itself once you are signed in.", wrap=True, xalign=0)
    intro.add_css_class("dim-label")
    box.append(intro)
    if code:
        code_lbl = Gtk.Label(label=code, selectable=True)
        code_lbl.add_css_class("title-1")
        code_lbl.add_css_class("monospace")
        box.append(code_lbl)
    status = Gtk.Label(label="Waiting for your approval…", wrap=True, xalign=0)
    box.append(status)
    spinner = Gtk.Spinner(spinning=True, halign=Gtk.Align.CENTER)
    box.append(spinner)
    if url:
        open_btn = Gtk.Button(label=f"Open {name} in Browser")
        open_btn.add_css_class("pill")
        open_btn.connect("clicked", lambda *_: open_url(url, parent_win))
        box.append(open_btn)
    tv.set_content(box)
    dlg.set_child(tv)

    state = {"done": False, "source": 0}

    def finish() -> None:
        if state["done"]:
            return
        state["done"] = True
        on_toast(f"Signed in to {name}")
        dlg.close()         # on_closed refreshes the rows (on_done)

    def check(overview) -> None:
        if not state["done"] and network_signed_in(overview, network):
            finish()

    def on_notify(method: str, params) -> bool:
        if method == "social.changed":
            check(params)
        elif (method == "signin.failed" and isinstance(params, dict)
              and params.get("provider") == network and not state["done"]):
            status.set_text(str(params.get("message") or "Sign-in failed. Close this window and try again."))
            spinner.set_spinning(False)
        return False        # run once (GLib.idle_add)

    def poll() -> bool:
        if state["done"]:
            state["source"] = 0
            return False
        daemon.call("social.overview", {}, lambda r, e: None if e else check(r))
        return True

    def on_closed(*_a) -> None:
        daemon.off_notification(on_notify)
        if state["source"]:
            GLib.source_remove(state["source"])
            state["source"] = 0
        if not state["done"] and network == "fluxer":
            daemon.call("social.cancelSignIn", {"network": network}, lambda *_: None)
        if on_done:
            on_done()

    daemon.on_notification(on_notify)
    state["source"] = GLib.timeout_add_seconds(SOCIAL_POLL_SECONDS, poll)
    dlg.connect("closed", on_closed)
    dlg.present(parent_win)
    if url:
        open_url(url, parent_win)


# ---- a launcher's browser request (game.openUrl) ----------------------------
BATTLENET_GONE_SECONDS = 10


def watch_game_links(daemon: DaemonClient, get_parent: Callable[[], Gtk.Window | None],
                     on_toast: Callable[[str], None]) -> None:
    """Open what a launcher asks its browser for (once per daemon): Battle.net's
    runtime sign-in in Mudos's own window, anything else in the user's browser.

    On Mudos Desktop the Battle.net prefix's browser is Mudos's link handler:
    the user's browser refuses the runtime's https://localbattle.net callback
    (a self-signed certificate), so the Wine client never got its token."""
    if getattr(daemon, "_mudos_links_watched", False):
        return
    daemon._mudos_links_watched = True  # type: ignore[attr-defined]
    open_windows: dict[str, Adw.Dialog] = {}

    def on_notify(method: str, params) -> bool:
        if method == "game.openUrl":
            target = link_target(params)
            parent = get_parent()
            if isinstance(params, dict):
                log.info("game.openUrl from %s: %s -> %s", params.get("gameId"),
                         safe_url(str(params.get("url") or "")), target or "dropped")
            if target == "browser":
                open_url(str(params["url"]), parent)
            elif target == "battlenet" and parent is not None:
                gid = str(params.get("gameId") or "")
                if old := open_windows.pop(gid, None):
                    old.close()
                open_windows[gid] = open_battlenet_link_dialog(
                    parent, daemon, params, on_toast, on_closed=lambda g=gid: open_windows.pop(g, None))
            elif target == "battlenet":
                open_url(str(params["url"]), None)
        return False

    daemon.on_notification(on_notify)


def open_battlenet_link_dialog(parent_win: Gtk.Window, daemon: DaemonClient, params: dict,
                               on_toast: Callable[[str], None],
                               on_closed: Callable[[], None] | None = None):
    """The Battle.net app sign-in page, trusting only the runtime's own
    loopback certificate (``localCert`` for ``localbattle.net``), and closed
    when the client has its token (``game.authConfirmed``) or has closed."""
    game_id = str(params.get("gameId") or "")
    url = str(params.get("url") or "")
    dlg = Adw.Dialog(title="Sign in to Battle.net", content_width=560, content_height=760)
    tv = Adw.ToolbarView()
    tv.add_top_bar(Adw.HeaderBar())
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    banner = Gtk.Label(label="Sign in to Battle.net below — Mudos hands the sign-in to the Battle.net "
                             "app and closes this window by itself.",
                       margin_top=8, margin_bottom=8, margin_start=12, margin_end=12, xalign=0, wrap=True)
    banner.add_css_class("dim-label")
    box.append(banner)

    if not HAS_WEBKIT:
        msg = Gtk.Label(label="Battle.net's sign-in needs WebKitGTK (the webkitgtk-6.0 package) to hand the "
                              "sign-in back to the Battle.net app. Install it, then sign in again.",
                        wrap=True, xalign=0, margin_start=12, margin_end=12)
        box.append(msg)
        tv.set_content(box)
        dlg.set_child(tv)
        dlg.present(parent_win)
        return dlg

    session = WebKit.NetworkSession.new_ephemeral()
    pem = str(params.get("localCert") or "")
    host = str(params.get("localCertHost") or "localbattle.net")
    trusted = {"cert": None}
    if pem:
        try:
            from gi.repository import Gio
            trusted["cert"] = Gio.TlsCertificate.new_from_pem(pem, -1)
            session.allow_tls_certificate_for_host(trusted["cert"], host)
        except (GLib.Error, TypeError, ValueError):
            trusted["cert"] = None
    ucm = WebKit.UserContentManager()
    _no_passkeys(ucm)
    wv = WebKit.WebView(vexpand=True, hexpand=True, user_content_manager=ucm, network_session=session)
    wv.get_settings().set_javascript_can_open_windows_automatically(True)
    _no_media(wv)
    box.append(wv)
    popups: list[Gtk.Window] = []
    state = {"done": False}

    def on_tls(view, failing_uri, certificate, _errors) -> bool:
        # Only the runtime's loopback listener, and only its own certificate.
        if not battlenet_cert_host_ok(failing_uri or "", host):
            return False
        cert = trusted["cert"]
        if cert is not None and not cert.is_same(certificate):
            return False
        if cert is None:
            subject = certificate.get_subject_name() if hasattr(certificate, "get_subject_name") else ""
            if "Blizzard Battle.net Local Cert" not in str(subject or ""):
                return False
        session.allow_tls_certificate_for_host(certificate, host)
        view.load_uri(failing_uri)
        return True

    def on_create(view, _action):
        popup = WebKit.WebView(related_view=view, settings=view.get_settings(),
                               user_content_manager=view.get_user_content_manager(), vexpand=True, hexpand=True)
        win = Gtk.Window(title="Sign in to Battle.net", default_width=520, default_height=680,
                         transient_for=parent_win, modal=False, destroy_with_parent=True, child=popup)
        popups.append(win)

        def drop(*_a) -> bool:
            if win in popups:
                popups.remove(win)
                win.destroy()
            return True

        popup.connect("ready-to-show", lambda *_: win.present())
        popup.connect("close", drop)
        popup.connect("load-failed-with-tls-errors", on_tls)
        popup.connect("create", on_create)
        watch(popup)
        win.connect("close-request", drop)
        return popup

    def on_decide(_view, decision, dtype) -> bool:
        if dtype in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
            try:
                uri = decision.get_navigation_action().get_request().get_uri() or ""
            except (AttributeError, TypeError):
                return False
            log.info("Battle.net window: %s %s", "pop-up" if dtype == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION
                     else "navigate", safe_url(uri))
        return False

    def on_failed(_view, _event, failing_uri, error) -> bool:
        log.info("Battle.net window: load failed at %s: %s", safe_url(failing_uri or ""),
                 safe_text(str(getattr(error, "message", "") or "")))
        return False

    def watch(view) -> None:
        view.connect("decide-policy", on_decide)
        view.connect("load-failed", on_failed)

    wv.connect("load-failed-with-tls-errors", on_tls)
    wv.connect("create", on_create)
    watch(wv)

    def finish(text: str) -> None:
        if state["done"]:
            return
        state["done"] = True
        on_toast(text)
        dlg.close()

    gone = {"source": 0}

    def stop_gone_timer() -> None:
        if gone["source"]:
            GLib.source_remove(gone["source"])
            gone["source"] = 0

    def client_gone() -> bool:
        gone["source"] = 0
        finish("Battle.net closed before it was signed in")
        return False

    def on_notify(method: str, p) -> bool:
        if method == "game.authConfirmed" and isinstance(p, dict) and p.get("gameId") == game_id:
            finish("Battle.net app signed in")
        elif method == "game.state":
            if isinstance(p, dict) and p.get("gameId") == game_id:
                stop_gone_timer()        # still (or again) running: Battle.net restarts itself
            elif not gone["source"]:
                # The client is gone: nothing left to hand the sign-in to.
                gone["source"] = GLib.timeout_add_seconds(BATTLENET_GONE_SECONDS, client_gone)
        return False

    def closed(*_a) -> None:
        daemon.off_notification(on_notify)
        stop_gone_timer()
        for win in popups:
            win.destroy()
        popups.clear()
        wv.stop_loading()
        if on_closed:
            on_closed()

    daemon.on_notification(on_notify)
    dlg.connect("closed", closed)
    tv.set_content(box)
    dlg.set_child(tv)
    dlg.present(parent_win)
    wv.load_uri(url)
    return dlg
