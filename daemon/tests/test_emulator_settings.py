import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.emulator_settings import ProviderError, rpcs3_config, sections, settings
from mudosd.providers.emulation import set_core_options


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = SimpleNamespace(config=self.root, games=self.root)

    def test_inheritance(self):
        def scale(game):
            return sections(self.paths, "ps2", game)["EmuCore/GS"]["upscale_multiplier"]
        settings(self.paths, "ps2", "a", "scale", "system")
        settings(self.paths, "ps2", "a", "scale")
        self.assertEqual((scale("a"), scale("b")), ("3", "2"))
        settings(self.paths, "ps2", "a", "reset")
        self.assertEqual(scale("a"), "2")
        settings(self.paths, "ps2", "a", "reset", "system")
        self.assertEqual(scale("a"), "1")
        with self.assertRaises(ProviderError):
            settings(self.paths, "ps2", "a", "../bad")

    def test_ps3_copy(self):
        path = rpcs3_config(self.root, sections(self.paths, "ps3", "a"))
        source = path.with_name("config.yml")
        source.write_text("Video:\n  VSync: true\n")
        settings(self.paths, "ps3", "a", "scale")
        rpcs3_config(self.root, sections(self.paths, "ps3", "a"))
        self.assertIn("Resolution Scale: 150", path.read_text())
        self.assertIn("VSync: true", path.read_text())
        self.assertNotIn("Resolution Scale", source.read_text())

    def test_choose_ps2_value_for_one_game(self):
        rows = settings(self.paths, "ps2", "a", "blend", value="High")
        blending = next(row for row in rows if row["key"] == "blend")
        self.assertEqual(blending["value"], "High")
        self.assertIn("Maximum", blending["choices"])
        self.assertEqual(sections(self.paths, "ps2", "a")["EmuCore/GS"]["accurate_blending_unit"], "3")
        self.assertEqual(sections(self.paths, "ps2", "b")["EmuCore/GS"]["accurate_blending_unit"], "1")
        with self.assertRaises(ProviderError):
            settings(self.paths, "ps2", "a", "blend", value="8")

    def test_ds_layout_reaches_core_options(self):
        settings(self.paths, "nds", "a", "screenLayout", value="Side by side")
        set_core_options("melonds", self.root, sections(self.paths, "nds", "a"))
        self.assertIn('melonds_screen_layout = "Left/Right"',
                      (self.root / "config/melonDS/melonDS.opt").read_text())

    def test_core_keeps_memory_cards(self):
        set_core_options("flycast", self.root, sections(self.paths, "dreamcast", "a"))
        text = (self.root / "config/Flycast/Flycast.opt").read_text()
        self.assertIn("VMU A1", text)
        self.assertIn("640x480", text)

    def test_switch(self):
        settings(self.paths, "switch", "a", "cache")
        row = sections(self.paths, "switch", "a")["Renderer"]
        self.assertEqual(row["use_disk_shader_cache"], "false")
        self.assertEqual(row["use_disk_shader_cache\\default"], "false")
