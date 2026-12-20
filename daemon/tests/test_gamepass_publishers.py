"""Game Pass titles that Battle.net, Ubisoft Connect or the EA app install and
launch: listed under that publisher (one card per game) with a Game Pass
entitlement, whether or not the publisher account is signed in yet."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mudosd.context import Context
from mudosd.db import Database
from mudosd.library import PARTNER_STATES, Library
from mudosd.paths import Paths
from mudosd.rpc import RpcServer


class FakePublisher:
    """A publisher with Mudos's own account flow (Ubisoft/EA style)."""
    managed_launcher = False
    supports_native_install = True
    supports_guided_install = False

    def __init__(self, provider_id: str, signed_in: bool, linked: bool) -> None:
        self.id = provider_id
        self.name = provider_id
        self.signed_in = signed_in
        self.linked = linked

    def client_installed(self) -> bool:
        return self.signed_in

    def client_signed_in(self) -> bool:
        return self.signed_in

    def client_ready(self) -> bool:
        return self.signed_in

    def has_credentials(self) -> bool:
        return self.signed_in

    def _auth(self) -> dict:
        return {"xboxLinked": self.linked}


def gp(key: str, title: str, publisher: str, **extra) -> dict:
    return {"key": key, "title": title, "platform": "windows", "installed": False,
            "extra": {"partnerLauncher": publisher, **extra}}


def own(key: str, title: str, installed: bool = False, **extra) -> dict:
    return {"key": key, "title": title, "platform": "windows", "installed": installed,
            "install_path": "/games/x" if installed else "", "extra": extra}


