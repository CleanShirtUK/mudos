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
        igdb = Igdb.__new__(Igdb)
        calls = []

        def query(endpoint, body):
            import re
            calls.append((endpoint, body))
            parts = body.split("\n")
            names = [m.group(1) if (m := re.search(r'search "([^"]+)"', p)) else f"Game {n}" for n, p in enumerate(parts)]
            return [{"name": str(n), "result": [{"id": 100 + n, "name": names[n]}]}
                    for n in range(len(parts)) if n != 3]           # one not found
        igdb.query = query
        wanted = [(f"Game {n}", (6,)) for n in range(12)]
        found = igdb.search_many(wanted)
        self.assertEqual(len(calls), 2)                              # 10 + 2
        self.assertTrue(all(e == "multiquery" for e, _ in calls))
        self.assertIn('query games "0" { search "Game 0";', calls[0][1])
        self.assertEqual(found[:5], [100, 101, 102, 0, 104])
        self.assertEqual(found[10:], [100, 101])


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
