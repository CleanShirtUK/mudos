"""A big library's artwork: IGDB searches ten to a call, and a service
that says "too many requests" is called more slowly from then on (P3)."""
import io
import json
import unittest
import urllib.error
from unittest import mock

from mudosd.metadata import Http, Igdb


class SearchManyTest(unittest.TestCase):
    def test_ten_titles_one_call(self):
        import re
        igdb = Igdb.__new__(Igdb)
        calls = []

        def query(endpoint, body):
            calls.append((endpoint, body))
            if endpoint == "multiquery":
                parts = body.split("\n")
                names = [m.group(1) if (m := re.search(r'name ~ "([^"]+)"', p)) else f"Game {n}" for n, p in enumerate(parts)]
                return [{"name": str(n), "result": [{"id": 100 + n, "name": names[n]}]}
                        for n in range(len(parts)) if n != 3]           # one missed by exact name match
            if endpoint == "games":
                if 'search "Need for Speed Carbon"' in body:
                    return [{"id": 99, "name": "Need for Speed: Carbon"}]
                return []
            raise AssertionError(endpoint)
        igdb.query = query
        wanted = [(f"Game {n}", (6,)) for n in range(12)]
        wanted[3] = ("Need for Speed Carbon", (6,))
        found = igdb.search_many(wanted)
        multiquery_calls = [c for c in calls if c[0] == "multiquery"]
        games_calls = [c for c in calls if c[0] == "games"]
        self.assertEqual(len(multiquery_calls), 2)                   # 10 + 2
        self.assertEqual(len(games_calls), 1)                        # fallback only for index 3
        self.assertIn('query games "0" { fields id,name,alternative_names.name; where name ~ "Game 0" & platforms = (6); limit 10; };', multiquery_calls[0][1])
        self.assertNotIn('search "', multiquery_calls[0][1])
        self.assertIn('search "Need for Speed Carbon"', games_calls[0][1])
        self.assertEqual(found[:5], [100, 101, 102, 99, 104])
        self.assertEqual(found[10:], [100, 101])

    def test_single_title_skips_multiquery(self):
        igdb = Igdb.__new__(Igdb)
        calls = []

        def query(endpoint, body):
            calls.append((endpoint, body))
            return [{"id": 99, "name": "Need for Speed: Carbon"}]
        igdb.query = query
        self.assertEqual(igdb.search_many([("Need for Speed Carbon", (6,))]), [99])
        self.assertEqual([c[0] for c in calls], ["games"])


class SlowDownTest(unittest.TestCase):
    def test_429_widens_the_gap(self):
        http = Http(0.1)
        answers = [urllib.error.HTTPError("https://x.test/a", 429, "Too Many", {}, None),
                   io.BytesIO(json.dumps({"ok": 1}).encode())]

        class Resp:
            def __init__(self, body): self.body = body
            def __enter__(self): return self.body
            def __exit__(self, *a): return False

        def urlopen(req, timeout):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return Resp(a)
        with mock.patch("urllib.request.urlopen", urlopen), mock.patch("time.sleep"):
            self.assertEqual(http.call("https://x.test/a", headers={}), {"ok": 1})
        self.assertAlmostEqual(http.gap, 0.2)


if __name__ == "__main__":
    unittest.main()
