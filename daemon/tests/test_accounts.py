"""A saved sign-in survives a failed check: credentials are entered once."""

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import library  # noqa: E402


class FakeDb:
    def __init__(self):
        self.values = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


class FakeProvider:
    id = "gog"
    name = "GOG"

    def __init__(self, account, saved):
        self._answer, self.saved, self.rechecked = account, saved, False

    async def account(self):
        return self._answer

    def has_credentials(self):
        return self.saved

    def recheck_account(self):
        self.rechecked = True


def signed_in(lib, provider):
    return asyncio.run(library.Library.signed_in(lib, provider))


class AccountTest(unittest.TestCase):
    def setUp(self):
        self.lib = SimpleNamespace(ctx=SimpleNamespace(db=FakeDb()))

    def test_verified_account_is_remembered(self):
        account, verified = signed_in(self.lib, FakeProvider({"name": "me"}, True))
        self.assertEqual((account, verified), ({"name": "me"}, True))
        self.assertEqual(self.lib.ctx.db.values["accounts"]["gog"], {"name": "me"})

    def test_failed_check_with_saved_sign_in_stays_signed_in(self):
        signed_in(self.lib, FakeProvider({"name": "me"}, True))
        account, verified = signed_in(self.lib, FakeProvider(None, True))   # e.g. offline at boot
        self.assertFalse(verified)
        self.assertEqual(account["name"], "me")
        self.assertTrue(account["unverified"])

    def test_no_saved_sign_in_is_signed_out(self):
        self.assertEqual(signed_in(self.lib, FakeProvider(None, False)), (None, True))


if __name__ == "__main__":
    unittest.main()
