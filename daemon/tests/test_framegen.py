"""Frame generation: which games get lsfg-vk, and the config it reads."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import framegen  # noqa: E402
from mudosd.providers.ports import _blocked  # noqa: E402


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

    def test_console_wide_with_opt_out(self):
        fg = make(Path(tempfile.mkdtemp()))
        fg.rpc_set(enabled=True, multiplier=3)
        fg.rpc_set_game("steam:2", "off")
        self.assertTrue(fg.env_for({"id": "steam:1"}))
        self.assertEqual(fg.env_for({"id": "steam:2"}), {})

    def test_config_names_dll_and_profile(self):
        tmp = Path(tempfile.mkdtemp())
        fg = make(tmp)
        fg.rpc_set(enabled=True, multiplier=3, flow_scale=0.6, performance=False)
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
        self.assertFalse(fg.rpc_status()["losslessInstalled"])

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


class BlockedTest(unittest.TestCase):
    def test_found_somewhere_is_not_blocked(self):
        self.assertEqual(_blocked([{"name": "A", "state": "romm"}, {"name": "B", "state": "console"}], True), "")

    def test_missing_names_romm_when_signed_in(self):
        text = _blocked([{"name": "Banjo-Kazooie (US 1.0 N64 ROM)", "state": "missing"}], True)
        self.assertIn("RomM server does not have Banjo-Kazooie", text)

    def test_missing_points_at_sign_in_otherwise(self):
        self.assertIn("Sign in to RomM", _blocked([{"name": "X", "state": "missing"}], False))


if __name__ == "__main__":
    unittest.main()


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
