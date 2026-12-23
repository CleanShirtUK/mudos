"""P15: a seeded RetroAchievements account reaches the shell at once (its
rows read "not signed in" until reopened)."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd import achievements, seed


class Db:
    def setting(self, k, d=None):
        return d

    def set_setting(self, k, v):
        pass


class SeedRetroTest(unittest.TestCase):
    def test_applying_a_seed_tells_the_shell(self):
        tmp = Path(tempfile.mkdtemp())
        notified = []
        paths = SimpleNamespace(config=tmp / "config", games=tmp / "games", libexec=tmp / "libexec",
                                provider_config=lambda p: tmp / "config" / p)
        ctx = SimpleNamespace(paths=paths, db=Db(), rpc=SimpleNamespace(notify=lambda m, p: notified.append((m, p))))
        ctx.achievements = SimpleNamespace(rpc_retro_status=lambda: achievements.Achievements.rpc_retro_status(ctx.achievements),
                                           _ra_file=lambda: paths.config / "retroachievements.json")
        f = tmp / "mudos-seed.json"
        f.write_text(json.dumps(seed.build_seed_payload(ra_username="ann", ra_api_key="k", ra_token="t")))
        r = asyncio.run(seed.SeedService(ctx).rpc_apply_file(str(f)))
        self.assertIn("retroachievements", r["applied"])
        retro = [p for m, p in notified if m == "achievements.retroChanged"]
        self.assertEqual(retro[-1]["username"], "ann")
        self.assertTrue(retro[-1]["signedIn"])


if __name__ == "__main__":
    unittest.main()
