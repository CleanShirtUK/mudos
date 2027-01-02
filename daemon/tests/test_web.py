"""The web browser's bookmarks, and the sites a store's sign-out forgets."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from mudosd.providers.base import ProviderError
from mudosd.providers.flatpak import FlatpakProvider
from mudosd.rpc import RpcError
from mudosd.web import BOOKMARKS, SITES, Web


class WebTest(unittest.TestCase):
    def setUp(self):
        self.kept, self.told = {}, []
        db = SimpleNamespace(setting=lambda k, d=None: self.kept.get(k, d), set_setting=self.kept.__setitem__)
        self.web = Web(SimpleNamespace(db=db, rpc=SimpleNamespace(notify=lambda m, p: self.told.append((m, p)))))

    def test_bookmarks_come_and_go(self):
        self.assertEqual(self.web.rpc_status()["bookmarks"], BOOKMARKS)
        url = "https://example.org/guide"
        out = self.web.rpc_set_bookmark(url, "  A \n guide ")
        self.assertEqual(out["bookmarks"][-1], {"url": url, "title": "A guide"})
        self.assertEqual(len(self.web.rpc_set_bookmark(url, "Again")["bookmarks"]), len(BOOKMARKS) + 1)
        self.assertEqual(self.web.rpc_set_bookmark(url, on=False)["bookmarks"], BOOKMARKS)
        for b in BOOKMARKS:
            self.web.rpc_set_bookmark(b["url"], on=False)
        self.assertEqual(self.web.rpc_status()["bookmarks"], [])       # all removed stays so

    def test_only_web_pages(self):
        for url in ("file:///etc/passwd", "mudos://itchio", "javascript:alert(1)", "https://", ""):
            with self.assertRaises(RpcError):
                self.web.rpc_set_bookmark(url)

    def test_a_sign_out_waits_until_the_shell_has_done_it(self):
        self.web.forget("gog")
        self.web.forget("gog")
        self.web.forget("romm")         # signs in on no site
        self.assertEqual(self.told, [("web.forget", {"sites": list(SITES["gog"])})] * 2)
        self.assertEqual(self.web.rpc_status()["forget"], list(SITES["gog"]))
        self.web.rpc_forgotten(["gog.com"])
        self.assertEqual(self.web.rpc_status()["forget"], [])

    def test_media_apps_and_custom_urls(self):
        out = self.web.rpc_media()
        ids = [a["id"] for a in out["apps"]]
        self.assertEqual(ids, ["youtube", "twitch", "plex", "jellyfin", "spotify", "archive"])
        self.assertIsInstance(out["widevine"], bool)
        self.assertTrue(next(a for a in out["apps"] if a["id"] == "spotify")["drm"])
        updated = self.web.rpc_set_media("jellyfin", url="http://192.168.0.10:8096")
        jf = next(a for a in updated["apps"] if a["id"] == "jellyfin")
        self.assertEqual(jf["url"], "http://192.168.0.10:8096")
        added = self.web.rpc_set_media("custom-emby", url="https://emby.example.org", title="Emby")
        self.assertEqual(added["apps"][-1]["title"], "Emby")
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "ftp://example.org"):
            with self.assertRaises(RpcError):
                self.web.rpc_set_media("jellyfin", url=bad)


class WebAppsRpcTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.kept = {}
        db = SimpleNamespace(setting=lambda k, d=None: self.kept.get(k, d), set_setting=self.kept.__setitem__)
        self.fp = FlatpakProvider(SimpleNamespace())
        self.fp.list_apps = AsyncMock(return_value={
            "available": True,
            "reason": "",
            "apps": [{"id": "flatpak:com.discordapp.Discord", "appId": "com.discordapp.Discord", "title": "Discord", "installed": False}],
        })
        self.fp.install_app = AsyncMock(return_value={"installed": True, "appId": "com.discordapp.Discord"})
        self.fp.uninstall_app = AsyncMock(return_value={"uninstalled": True, "appId": "com.discordapp.Discord"})
        self.fp.launch_app = AsyncMock(return_value={"launched": True, "appId": "com.discordapp.Discord"})
        self.notified = []
        ctx = SimpleNamespace(
            db=db,
            rpc=SimpleNamespace(notify=lambda m, p: self.notified.append((m, p))),
            library=SimpleNamespace(providers={"flatpak": self.fp}),
        )
        self.web = Web(ctx)

    async def test_web_apps_and_flatpak_rpcs(self):
        res = await self.web.rpc_apps()
        self.assertEqual([a["id"] for a in res["webApps"]], ["youtube", "twitch", "plex", "jellyfin", "spotify", "archive"])
        self.assertTrue(res["flatpakAvailable"])
        self.assertEqual(res["flatpakApps"][0]["appId"], "com.discordapp.Discord")

        inst = await self.web.rpc_install_flatpak("com.discordapp.Discord")
        self.assertTrue(inst["installed"])
        self.assertEqual(inst["flatpakApps"][0]["appId"], "com.discordapp.Discord")

        launched = await self.web.rpc_launch_flatpak("com.discordapp.Discord")
        self.assertTrue(launched["launched"])
        self.fp.launch_app.assert_awaited_once_with("com.discordapp.Discord")

        removed = await self.web.rpc_uninstall_flatpak("com.discordapp.Discord")
        self.assertTrue(removed["uninstalled"])
        self.assertEqual(
            self.notified,
            [("apps.changed", {"provider": "flatpak"}), ("apps.changed", {"provider": "flatpak"})],
        )

    async def test_flatpak_provider_error_maps_to_rpc_error(self):
        self.fp.install_app = AsyncMock(side_effect=ProviderError("Flatpak is not installed"))
        with self.assertRaises(RpcError):
            await self.web.rpc_install_flatpak("com.discordapp.Discord")


if __name__ == "__main__":
    unittest.main()
