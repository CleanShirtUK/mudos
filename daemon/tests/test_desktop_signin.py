"""Mudos Desktop sign-ins: EA's qrc:// hand-off and cookies, Discord/Fluxer
closing by themselves, the Battle.net app callback, and the new stores in
onboarding and Settings (with their pinned CLIs)."""

from __future__ import annotations

import asyncio
import os
import re
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

from mudos_desktop import deps
from mudos_desktop import signin_logic as sl
from mudosd import social
from mudosd.launcher import Launcher
from mudosd.paths import Paths
from mudosd.providers import battlenet as bn
from mudosd.providers import ea
from mudosd.providers import ubisoft as ubi
from mudosd.web_links import url_spool

EA_CAPTURE = re.compile(ea.CAPTURE_PATTERN)


# ---- EA: qrc:// and the session cookies ---------------------------------------
class EaHandoffTests(unittest.TestCase):
    def test_qrc_redirect_with_code_finishes_the_sign_in(self):
        for uri in ("qrc:///html/login_successful.html?code=XYZ", "qrc:/html/login_successful.html?code=XYZ&x=1"):
            self.assertEqual(sl.navigation_verdict(uri, EA_CAPTURE), "capture", uri)

    def test_other_app_schemes_are_stopped_not_followed(self):
        for uri in ("qrc:///html/other.html", "origin2://game/launch", "uplay://launch/1/0"):
            self.assertEqual(sl.navigation_verdict(uri, EA_CAPTURE), "block", uri)

    def test_web_pages_load_normally(self):
        for uri in ("https://signin.ea.com/p/juno/login", "http://127.0.0.1:1/x", "about:blank", "data:text/html,x",
                    "blob:https://ea.com/1", ""):
            self.assertEqual(sl.navigation_verdict(uri, EA_CAPTURE), "allow", uri)
        self.assertEqual(sl.navigation_verdict("https://accounts.ea.com/x?code=1", None), "allow")

    def test_webkit_unsafe_redirect_error_is_a_handoff(self):
        self.assertTrue(sl.handoff_failure("Redirection to URL with a scheme that is not HTTP(S)"))
        self.assertTrue(sl.handoff_failure("Unsupported URI scheme"))
        self.assertFalse(sl.handoff_failure("Could not resolve host name"))
        self.assertFalse(sl.handoff_failure(""))

    def test_cookies_only_from_ea_and_its_subdomains(self):
        cookies = [(".ea.com", "remid", "R" * 40), ("accounts.ea.com", "sid", "S"), ("evil-ea.com", "sid", "X"),
                   ("ea.com.evil.net", "remid", "Y"), (".ea.com", "other", "Z"), ("signin.ea.com", "remid", "")]
        found = sl.cookie_capture(cookies, "ea.com", ["remid", "sid"])
        self.assertEqual(found, {"remid": "R" * 40, "sid": "S"})
        self.assertEqual(sl.cookie_payload(found, ["remid", "sid"]), '{"cookies": {"remid": "' + "R" * 40 + '", "sid": "S"}}')
        self.assertEqual(sl.cookie_payload({}, ["remid", "sid"]), "")

    def test_sign_in_tells_the_desktop_which_cookies_to_capture(self):
        info = ea.SignIn(method="webview", url="https://accounts.ea.com/", capture=ea.CAPTURE_PATTERN,
                         capture_cookie_domain="ea.com", capture_cookie_names=["remid", "sid"]).as_dict()
        self.assertEqual((info["captureCookieDomain"], info["captureCookieNames"]), ("ea.com", ["remid", "sid"]))


