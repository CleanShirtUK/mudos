"""Tests for Xodus Xbox PC / Game Pass provider (F1)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mudosd.context import Context
from mudosd.db import Database
from mudosd.paths import Paths
from mudosd.providers.xodus import XodusProvider, _parse_ms_product
from mudosd.rpc import RpcServer
from mudosd.runners import RunnerManager


class XodusTests(unittest.TestCase):
    def _make_ctx(self, tmp: Path) -> Context:
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.runners = RunnerManager(ctx)
        return ctx

    def test_parse_gdk_vs_legacy_uwp_product(self):
        gdk_prod = {
            "ProductId": "9NBLGGH42CFD",
            "LocalizedProperties": [{
                "ProductTitle": "Forza Horizon 5",
                "ShortDescription": "Open world racing",
                "Images": [{"ImagePurpose": "Poster", "Uri": "//store.example/fh5.jpg"}],
            }],
            "DisplaySkuAvailabilities": [{
                "Sku": {"Properties": {"Packages": [
                    {"PackageFormat": "MSIXVC", "MaxDownloadSizeInBytes": 120_000_000_000}
                ]}}
            }],
        }
        entry = _parse_ms_product(gdk_prod, {}, "US")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["key"], "9NBLGGH42CFD")
        self.assertEqual(entry["art"]["cover"], "https://store.example/fh5.jpg")
        self.assertEqual(entry["extra"]["designation"], "GDK / MSIXVC")
        self.assertNotIn("unsupported", entry["extra"])

        uwp_prod = {
            "ProductId": "9NBLGGH4PBBM",
            "LocalizedProperties": [{"ProductTitle": "Gears of War 4"}],
            "DisplaySkuAvailabilities": [{
                "Sku": {"Properties": {"Packages": [{"PackageFormat": "EAppxBundle"}]}}
            }],
        }
        uwp_entry = _parse_ms_product(uwp_prod, {}, "US")
        self.assertEqual(uwp_entry["extra"]["designation"], "Legacy UWP")
        self.assertIn("unsupported", uwp_entry["extra"])

        ext_prod = {
            "ProductId": "9NMW7RJ8FP94",
            "LocalizedProperties": [{"ProductTitle": "Crash Bandicoot 4"}],
            "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": []}}}],
        }
        ext_entry = _parse_ms_product(ext_prod, {}, "GB")
        self.assertEqual(ext_entry["extra"]["designation"], "External Launcher")
        self.assertIn("unsupported", ext_entry["extra"])

    def test_launch_prefers_proton_xo_and_xgameruntime_override(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ctx = self._make_ctx(tmp)
            xo_dir = ctx.runners.user_compat_dir / "Proton-XO-9.0"
            (xo_dir / "files/bin").mkdir(parents=True)
            (xo_dir / "proton").write_text("#!/bin/sh\n")
            xo_wine = xo_dir / "files/bin/wine"
            xo_wine.write_text("#!/bin/sh\n")
            xo_wine.chmod(0o755)

            game_dir = tmp / "game"
            game_dir.mkdir()
            (game_dir / "Game.exe").write_bytes(b"MZ")
            (game_dir / "UnityCrashHandler64.exe").write_bytes(b"MZ")
            (game_dir / "MicrosoftGame.Config").write_text(
                '<!-- <Executable Name="Fake.exe"/> --><ExecutableList><Executable Name="Game.exe" Id="Game"/></ExecutableList>'
            )

            prov = XodusProvider(ctx)
            prov.exe = "/usr/bin/xodus-cli"
            prov._supports_materialize = True
            game = {
                "id": "xodus:9NTEST",
                "key": "9NTEST",
                "title": "Test Xbox Game",
                "install_path": str(game_dir),
                "extra": {"productId": "9NTEST", "market": "GB"},
            }
            with patch("mudosd.providers.windows.umu_id", return_value="umu-default"):
                spec = asyncio.run(prov.launch(game))
            self.assertEqual(spec.argv[:3], ["/usr/bin/xodus-cli", "run", str(game_dir)])
            wrapper_path = Path(spec.argv[3])
            self.assertTrue(wrapper_path.is_file())
            self.assertIn(str(xo_dir / "proton"), wrapper_path.read_text())
            self.assertIn("--materialize-chain", spec.argv)
            self.assertIn("--exe", spec.argv)
            self.assertEqual(spec.argv[spec.argv.index("--exe") + 1], "Game.exe")
            self.assertEqual(spec.env["PROTONPATH"], str(xo_dir))
            self.assertIn("XODUS_SOCKET", spec.env)
            self.assertNotIn("WINEDLLOVERRIDES", spec.env)

    def test_catalogue_hides_unsupported_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": []})
            fake_sigl = [{"id": "9NGDK"}, {"id": "9NEXT"}, {"id": "9NUWP"}]
            fake_cat = {
                "Products": [
                    {
                        "ProductId": "9NGDK",
                        "LocalizedProperties": [{"ProductTitle": "Native GDK Game"}],
                        "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": [
                            {"PackageFormat": "MSIXVC", "ContentId": "11111111-1111-1111-1111-111111111111",
                             "PlatformDependencies": [{"PlatformName": "Windows.Desktop"}],
                             "MaxDownloadSizeInBytes": 500_000_000}
                        ]}}}],
                    },
                    {
                        "ProductId": "9NEXT",
                        "LocalizedProperties": [{"ProductTitle": "External Launcher Game"}],
                        "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": []}}}],
                    },
                    {
                        "ProductId": "9NUWP",
                        "LocalizedProperties": [{"ProductTitle": "Legacy UWP Game"}],
                        "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": [
                            {"PackageFormat": "EAppxBundle"}
                        ]}}}],
                    },
                ]
            }

            def fake_http(url: str, timeout: float = 15.0):
                return fake_sigl if "sigls" in url else fake_cat

            with patch("mudosd.providers.xodus._http_json", side_effect=fake_http):
                entries = asyncio.run(prov.catalogue())
            self.assertEqual([e["key"] for e in entries], ["9NGDK"])

            prov._save_auth({"signedIn": True, "gamertag": "Tester", "market": "GB", "productIds": [], "showUnsupported": True})
            with patch("mudosd.providers.xodus._http_json", side_effect=fake_http):
                all_entries = asyncio.run(prov.catalogue())
            self.assertEqual([e["key"] for e in all_entries], ["9NGDK", "9NEXT", "9NUWP"])

    def test_installed_ignores_hidden_xodus_chain_views(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            root = ctx.paths.install_root("xodus")
            real_dir = root / "9MWXF3SRD7QN"
            chain_dir = root / ".xodus-chain-abc123"
            real_dir.mkdir(parents=True)
            chain_dir.mkdir(parents=True)
            marker = '{"productId":"9MWXF3SRD7QN","title":"BALL x PIT","exe":"BALL x PIT.exe","size":100}'
            (real_dir / ".mudos-xodus.json").write_text(marker)
            (chain_dir / ".mudos-xodus.json").write_text(marker)
            found = prov._installed()
            self.assertEqual(found["9MWXF3SRD7QN"]["path"], str(real_dir))

    def test_launch_rejects_empty_install_path_instead_of_cwd(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self._make_ctx(Path(td))
            prov = XodusProvider(ctx)
            prov.exe = "/usr/bin/xodus-cli"
            game = {"id": "xodus:9NEMPTY", "key": "9NEMPTY", "title": "Not Installed", "install_path": "", "extra": {}}
            from mudosd.providers.base import ProviderError
            with self.assertRaises(ProviderError):
                asyncio.run(prov.launch(game))


if __name__ == "__main__":
    unittest.main()
