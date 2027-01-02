"""Unit tests for DesktopSteamProvider (binary VDF achievements, Aurelia hybrid, silent launch) and Android registration."""

from __future__ import annotations

import asyncio
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.__main__ import build_providers
from mudosd.providers.steam_desktop import (
    DesktopSteamProvider,
    STEAMID64_OFFSET,
    parse_binary_vdf,
    read_local_steam_achievements,
)


def _cstr(text: str) -> bytes:
    return text.encode("utf-8") + b"\x00"


def _encode_bvdf(mapping: dict) -> bytes:
    buf = bytearray()
    for key, val in mapping.items():
        if isinstance(val, dict):
            buf.append(0x00)
            buf.extend(_cstr(key))
            buf.extend(_encode_bvdf(val))
            buf.append(0x08)
        elif isinstance(val, str):
            buf.append(0x01)
            buf.extend(_cstr(key))
            buf.extend(_cstr(val))
        elif isinstance(val, int):
            buf.append(0x02)
            buf.extend(_cstr(key))
            buf.extend(struct.pack("<I", val))
        else:
            raise TypeError(f"unsupported value type: {type(val)}")
    return bytes(buf)


class BinaryVdfTests(unittest.TestCase):
    def test_round_trip_nested_dict_string_uint32(self):
        src = {
            "381210": {
                "stats": {
                    "1": {
                        "type": 4,
                        "bits": {
                            "0": {"name": "DBD_ACH_0", "display": {"name": {"english": "Agonizing Escape"}}},
                        },
                    }
                }
            }
        }
        parsed = parse_binary_vdf(_encode_bvdf(src))
        self.assertEqual(parsed, src)

    def test_malformed_binary_vdf_raises_value_error(self):
        with self.assertRaises(ValueError):
            parse_binary_vdf(b"\x01key_no_null")
        with self.assertRaises(ValueError):
            parse_binary_vdf(b"\x02x\x00\x01\x02")
        with self.assertRaises(ValueError):
            parse_binary_vdf(b"\x7fkey\x00")


class LocalSteamAchievementsTests(unittest.TestCase):
    def test_dead_by_daylight_binary_vdf_stats_and_schema(self):
        acct32 = "123456"
        steamid64 = str(STEAMID64_OFFSET + int(acct32))
        app_id = "381210"
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            steam = home / ".local/share/Steam"
            (steam / "steamapps").mkdir(parents=True)
            stats_dir = steam / "userdata" / acct32 / "config/stats"
            schema_dir = steam / "appcache/stats"
            stats_dir.mkdir(parents=True)
            schema_dir.mkdir(parents=True)

            schema = {
                app_id: {
                    "stats": {
                        "1": {
                            "type": 4,
                            "bits": {
                                "0": {
                                    "name": "ACH_SURVIVOR_WIN",
                                    "display": {
                                        "name": {"english": "Survived"},
                                        "desc": {"english": "Escape a trial."},
                                        "hidden": 0,
                                    },
                                    "icon": "unlocked.jpg",
                                    "icon_gray": "locked.jpg",
                                },
                                "1": {
                                    "name": "ACH_SECRET",
                                    "display": {
                                        "name": {"english": "Secret Trial"},
                                        "desc": {"english": "Hidden task."},
                                        "hidden": 1,
                                    },
                                },
                            },
                        }
                    }
                }
            }
            stats = {
                app_id: {
                    "1": {
                        "data": 0b01,
                        "AchievementTimes": {"0": 1700000123},
                    }
                }
            }
            (schema_dir / f"UserGameStatsSchema_{app_id}.bin").write_bytes(_encode_bvdf(schema))
            (stats_dir / f"UserGameStats_{acct32}_{app_id}.bin").write_bytes(_encode_bvdf(stats))

            items = read_local_steam_achievements(home, app_id, steamid64)
            by_key = {it["achievement_key"]: it for it in items}
            self.assertEqual(set(by_key), {"ACH_SURVIVOR_WIN", "ACH_SECRET"})
            self.assertTrue(by_key["ACH_SURVIVOR_WIN"]["unlocked"])
            self.assertEqual(by_key["ACH_SURVIVOR_WIN"]["unlock_time"], 1700000123)
            self.assertIn("381210/unlocked.jpg", by_key["ACH_SURVIVOR_WIN"]["image_url_unlocked"])
            self.assertTrue(by_key["ACH_SURVIVOR_WIN"]["visible"])
            self.assertFalse(by_key["ACH_SECRET"]["unlocked"])
            self.assertFalse(by_key["ACH_SECRET"]["visible"])


