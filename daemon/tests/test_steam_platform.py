"""Steam installs: the Linux build when Steam expects it, else Windows by name."""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.base import ProviderError  # noqa: E402
from mudosd.providers.steam import SteamProvider  # noqa: E402

GAME = {"extra": {"appId": "1262060"}, "title": "Battle Ram"}


def provider(errors):
    p = SteamProvider.__new__(SteamProvider)
    p._ensure_ready = mock.AsyncMock()
    calls = []

    async def install(app_id, job, *opts):
        calls.append(opts)
        if errors:
            err = errors.pop(0)
            if err:
                raise ProviderError(err)
    p._install = install
    return p, calls


class PlatformTest(unittest.TestCase):
    def test_no_linux_depots_falls_back_to_windows(self):
        p, calls = provider(["Valve's client would swap it", "No native Linux depots found. This game may only support Windows (Proton)."])
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [(), ("--platform", "linux"), ("--platform", "windows")])

    def test_linux_build_when_steam_expects_it(self):
        p, calls = provider(["Valve's client would swap it", None])
        asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [(), ("--platform", "linux")])

    def test_other_errors_are_not_retried(self):
        p, calls = provider(["Not enough space"])
        with self.assertRaises(ProviderError):
            asyncio.run(p.install(GAME, mock.Mock()))
        self.assertEqual(calls, [()])


if __name__ == "__main__":
    unittest.main()
