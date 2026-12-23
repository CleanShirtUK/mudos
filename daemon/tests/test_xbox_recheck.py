"""P17: once Xbox signs in, the stores whose Xbox link can be checked again
(EA's) are, at once, and their rows pushed to the shell."""

import types
import unittest
from unittest import mock

from mudosd.library import Library


class _Ea:
    id = "ea"

    def __init__(self):
        self.asked = []

    async def xbox_link_status(self, refresh: bool = False):
        self.asked.append(refresh)
        return {"linked": True, "known": True}


class _Battlenet:
    id = "battlenet"

    async def xbox_link_status(self):   # reads what its own sign-in saw
        raise AssertionError("not asked")


class XboxRecheckTest(unittest.IsolatedAsyncioTestCase):
    async def test_xbox_signing_in_rechecks_ea_only(self):
        ea = _Ea()
        lib = types.SimpleNamespace(providers={"ea": ea, "battlenet": _Battlenet(), "xodus": types.SimpleNamespace(id="xodus")},
                                    push_provider=mock.AsyncMock())
        await Library._recheck_xbox_links(lib)
        self.assertEqual(ea.asked, [True])
        lib.push_provider.assert_awaited_once_with(ea)


if __name__ == "__main__":
    unittest.main()
