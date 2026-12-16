import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from mudosd.emulator_settings import ProviderError, choice_values, resume_options, rpcs3_config, sections, settings
from mudosd.launcher import Launcher
from mudosd.library import Library
from mudosd.providers.emulation import set_core_options
from mudosd.rpc import RpcError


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

    def test_resolution_dimensions_are_display_only(self):
        ps2 = settings(self.paths, "ps2", "a", "scale", value="2×")[0]
        self.assertEqual(ps2["value"], "2×")
        self.assertEqual(ps2["choiceLabels"]["2×"], "2× (≈1280×896)")
        self.assertEqual(sections(self.paths, "ps2", "a")["EmuCore/GS"]["upscale_multiplier"], "2")
        for system, value, expected in (
            ("psp", "2×", "2× (960×544)"),
            ("gamecube", "2×", "2× (1280×1056)"),
            ("3ds", "2×", "2× (800×480)"),
            ("ps3", "150%", "150% (≈1920×1080)"),
            ("switch", "¾×", "¾× (≈960×540)"),
            ("ps5", "1080p", "1080p (1920×1080)"),
        ):
            with self.subTest(system=system):
                self.assertEqual(settings(self.paths, system, "a")[0]["choiceLabels"][value], expected)

    def running_game(self, system="ps2", driver=""):
        ctx = SimpleNamespace(paths=self.paths, rpc=Mock())
        ctx.launcher = Launcher(ctx)
        active = choice_values(settings(self.paths, system, "a"))
        ctx.launcher.current = {"gameId": "a", "state": "running", "frozen": True,
                                "optionSystem": system, "optionDriver": driver, "activeOptions": active,
                                "resumeOptions": resume_options(system, active, driver)}
        library = Library.__new__(Library)
        library.ctx = ctx
        library.game = lambda game_id: {"provider": "romm", "extra": {"system": system}}
        library._launching = ""
        return ctx.launcher, library

    def test_repeated_resumes_apply_only_changed_live_values(self):
        launcher, library = self.running_game()
        launcher._units = lambda: ["game.scope"]
        library.rpc_emulator_settings("a", "scale", value="2×")
        library.rpc_emulator_settings("a", "aspect", value="16:9")
        library.rpc_emulator_settings("a", "blend", value="High")

        async def run():
            await launcher.set_frozen(False)
            library.rpc_emulator_settings("a", "aspect", "system", "4:3")
            await launcher.set_frozen(True)
            await launcher.set_frozen(False)  # per-game aspect wins over a system default
            await launcher.set_frozen(True)
            library.rpc_emulator_settings("a", "scale", value="1×")
            await launcher.set_frozen(False)

        with (patch("mudosd.launcher._systemctl", new_callable=AsyncMock, return_value=True),
              patch("mudosd.launcher._game_has_keyboard", new_callable=AsyncMock, return_value=True),
              patch("mudosd.launcher.procutil.run", new_callable=AsyncMock) as send):
            asyncio.run(run())
        self.assertEqual([call.args[0][5:] for call in send.await_args_list],
                         [["F22"], ["F24", "F24"], ["F23"]])
        rows = {row["key"]: row for row in library.rpc_emulator_settings("a")}
        self.assertEqual(rows["aspect"]["activeValue"], "16:9")
        self.assertFalse(rows["scale"]["pending"])
        self.assertEqual(rows["blend"]["timing"], "restart")
        self.assertTrue(rows["blend"]["pending"])

    def test_software_resolution_and_other_emulators_use_restart(self):
        self.assertEqual(resume_options("ps2", {"renderer": "Software", "scale": "1×", "aspect": "Automatic"}),
                         {"aspect"})
        _, library = self.running_game("ps3")
        row = library.rpc_emulator_settings("a", "scale", value="150%")[0]
        self.assertTrue(row["pending"])
        self.assertEqual((row["timing"], row["activeValue"]), ("restart", "100%"))

    def test_retroarch_uses_the_running_process_and_its_acknowledgement(self):
        launcher, library = self.running_game("nds", "retroarch")
        pipe = Mock()
        pipe.apply = AsyncMock(side_effect=[True, True, False])
        launcher.current["optionPipe"] = pipe
        library.rpc_emulator_settings("a", "screenLayout", value="Side by side")
        library.rpc_emulator_settings("a", "integerScale", value="On")
        library.rpc_emulator_settings("a", "smooth", value="On")
        asyncio.run(launcher._resume_game_options(launcher.current))
        self.assertEqual([call.args for call in pipe.apply.await_args_list],
                         [("melonds_screen_layout", "Left/Right"), ("video_scale_integer", "true"), ("video_smooth", "true")])
        rows = {row["key"]: row for row in library.rpc_emulator_settings("a")}
        self.assertEqual((rows["integerScale"]["activeValue"], rows["integerScale"]["pending"]), ("On", False))
        self.assertEqual((rows["smooth"]["activeValue"], rows["smooth"]["timing"]), ("Off", "restart"))
        self.assertEqual(rows["screenLayout"]["activeValue"], "Side by side")

    def test_stella_maps_display_names_to_matching_presets(self):
        launcher, library = self.running_game("atari2600", "stella")
        library.rpc_emulator_settings("a", "filter", value="Composite")
        with (patch("mudosd.launcher._game_has_keyboard", new_callable=AsyncMock, return_value=True),
              patch("mudosd.launcher.procutil.run", new_callable=AsyncMock) as send):
            asyncio.run(launcher._resume_game_options(launcher.current))
        self.assertEqual(send.await_args.args[0][-1], "ctrl+alt+3")
        self.assertEqual(sections(self.paths, "atari2600", "a")["Arguments"]["-tv.filter"], "3")
        self.assertEqual(library.rpc_emulator_settings("a")[0]["activeValue"], "Composite")

    def test_focus_loss_leaves_the_change_pending_for_restart(self):
        launcher, library = self.running_game()
        library.rpc_emulator_settings("a", "scale", value="2×")
        with (patch("mudosd.launcher._game_has_keyboard", new_callable=AsyncMock, return_value=False),
              patch("mudosd.launcher.asyncio.sleep", new_callable=AsyncMock),
              patch("mudosd.launcher.procutil.run", new_callable=AsyncMock) as send):
            asyncio.run(launcher._resume_game_options(launcher.current))
        send.assert_not_awaited()
        row = library.rpc_emulator_settings("a")[0]
        self.assertTrue(row["pending"])
        self.assertEqual((row["timing"], row["activeValue"]), ("restart", "1×"))

    def test_playing_through_a_port_uses_its_own_launch(self):
        launcher, library = self.running_game("wii", "retroarch")
        launcher.current["via"] = "ports:wii"
        self.assertEqual(library.rpc_emulator_settings("a"), [])
        with self.assertRaises(RpcError):
            library.rpc_emulator_settings("a", "scale", value="2×")
        self.assertEqual(sections(self.paths, "wii", "a")["dolphin-emu"]["dolphin_efb_scale"], "1")

    def test_restart_waits_for_exit_cleanup_before_launch(self):
        launcher, library = self.running_game()
        history = []

        async def cleanup():
            await asyncio.sleep(0)
            history.append("saves")

        async def stop():
            launcher.current["exitTasks"] = [asyncio.create_task(cleanup())]
            launcher.current = None

        async def launch(game_id):
            self.assertEqual(library._launching, game_id)
            history.append("launch")
            return {"gameId": game_id}

        launcher.quit = stop
        library._launch = launch
        self.assertEqual(asyncio.run(library.rpc_restart("a")), {"gameId": "a"})
        self.assertEqual(history, ["saves", "launch"])