class DesktopSteamProviderTests(unittest.TestCase):
    def _ctx(self, home: Path, settings: dict | None = None):
        store = dict(settings or {})
        db = mock.Mock()
        db.setting.side_effect = lambda key, default=None: store.get(key, default)
        db.set_setting.side_effect = lambda key, val: store.__setitem__(key, val)
        paths = SimpleNamespace(home=home)
        return SimpleNamespace(paths=paths, db=db, mode="desktop", profile="desktop")

    def test_launch_uses_silent_applaunch_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            prov = DesktopSteamProvider(self._ctx(Path(tmp)))
            with mock.patch.object(prov, "_steam_cmd", return_value=["/usr/bin/steam"]):
                spec = asyncio.run(prov.launch({"key": "381210", "extra": {"appId": "381210", "desktopSteam": True}}))
            self.assertEqual(
                spec.argv,
                ["/usr/bin/steam", "-silent", "-nofriendsui", "-nochatui", "-applaunch", "381210"],
            )

    def test_status_exposes_aurelia_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            prov = DesktopSteamProvider(self._ctx(Path(tmp)))
            with mock.patch("mudosd.providers.steam_desktop._find_aurelia", return_value=""):
                st = prov.rpc_status()
                au = prov.rpc_aurelia_status()
            self.assertFalse(st["aureliaInstalled"])
            self.assertFalse(st["aureliaSignedIn"])
            self.assertEqual(au, {"aureliaInstalled": False, "aureliaSignedIn": False})

    def test_achievements_prefers_aurelia_then_web_api_then_local_vdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            prov = DesktopSteamProvider(self._ctx(Path(tmp), {"steam_desktop": {"apiKey": "k", "steamId": "76561197960265729"}}))
            helper = SimpleNamespace(
                has_credentials=lambda: True,
                _json=mock.AsyncMock(return_value={"achievements": [{"achievement_key": "FROM_AURELIA", "unlocked": True}]}),
            )
            with mock.patch.object(prov, "_get_aurelia", return_value=helper):
                rows = asyncio.run(prov.achievements("381210"))
            self.assertEqual(rows[0]["achievement_key"], "FROM_AURELIA")

            # Aurelia unavailable -> Web API
            with (
                mock.patch.object(prov, "_get_aurelia", return_value=None),
                mock.patch("mudosd.providers.steam_desktop._fetch_web_api_achievements",
                           return_value=[{"achievement_key": "FROM_WEB", "unlocked": True}]),
            ):
                rows = asyncio.run(prov.achievements("381210"))
            self.assertEqual(rows[0]["achievement_key"], "FROM_WEB")

            # Neither -> local binary VDF
            with (
                mock.patch.object(prov, "_get_aurelia", return_value=None),
                mock.patch("mudosd.providers.steam_desktop._fetch_web_api_achievements", return_value=[]),
                mock.patch("mudosd.providers.steam_desktop.read_local_steam_achievements",
                           return_value=[{"achievement_key": "FROM_VDF", "unlocked": True}]),
            ):
                rows = asyncio.run(prov.achievements("381210"))
            self.assertEqual(rows[0]["achievement_key"], "FROM_VDF")


class AndroidRegistrationTests(unittest.TestCase):
    def test_android_provider_always_registered_and_clears_stale_rows_when_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            db = mock.Mock()
            db.setting.return_value = False
            db.games.return_value = [{"id": "android:com.example.app"}]
            paths = SimpleNamespace(
                home=home,
                data=home / "data",
                config=home / "config",
                cache=home / "cache",
                runtime=home / "run",
                roms=home / "roms",
                install_root=lambda p: home / p,
                provider_config=lambda p: home / "config" / p,
            )
            ctx = SimpleNamespace(paths=paths, db=db, mode="desktop", profile="desktop")
            provs = build_providers(ctx)
            ids = [p.id for p in provs]
            self.assertIn("android", ids)
            db.sync_provider.assert_called_once_with("android", [])


if __name__ == "__main__":
    unittest.main()
