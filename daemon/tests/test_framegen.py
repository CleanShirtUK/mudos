"""Frame generation: which games get lsfg-vk, and the config it reads."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import framegen
from mudosd.rpc import RpcError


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


def make_mako(tmp: Path, with_lsfg: bool = False, with_public_dll: bool = False, with_lsfg_dll: bool = False):
    paths = SimpleNamespace(home=tmp, data=tmp / "data", install_root=lambda p: tmp / "Games" / p)
    if with_public_dll:
        dll = tmp / "Games/steam/steamapps/common/Lossless Scaling/Lossless.dll"
        dll.parent.mkdir(parents=True, exist_ok=True)
        dll.write_bytes(b"MZ")
    if with_lsfg_dll:
        dll = tmp / "Games/steam/steamapps/common/Lossless Scaling lsfg-vk/lsfg-vk.dll"
        dll.parent.mkdir(parents=True, exist_ok=True)
        dll.write_bytes(b"MZ")
    ctx = SimpleNamespace(paths=paths, db=FakeDb(), launcher=SimpleNamespace(current=None))
    fg = framegen.FrameGen(ctx)
    fg.mako_installed = lambda: True
    fg.lsfg_installed = lambda: with_lsfg
    return fg


class MakoFrameGenTest(unittest.TestCase):
    def test_mako_ready_without_lossless_and_writes_config(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make_mako(tmp, with_lsfg=True)
        self.assertEqual(fg.ready(), "")
        self.assertEqual(fg.status()["backend"], "mako")
        fg.rpc_set(multiplier=3, flow_scale=0.6, performance=False,
                   scaling=True, scaling_method="mako", scaling_factor=1.5, scaling_sharpness=0.7)
        fg.rpc_set_game("steam:42", "on")
        env = fg.env_for({"id": "steam:42"})
        self.assertEqual(env["ENABLE_MAKO"], "1")
        self.assertEqual(env["MAKO_PROFILE"], "mudos")
        self.assertEqual(env["DISABLE_LSFGVK"], "1")
        self.assertEqual(env["DISABLE_LSFG"], "1")
        self.assertEqual(env["ENABLE_MAKO_SPATIAL_SCALING"], "1")
        self.assertNotIn("LSFGVK_PROFILE", env)
        text = (tmp / ".config/mako-render/conf.toml").read_text()
        self.assertIn("version = 2", text)
        self.assertIn('frame_generation_model = "mako-fg"', text)
        self.assertIn('mako_fg_mode = "balanced"', text)
        self.assertIn("multiplier = 3", text)
        self.assertIn("flow_scale = 0.60", text)
        self.assertIn("scaling_enabled = true", text)
        self.assertIn('scaling_method = "mako"', text)
        self.assertIn("scaling_factor = 1.50", text)
        self.assertIn("scaling_sharpness = 0.70", text)

    def test_mako_scaling_off_sets_disable_env(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make_mako(tmp)
        fg.rpc_set_game("steam:42", "on")
        env = fg.env_for({"id": "steam:42"})
        self.assertEqual(env["DISABLE_MAKO_SPATIAL_SCALING"], "1")
        self.assertNotIn("ENABLE_MAKO_SPATIAL_SCALING", env)

    def test_mutual_exclusion_when_lsfg_selected(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make_mako(tmp, with_lsfg=True, with_lsfg_dll=True)
        fg.rpc_set(backend="lsfg")
        fg.rpc_set_game("steam:42", "on")
        env = fg.env_for({"id": "steam:42"})
        self.assertEqual(env["LSFGVK_PROFILE"], "mudos")
        self.assertEqual(env["PROTON_USE_WOW64"], "1")
        self.assertEqual(env["DISABLE_MAKO"], "1")
        self.assertEqual(env["DISABLE_MAKO_SPATIAL_SCALING"], "1")
        self.assertNotIn("ENABLE_MAKO", env)

    def test_mako_live_rewrite(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make_mako(tmp)
        fg.rpc_set_game("steam:42", "on")
        fg.env_for({"id": "steam:42"})
        fg.rpc_set(multiplier=4, scaling=True, scaling_factor=2.0)
        text = (tmp / ".config/mako-render/conf.toml").read_text()
        self.assertIn("multiplier = 4", text)
        self.assertIn("scaling_enabled = true", text)
        self.assertIn("scaling_factor = 2.00", text)

    def test_mako_lossless_model_and_ls1_require_dll(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make_mako(tmp, with_public_dll=False)
        fg.rpc_set(model="lossless-scaling")
        self.assertIn("Lossless Scaling", fg.ready())
        fg.rpc_set(model="mako-fg", scaling=True, scaling_method="ls1")
        self.assertIn("Lossless Scaling", fg.ready())

        fg2 = make_mako(Path(tempfile.mkdtemp()), with_public_dll=True)
        fg2.rpc_set(model="lossless-scaling", scaling=True, scaling_method="ls1")
        self.assertEqual(fg2.ready(), "")
        fg2.rpc_set_game("steam:9", "on")
        fg2.env_for({"id": "steam:9"})
        text = fg2.mako_config_file.read_text()
        self.assertIn("Lossless.dll", text)
        self.assertIn('frame_generation_model = "lossless-scaling"', text)
        self.assertIn('scaling_method = "ls1"', text)

    def test_mako_rejects_bad_values(self):
        fg = make_mako(Path(tempfile.mkdtemp()))
        for kwargs in (
            {"backend": "other"},
            {"model": "unknown"},
            {"scaling_method": "bicubic"},
            {"scaling_factor": 3.0},
            {"scaling_sharpness": 1.5},
        ):
            with self.assertRaises(RpcError):
                fg.rpc_set(**kwargs)

    def test_mako_adaptive_antilag_headroom_hdr_and_shaders_only(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make_mako(tmp)
        fg.rpc_set(
            frame_gen_enabled=False,
            fg_mode="adaptive",
            target_fps=0,
            ultra_performance=True,
            anti_lag=True,
            gpu_headroom=10,
            hdr_quality="quality",
            scaling=True,
            scaling_anti_aliasing=True,
            shaders=True,
            shader_sharpening="cas",
            shader_anti_aliasing="smaa",
            shader_effects=["hdr_look", "vibrance"],
        )
        fg.rpc_set_game("steam:99", "on")
        env = fg.env_for({"id": "steam:99"})
        self.assertEqual(env["ENABLE_MAKO"], "1")
        self.assertEqual(env["MAKO_ANTI_LAG"], "1")
        self.assertEqual(env["ENABLE_MAKO_SPATIAL_SCALING"], "1")
        self.assertEqual(env["ENABLE_VKBASALT"], "1")
        self.assertEqual(env["DISABLE_MANGOHUD"], "1")
        self.assertEqual(env["VKBASALT_CONFIG_FILE"], str(fg.vkbasalt_config_file))

        conf = fg.mako_config_file.read_text()
        self.assertIn("frame_generation_provisioned = false", conf)
        self.assertIn("frame_generation_enabled = false", conf)
        self.assertIn("adaptive = true", conf)
        self.assertIn("adaptive_target_refresh_rate = true", conf)
        self.assertIn("ultra_performance = true", conf)
        self.assertIn("anti_lag = true", conf)
        self.assertIn("gpu_headroom_percent = 10", conf)
        self.assertIn('hdr_quality = "quality"', conf)
        self.assertIn("scaling_anti_aliasing = true", conf)

        vk_conf = fg.vkbasalt_config_file.read_text()
        self.assertIn("smaa", vk_conf)
        self.assertIn("makoHDRLook", vk_conf)
        self.assertIn("makoVibrance", vk_conf)
        self.assertIn("cas", vk_conf)

    def test_mako_shaders_validation_rejects_unknown_effect(self):
        fg = make_mako(Path(tempfile.mkdtemp()))
        with self.assertRaises(RpcError):
            fg.rpc_set(shader_effects=["does_not_exist"])
        with self.assertRaises(RpcError):
            fg.rpc_set(gpu_headroom=7)
        with self.assertRaises(RpcError):
            fg.rpc_set(hdr_quality="ultra")

    def test_mako_uses_vk_add_implicit_layer_path_and_tracks_shaders_loaded(self):
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        vk_dir = tmp / ".local/share/mako-render/vulkan/vkbasalt.d"
        vk_dir.mkdir(parents=True)
        (vk_dir / "vkBasalt.json").write_text("{}")

        fg = make_mako(tmp)
        fg.rpc_set_game("steam:55", "on")
        fg.ctx.launcher.current = {"gameId": "steam:55"}
        with mock.patch("mudosd.reshade.mako_vkbasalt_dir", return_value=vk_dir):
            env = fg.env_for({"id": "steam:55"})
        self.assertEqual(env["VK_ADD_IMPLICIT_LAYER_PATH"], str(vk_dir))
        self.assertNotIn("VK_IMPLICIT_LAYER_PATH", env)
        self.assertNotIn("VK_INSTANCE_LAYERS", env)
        self.assertEqual(env["VKBASALT_CONFIG_FILE"], str(fg.vkbasalt_config_file))
        self.assertEqual(env["VKBASALT_CONFIG_RELOAD"], "1")
        self.assertNotIn("ENABLE_VKBASALT", env)
        self.assertFalse(fg.status()["running"]["shadersLoaded"])

        # Enabling shader effects auto-enables shaders and updates running config live.
        status = fg.rpc_set(shader_effects=["clarity"])
        self.assertTrue(status["settings"]["shaders"])
        self.assertIn("makoClarity", fg.vkbasalt_config_file.read_text())

        # Clearing all shader effects auto-disables shaders and clears live vkBasalt conf.
        status2 = fg.rpc_set(shader_effects=[])
        self.assertFalse(status2["settings"]["shaders"])
        self.assertNotIn("makoClarity", fg.vkbasalt_config_file.read_text())

        # Launching with shaders on marks shadersLoaded=True and sets ENABLE_VKBASALT.
        fg.rpc_set(shader_effects=["vibrance"])
        with mock.patch("mudosd.reshade.mako_vkbasalt_dir", return_value=vk_dir):
            env2 = fg.env_for({"id": "steam:55"})
        self.assertEqual(env2["ENABLE_VKBASALT"], "1")
        self.assertEqual(env2["DISABLE_MANGOHUD"], "1")
        self.assertTrue(fg.status()["running"]["shadersLoaded"])

        fg.game_ended()
        fg.ctx.launcher.current = None
        self.assertIsNone(fg.status()["running"])

    def test_mako_auto_enables_shaders_for_sharpening_and_aa(self):
        fg = make_mako(Path(tempfile.mkdtemp()))
        st = fg.rpc_set(shader_sharpening="cas")
        self.assertTrue(st["settings"]["shaders"])
        st = fg.rpc_set(shader_sharpening="none")
        self.assertFalse(st["settings"]["shaders"])
        st = fg.rpc_set(shader_anti_aliasing="smaa")
        self.assertTrue(st["settings"]["shaders"])
        st = fg.rpc_set(shader_anti_aliasing="none")
        self.assertFalse(st["settings"]["shaders"])
        # Explicit shaders=False overrides auto-enable.
        st = fg.rpc_set(shaders=False, shader_effects=["clarity"])
        self.assertFalse(st["settings"]["shaders"])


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
