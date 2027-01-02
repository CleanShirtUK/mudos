"""Unit tests for Store trailers, app storefront curation, and fallbacks."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.flatpak import UTILITY_APPS
from mudosd.store import CURATED_APKS, Store, _apk_app_item, _flatpak_app_item, offer, trailer_url


def _make_store(games=None):
    db = SimpleNamespace(
        setting=lambda k, d=None: "GB" if k == "storeCountry" else d,
        games=lambda: list(games or []),
    )
    rpc = SimpleNamespace(notify=lambda *a, **kw: None)
    library = SimpleNamespace(providers={})
    metadata = SimpleNamespace(keys=SimpleNamespace(load=dict), uses=lambda *_: False)
    return Store(SimpleNamespace(db=db, rpc=rpc, library=library, metadata=metadata))


class StoreTrailerTests(unittest.IsolatedAsyncioTestCase):
    def test_trailer_url_rejects_youtube_and_non_https(self):
        self.assertEqual(trailer_url([{"mp4": {"480": "https://www.youtube.com/watch?v=abc"}}]), "")
        self.assertEqual(trailer_url([{"mp4": {"480": "https://youtu.be/abc"}}]), "")
        self.assertEqual(trailer_url([{"hls_h264": "https://youtube-nocookie.com/embed/abc"}]), "")
        self.assertEqual(trailer_url([{"mp4": {"480": "http://cdn.example.com/trailer.mp4"}}]), "")
        self.assertEqual(
            trailer_url([
                {"mp4": {"480": "https://youtu.be/abc"}},
                {"mp4": {"480": "https://video.akamai.steamstatic.com/store_trailers/123/movie480.mp4"}},
            ]),
            "https://video.akamai.steamstatic.com/store_trailers/123/movie480.mp4",
        )

    async def test_rpc_game_returns_direct_trailer_for_cross_matched_gog_game(self):
        st = _make_store()
        direct = "https://video.akamai.steamstatic.com/store_trailers/42/movie480.mp4"
        st._steam_search = mock.AsyncMock(return_value=[{
            "key": "hades",
            "title": "Hades",
            "offers": [offer("steam", "1145360", "https://store.steampowered.com/app/1145360/",
                             cents=1999, original=1999, currency="GBP")],
            "art": {"cover": "https://cdn.example/hades.jpg"},
        }])
        st._gog = mock.AsyncMock(return_value=[])
        st._steam_details = mock.AsyncMock(return_value={
            "offer": offer("steam", "1145360", "https://store.steampowered.com/app/1145360/",
                           cents=1999, original=1999, currency="GBP"),
            "summary": "Roguelike dungeon crawler.",
            "trailer": direct,
            "screenshots": [],
        })
        st._gog_details = mock.AsyncMock(return_value={})
        st._epic_link = mock.AsyncMock(return_value=None)

        gog_offer = offer("gog", "1234", "https://www.gog.com/en/game/hades",
                          cents=1999, original=1999, currency="GBP")
        result = await st.rpc_game("Hades", offers=[gog_offer])
        self.assertEqual(result["trailer"], direct)

    async def test_rpc_game_strips_youtube_trailer(self):
        st = _make_store()
        st._steam_search = mock.AsyncMock(return_value=[])
        st._gog = mock.AsyncMock(return_value=[])
        st._steam_details = mock.AsyncMock(return_value={
            "offer": offer("steam", "99", "https://store.steampowered.com/app/99/",
                           cents=999, original=999, currency="GBP"),
            "summary": "Test game.",
            "trailer": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        })
        st._gog_details = mock.AsyncMock(return_value={})
        st._epic_link = mock.AsyncMock(return_value=None)

        steam_offer = offer("steam", "99", "https://store.steampowered.com/app/99/",
                            cents=999, original=999, currency="GBP")
        result = await st.rpc_game("Test Game", offers=[steam_offer])
        self.assertEqual(result["trailer"], "")


class StoreAppsTests(unittest.IsolatedAsyncioTestCase):
    def test_app_store_item_schema(self):
        fp = _flatpak_app_item("org.videolan.VLC", "VLC", "Media player", "Media", "", installed=True)
        self.assertTrue(fp["appStore"])
        self.assertEqual(fp["appKind"], "flatpak")
        self.assertEqual(fp["id"], "org.videolan.VLC")
        self.assertEqual(fp["packageName"], "org.videolan.VLC")
        self.assertTrue(fp["installed"])
        self.assertEqual(fp["offers"], [])
        self.assertIn("icon", fp["art"])
        self.assertIn("wide", fp["art"])
        self.assertIn("cover", fp["art"])

        apk = _apk_app_item(
            "org.jellyfin.androidtv",
            "Jellyfin for Android TV",
            "Media client",
            "Media",
            "https://f-droid.org/repo/org.jellyfin.androidtv/en-US/icon.png",
            "https://f-droid.org/en/packages/org.jellyfin.androidtv",
            installed=False,
        )
        self.assertTrue(apk["appStore"])
        self.assertEqual(apk["appKind"], "apk")
        self.assertEqual(apk["downloadUrl"], "https://f-droid.org/en/packages/org.jellyfin.androidtv")
        self.assertFalse(apk["installed"])
        self.assertEqual(apk["offers"], [])

    async def test_apps_home_falls_back_to_curated_and_excludes_game_recipes(self):
        recipe_id = "org.videolan.VLC"
        st = _make_store(games=[{"provider": "android", "key": "org.xbmc.kodi", "installed": True}])
        st._get = mock.AsyncMock(return_value=None)
        fake_recipe = SimpleNamespace(flatpak=recipe_id)
        with mock.patch("mudosd.store.recipes.load_flatpaks", return_value={"vlc": fake_recipe}):
            items = await st._apps_home()

        flatpak_ids = {i["id"] for i in items if i["appKind"] == "flatpak"}
        apk_ids = {i["packageName"] for i in items if i["appKind"] == "apk"}
        self.assertNotIn(recipe_id, flatpak_ids)
        self.assertEqual(len(flatpak_ids), len(UTILITY_APPS) - 1)
        self.assertEqual(apk_ids, {a["packageName"] for a in CURATED_APKS})
        kodi = next(i for i in items if i["packageName"] == "org.xbmc.kodi")
        self.assertTrue(kodi["installed"])

    async def test_rpc_home_includes_apps_section(self):
        st = _make_store()
        st._ports = mock.AsyncMock(return_value=[])
        st._steam_featured = mock.AsyncMock(return_value={})
        st._gog = mock.AsyncMock(return_value=[])
        st._epic_free = mock.AsyncMock(return_value=([], []))
        st._apps_home = mock.AsyncMock(return_value=[
            _flatpak_app_item("org.mozilla.firefox", "Firefox", "Browser", "Browser", "", installed=False),
            _apk_app_item("org.fdroid.fdroid", "F-Droid", "APK store", "Tools", "", "https://f-droid.org/F-Droid.apk"),
        ])

        res = await st.rpc_home()
        apps_sec = next((s for s in res["sections"] if s["id"] == "apps"), None)
        self.assertIsNotNone(apps_sec)
        self.assertEqual(apps_sec["title"], "Apps (Flatpak & Android)")
        self.assertEqual(len(apps_sec["items"]), 2)
        self.assertTrue(all(i["appStore"] for i in apps_sec["items"]))

    async def test_apps_search_merges_flathub_and_fdroid_with_fallback(self):
        st = _make_store()
        st.flathub = SimpleNamespace(call=mock.Mock(return_value={
            "hits": [
                {"app_id": "com.example.App", "name": "Example Media", "summary": "Streams video",
                 "categories": ["AudioVideo"], "icon": "https://dl.flathub.org/icon.png"},
                {"app_id": "com.example.Game", "name": "Example Game", "summary": "A game",
                 "categories": ["Game"], "icon": "https://dl.flathub.org/game.png"},
            ]
        }))
        st.fdroid = SimpleNamespace(call=mock.Mock(return_value={
            "apps": [
                {"name": "Media Player", "summary": "Plays files",
                 "icon": "https://f-droid.org/icon.png",
                 "url": "https://f-droid.org/en/packages/org.example.mediaplayer"},
            ]
        }))
        with mock.patch("mudosd.store.recipes.load_flatpaks", return_value={}):
            results = await st._apps_search("media")

        ids = {i["id"] for i in results}
        self.assertIn("com.example.App", ids)
        self.assertNotIn("com.example.Game", ids)
        self.assertIn("org.example.mediaplayer", ids)
        self.assertIn("org.videolan.vlc", ids)  # curated APK match

    async def test_resolve_apk_url_for_fdroid_package(self):
        st = _make_store()
        st._get = mock.AsyncMock(return_value={"suggestedVersionCode": 12345})
        resolved = await st._resolve_apk_url("https://f-droid.org/en/packages/org.jellyfin.androidtv",
                                             "org.jellyfin.androidtv")
        self.assertEqual(resolved, "https://f-droid.org/repo/org.jellyfin.androidtv_12345.apk")


if __name__ == "__main__":
    unittest.main()
