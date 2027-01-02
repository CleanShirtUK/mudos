"""Frame generation: which games get lsfg-vk, and the config it reads."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import framegen  # noqa: E402


class FakeDb:
    def __init__(self):
        self.values = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value

    def game(self, game_id):
        return None


def make(tmp: Path, with_dll=True):
    paths = SimpleNamespace(home=tmp, install_root=lambda p: tmp / "Games" / p)
    if with_dll:
        dll = tmp / "Games/steam/steamapps/common/Lossless Scaling/lsfg-vk.dll"
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b"MZ")
    ctx = SimpleNamespace(paths=paths, db=FakeDb(), launcher=SimpleNamespace(current=None))
    fg = framegen.FrameGen(ctx)
    fg.layer_installed = lambda: True
    return fg


class FrameGenTest(unittest.TestCase):
    def test_off_by_default_and_per_game_on(self):
        fg = make(Path(tempfile.mkdtemp()))
        self.assertEqual(fg.env_for({"id": "steam:1"}), {})
        fg.rpc_set_game("steam:1", "on")
        self.assertEqual(fg.env_for({"id": "steam:1"})["LSFGVK_PROFILE"], "mudos")
        self.assertEqual(fg.env_for({"id": "steam:2"}), {})

    def test_there_is_no_console_wide_on(self):
        """B34: an older client's enabled changes nothing; only a game's own on counts."""
        fg = make(Path(tempfile.mkdtemp()))
        fg.ctx.db.set_setting("framegen", {"enabled": True, "multiplier": 3})   # from before
        fg.rpc_set(enabled=True)
        self.assertEqual(fg.env_for({"id": "steam:1"}), {})
        self.assertNotIn("enabled", fg.status()["settings"])
        fg.rpc_set_game("steam:1", "on")
        self.assertTrue(fg.env_for({"id": "steam:1"}))
        fg.rpc_set_game("steam:1", "off")
        self.assertEqual(fg.env_for({"id": "steam:1"}), {})

    def test_an_emulated_game_is_said_to_be(self):
        fg = make(Path(tempfile.mkdtemp()))
        fg.ctx.db.game = lambda gid: {"romm:2220": {"platform": "gb"}, "romm:9": {"platform": "windows"}}.get(gid)
        self.assertTrue(fg.rpc_game("romm:2220")["emulated"])
        self.assertTrue(fg.rpc_game("emulation:snes-1")["emulated"])
        self.assertFalse(fg.rpc_game("romm:9")["emulated"])   # a PC game in RomM
        self.assertFalse(fg.rpc_game("steam:1")["emulated"])
        fg.rpc_set_game("romm:2220", "on")                     # still the player's choice
        self.assertTrue(fg.env_for({"id": "romm:2220"}))

    def test_config_names_dll_and_profile(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make(tmp)
        fg.rpc_set(multiplier=3, flow_scale=0.6, performance=False)
        fg.rpc_set_game("steam:1", "on")
        fg.env_for({"id": "steam:1"})
        text = (tmp / ".config/lsfg-vk/conf.toml").read_text()
        self.assertIn("version = 2", text)
        self.assertIn('name = "mudos"', text)
        self.assertIn("multiplier = 3", text)
        self.assertIn("flow_scale = 0.60", text)
        self.assertIn("performance_mode = false", text)
        self.assertIn("Lossless Scaling/lsfg-vk.dll", text)

    def test_live_change_rewrites_running_profile(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make(tmp)
        fg.rpc_set_game("steam:1", "on")
        fg.env_for({"id": "steam:1"})
        fg.rpc_set(multiplier=4)
        self.assertIn("multiplier = 4", (tmp / ".config/lsfg-vk/conf.toml").read_text())

    def test_without_dll_nothing_is_enabled(self):
        fg = make(Path(tempfile.mkdtemp()), with_dll=False)
        fg.rpc_set(enabled=True)
        self.assertEqual(fg.env_for({"id": "steam:1"}), {})
        self.assertIn("Lossless Scaling", fg.ready())

    def test_public_branch_dll_is_not_enough(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make(tmp, with_dll=False)
        folder = tmp / "Games/steam/steamapps/common/Lossless Scaling"
        folder.mkdir(parents=True)
        (folder / "Lossless.dll").write_bytes(b"MZ")
        fg.rpc_set(enabled=True)
        self.assertEqual(fg.env_for({"id": "steam:1"}), {})
        self.assertTrue(fg.ready())
        self.assertFalse(fg.status()["losslessInstalled"])

    def test_branch_in_clients_library_is_found(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make(tmp, with_dll=False)
        folder = tmp / ".local/share/Steam/steamapps/common/Lossless Scaling lsfg-vk"
        folder.mkdir(parents=True)
        (folder / "lsfg-vk.dll").write_bytes(b"MZ")
        self.assertEqual(fg.dll(), folder / "lsfg-vk.dll")
        self.assertEqual(fg.ready(), "")

    def test_rejects_bad_values(self):
        fg = make(Path(tempfile.mkdtemp()))
        with self.assertRaises(Exception):
            fg.rpc_set(multiplier=7)
        with self.assertRaises(Exception):
            fg.rpc_set(flow_scale=2.0)


class WantBranchTest(unittest.TestCase):
    def test_writes_record_and_proton(self):
        from mudosd.providers.steam import _want_branch
        root = Path(tempfile.mkdtemp())
        (root / "config").mkdir()
        (root / "compatibilitytools.d/GE-Proton11-16").mkdir(parents=True)
        (root / "config/config.vdf").write_text(
            '"InstallConfigStore"\n{\n"Software"\n{\n"Valve"\n{\n"Steam"\n{\n"a"\t\t"1"\n}\n}\n}\n}\n')
        _want_branch(root, "993090", "lsfg-vk", "Lossless Scaling lsfg-vk")
        _want_branch(root, "993090", "lsfg-vk", "Lossless Scaling lsfg-vk")   # idempotent
        acf = (root / "steamapps/appmanifest_993090.acf").read_text()
        self.assertIn('"BetaKey"\t\t"lsfg-vk"', acf)
        self.assertIn('"StateFlags"\t\t"1026"', acf)
        config = (root / "config/config.vdf").read_text()
        self.assertEqual(config.count('"993090"'), 1)
        self.assertIn("GE-Proton11-16", config)

class LosslessOwnedTest(unittest.TestCase):
    """First setup holds the library back (the database is empty): Steam is
    asked about Lossless Scaling instead of reporting it not owned."""

    def run_owned(self, answer, calls):
        import asyncio
        import tempfile

        class Steam:
            async def owns(self, app):
                calls.append(app)
                return answer

        with tempfile.TemporaryDirectory() as d:
            fg = make(Path(d), with_dll=False)
            fg.ctx.library = SimpleNamespace(providers={"steam": Steam()})
            first = asyncio.run(fg.lossless_owned())
            second = asyncio.run(fg.lossless_owned())
            return first, second, fg.status()["losslessOwned"]

    def test_owned_on_steam_while_library_is_held(self):
        calls = []
        self.assertEqual(self.run_owned(True, calls), (True, True, True))
        self.assertEqual(calls, ["993090"])          # asked once, then kept

    def test_not_owned(self):
        self.assertEqual(self.run_owned(False, []), (False, False, False))

    def test_unknown_asks_again(self):
        calls = []
        self.assertEqual(self.run_owned(None, calls)[:2], (False, False))
        self.assertEqual(len(calls), 2)              # no answer is not kept


class SteamBetaBranchUpdatesTest(unittest.TestCase):
    """Aurelia cannot fetch beta-branch manifests (CDN 401): updates() skips
    non-public branches, catalogue() preserves them, and update() delegates to
    Valve's Steam client via fetch_branch()."""

    def _make_provider(self):
        from mudosd.providers.steam import SteamProvider
        provider = object.__new__(SteamProvider)
        provider.has_credentials = lambda: True
        provider.rejected = lambda: False
        provider._place_art = lambda _entries: None
        return provider

    def test_updates_skips_non_public_branches(self):
        import asyncio
        provider = self._make_provider()

        async def fake_json(*_args, **_kwargs):
            return {
                "games": [
                    {"app_id": 993090, "update_available": True, "active_branch": "lsfg-vk"},
                    {"app_id": 100, "update_available": True, "active_branch": "beta"},
                    {"app_id": 200, "update_available": True, "active_branch": "public"},
                    {"app_id": 300, "update_available": True, "active_branch": ""},
                    {"app_id": 400, "update_available": True},
                    {"app_id": 500, "update_available": False, "active_branch": "public"},
                ]
            }

        provider._json = fake_json
        self.assertEqual(asyncio.run(provider.updates()), ["200", "300", "400"])

    def test_catalogue_records_non_public_branch(self):
        import asyncio
        provider = self._make_provider()

        async def fake_json(*_args, **_kwargs):
            return [
                {"app_id": 993090, "name": "Lossless Scaling", "is_owned": True,
                 "is_installed": True, "install_path": "/games/Lossless Scaling lsfg-vk",
                 "active_branch": "lsfg-vk"},
                {"app_id": 200, "name": "Public App", "is_owned": True, "active_branch": "public"},
                {"app_id": 300, "name": "Default App", "is_owned": True, "active_branch": ""},
            ]

        provider._json = fake_json
        entries = {e["key"]: e for e in asyncio.run(provider.catalogue())}
        self.assertEqual(entries["993090"]["extra"].get("branch"), "lsfg-vk")
        self.assertNotIn("branch", entries["200"]["extra"])
        self.assertNotIn("branch", entries["300"]["extra"])

    def test_update_delegates_beta_branch_to_fetch_branch(self):
        import asyncio

        from mudosd.providers.base import ProviderError
        provider = self._make_provider()
        delegated = []
        installed = []

        async def fake_fetch(app, branch, folder):
            delegated.append((app, branch, folder))
            return Path("/games") / folder

        async def fake_ensure_ready():
            pass

        async def fake_install(*args, **kwargs):
            installed.append((args, kwargs))

        provider.fetch_branch = fake_fetch
        provider._ensure_ready = fake_ensure_ready
        provider._install = fake_install

        asyncio.run(provider.update({
            "install_path": "/home/mudos/.local/share/Steam/steamapps/common/Lossless Scaling lsfg-vk",
            "extra": {"appId": "993090", "branch": "lsfg-vk"},
        }, SimpleNamespace()))
        self.assertEqual(delegated, [("993090", "lsfg-vk", "Lossless Scaling lsfg-vk")])
        self.assertEqual(installed, [])

        with self.assertRaises(ProviderError):
            asyncio.run(provider.update({"extra": {"appId": "993090", "branch": "lsfg-vk"}}, SimpleNamespace()))
        self.assertEqual(installed, [])
