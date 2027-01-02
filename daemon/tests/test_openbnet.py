"""Synthetic snapshots only. No clients, accounts or external services."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from mudosd.__main__ import build_providers
from mudosd.context import Context
from mudosd.db import Database
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers.base import ProviderError
from mudosd.providers.battlenet import BattleNetProvider
from mudosd.providers.openbnet import MAX_BYTES, OpenBNetProvider


class OpenBNetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"XDG_DATA_HOME": str(root / "data")}))
        self.connect = self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.spawn = self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        paths = Paths(root, root)
        db = Database(paths.database)
        self.addCleanup(db.conn.close)
        self.ctx = Context(paths, db, Mock())
        self.provider = OpenBNetProvider(self.ctx)
        self.cache = paths.data / "openbnet" / "catalogue.json"
        self.cache.parent.mkdir()
        self.game = {"product": " Demo_1 ", "title": " Sample game "}

    def tearDown(self):
        self.connect.assert_not_called()
        self.spawn.assert_not_called()

    def snapshot(self, *games):
        self.cache.write_text(json.dumps({"games": games}), encoding="utf-8")

    def test_registration_requires_explicit_boolean_and_keeps_battlenet(self):
        self.snapshot(self.game)
        defaults = [p.id for p in build_providers(self.ctx)]
        self.assertNotIn("openbnet", defaults)
        self.assertEqual(defaults.count("battlenet"), 1)
        for value in (False, None, "true", 1, {}, True):
            with self.subTest(value=value):
                self.ctx.db.set_setting("openbnet.enabled", value)
                providers = build_providers(self.ctx)
                ids = [p.id for p in providers]
                self.assertEqual(ids, defaults + (["openbnet"] if value is True else []))
                self.assertIsInstance(providers[ids.index("battlenet")], BattleNetProvider)
                if value is True:
                    self.assertIsInstance(providers[-1], OpenBNetProvider)

    async def test_missing_cache_is_unavailable_and_does_not_create_files(self):
        ok, reason = await self.provider.available()
        self.assertFalse(ok)
        self.assertIn("catalogue.json", reason)
        with self.assertRaisesRegex(ProviderError, "could not read"):
            await self.provider.catalogue()
        self.assertFalse(self.cache.exists())

    async def test_symlink_is_refused(self):
        self.snapshot(self.game)
        fixture = self.cache.rename(self.cache.with_suffix(".fixture"))
        self.cache.symlink_to(fixture)
        self.assertFalse((await self.provider.available())[0])
        with self.assertRaises(ProviderError):
            await self.provider.catalogue()

    async def test_no_account_or_saved_sign_in(self):
        self.snapshot(self.game)
        self.assertEqual(await self.provider.available(), (True, ""))
        self.assertFalse(self.provider.needs_account)
        self.assertIsNone(await self.provider.account())
        self.assertFalse(self.provider.has_credentials())
        self.assertIsNone(await self.provider.xbox_link_status())
        self.assertFalse(self.provider.supports_native_install)
        self.assertFalse(self.provider.supports_guided_install)
        self.assertEqual(await self.provider.updates(), [])

    async def test_catalogue_normalises_and_filters_fields(self):
        self.snapshot({**self.game, "download_size": 1024, "extra": {"owned": True},
                       "installed": True, "install_path": "ignored", "art": {"cover": "ignored"}})
        [entry] = await self.provider.catalogue()
        self.assertEqual(entry["key"], "demo_1")
        self.assertEqual(entry["title"], "Sample game")
        self.assertEqual(entry["platform"], "windows")
        self.assertEqual(entry["download_size"], 1024)
        self.assertFalse(entry["installed"])
        self.assertEqual(entry["install_path"], "")
        self.assertEqual(entry["install_size"], 0)
        self.assertEqual(set(entry["extra"]), {"unsupported"})
        self.assertNotIn("art", entry)
        self.snapshot()
        self.assertEqual(await self.provider.catalogue(), [])

    async def test_refresh_with_fake_anticheat_service_and_temporary_database(self):
        self.snapshot(self.game, {"product": "Demo-2", "title": "Second",
                                  "install": {"build": " 1.2 ", "size": 4096, "path": "ignored"}})
        library = Library(self.ctx, [self.provider])
        library.anticheat.table = AsyncMock(return_value={})
        library.quiet = True
        await library.refresh_now("openbnet")
        library.anticheat.table.assert_awaited_once()
        game = self.ctx.db.game("openbnet:demo-2")
        self.assertTrue(game["installed"])
        self.assertEqual(game["install_size"], 4096)
        self.assertEqual(game["extra"]["build"], "1.2")
        self.assertTrue(game["extra"]["unsupported"])
        root = self.ctx.paths.install_root("openbnet")
        self.assertEqual(game["install_path"], str(root / "demo-2"))
        self.assertFalse(root.exists())
        self.assertEqual((await library.provider_state(self.provider))["games"], 2)
        self.cache.write_bytes(b"{")
        with self.assertLogs("mudosd.library", "WARNING"):
            await library.refresh_now("openbnet")
        self.assertEqual(len(self.ctx.db.games("openbnet")), 2)

    async def test_invalid_snapshots_fail_as_a_whole(self):
        for data in (b"{", b"\xff", b"[]", b"{}", b'{"games":{}}', b" " * MAX_BYTES + b'{"games":[]}'):
            with self.subTest(length=len(data)):
                self.cache.write_bytes(data)
                with self.assertRaisesRegex(ProviderError, "valid catalogue"):
                    await self.provider.catalogue()

    async def test_invalid_entries_and_duplicates_reject_entire_snapshot(self):
        for invalid in (None, {"product": "demo_1"}, {"product": "../other"},
                        {"product": "a/b"}, {"product": 1}, {"title": " "}, {"title": "\ud800"},
                        {"download_size": -1}, {"download_size": True}, {"download_size": 2**63},
                        {"install": None}, {"install": []}, {"install": {"build": "x"}},
                        {"install": {"build": "", "size": 0}}, {"install": {"build": "x", "size": 1.2}}):
            with self.subTest(invalid=invalid):
                row = {"product": "other", "title": "Second", **invalid} if isinstance(invalid, dict) else invalid
                self.snapshot(self.game, row)
                with self.assertRaisesRegex(ProviderError, "valid catalogue"):
                    await self.provider.catalogue()

    async def test_live_operations_fail_without_side_effects(self):
        self.snapshot(self.game)
        before = self.cache.read_bytes()
        p = self.provider
        for operation in (p.sign_in_start(), p.sign_in_complete("ignored"), p.sign_out(),
                          p.install({}, Mock(), install_root=self.cache.parent), p.uninstall({}),
                          p.update({}, Mock()), p.launch({}), p.complete_xbox_link("ignored"),
                          p.open_client(), p.client_sign_in(), p.sign_in_message({})):
            with self.subTest(operation=operation), self.assertRaisesRegex(ProviderError, "OpenBNet"):
                await operation
        self.assertEqual(self.cache.read_bytes(), before)