# ---- Ubisoft: the provider's capture script, not the login page ---------------
class CaptureScriptTests(unittest.TestCase):
    def _run(self, store: dict, path: str) -> list[str]:
        """The wrapped Ubisoft script in JavaScriptCore (WebKit's engine)."""
        try:
            import gi
            gi.require_version("JavaScriptCore", "6.0")
            from gi.repository import JavaScriptCore as JSC
        except (ImportError, ValueError):
            self.skipTest("JavaScriptCore 6.0 not installed")
        import json
        ctx = JSC.Context()
        ctx.evaluate(
            "var posted=[];var logged=[];var console={log:function(m){logged.push(m)}};"
            "var setInterval=function(){return 1};var clearInterval=function(){};"
            "var window={console:console,webkit:{messageHandlers:{" + sl.CAPTURE_HANDLER + ":{"
            "postMessage:function(m){posted.push(m)}}}}};"
            "var localStorage={getItem:function(k){return " + json.dumps(store) + "[k]||null}};"
            "var location={href:'https://connect.ubisoft.com" + path + "',pathname:'" + path.split("?")[0] + "',"
            "replace:function(){}};", -1)
        ctx.evaluate(sl.capture_script_source(ubi.SIGNIN_CAPTURE_SCRIPT), -1)
        self.assertIsNone(ctx.get_exception())
        return json.loads(ctx.evaluate("JSON.stringify(posted)", -1).to_string())

    def test_login_page_itself_is_no_result(self):
        # The capture pattern matches /login: the desktop must not finish with the form.
        self.assertTrue(re.search(ubi.CAPTURE_PATTERN, ubi.LOGIN_URL))
        self.assertEqual(self._run({}, "/login?appId=x"), [])

    def test_logged_in_page_posts_the_ticket(self):
        import json
        posted = self._run({"PRODloginData": json.dumps({"ticket": "T2", "sessionId": "S2"})}, "/logged-in.html?x")
        self.assertEqual(len(posted), 1)
        parsed = ubi.parse_ubisoft_capture(ubi.LOGGED_IN_URL + "\n" + posted[0])
        self.assertEqual((parsed["ticket"], parsed["sessionId"]), ("T2", "S2"))


# ---- Discord & Fluxer: the dialog closes once the daemon says so ---------------
class SocialStateTests(unittest.TestCase):
    def test_discord_signed_in_when_ready_fluxer_when_signed_in(self):
        ov = {"networks": [{"id": "discord", "state": "ready"}, {"id": "fluxer", "signedIn": False}]}
        self.assertTrue(sl.network_signed_in(ov, "discord"))
        self.assertFalse(sl.network_signed_in(ov, "fluxer"))
        self.assertFalse(sl.network_signed_in({"networks": [{"id": "discord", "state": "checking"}]}, "discord"))
        self.assertFalse(sl.network_signed_in(None, "discord"))

    def test_social_rows(self):
        ov = {"networks": [{"id": "discord", "state": "signedOut"}, {"id": "fluxer", "signedIn": True}]}
        self.assertEqual(sl.social_row_state(ov, "discord")["label"], "Sign In")
        fluxer = sl.social_row_state(ov, "fluxer")
        self.assertEqual((fluxer["label"], fluxer["sensitive"], fluxer["signed_in"]), ("Sign Out", True, True))
        self.assertFalse(sl.social_row_state({"networks": []}, "discord")["visible"])
        setup = sl.social_row_state({"networks": [{"id": "discord", "state": "setup"}]}, "discord")
        self.assertFalse(setup["sensitive"])


class FakeNet:
    id, name, chat = "discord", "Discord", True

    def __init__(self) -> None:
        self.state, self.message, self.ok = "checking", "", False

    def signed_in(self) -> bool:
        return self.ok

    def connecting(self) -> bool:
        return False

    async def friends(self) -> list:
        return []

    def status(self) -> dict:
        return {"id": self.id, "name": self.name, "state": self.state, "message": self.message, "chat": True}


