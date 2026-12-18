"""Browser handoff for native applications and Wine, including SSO callbacks."""

import asyncio
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from mudosd import procutil, web_links
from mudosd.launcher import Launcher
from mudosd.paths import Paths
from mudosd.providers import windows


class WebLinkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "console home"
        self.home.mkdir()
        self.ctx = SimpleNamespace(paths=Paths(self.home, self.home / "run"), rpc=Mock(),
                                   library=SimpleNamespace(providers={}))
        self.launcher = Launcher(self.ctx)
        self.addAsyncCleanup(self.launcher.stop_web_links)

    def write_link(self, url):
        handler = web_links.url_handler(self.home)
        return subprocess.run([str(handler), url], check=False, capture_output=True)

    async def test_native_and_wine_links_reach_same_browser_with_queries_intact(self):
        url = "https://battle.net/login?state=fixture&redirect_uri=http%3A%2F%2Flocalhost%3A12345"
        callback = "http://localhost:12345/?code=fixture&state=fixture"
        self.assertEqual(self.write_link(url).returncode, 0)
        spool = web_links.url_spool(self.home)
        item, = spool.glob("*.url")
        self.assertEqual(stat.S_IMODE(item.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(spool.stat().st_mode), 0o700)
        self.launcher.current = {"gameId": "system:battlenet-launcher", "title": "Battle.net"}
        await self.launcher._dispatch_links()
        self.ctx.rpc.notify.assert_called_once_with("game.openUrl", {
            "gameId": "system:battlenet-launcher", "title": "Battle.net", "url": url,
        })
        self.assertEqual(list(spool.glob("*.url")), [])
        self.launcher.current = None
        self.assertEqual(self.write_link(callback).returncode, 0)
        await self.launcher._dispatch_links()
        self.ctx.rpc.notify.assert_called_with("game.openUrl", {"gameId": "", "title": "", "url": callback})

    async def test_link_from_closed_launcher_does_not_open_over_home_or_another_game(self):
        with patch.dict(os.environ, {"MUDOS_GAME_ID": "system:battlenet-launcher"}):
            self.assertEqual(self.write_link("https://example.test/stale").returncode, 0)
            await self.launcher._dispatch_links()
            self.launcher.current = {"gameId": "system:ea-launcher", "title": "EA app"}
            self.assertEqual(self.write_link("https://example.test/also-stale").returncode, 0)
        await self.launcher._dispatch_links()
        self.ctx.rpc.notify.assert_not_called()

    async def test_malformed_requests_are_discarded_and_store_rewriting_is_retained(self):
        self.assertNotEqual(self.write_link("file:///etc/passwd").returncode, 0)
        self.assertEqual(self.write_link("https://[invalid").returncode, 0)
        self.assertEqual(self.write_link("https://example.test/\nhttps://second.test").returncode, 0)
        provider = Mock(web_url=AsyncMock(return_value="https://example.test/signed-in"))
        self.ctx.library.providers["test"] = provider
        await self.launcher._dispatch_links()
        self.ctx.rpc.notify.assert_not_called()
        self.assertEqual(self.write_link("https://example.test/").returncode, 0)
        await self.launcher._dispatch_links()
        provider.web_url.assert_awaited_once_with("https://example.test/")
        self.ctx.rpc.notify.assert_called_once_with("game.openUrl", {
            "gameId": "", "title": "", "url": "https://example.test/signed-in",
        })

    async def test_stale_link_is_removed_on_start_and_watcher_works_at_home(self):
        self.assertEqual(self.write_link("https://example.test/stale").returncode, 0)
        with patch.object(web_links, "register_default", new=AsyncMock()) as register:
            await self.launcher.start_web_links()
        handler = web_links.url_handler(self.home)
        command = self.ctx.paths.libexec / "mudos-open-url"
        if not command.is_file():
            command = handler
        register.assert_awaited_once_with(self.home, command)
        self.assertEqual(list(web_links.url_spool(self.home).glob("*.url")), [])
        with patch.object(self.launcher, "_publish_session_env", new=AsyncMock()):
            self.launcher.set_session_env({"DISPLAY": ":1"})
        self.assertEqual(self.launcher.session_env["BROWSER"], str(command))
        self.assertEqual(self.write_link("https://example.test/current").returncode, 0)
        for _ in range(20):
            if self.ctx.rpc.notify.called:
                break
            await asyncio.sleep(0.05)
        self.ctx.rpc.notify.assert_called_once_with("game.openUrl", {
            "gameId": "", "title": "", "url": "https://example.test/current",
        })

    async def test_existing_prefix_is_registered_and_repaired_after_registry_reset(self):
        prefix = self.home / "Games/prefixes/battlenet-client"
        registry = prefix / "pfx/user.reg"
        handler = web_links.url_handler(self.home)
        env = {"GAMEID": "umu-default", "WINEPREFIX": str(prefix)}

        async def regedit(argv, **kwargs):
            self.assertEqual(argv[:2], ["umu-run", "regedit"])
            self.assertEqual(kwargs["env"]["WINEPREFIX"], str(prefix))
            self.assertIn(str(handler), (prefix / "mudos-links.reg").read_text())
            registry.parent.mkdir(parents=True, exist_ok=True)
            registry.write_text(f'"Browsers"="{handler}"')

        with patch.object(windows, "umu_run", return_value="umu-run"), patch.object(
            procutil, "run", new=AsyncMock(side_effect=regedit)
        ) as run:
            await windows.prepare_prefix(self.home, prefix, env)
            self.assertTrue((prefix / ".mudos-links").is_file())
            await windows.prepare_prefix(self.home, prefix, env)
            run.assert_awaited_once()
            registry.write_text("[Software]")
            await windows.prepare_prefix(self.home, prefix, env)
            self.assertEqual(run.await_count, 2)

    @unittest.skipUnless(shutil.which("xdg-mime"), "xdg-utils is unavailable")
    async def test_native_http_and_https_defaults_in_isolated_xdg_directories(self):
        data = self.home / "data"
        config = self.home / "config"
        data.mkdir()
        config.mkdir()
        env = {"XDG_DATA_HOME": str(data), "XDG_CONFIG_HOME": str(config), "XDG_CURRENT_DESKTOP": "X-Generic",
               "XDG_DATA_DIRS": str(data), "XDG_CONFIG_DIRS": str(config), "MUDOS_HOME": str(self.home)}
        web_links.url_handler(self.home)
        command = Path(__file__).resolve().parents[2] / "system/lib/mudos-open-url"
        with patch.dict(os.environ, env):
            await web_links.register_default(self.home, command)
            for scheme in ("http", "https"):
                default = await procutil.run(["xdg-mime", "query", "default", f"x-scheme-handler/{scheme}"],
                                             timeout=10)
                self.assertEqual(default.strip(), web_links.DESKTOP_ID)
        desktop_file = data / "applications" / web_links.DESKTOP_ID
        desktop = desktop_file.read_text()
        self.assertIn(f"Exec={command} %u", desktop)
        self.assertIn("MimeType=x-scheme-handler/http;x-scheme-handler/https;", desktop)
        if shutil.which("gio"):
            # Exercise the registered command through the desktop-file parser,
            # including a handler path containing a space.
            url = "https://example.test/auth?state=fixture"
            await procutil.run(["gio", "launch", str(desktop_file), url], env=env, timeout=10)
            for _ in range(20):
                if list(web_links.url_spool(self.home).glob("*.url")):
                    break
                await asyncio.sleep(0.05)
            await self.launcher._dispatch_links()
            self.ctx.rpc.notify.assert_called_once_with("game.openUrl", {"gameId": "", "title": "", "url": url})
            self.ctx.rpc.notify.reset_mock()
        if shutil.which("xdg-open"):
            # Exercise the generic Linux browser opener with no host-browser
            # fallback and an isolated MIME configuration/display environment.
            url = "https://example.test/xdg?state=fixture"
            await procutil.run(["xdg-open", url], env={**env, "DISPLAY": ":123", "BROWSER": "/bin/false"}, timeout=10)
            await self.launcher._dispatch_links()
            self.ctx.rpc.notify.assert_called_once_with("game.openUrl", {"gameId": "", "title": "", "url": url})
