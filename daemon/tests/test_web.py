"""The web browser's bookmarks, and the sites a store's sign-out forgets."""
import unittest
from types import SimpleNamespace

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


if __name__ == "__main__":
    unittest.main()
