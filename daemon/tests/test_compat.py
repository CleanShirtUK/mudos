"""Tests for ProtonDB, Steam Deck Verified, UMU mapping, and emulator compatibility badges (F2)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mudosd.compat import CompatibilityService
from mudosd.context import Context
from mudosd.db import Database
from mudosd.library import Library, public_game
from mudosd.paths import Paths
from mudosd.providers.base import Provider
from mudosd.rpc import RpcServer


class StubProvider(Provider):
    id = "steam"
    name = "Steam"


class CompatTests(unittest.TestCase):
    def _make_ctx(self, tmp: Path) -> Context:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.compat = CompatibilityService(ctx)
        ctx.library = Library(ctx, [StubProvider(ctx)])
        return ctx

    def test_instant_badges_for_native_and_retro_cores(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            try:
                g_native = {"id": "ports:sm64", "provider": "ports", "platform": "linux", "extra": {}}
                b1 = ctx.compat.cached_for(g_native)
                self.assertEqual(b1["tier"], "native")
                self.assertEqual(b1["tone"], "good")

                g_snes = {"id": "romm:10", "provider": "romm", "platform": "snes", "extra": {"system": "snes"}}
                b2 = ctx.compat.cached_for(g_snes)
                self.assertEqual(b2["tier"], "verified_core")
                self.assertEqual(b2["label"], "Verified Core")

                g_ac = {"id": "epic:fn", "provider": "epic", "platform": "windows",
                        "extra": {"unsupported": "Uses unsupported kernel anti-cheat"}}
                b3 = ctx.compat.cached_for(g_ac)
                self.assertEqual(b3["tier"], "unsupported")
                self.assertEqual(b3["tone"], "bad")
            finally:
                ctx.compat.close()

    def test_protondb_and_deck_lookup_with_umu_mapping_and_cache(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            try:
                def fake_http(url: str, timeout: float = 8.0):
                    if "umu_api.php" in url:
                        return [{"umu_id": "umu-1145360"}]
                    if "protondb.com" in url:
                        return {"tier": "platinum", "score": 0.96, "total": 420}
                    if "ajaxgetdeckappcompatibilityreport" in url:
                        return {"results": {"resolved_category": 3}}
                    return {}

                g = {"id": "epic:hades", "provider": "epic", "key": "hades",
                     "title": "Hades", "platform": "windows", "installed": True,
                     "install_size": 0, "download_size": 0, "art": {}, "extra": {"appName": "hades"},
                     "last_played": 0, "playtime": 0, "added_at": 0}
                with patch("mudosd.compat._http_json", side_effect=fake_http):
                    badge = asyncio.run(ctx.compat.lookup(g))
                self.assertEqual(badge["tier"], "platinum")
                self.assertEqual(badge["deckStatus"], "verified")
                self.assertEqual(badge["steamAppId"], "1145360")

                # Cached on public_game immediately with no network call
                pub = public_game(g, compat=ctx.compat)
                self.assertEqual(pub["compat"]["tier"], "platinum")
            finally:
                ctx.compat.close()


if __name__ == "__main__":
    unittest.main()
