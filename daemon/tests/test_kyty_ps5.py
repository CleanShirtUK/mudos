"""Tests for BC-250 exclusive KytyPS5-Native provider (F5)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.paths import Paths
from mudosd.providers.kyty_ps5 import KytyPs5Provider
from mudosd.rpc import RpcServer


class KytyPs5Tests(unittest.TestCase):
    def _make_ctx(self, tmp: Path, profile: str = "bc250") -> Context:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        return Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket), profile=profile)

    def test_bc250_exclusive_and_scans_param_json_and_launches(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # Non-BC-250 profile refuses availability
            ctx_pc = self._make_ctx(tmp / "pc", profile="pc")
            prov_pc = KytyPs5Provider(ctx_pc)
            ok, reason = asyncio.run(prov_pc.available())
            self.assertFalse(ok)
            self.assertIn("BC-250", reason)

            # BC-250 profile scans PS5 title folder with sce_sys/param.json + icon0.png
            ctx = self._make_ctx(tmp / "bc", profile="bc250")
            prov = KytyPs5Provider(ctx)
            prov.exe = "/opt/kyty-ps5/kyty_emulator"

            game_dir = ctx.paths.games / "PS5" / "PPSA01316_GT7"
            sce = game_dir / "sce_sys"
            sce.mkdir(parents=True)
            (game_dir / "eboot.bin").write_bytes(b"\x7fELF")
            (sce / "icon0.png").write_bytes(b"\x89PNG")
            (sce / "param.json").write_text(json.dumps({
                "titleId": "PPSA01316",
                "contentVersion": "01.490.000",
                "localizedParameters": {
                    "defaultLanguage": "en-US",
                    "en-US": {"titleName": "Gran Turismo 7"},
                },
            }))

            entries = asyncio.run(prov.catalogue())
            self.assertEqual(len(entries), 1)
            gt7 = entries[0]
            self.assertEqual(gt7["key"], "PPSA01316")
            self.assertEqual(gt7["title"], "Gran Turismo 7")
            self.assertEqual(gt7["platform"], "ps5")
            self.assertIn("cover", gt7["art"])

            with patch("mudosd.providers.kyty_ps5.procutil.run_helper", new=AsyncMock(return_value="ok")):
                spec = asyncio.run(prov.launch({"id": "kyty_ps5:PPSA01316", **gt7}))
            self.assertEqual(spec.argv, ["/opt/kyty-ps5/kyty_emulator", "--game", str(game_dir)])
            self.assertEqual(spec.env["KYTY_NATIVE_GPU"], "1")
            self.assertEqual(spec.env["RADV_PERFTEST"], "gpl")


if __name__ == "__main__":
    unittest.main()
