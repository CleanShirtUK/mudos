import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from mudosd.store import Store


class Media(unittest.IsolatedAsyncioTestCase):
    async def test_https_movie_and_still(self):
        data = {"movies": [{"mp4": {"480": "file:///bad"}},
                           {"webm": {"480": "https://example.org/clip"}}],
                "screenshots": [{"path_full": "still"}]}
        store = SimpleNamespace(steam=None, country="GB",
                                _get=AsyncMock(return_value={"1": {"data": data}}))
        result = await Store._steam_details(store, "1")
        self.assertEqual(result["trailer"], "https://example.org/clip")
        self.assertEqual(result["screenshots"], ["still"])
        del data["movies"]
        self.assertEqual((await Store._steam_details(store, "1"))["trailer"], "")

    async def test_stream_and_repeated_media_lookup(self):
        db = SimpleNamespace(game=lambda _: {"extra": {}}, setting=lambda _, default: default)
        store = Store(SimpleNamespace(db=db))
        url = "https://video.akamai.steamstatic.com/example.m3u8"
        store._get = AsyncMock(return_value={"1": {"data": {"movies": [{"hls_h264": url}]}}})
        for _ in range(2):
            self.assertEqual((await store.rpc_media("steam:1"))["trailer"], url)
        store._get.assert_awaited_once()
