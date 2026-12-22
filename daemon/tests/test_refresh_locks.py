"""P1-14: sign-in refreshes through store CLIs never run at the same time:
one `gogdl auth` serves every caller, and optima-cli calls that can spend
Ubisoft's single-use remember-me ticket take turns."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.providers import gog, ubisoft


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
