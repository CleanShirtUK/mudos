"""Mudos Desktop's USB creator seeds Fluxer like Discord and the stores."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"
sys.path.insert(0, str(DESKTOP))

from mudos_desktop.usb_creator import seed_rows
from mudosd import seed_accounts


class SocialRowTest(unittest.TestCase):
    def test_fluxer_signed_out_offers_sign_in(self):
        row = seed_rows.social_row({"id": "fluxer", "signedIn": False})
        self.assertEqual((row["visible"], row["label"], row["sensitive"], row["signed_in"]),
                         (True, "Sign In", True, False))

    def test_fluxer_signed_in_names_the_account_and_offers_sign_out(self):
        row = seed_rows.social_row({"id": "fluxer", "signedIn": True, "account": "player"})
        self.assertEqual(row["subtitle"], "Signed in as player ✓")
        self.assertEqual(row["label"], "Sign Out")
        self.assertTrue(row["signed_in"])

    def test_missing_network_hides_the_row(self):
        self.assertFalse(seed_rows.social_row(None)["visible"])

    def test_discord_keeps_its_states(self):
        self.assertEqual(seed_rows.social_row({"id": "discord", "state": "ready"})["subtitle"], "Signed in ✓")
        self.assertFalse(seed_rows.social_row({"id": "discord", "state": "ready"})["sensitive"])
        self.assertEqual(seed_rows.social_row({"id": "discord", "state": "checking"})["subtitle"], "Connecting…")

    def test_handoff_toast(self):
        self.assertEqual(seed_rows.handoff_toast({"code": "ABCD-EFGH-IJK"}, "Fluxer"),
                         "Approve Mudos in your browser to sign in to Fluxer — code ABCD-EFGH-IJK")
        self.assertNotIn("code", seed_rows.handoff_toast({}, "Fluxer"))


class FluxerCollectedTest(unittest.TestCase):
    def test_staging_fluxer_session_goes_into_the_bundle(self):
        home = Path(tempfile.mkdtemp())
        roots = seed_accounts.Roots.for_home(home)
        session = roots.config / "providers/fluxer/session.json"
        session.parent.mkdir(parents=True)
        session.write_text(json.dumps({"token": "t", "name": "player"}))
        payload = seed_accounts.collect_accounts(roots, runtimes=False, keyring=False)
        self.assertIn("fluxer", payload["accounts"])
        self.assertIn("config:providers/fluxer/session.json", payload["accounts"]["fluxer"]["files"])


if __name__ == "__main__":
    unittest.main()
