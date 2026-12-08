"""A store's account answer is asked for, not taken from an empty cache, right after boot."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from mudosd.paths import Paths
from mudosd.providers import epic, gog, steam


class Ctx:
    def __init__(self, home: Path) -> None:
        self.paths = Paths(home=home, runtime=home / "run")


class NeverCheckedIsStale(unittest.TestCase):
    def test_fresh_and_reset_caches_are_stale_at_boot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(time, "monotonic", return_value=5.0):
            for module, cls in ((gog, gog.GogProvider), (epic, epic.EpicProvider), (steam, steam.SteamProvider)):
                provider = cls(Ctx(Path(tmp)))
                self.assertGreaterEqual(time.monotonic() - provider._account[0], module.ACCOUNT_TTL, cls.__name__)
                provider._account = (time.monotonic(), {"name": "x"})
                provider.recheck_account()
                self.assertGreaterEqual(time.monotonic() - provider._account[0], module.ACCOUNT_TTL, cls.__name__)


if __name__ == "__main__":
    unittest.main()
