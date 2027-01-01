"""Plain compatibility verdicts on cards; exact upstream ratings for the page."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.compat import _badge, plain  # noqa: E402


class PlainTest(unittest.TestCase):
    def v(self, b):
        return plain(b).get("plain")

    def test_four_tiers(self):
        for tier in ("platinum", "native", "verified_core"):
            self.assertEqual(self.v(_badge(tier, "protondb")), "Should run great")
        for tier in ("gold", "playable"):
            self.assertEqual(self.v(_badge(tier, "protondb")), "Should run well")
        for tier in ("silver", "bronze"):
            self.assertEqual(self.v(_badge(tier, "protondb")), "May have problems")
        self.assertEqual(self.v(_badge("borked", "protondb")), "Won't run")
        self.assertEqual(self.v(_badge("unsupported", "anticheat", detail="Kernel anti-cheat")), "Won't run")

    def test_deck_verified_lifts_gold(self):
        b = {**_badge("gold", "protondb"), "deckStatus": "verified", "deckLabel": "Deck Verified"}
        p = plain(b)
        self.assertEqual(p["plain"], "Should run great")
        self.assertEqual(p["upstream"], "ProtonDB: Gold, Steam Deck: Verified")

    def test_deck_only_rating_does_not_claim_protondb(self):
        b = {**_badge("unsupported", "deck"), "deckStatus": "unsupported", "deckLabel": "Deck Unsupported"}
        p = plain(b)
        self.assertEqual(p["plain"], "May have problems")
        self.assertEqual(p["upstream"], "Steam Deck: Unsupported")

    def test_empty_and_unknown_pass_through(self):
        self.assertEqual(plain({}), {})
        self.assertNotIn("plain", plain(_badge("mystery", "protondb")))


if __name__ == "__main__":
    unittest.main()