class DesktopSocialRefreshTests(unittest.IsolatedAsyncioTestCase):
    """Desktop runs no social poll loop (start() is console-only), so nothing
    ever sent social.changed once Discord connected in the background."""

    def social(self):
        tmp = Path(tempfile.mkdtemp())
        rpc = Mock()
        ctx = SimpleNamespace(paths=SimpleNamespace(data=tmp, home=tmp), rpc=rpc,
                              library=SimpleNamespace(providers={}), launcher=SimpleNamespace(current=None),
                              db=SimpleNamespace(games=lambda *_: []))
        soc = social.Social(ctx)
        soc.networks = {"discord": FakeNet()}
        return soc, rpc

    def changed_states(self, rpc) -> list[str]:
        return [c.args[1]["networks"][0]["state"] for c in rpc.notify.call_args_list if c.args[0] == "social.changed"]

    async def test_a_sign_in_without_the_poll_loop_still_notifies(self):
        soc, rpc = self.social()
        self.assertIsNone(soc._task)
        soc.networks["discord"].ok = True         # Discord's helper said "ready"
        soc.changed()
        await asyncio.wait_for(soc._once, 2)
        self.assertEqual(self.changed_states(rpc), ["ready"])
        self.assertTrue(sl.network_signed_in(rpc.notify.call_args.args[1], "discord"))

    async def test_changes_coalesce_and_one_during_a_refresh_asks_for_another(self):
        soc, rpc = self.social()
        net = soc.networks["discord"]
        net.ok = True
        soc.changed()
        soc.changed()                              # before it ran: the same refresh
        await asyncio.wait_for(soc._once, 2)
        self.assertEqual(self.changed_states(rpc), ["ready"])

        calls = []

        async def friends():
            calls.append(1)
            if len(calls) == 1:
                soc.changed()                      # signed out while the refresh ran
                net.ok = False
            return []

        net.friends = friends
        soc.changed()
        await asyncio.wait_for(soc._once, 2)
        self.assertEqual(self.changed_states(rpc), ["ready", "ready", "signedOut"])

    async def test_first_overview_on_desktop_leaves_checking(self):
        soc, rpc = self.social()
        await soc.rpc_overview()
        await asyncio.wait_for(soc._once, 2)
        self.assertEqual(self.changed_states(rpc), ["signedOut"])

    async def test_console_loop_is_untouched(self):
        soc, _rpc = self.social()
        soc._task = Mock()                         # the console's poll loop runs
        soc.changed()
        self.assertIsNone(soc._once)
        self.assertTrue(soc._wake.is_set())


