"""Adults-only games in the Store: hidden unless the player shows them."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import steam_art
from mudosd.store import Store, merge


def gog(title, *tags):
    return {"id": title, "title": title, "tags": [{"slug": t} for t in tags]}


class Adult(unittest.IsolatedAsyncioTestCase):
    def store(self, **settings):
        db = SimpleNamespace(setting=lambda k, d=None: settings.get(k, d), set_setting=settings.__setitem__)
        told = []
        store = Store(SimpleNamespace(db=db, rpc=SimpleNamespace(notify=lambda *a: told.append(a)),
                                      library=SimpleNamespace(providers={})))
        store._mark_owned = lambda items: items
        store.told = told
        return store

    def test_only_steams_adults_only_category_counts(self):
        rows = [{"appid": 1, "content_descriptorids": [1, 2, 5]}, {"appid": 2, "content_descriptorids": [1, 3]}, {"appid": 3}]
        adult = set()
        steam_art.ask(SimpleNamespace(call=lambda *_, **__: {"response": {"store_items": rows}}), [1, 2, 3], adult)
        self.assertEqual(adult, {"2"})

    async def test_search_hides_them_and_shows_them_when_asked(self):
        store = self.store()
        store._get = AsyncMock(side_effect=lambda http, url, **_: {"products": [gog("Ordinary", "mature", "nudity"), gog("Adult", "nsfw")]}
                               if "gog" in url else {"items": [{"type": "app", "id": 7, "name": "Steamy"}, {"type": "app", "id": 8, "name": "Plain"}]})
        def ask(_http, _apps, adult):
            adult.add("7")
            return {}
        with patch.object(steam_art, "ask", ask):
            names = [i["title"] for i in (await store.rpc_search("x"))["items"]]
            self.assertEqual(names, ["Plain", "Ordinary"])
            self.assertEqual(store.rpc_set_hide_adult(False), {"hideAdult": False})
            names = [i["title"] for i in (await store.rpc_search("x"))["items"]]
        self.assertEqual(names, ["Steamy", "Plain", "Ordinary", "Adult"])
        self.assertEqual(store.told, [("store.changed", {"hideAdult": False})])     # an open Store reads again

    def test_one_stores_word_is_enough(self):
        one = {"key": "a", "title": "A", "offers": [{"store": "steam"}], "art": {}}
        two = {"key": "a", "title": "A", "offers": [{"store": "gog"}], "art": {}, "adult": True}
        self.assertTrue(merge([one, two])[0]["adult"])


if __name__ == "__main__":
    unittest.main()
