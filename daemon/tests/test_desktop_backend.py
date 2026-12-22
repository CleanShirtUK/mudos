"""Unit tests for DesktopSteamProvider and SeedService (mudosd --mode desktop)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import seed  # noqa: E402
from mudosd.providers import steam_desktop  # noqa: E402
from mudosd.rpc import RpcError


class FakeDb:
    def __init__(self):
        self.values = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


class DesktopSteamTest(unittest.TestCase):
    def test_vdf_parser_and_catalogue(self):
        tmp = Path(tempfile.mkdtemp())
        steam = tmp / ".local/share/Steam"
        apps = steam / "steamapps"
        cfg = steam / "config"
        apps.mkdir(parents=True)
        cfg.mkdir(parents=True)

        # Secondary library drive
        ext = tmp / "SecondDrive/SteamLibrary"
        (ext / "steamapps").mkdir(parents=True)

        (apps / "libraryfolders.vdf").write_text(f'''"libraryfolders"
{{
    "0" {{ "path" "{steam}" }}
    "1" {{ "path" "{ext}" }}
}}
''')
        (cfg / "loginusers.vdf").write_text('''"users"
{
    "76561198000000001"
    {
        "AccountName" "olduser"
        "PersonaName" "Old"
        "MostRecent" "0"
    }
    "76561198000000002"
    {
        "AccountName" "josh"
        "PersonaName" "CleanShirtUK"
        "MostRecent" "1"
    }
}
''')
        (apps / "appmanifest_620.acf").write_text('''"AppState"
{
    "appid" "620"
    "name" "Portal 2"
    "StateFlags" "4"
    "installdir" "Portal 2"
    "SizeOnDisk" "12000000000"
}
''')
        # Tool should be ignored
        (apps / "appmanifest_1493710.acf").write_text('''"AppState"
{
    "appid" "1493710"
    "name" "Proton Experimental"
    "StateFlags" "4"
    "installdir" "Proton - Experimental"
    "SizeOnDisk" "1000000000"
}
''')
        # Secondary drive game
        (ext / "steamapps" / "appmanifest_1091500.acf").write_text('''"AppState"
{
    "appid" "1091500"
    "name" "Cyberpunk 2077"
    "StateFlags" "4"
    "installdir" "Cyberpunk 2077"
    "SizeOnDisk" "70000000000"
}
''')

        user = steam_desktop.detect_steam_user(tmp)
        self.assertEqual(user["steamId"], "76561198000000002")
        self.assertEqual(user["personaName"], "CleanShirtUK")

        ctx = SimpleNamespace(
            paths=SimpleNamespace(home=tmp, install_root=lambda p: tmp / "Games" / p),
            db=FakeDb(),
            library=SimpleNamespace(refresh=lambda p=None: None),
        )
        prov = steam_desktop.DesktopSteamProvider(ctx)
        rows = asyncio.run(prov.catalogue())
        by_key = {r["key"]: r for r in rows}
        self.assertIn("620", by_key)
        self.assertIn("1091500", by_key)
        self.assertNotIn("1493710", by_key)
        self.assertTrue(by_key["620"]["installed"])
        self.assertEqual(by_key["1091500"]["title"], "Cyberpunk 2077")

    def test_workshop_uses_the_installed_games_app_id(self):
        game = {"provider": "steam", "installed": True, "extra": {"appId": "620"}}
        provider = steam_desktop.DesktopSteamProvider(SimpleNamespace(
            library=SimpleNamespace(game=lambda _: game), paths=SimpleNamespace(home=Path("/nonexistent"))))
        with (patch.object(provider, "_steam_cmd", return_value=["flatpak", "run", "com.valvesoftware.Steam"]),
              patch("mudosd.providers.steam_desktop.steam_running", return_value=True),
              patch("mudosd.providers.steam_desktop.asyncio.create_subprocess_exec", new_callable=AsyncMock) as spawn):
            asyncio.run(provider.rpc_open_workshop("steam:620"))
            spawn.assert_awaited_once_with("flatpak", "run", "com.valvesoftware.Steam",
                                           "steam://url/SteamWorkshopPage/620", stdout=asyncio.subprocess.DEVNULL,
                                           stderr=asyncio.subprocess.DEVNULL)
            game["extra"]["appId"] = "620/other"
            with self.assertRaises(RpcError):
                asyncio.run(provider.rpc_open_workshop("steam:620"))
            spawn.assert_awaited_once()


    def test_workshop_resends_the_url_once_a_cold_steam_is_up(self):
        # DSK-12: a starting Steam drops the URL and opens its library.
        game = {"provider": "steam", "installed": True, "extra": {"appId": "620"}}
        provider = steam_desktop.DesktopSteamProvider(SimpleNamespace(
            library=SimpleNamespace(game=lambda _: game), paths=SimpleNamespace(home=Path("/nonexistent"))))
        states = iter([False, False, True])

        async def run():
            await provider.rpc_open_workshop("steam:620")
            await provider._workshop_retry

        with (patch.object(provider, "_steam_cmd", return_value=["steam"]),
              patch("mudosd.providers.steam_desktop.steam_running", side_effect=lambda _h: next(states)),
              patch("mudosd.providers.steam_desktop.STEAM_SETTLE", 0),
              patch("mudosd.providers.steam_desktop.asyncio.sleep", new_callable=AsyncMock),
              patch("mudosd.providers.steam_desktop.asyncio.create_subprocess_exec", new_callable=AsyncMock) as spawn):
            asyncio.run(run())
        self.assertEqual(spawn.await_count, 2)
        self.assertEqual(spawn.await_args.args, ("steam", "steam://url/SteamWorkshopPage/620"))

    def test_has_workshop_reads_store_category_and_caches(self):
        # DSK-12: games without a Workshop get no Workshop button.
        game = {"provider": "steam", "installed": True, "extra": {"appId": "1903340"}}
        saved: dict = {}
        db = SimpleNamespace(setting=lambda k, d=None: saved.get(k, d),
                             set_setting=lambda k, v: saved.__setitem__(k, v))
        provider = steam_desktop.DesktopSteamProvider(SimpleNamespace(
            library=SimpleNamespace(game=lambda _: game), db=db))
        with patch("mudosd.providers.steam_desktop._store_has_workshop", return_value=False) as store:
            self.assertFalse(asyncio.run(provider.rpc_has_workshop("steam:1903340")))
            self.assertFalse(asyncio.run(provider.rpc_has_workshop("steam:1903340")))
        store.assert_called_once_with("1903340")
        game["extra"]["appId"] = "620"
        with patch("mudosd.providers.steam_desktop._store_has_workshop", return_value=None):
            self.assertTrue(asyncio.run(provider.rpc_has_workshop("steam:620")))  # unknown: offer it
        self.assertNotIn("620", saved["steam_workshop_apps"])

    def test_store_workshop_category_parsing(self):
        def answer(body):
            resp = unittest.mock.MagicMock()
            resp.__enter__.return_value = resp
            resp.read.return_value = json.dumps(body).encode()
            return resp

        cases = [
            ({"620": {"success": True, "data": {"categories": [{"id": 2}, {"id": 30}]}}}, True),
            ({"620": {"success": True, "data": {"categories": [{"id": 2}]}}}, False),
            ({"620": {"success": True, "data": []}}, False),
            ({"620": {"success": False}}, None),
        ]
        for body, expected in cases:
            with patch("mudosd.providers.steam_desktop.urllib.request.urlopen", return_value=answer(body)):
                self.assertIs(steam_desktop._store_has_workshop("620"), expected)

    def test_steam_running_reads_the_pid_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertFalse(steam_desktop.steam_running(home))
            (home / ".steam").mkdir()
            (home / ".steam/steam.pid").write_text(str(os.getpid()))
            self.assertTrue(steam_desktop.steam_running(home))
            (home / ".steam/steam.pid").write_text("garbage")
            self.assertFalse(steam_desktop.steam_running(home))

class SeedPayloadTest(unittest.TestCase):
    def test_build_and_export(self):
        tmp = Path(tempfile.mkdtemp())
        cfg = tmp / "config"
        (cfg / "providers/romm").mkdir(parents=True)
        (cfg / "metadata.json").write_text(json.dumps({"igdb_client_id": "cid", "sgdb_key": "skey"}))
        (cfg / "retroachievements.json").write_text(json.dumps({"username": "josh", "api_key": "rakey"}))
        (cfg / "providers/romm/config.json").write_text(json.dumps({"url": "http://romm.lan", "username": "u", "password": "p"}))
        db = FakeDb()
        db.set_setting("framegen", {"enabled": True, "multiplier": 3})
        db.set_setting("perfoverlay", {"level": 2})

        ctx = SimpleNamespace(
            paths=SimpleNamespace(config=cfg, provider_config=lambda p: cfg / "providers" / p),
            db=db,
        )
        svc = seed.SeedService(ctx)
        exported = svc.rpc_export()
        self.assertEqual(exported["metadata"]["igdbClientId"], "cid")
        self.assertEqual(exported["metadata"]["sgdbKey"], "skey")
        self.assertEqual(exported["romm"]["url"], "http://romm.lan")
        self.assertEqual(exported["retroachievements"]["username"], "josh")
        self.assertEqual(exported["defaults"]["perfOverlayLevel"], 2)
        self.assertNotIn("frameGenEnabled", exported["defaults"])   # per game only (B34)
        self.assertEqual(exported["defaults"]["frameGenMultiplier"], 3)


if __name__ == "__main__":
    unittest.main()
