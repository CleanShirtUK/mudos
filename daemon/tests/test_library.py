import unittest
from types import SimpleNamespace
from unittest import mock

from mudosd import library


class UninstallPartsTest(unittest.TestCase):
    def setUp(self):
        self.game = {"id": "romm:3587", "provider": "romm", "title": "Crash Team Racing", "installed": True,
                     "extra": {}, "install_size": 100}
        self.port = {"id": "ports:ctr", "provider": "ports", "title": "CTR", "installed": True,
                     "extra": {"plays": self.game["id"], "project": "CTR PC"}, "install_size": 50}
        rows = {g["id"]: g for g in (self.game, self.port)}
        db = SimpleNamespace(game=rows.get, games=lambda provider: [self.port])
        self.lib = library.Library(SimpleNamespace(db=db, paths=mock.MagicMock()), [
            SimpleNamespace(id="ports", reads=lambda port, game: True)])
        self.enterContext(mock.patch.dict(library.VIA, clear=True))
        self.enterContext(mock.patch.object(library, "COMMUNITY", [None]))

    def test_both_cards_offer_the_port_first_then_the_rom_without_cached_links(self):
        for game in (self.game, self.port):
            parts = self.lib.rpc_uninstall_parts(game["id"])
            self.assertEqual([(p["id"], p["kind"], p["needsGame"]) for p in parts],
                             [("ports:ctr", "version", True), ("romm:3587", "game", False)])

    def test_independent_copy_and_missing_parts(self):
        self.lib.providers["ports"].reads = lambda port, game: False
        self.assertFalse(self.lib.rpc_uninstall_parts("ports:ctr")[0]["needsGame"])
        self.game["installed"] = False
        self.assertEqual([p["id"] for p in self.lib.rpc_uninstall_parts("ports:ctr")], ["ports:ctr"])
        self.port["installed"] = False
        self.assertEqual(self.lib.rpc_uninstall_parts("romm:3587"), [])