class GamePassUnderPublisher(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        root = Path(self.td.name)
        paths = Paths(home=root / "home", runtime=root / "run")
        paths.ensure()
        self.ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        PARTNER_STATES.clear()
        self.addCleanup(PARTNER_STATES.clear)

    def library(self, signed_in: bool, linked: bool = True) -> Library:
        pubs = [FakePublisher(p, signed_in, linked) for p in ("ubisoft", "ea", "battlenet")]
        self.ctx.library = Library(self.ctx, pubs)
        return self.ctx.library

    def listed(self) -> dict[str, dict]:
        """What the shell's lists show: entries not standing in for another."""
        games = self.ctx.library.rpc_list()
        return {g["id"]: g for g in games if not g["playsFor"]}

    def test_signed_out_publisher_lists_game_pass_titles_under_it(self) -> None:
        self.library(signed_in=False)
        self.ctx.db.sync_provider("xodus", [
            gp("9P4D0K92BM7V", "Watch Dogs: Legion", "ubisoft"),
            gp("9NEA001", "It Takes Two", "ea"),
            gp("9NBN001", "Diablo IV", "battlenet"),
            {"key": "9XBOX01", "title": "Halo Infinite", "platform": "windows", "installed": False, "extra": {}},
        ])
        shown = self.listed()
        self.assertEqual(shown["xodus:9P4D0K92BM7V"]["provider"], "ubisoft")
        self.assertEqual(shown["xodus:9NEA001"]["provider"], "ea")
        self.assertEqual(shown["xodus:9NBN001"]["provider"], "battlenet")
        for gid in ("xodus:9P4D0K92BM7V", "xodus:9NEA001", "xodus:9NBN001"):
            self.assertEqual(shown[gid]["catalogProvider"], "xodus")
            self.assertEqual(shown[gid]["entitlement"], "gamepass")
            self.assertTrue(shown[gid]["gamePass"])
            self.assertTrue(shown[gid]["partnerNeedsSetup"])         # the page guides to sign in first
        self.assertFalse(shown["xodus:9P4D0K92BM7V"]["partnerAccountSignedIn"])
        # Xbox's own Game Pass titles stay Xbox's, with no publisher badge.
        self.assertEqual(shown["xodus:9XBOX01"]["provider"], "xodus")
        self.assertEqual(shown["xodus:9XBOX01"]["entitlement"], "")
        # Nothing publisher-launched is left in Xodus's list.
        self.assertEqual([g for g in shown.values() if g["provider"] == "xodus"], [shown["xodus:9XBOX01"]])

    def test_signed_in_publisher_entry_is_the_one_card(self) -> None:
        self.library(signed_in=True, linked=True)
        self.ctx.db.sync_provider("xodus", [gp("9P4D0K92BM7V", "Watch Dogs: Legion", "ubisoft"),
                                            gp("9NEA001", "It Takes Two", "ea")])
        # The publishers' catalogues have the Game Pass titles once linked.
        self.ctx.db.sync_provider("ubisoft", [own("3353", "Watch Dogs®: Legion")])
        self.ctx.db.sync_provider("ea", [own("it-takes-two", "It Takes Two")])
        shown = self.listed()
        self.assertNotIn("xodus:9P4D0K92BM7V", shown)
        self.assertNotIn("xodus:9NEA001", shown)
        for gid, provider in (("ubisoft:3353", "ubisoft"), ("ea:it-takes-two", "ea")):
            self.assertEqual(shown[gid]["provider"], provider)
            self.assertEqual(shown[gid]["entitlement"], "gamepass")
            self.assertFalse(shown[gid]["installed"])               # ready for its one-press install
        all_games = {g["id"]: g for g in self.ctx.library.rpc_list()}
        self.assertEqual(all_games["xodus:9P4D0K92BM7V"]["playsFor"], "ubisoft:3353")
        self.assertFalse(all_games["xodus:9P4D0K92BM7V"]["partnerNeedsSetup"])
        titles = [g["title"] for g in shown.values()]
        self.assertEqual(len(titles), 2)                             # zero duplicates

    def test_installed_publisher_copy_plays_for_the_game_pass_entry(self) -> None:
        self.library(signed_in=True)
        self.ctx.db.sync_provider("xodus", [gp("9NEA001", "It Takes Two", "ea")])
        self.ctx.db.sync_provider("ea", [own("it-takes-two", "It Takes Two", installed=True)])
        shown = self.listed()
        self.assertEqual(list(shown), ["ea:it-takes-two"])
        self.assertEqual(shown["ea:it-takes-two"]["entitlement"], "gamepass")
        entry = next(g for g in self.ctx.library.rpc_list() if g["id"] == "xodus:9NEA001")
        self.assertTrue(entry["installed"])
        self.assertEqual(entry["partnerGameId"], "ea:it-takes-two")

    def test_publisher_owned_without_game_pass_has_no_badge(self) -> None:
        self.library(signed_in=True)
        self.ctx.db.sync_provider("ubisoft", [own("2688", "WATCH_DOGS® 2")])
        shown = self.listed()
        self.assertEqual(shown["ubisoft:2688"]["entitlement"], "")
        self.assertFalse(shown["ubisoft:2688"]["gamePass"])

    def test_ambiguous_publisher_match_keeps_the_game_pass_card(self) -> None:
        self.library(signed_in=True)
        self.ctx.db.sync_provider("xodus", [gp("9NBN001", "Diablo IV", "battlenet")])
        self.ctx.db.sync_provider("battlenet", [own("fenris", "Diablo IV"), own("fenris2", "Diablo® IV")])
        shown = self.listed()
        self.assertIn("xodus:9NBN001", shown)                      # unsure which: never hidden
        self.assertEqual(shown["xodus:9NBN001"]["provider"], "battlenet")

    def test_unsupported_reason_moves_to_the_card_shown(self) -> None:
        self.library(signed_in=True)
        self.ctx.db.sync_provider("xodus", [gp("9NEA002", "Battlefield 2042", "ea",
                                               unsupported="This game uses EA Javelin Anticheat.")])
        self.ctx.db.sync_provider("ea", [own("bf2042", "Battlefield 2042")])
        shown = self.listed()
        self.assertEqual(list(shown), ["ea:bf2042"])
        self.assertIn("Javelin", shown["ea:bf2042"]["unsupported"])

    def test_only_the_three_publishers_move(self) -> None:
        self.library(signed_in=False)
        self.ctx.db.sync_provider("xodus", [gp("9P", "T", "notaclient")])
        shown = self.listed()
        self.assertEqual(shown["xodus:9P"]["provider"], "xodus")
        self.assertEqual(shown["xodus:9P"]["entitlement"], "")

    def test_xodus_stub_without_partner_launcher_collapses_onto_publisher(self) -> None:
        self.library(signed_in=True, linked=True)
        self.ctx.db.sync_provider("xodus", [
            {"key": "9NC2HVPRQQ9F", "title": "Assassin's Creed Origins", "platform": "windows",
             "installed": False, "extra": {"designation": "GDK / MSIXVC", "contentId": "cid-1"}},
            {"key": "9PP5G1F0C2B6", "title": "Halo Infinite", "platform": "windows",
             "installed": False, "extra": {"designation": "GDK / MSIXVC", "contentId": "cid-2"}},
        ])
        self.ctx.db.sync_provider("ubisoft", [own("3539", "Assassin's Creed® Origins")])
        shown = self.listed()
        self.assertNotIn("xodus:9NC2HVPRQQ9F", shown)
        self.assertIn("ubisoft:3539", shown)
        self.assertEqual(shown["ubisoft:3539"]["entitlement"], "gamepass")
        self.assertTrue(shown["ubisoft:3539"]["gamePass"])
        # Native Xodus title not listed in any publisher stays on Xodus.
        self.assertIn("xodus:9PP5G1F0C2B6", shown)
        self.assertEqual(shown["xodus:9PP5G1F0C2B6"]["provider"], "xodus")

if __name__ == "__main__":
    unittest.main()
