"""Tests for Amazon Games provider backed by pinned Nile CLI."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers import amazon
from mudosd.providers.base import ProviderError


class FakeJob:
    def __init__(self):
        self.updates = []

    def update(self, *, force=False, **fields):
        self.updates.append(fields)

    def run_token(self):
        return 1

    def check_stop(self, token):
        pass


def _write_stub_nile(directory: Path) -> Path:
    script = directory / "stub_nile.py"
    script.write_text(
        """#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
cfg = pathlib.Path(os.environ["NILE_CONFIG_PATH"]) / "nile"
cfg.mkdir(parents=True, exist_ok=True)
if args[:2] == ["auth", "--status"]:
    if (cfg / "user.json").is_file():
        print(json.dumps({"Username": "amazon_player", "LoggedIn": True}))
    else:
        print(json.dumps({"Username": "<not logged in>", "LoggedIn": False}))
elif args[:3] == ["auth", "--login", "--non-interactive"]:
    print(json.dumps({
        "url": "https://www.amazon.com/ap/signin?openid.ns=x",
        "client_id": "cid123",
        "code_verifier": "ver456",
        "serial": "ser789",
    }))
elif args[0] == "register":
    (cfg / "user.json").write_text(json.dumps({"user": "amazon_player"}))
elif args[:2] == ["auth", "--logout"]:
    (cfg / "user.json").unlink(missing_ok=True)
elif args[:2] == ["library", "sync"]:
    pass
elif args[:3] == ["library", "list", "--json"]:
    print(json.dumps([
        {
            "id": "ent-1",
            "product": {
                "id": "prod-1",
                "title": "Test Amazon Game",
                "sku": "SKU-1",
                "productDetail": {
                    "iconUrl": "https://m.media-amazon.com/icon.png",
                    "backgroundUrl1": "https://m.media-amazon.com/hero.png",
                },
            },
        }
    ]))
elif args[0] == "install":
    print("Downloading 25.0%")
    print("Downloading 100.0%", flush=True)
elif args[0] == "list-updates":
    print(json.dumps([{"id": "prod-1"}]))
elif args[0] == "update":
    print("Updating 50.0%")
    print("Updating 100.0%", flush=True)
elif args[0] == "uninstall":
    pass