# ---- Battle.net: the runtime's loopback callback on Desktop ---------------------
class BattleNetDesktopCallbackTests(unittest.IsolatedAsyncioTestCase):
    def launcher(self, mode: str):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        paths = Paths(home, home / "run")
        paths.ensure()
        bnet = Mock()
        bnet.local_callback_cert_pem = Mock(return_value="-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
        bnet.sync_local_callback_cert = Mock(return_value=True)
        bnet.web_url = AsyncMock(return_value="")
        ctx = SimpleNamespace(paths=paths, rpc=Mock(), mode=mode,
                              library=SimpleNamespace(providers={"battlenet": bnet}))
        launcher = Launcher(ctx)
        launcher.session_env = {"DISPLAY": ":0"}
        launcher.current = {"gameId": "system:battlenet-client", "title": "Battle.net sign-in", "state": "running"}
        launcher._start_auth_watch = Mock()
        spool = url_spool(home)
        spool.mkdir(parents=True)
        (spool / "1.url").write_text("game=system:battlenet-client\nhttps://account.battle.net/login?ref=x\n")
        return launcher, ctx, bnet

    def opened(self, ctx) -> dict:
        calls = [c.args[1] for c in ctx.rpc.notify.call_args_list if c.args[0] == "game.openUrl"]
        self.assertEqual(len(calls), 1)
        return calls[0]

    async def test_desktop_sends_the_callback_certificate_and_leaves_nss_alone(self):
        launcher, ctx, bnet = self.launcher("desktop")
        await launcher._dispatch_links()
        payload = self.opened(ctx)
        self.assertEqual(payload["url"], "https://account.battle.net/login?ref=x")
        self.assertIn("BEGIN CERTIFICATE", payload["localCert"])
        self.assertEqual(payload["localCertHost"], "localbattle.net")
        bnet.sync_local_callback_cert.assert_not_called()
        launcher._start_auth_watch.assert_called_once_with("system:battlenet-client")
        self.assertEqual(sl.link_target(payload), "battlenet")

    async def test_console_keeps_trusting_in_nss(self):
        launcher, ctx, bnet = self.launcher("console")
        await launcher._dispatch_links()
        self.assertNotIn("localCert", self.opened(ctx))
        bnet.sync_local_callback_cert.assert_called_once()

    async def test_sign_in_page_without_a_certificate_says_so(self):
        """B40: it opened, signed in, and never got back to Battle.net."""
        for mode, saved, advice in (("console", True, "start the sign-in again"),
                                    ("desktop", True, "start the sign-in again"),
                                    ("console", False, "email and password"),
                                    ("desktop", False, "email and password")):
            with self.subTest(mode=mode, saved=saved):
                launcher, ctx, bnet = self.launcher(mode)
                bnet.find_local_callback_cert = Mock(return_value=b"")
                bnet.callback_cert_saved = Mock(return_value=saved)
                (url_spool(ctx.paths.home) / "1.url").write_text(
                    "game=system:battlenet-client\nhttps://account.battle.net/login/flow/start"
                    "?ref=x&cb=https%253A%252F%252Flocalbattle.net%253A22885%252F\n")
                with patch("mudosd.launcher.asyncio.sleep", AsyncMock()), \
                        self.assertLogs("mudosd.launcher", "WARNING") as logged:
                    await launcher._dispatch_links()
                self.assertEqual([c.args[0] for c in ctx.rpc.notify.call_args_list], ["notice"])
                self.assertIn(advice, ctx.rpc.notify.call_args.args[1]["text"])
                self.assertNotIn("ref=x", "".join(logged.output))
        # A page that does not come back ("Forgot password") opens.
        launcher, ctx, bnet = self.launcher("console")
        bnet.find_local_callback_cert = Mock(return_value=b"")
        await launcher._dispatch_links()
        self.opened(ctx)
        # Nobody can tell (no openssl): the page opens as before.
        launcher, ctx, bnet = self.launcher("console")
        (url_spool(ctx.paths.home) / "1.url").write_text(
            "game=system:battlenet-client\nhttps://account.battle.net/login?cb=https%3A%2F%2Flocalbattle.net%3A22885\n")
        bnet.can_check_callback_cert = Mock(return_value=False)
        bnet.find_local_callback_cert = Mock(return_value=b"")
        await launcher._dispatch_links()
        self.opened(ctx)

    async def test_desktop_link_watcher_never_takes_the_users_browser(self):
        launcher, _ctx, _bnet = self.launcher("desktop")
        with patch("mudosd.launcher.web_links.register_default", new=AsyncMock()) as register:
            await launcher.start_web_links(register_default=False)
            await launcher.stop_web_links()
        register.assert_not_awaited()
        self.assertIsNone(launcher._browser_handler)
        launcher.set_session_env({"DISPLAY": ":0"})
        self.assertNotIn("BROWSER", launcher.session_env)

    async def test_certificate_waits_for_the_listener(self):
        bnet = Mock()
        bnet.local_callback_cert_pem = Mock(side_effect=["", "", "PEM"])
        from mudosd import launcher as launcher_mod
        self.assertEqual(await launcher_mod._battlenet_callback_cert(bnet, attempts=4, wait=0),
                         {"localCert": "PEM", "localCertHost": "localbattle.net"})
        bnet.local_callback_cert_pem = Mock(return_value="")
        self.assertEqual(await launcher_mod._battlenet_callback_cert(bnet, attempts=2, wait=0), {})

    def test_pem_of_the_listener_certificate(self):
        provider = bn.BattleNetProvider.__new__(bn.BattleNetProvider)
        with patch.object(bn.BattleNetProvider, "find_local_callback_cert", return_value=b"\x30\x03\x02\x01\x01"):
            pem = provider.local_callback_cert_pem()
        self.assertEqual(ssl.PEM_cert_to_DER_cert(pem), b"\x30\x03\x02\x01\x01")
        with patch.object(bn.BattleNetProvider, "find_local_callback_cert", return_value=b""):
            self.assertEqual(provider.local_callback_cert_pem(), "")

    def test_links_go_to_the_right_window(self):
        self.assertEqual(sl.link_target({"gameId": "system:battlenet-client", "url": "https://oauth.battle.net/x"}),
                         "battlenet")
        self.assertEqual(sl.link_target({"gameId": "battlenet:fenris", "url": "https://account.blizzard.com/"}),
                         "battlenet")
        self.assertEqual(sl.link_target({"gameId": "battlenet:fenris", "url": "https://example.com/news"}), "browser")
        self.assertEqual(sl.link_target({"gameId": "ubisoft:1", "url": "https://account.battle.net/"}), "browser")
        self.assertEqual(sl.link_target({"gameId": "system:battlenet-client", "url": "file:///etc/passwd"}), "")
        self.assertEqual(sl.link_target(None), "")

    def test_only_the_loopback_listener_may_present_its_certificate(self):
        self.assertTrue(sl.battlenet_cert_host_ok("https://localbattle.net:22885/callback"))
        self.assertFalse(sl.battlenet_cert_host_ok("https://evil.localbattle.net.example:22885/"))
        self.assertFalse(sl.battlenet_cert_host_ok("https://account.battle.net/"))
        self.assertFalse(sl.battlenet_cert_host_ok("https://127.0.0.1:22885/"))


# ---- New stores in onboarding and Settings, and their CLIs (P1-20) --------------
class DesktopStoresTests(unittest.TestCase):
    def test_new_stores_have_rows_and_features(self):
        ids = [pid for pid, _t, _d in sl.DESKTOP_STORES]
        for pid in ("ea", "ubisoft", "battlenet", "epic", "gog", "xodus"):
            self.assertIn(pid, ids)
        for pid in ("ea", "ubisoft", "battlenet"):
            self.assertIn(pid, deps.FEATURES_BY_ID)
        self.assertEqual([p for p, _ in sl.RUNTIME_STORES], ["ubisoft", "battlenet"])
        self.assertIn("fluxer", [n for n, _t, _d in sl.SOCIAL_NETWORKS])

    def test_store_and_runtime_rows(self):
        self.assertEqual(sl.store_row_state({"available": False, "reason": "no maxima-cli"})["subtitle"],
                         "no maxima-cli")
        signed = sl.store_row_state({"available": True, "account": {"name": "Player"}})
        self.assertEqual((signed["subtitle"], signed["label"]), ("Signed in as Player ✓", "Reconnect"))
        self.assertFalse(sl.runtime_row_state({"account": None})["sensitive"])
        self.assertTrue(sl.runtime_row_state({"account": {"name": "x"}, "client": {}})["sensitive"])
        done = sl.runtime_row_state({"account": {"name": "x"}, "client": {"signedIn": True}})
        self.assertEqual((done["sensitive"], done["signed_in"]), (False, True))

    def test_runtime_rows_while_a_runtime_signs_in(self):
        # P10: the first Ubisoft Connect sign-in installs Connect silently for
        # minutes; its row shows the stage and the other runtime waits.
        busy = {"gameId": "system:ubisoft-client", "title": "Ubisoft sign-in",
                "stage": "Installing Ubisoft Connect…", "detail": "One-time silent setup"}
        ubi = sl.runtime_row_state({"id": "ubisoft", "account": {"name": "x"}, "client": {}}, busy)
        self.assertEqual(ubi["subtitle"], "Installing Ubisoft Connect… One-time silent setup")
        self.assertFalse(ubi["sensitive"])
        bnet = sl.runtime_row_state({"id": "battlenet", "account": {"name": "x"}, "client": {}}, busy)
        self.assertEqual(bnet["subtitle"], "Waiting for Ubisoft sign-in to finish…")
        self.assertFalse(bnet["sensitive"])
        done = sl.runtime_row_state({"id": "battlenet", "account": {"name": "x"},
                                     "client": {"signedIn": True}}, busy)
        self.assertTrue(done["signed_in"])
        idle = sl.runtime_row_state({"id": "battlenet", "account": {"name": "x"}, "client": {}}, None)
        self.assertTrue(idle["sensitive"])

    def test_busy_message_names_what_is_open(self):
        from mudosd.library import busy_message
        self.assertEqual(busy_message({"gameId": "system:ubisoft-client", "title": "Ubisoft sign-in"}),
                         "Wait for the Ubisoft sign-in to finish first.")
        self.assertEqual(busy_message({"gameId": "steam:1", "title": "Celeste"}), "Close Celeste first.")
        self.assertEqual(busy_message(None), "Close the current game or launcher first.")

    def pins(self, script: Path) -> dict[str, tuple[str, str]]:
        text = script.read_text()
        out = {}
        for name in ("optima-cli", "maxima-cli"):
            m = re.search(rf"fetch_tool (?:\"\$bin\" )?{name} \\\s*\n\s*(\S+) \\\s*\n\s*([0-9a-f]{{64}})", text)
            self.assertIsNotNone(m, f"{name} in {script.name}")
            out[name] = (m.group(1), m.group(2))
        return out

    def test_desktop_installer_and_onboarding_pin_what_the_console_pins(self):
        console = self.pins(ROOT / "install.sh")
        desktop = self.pins(ROOT / "desktop/install-desktop.sh")
        self.assertEqual(console, desktop)
        self.assertIn("v0.4.0", console["optima-cli"][0])
        self.assertIn("v0.14.4", console["maxima-cli"][0])
        for tool, name in (("optima_cli", "optima-cli"), ("maxima_cli", "maxima-cli")):
            spec = deps.BUNDLED_TOOLS[tool]
            self.assertEqual((spec.url, spec.sha256), console[name])
            self.assertEqual(spec.dest_rel, f"bin/{name}")
        text = (ROOT / "desktop/install-desktop.sh").read_text()
        self.assertEqual(text.count('system/lib/mudos-maxima-bootstrap" "$LIB/bin/maxima-bootstrap"'), 2)
        self.assertEqual(text.count('system/lib/mudos-maxima-umu-run" "$LIB/bin/maxima-umu-run"'), 2)

    def test_features_need_their_clis(self):
        self.assertEqual(deps.FEATURES_BY_ID["ea"].bundled, ("maxima_cli", "maxima_bootstrap", "maxima_umu_run"))
        self.assertEqual(deps.FEATURES_BY_ID["ubisoft"].bundled, ("optima_cli",))
        self.assertEqual(deps.FEATURES_BY_ID["steam"].bundled, ("aurelia",))
        self.assertEqual(deps.FEATURES_BY_ID["itchio"].bundled, ("butler",))
        self.assertEqual(deps.FEATURES_BY_ID["amazon"].bundled, ("nile",))
        self.assertEqual(deps.FEATURES_BY_ID["xodus"].bundled, ("xodus_cli", "xodus_service"))
        self.assertEqual(deps.FEATURES_BY_ID["emulation"].bundled, ("orbis",))
        self.assertEqual(deps.FEATURES_BY_ID["lsfg"].bundled, ("mako_renderer",))
        self.assertIn("gamescope", deps.FEATURES_BY_ID["big_picture"].packages)
        self.assertIn("waydroid", deps.FEATURES_BY_ID["android"].packages)
        usb = set(deps.FEATURES_BY_ID["usb_accounts"].bundled)
        self.assertTrue({"maxima_cli", "maxima_bootstrap", "optima_cli"} <= usb)
        battlenet = deps.FEATURES_BY_ID["battlenet"].packages
        self.assertTrue({"umu-launcher", "xvfb", "xdotool"} <= set(battlenet))

    def test_missing_clis_show_up_in_the_install_step(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MUDOS_LIBEXEC": tmp}), patch.object(
            deps, "_libexec_search_dirs", return_value=[Path(tmp)]
        ), patch.object(deps.shutil, "which", return_value=None):
            missing, _pkgs = deps.missing_for_features({"ea", "ubisoft"})
            self.assertEqual(missing, ["maxima_cli", "maxima_bootstrap", "maxima_umu_run", "optima_cli"])
            self.assertIn("maxima-cli", deps.feature_missing_names("ea"))
            # The shims come from this checkout, not a download.
            dest = deps.install_bundled_tool("maxima_bootstrap")
            self.assertEqual(dest, Path(tmp) / "bin/maxima-bootstrap")
            self.assertEqual(dest.read_bytes(), (ROOT / "system/lib/mudos-maxima-bootstrap").read_bytes())
            self.assertTrue(os.access(dest, os.X_OK))
            self.assertTrue(deps.is_bundled_installed("maxima_bootstrap"))
            self.assertEqual(deps.missing_for_features({"ea"})[0], ["maxima_cli", "maxima_umu_run"])

    def test_libexec_bundled_tools_resolve_in_providers(self):
        from types import SimpleNamespace

        from mudosd.providers.amazon import nile_binary
        from mudosd.providers.itchio import ItchioProvider
        from mudosd.ps4_pkg import orbis_binary
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in ("bin/nile", "bin/orbis", "butler/butler"):
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("#!/bin/sh\n")
                p.chmod(0o755)
            paths = SimpleNamespace(
                libexec=root,
                data=root / "data",
                provider_config=lambda _name: root / "cfg",
            )
            self.assertEqual(nile_binary(paths), root / "bin/nile")
            self.assertEqual(orbis_binary(paths), root / "bin/orbis")
            itch = ItchioProvider(SimpleNamespace(paths=paths, profile="desktop"))
            self.assertEqual(itch.butler.exe, root / "butler/butler")


# ---- The GTK side, when a display and GTK 4 / libadwaita are here -------------
def _gtk_ready() -> bool:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk  # noqa: F401
        return Gtk.init_check() if hasattr(Gtk, "init_check") else True
    except (ImportError, ValueError):
        return False


class FakeDaemon:
    connected = False

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.listeners: list = []
        self.results: dict[str, object] = {}

    def call(self, method, params=None, callback=None):
        self.calls.append((method, params or {}))
        if callback:
            callback(self.results.get(method), None)

    def on_notification(self, cb):
        self.listeners.append(cb)

    def off_notification(self, cb):
        if cb in self.listeners:
            self.listeners.remove(cb)

    def on_connected(self, cb):
        pass

    def notify(self, method, params):
        for cb in list(self.listeners):
            cb(method, params)


@unittest.skipUnless(_gtk_ready(), "no display or GTK 4 / libadwaita")
class DesktopDialogsGtkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gi.repository import Adw
        Adw.init()

    def window(self):
        from gi.repository import Adw
        win = Adw.Window()
        win.present()
        self.addCleanup(win.destroy)
        return win

    def spin(self, seconds=0.3):
        from gi.repository import GLib
        ctx = GLib.MainContext.default()
        end = GLib.get_monotonic_time() + int(seconds * 1e6)
        while GLib.get_monotonic_time() < end:
            ctx.iteration(False)

    def test_discord_dialog_closes_on_social_changed_and_cleans_up(self):
        from mudos_desktop import dialogs
        daemon = FakeDaemon()
        daemon.results["social.signIn"] = {"url": "https://discord.com/activate?user_code=ABCD", "code": "ABCD"}
        toasts, done = [], []
        with patch.object(dialogs, "open_url") as opened:
            dialogs.open_social_signin_dialog(self.window(), daemon, "discord", toasts.append, lambda: done.append(1))
        opened.assert_called_once()
        self.assertEqual(len(daemon.listeners), 1)
        daemon.notify("social.changed", {"networks": [{"id": "discord", "state": "checking"}]})
        self.assertEqual(toasts, [])
        daemon.notify("social.changed", {"networks": [{"id": "discord", "state": "ready"}]})
        self.spin()
        self.assertEqual(toasts, ["Signed in to Discord"])
        self.assertEqual(done, [1])
        self.assertEqual(daemon.listeners, [])     # listener and poll timer gone with the dialog

    def test_fluxer_dialog_closed_by_hand_cancels_the_handoff(self):
        from mudos_desktop import dialogs
        daemon = FakeDaemon()
        daemon.results["social.signIn"] = {"url": "https://fluxer.app/handoff/X", "code": "ABCD-EFGH-IJK"}
        with patch.object(dialogs, "open_url"):
            dialogs.open_social_signin_dialog(self.window(), daemon, "fluxer", lambda _t: None)
        dlg = self._last_dialog()
        dlg.close()
        self.spin()
        self.assertIn(("social.cancelSignIn", {"network": "fluxer"}), daemon.calls)
        self.assertEqual(daemon.listeners, [])

    def _last_dialog(self):
        from gi.repository import Adw, Gtk
        for top in Gtk.Window.list_toplevels():
            dlg = top.get_visible_dialog() if isinstance(top, Adw.Window) else None
            if isinstance(dlg, Adw.Dialog):
                return dlg
        self.fail("no dialog shown")

    def test_onboarding_and_settings_offer_the_new_stores_and_fluxer(self):
        from gi.repository import Adw
        from mudos_desktop.launcher.settings import SettingsView
        from mudos_desktop.onboarding import OnboardingWindow
        daemon = FakeDaemon()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
            app = Adw.Application(application_id="uk.cleanshirt.MudosDesktop.Test")
            app.register(None)
            win = OnboardingWindow(app, daemon, on_finish=lambda: None)
            self.addCleanup(win.destroy)
            for pid in ("ea", "ubisoft", "battlenet"):
                self.assertIn(pid, win._prov_rows)
                self.assertIn(pid, win._feat_switches)
            self.assertEqual(set(win._runtime_rows), {"ubisoft", "battlenet"})
            win._on_social_status({"networks": [{"id": "fluxer", "signedIn": False}]}, None)
            self.assertTrue(win._social_rows["fluxer"].get_visible())
            self.assertFalse(win._social_rows["discord"].get_visible())
            win._on_providers([{"id": "battlenet", "available": True, "account": {"name": "P"}, "client": {}}], None)
            self.assertTrue(win._runtime_btns["battlenet"].get_sensitive())
            win._client_sign_in("battlenet")
            self.assertIn(("library.clientSignIn", {"provider": "battlenet"}), daemon.calls)

            view = SettingsView(self.window(), daemon, lambda _t: None)
            for pid in ("ea", "ubisoft", "battlenet"):
                self.assertIn(pid, view._account_rows)
            self.assertEqual(set(view._runtime_rows), {"ubisoft", "battlenet"})
            view._on_social({"networks": [{"id": "discord", "state": "ready"}, {"id": "fluxer", "signedIn": True}]}, None)
            self.assertTrue(view.social_grp.get_visible())
            self.assertEqual(view._social_rows["fluxer"][1].get_label(), "Sign Out")


if __name__ == "__main__":
    unittest.main()
