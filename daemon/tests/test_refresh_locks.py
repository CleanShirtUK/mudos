"""P1-14: sign-in refreshes through store CLIs never run at the same time:
one `gogdl auth` serves every caller, and optima-cli calls that can spend
Ubisoft's single-use remember-me ticket take turns."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd import social
from mudosd.providers import gog, ubisoft
from mudosd.providers.base import ProviderError


class GogTokenSingleFlight(unittest.TestCase):
    def test_one_gogdl_auth_for_concurrent_callers_and_cached(self):
        home = Path(tempfile.mkdtemp())
        p = gog.GogProvider.__new__(gog.GogProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home, provider_config=lambda pid: home / pid))
        p.auth_file.write_text("{}")
        p._cli = lambda *a: ["gogdl", *a]
        calls = []

        async def run(argv, timeout=0):
            calls.append(argv)
            await asyncio.sleep(0.05)
            return json.dumps({"access_token": f"tok{len(calls)}", "expires_in": 3600})

        async def go():
            with mock.patch.object(gog.procutil, "run", run):
                toks = await asyncio.gather(*(p._token() for _ in range(5)))
                again = await p._token()
                return toks, again

        toks, again = asyncio.run(go())
        self.assertEqual(len(calls), 1)
        self.assertEqual(set(toks), {"tok1"})
        self.assertEqual(again, "tok1")          # cached until shortly before it expires


    def test_a_token_is_kept_no_longer_than_gog_does(self):
        """gogdl's expires_in counts from its loginTime: half an hour of 401s."""
        home = Path(tempfile.mkdtemp())
        p = gog.GogProvider.__new__(gog.GogProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home, provider_config=lambda pid: home / pid))
        p.auth_file.write_text("{}")
        p._cli = lambda *a: ["gogdl", *a]
        run = mock.AsyncMock(return_value=json.dumps({"access_token": "old", "expires_in": 3600,
                                                      "loginTime": time.time() - 3300}))
        with mock.patch.object(gog.procutil, "run", run), mock.patch.object(gog.time, "monotonic", lambda: 1000.0):
            asyncio.run(p._token())
        self.assertLessEqual(p._token_cache[0], 1000.0 + 300)


class GogFriends(unittest.TestCase):
    """GOG's chat service refuses a token (401) while the library still works."""

    def setUp(self):
        self.tokens, self.good, self.asked = ["t1"], set(), []
        store = SimpleNamespace(user_id=lambda: "7", has_credentials=lambda: True, _token=self.token, fresh_token=self.fresh)
        ctx = SimpleNamespace(library=SimpleNamespace(providers={"gog": store}))
        self.net = social.GogNetwork(SimpleNamespace(ctx=ctx))
        self.store = store
        patch = mock.patch.object(social, "_get_json", self.get)
        patch.start()
        self.addCleanup(patch.stop)

    async def token(self):
        return self.tokens[0]

    async def fresh(self):
        if len(self.tokens) > 1:
            self.tokens.pop(0)
        return self.tokens[0]

    def get(self, url, token, _scheme):
        self.asked.append(token)
        if token not in self.good:
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
        return {"items": [{"user": {"id": "9", "username": "Sam"}}]}

    def test_an_old_token_is_renewed(self):
        self.tokens, self.good = ["old", "new"], {"new"}
        self.assertEqual([f["name"] for f in asyncio.run(self.net.friends())], ["Sam"])
        self.assertEqual(self.asked, ["old", "new"])

    def test_a_refusal_is_said_and_not_asked_for_ever(self):
        for _ in range(3):
            with self.assertRaisesRegex(ProviderError, "friends list"):
                asyncio.run(self.net.friends())
        self.assertEqual(self.asked, ["t1"])
        self.tokens, self.good = ["t2"], {"t2"}         # renewed, or signed in again
        self.assertEqual(len(asyncio.run(self.net.friends())), 1)

    def test_no_account_number_is_not_an_empty_list(self):
        self.store.user_id = lambda: ""
        with self.assertRaises(ProviderError):
            asyncio.run(self.net.friends())


class UbisoftOptimaTurns(unittest.TestCase):
    def test_refresh_and_list_games_never_overlap(self):
        p = ubisoft.UbisoftProvider.__new__(ubisoft.UbisoftProvider)
        p._optima = lambda: "/usr/bin/optima-cli"
        p._optima_env = dict
        running = {"now": 0, "max": 0}

        class Proc:
            returncode = 0

            async def communicate(self):
                running["now"] += 1
                running["max"] = max(running["max"], running["now"])
                await asyncio.sleep(0.03)
                running["now"] -= 1
                return b"", b""

        async def exec_(*a, **k):
            return Proc()

        async def go():
            with mock.patch.object(ubisoft.asyncio, "create_subprocess_exec", exec_):
                await asyncio.gather(p._run_optima("refresh"), p._run_optima("list-games", "--json"),
                                     p._run_optima("refresh"))
        asyncio.run(go())
        self.assertEqual(running["max"], 1)


if __name__ == "__main__":
    unittest.main()


class EpicSessionSingleFlight(unittest.TestCase):
    def test_one_legendary_status_for_concurrent_callers(self):
        from mudosd.providers import epic
        home = Path(tempfile.mkdtemp())
        cfg = home / "epic"
        cfg.mkdir()
        (cfg / "user.json").write_text(json.dumps({"access_token": "old", "expires_at": "2000-01-01T00:00:00.000Z"}))
        p = epic.EpicProvider.__new__(epic.EpicProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(provider_config=lambda pid: home / pid))
        calls = []

        async def run(*args, timeout=0):
            calls.append(args)
            await asyncio.sleep(0.05)
            (cfg / "user.json").write_text(json.dumps({"access_token": "new",
                                                       "expires_at": "2999-01-01T00:00:00.000Z"}))
            return ""
        p._run = run

        async def go():
            return await asyncio.gather(*(p.session() for _ in range(4)))
        out = asyncio.run(go())
        self.assertEqual(len(calls), 1)
        self.assertEqual({t["access_token"] for t in out}, {"new"})