"""
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


class AmazonProviderTest(unittest.TestCase):
    def _make(self, tmp: Path):
        paths = SimpleNamespace(
            home=tmp,
            data=tmp / "data",
            games=tmp / "Games",
            provider_config=lambda name: tmp / "cfg" / name,
            install_root=lambda name: tmp / "Games" / name,
        )
        ctx = SimpleNamespace(paths=paths, web=mock.Mock())
        return amazon.AmazonProvider(ctx)

    def test_nile_pin_and_elf_verification(self):
        self.assertEqual(amazon.NILE_VERSION, "1.2.0")
        self.assertEqual(len(amazon.NILE_SHA256), 64)
        with tempfile.TemporaryDirectory() as d:
            bin_p = Path(d) / "nile"
            data = b"\x7fELF" + b"\x00" * 64
            bin_p.write_bytes(data)
            sha = hashlib.sha256(data).hexdigest()
            amazon._verify_nile(bin_p, sha)
            with self.assertRaises(ProviderError):
                amazon._verify_nile(bin_p, "0" * 64)
            bad = Path(d) / "bad"
            bad.write_bytes(b"#!/bin/sh\n")
            with self.assertRaises(ProviderError):
                amazon._verify_nile(bad, hashlib.sha256(bad.read_bytes()).hexdigest())

    def test_auth_sign_in_and_sign_out(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stub = _write_stub_nile(tmp)
            prov = self._make(tmp)
            with mock.patch.dict(os.environ, {"MUDOS_NILE_BIN": str(stub)}):
                self.assertEqual(asyncio.run(prov.available()), (True, ""))
                self.assertIsNone(asyncio.run(prov.account()))
                si = asyncio.run(prov.sign_in_start())
                self.assertEqual(si.method, "webview")
                self.assertRegex("https://www.amazon.com/ap/maplanding?openid.oa2.authorization_code=ABC", si.capture)
                asyncio.run(prov.sign_in_complete("https://www.amazon.com/ap/maplanding?openid.oa2.authorization_code=ABC"))
                self.assertTrue(prov.has_credentials())
                self.assertEqual(asyncio.run(prov.account()), {"name": "amazon_player"})
                asyncio.run(prov.sign_out())
                self.assertFalse(prov.has_credentials())
                prov.ctx.web.forget.assert_called_once_with("amazon")

    def test_catalogue_install_updates_and_uninstall(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stub = _write_stub_nile(tmp)
            prov = self._make(tmp)
            nile_cfg = prov.config_dir / "nile"
            nile_cfg.mkdir(parents=True)
            (nile_cfg / "user.json").write_text("{}")
            game_dir = tmp / "Games/amazon/test-game"
            game_dir.mkdir(parents=True)
            (nile_cfg / "installed.json").write_text(json.dumps([
                {"id": "prod-1", "path": str(game_dir), "size": 2048, "version": "1.0"}
            ]))
            with mock.patch.dict(os.environ, {"MUDOS_NILE_BIN": str(stub)}):
                entries = asyncio.run(prov.catalogue())
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["key"], "prod-1")
                self.assertTrue(entries[0]["installed"])
                self.assertEqual(entries[0]["art"]["cover"], "https://m.media-amazon.com/icon.png")

                job = FakeJob()
                asyncio.run(prov.install(entries[0], job))
                self.assertTrue(any(u.get("progress") == 0.25 for u in job.updates))
                self.assertTrue(any(u.get("progress") == 1.0 for u in job.updates))

                self.assertEqual(asyncio.run(prov.updates()), ["prod-1"])
                upd_job = FakeJob()
                asyncio.run(prov.update(entries[0], upd_job))
                self.assertTrue(any(u.get("progress") == 0.5 for u in upd_job.updates))

                asyncio.run(prov.uninstall(entries[0]))

    def test_launch_parses_fuel_json_and_sets_sdk_env(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            stub = _write_stub_nile(tmp)
            prov = self._make(tmp)
            nile_cfg = prov.config_dir / "nile"
            nile_cfg.mkdir(parents=True)
            (nile_cfg / "user.json").write_text("{}")
            game_dir = tmp / "Games/amazon/test-game"
            (game_dir / "bin").mkdir(parents=True)
            (game_dir / "fuel.json").write_text(
                "{\n"
                '  // Amazon launch spec\n'
                '  "Main": {"Command": "bin\\\\game.exe", "Args": ["--skip-intro"], "WorkingSubdirOverride": "bin",},\n'
                "}\n"
            )
            game = {
                "key": "prod-1",
                "title": "Test Amazon Game",
                "install_path": str(game_dir),
                "extra": {"entitlement_id": "ent-1", "sku": "SKU-1"},
            }
            with (
                mock.patch.dict(os.environ, {"MUDOS_NILE_BIN": str(stub)}),
                mock.patch("mudosd.providers.amazon.windows.umu_run", return_value="/usr/bin/umu-run"),
                mock.patch("mudosd.providers.amazon.windows.umu_env", new=mock.AsyncMock(return_value={"GAMEID": "umu-default"})),
                mock.patch("mudosd.providers.amazon.windows.prepare_prefix", new=mock.AsyncMock()),
            ):
                spec = asyncio.run(prov.launch(game))
            self.assertEqual(spec.argv, ["/usr/bin/umu-run", str(game_dir / "bin/game.exe"), "--skip-intro"])
            self.assertEqual(spec.cwd, str(game_dir / "bin"))
            self.assertEqual(spec.env["AMAZON_GAMES_FUEL_ENTITLEMENT_ID"], "ent-1")
            self.assertEqual(spec.env["AMAZON_GAMES_FUEL_PRODUCT_SKU"], "SKU-1")
            self.assertEqual(spec.env["AMAZON_GAMES_FUEL_DISPLAY_NAME"], "amazon_player")
            self.assertIn("FUEL_DIR", spec.env)

    def test_current_user_json_credentials_fallback_and_sign_out_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            prov = self._make(tmp)
            nile_cfg = prov.config_dir / "nile"
            nile_cfg.mkdir(parents=True)
            (nile_cfg / "current_user.json").write_text(json.dumps({"name": "Josh"}))
            enc_file = nile_cfg / "f6ced0f20636e137d507e68d08db0172.enc"
            enc_file.write_bytes(b"secret")
            self.assertTrue(prov.has_credentials())

            # Nile auth --status fails transiently -> falls back to current_user.json["name"]
            with mock.patch.object(prov, "_run", new=mock.AsyncMock(side_effect=ProviderError("offline"))):
                self.assertEqual(asyncio.run(prov.account()), {"name": "Josh"})

            # Sign out removes current_user.json, user.json, and *.enc
            (nile_cfg / "user.json").write_text("{}")
            with mock.patch.object(prov, "_run", new=mock.AsyncMock(return_value=(0, "", ""))):
                asyncio.run(prov.sign_out())
            self.assertFalse(prov.has_credentials())
            self.assertFalse((nile_cfg / "current_user.json").exists())
            self.assertFalse((nile_cfg / "user.json").exists())
            self.assertFalse(enc_file.exists())


if __name__ == "__main__":
    unittest.main()
