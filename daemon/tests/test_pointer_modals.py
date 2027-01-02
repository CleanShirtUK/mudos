"""Unit tests for automatic SETUP_POINTER switching on interactive launch modals (B52)."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mudosd import procutil
from mudosd.gamepad_profiles import BUILTIN_GAMEPAD, SETUP_POINTER
from mudosd.launcher import Launcher


class PointerModalTests(unittest.TestCase):
    def _make_launcher(self, game_id: str = "xodus:9PK087LNGJC5", *, pointer: bool = False):
        pushes: list[dict] = []
        ctx = SimpleNamespace(
            gamepad=SimpleNamespace(resolve_for_game=lambda gid: BUILTIN_GAMEPAD),
            rpc=SimpleNamespace(notify=lambda event, payload: pushes.append(payload) if event == "game.state" else None),
            paths=SimpleNamespace(runtime=None),
        )
        launcher = Launcher(ctx)
        launcher.session_env = {"DISPLAY": ":0"}
        launcher.current = {
            "gameId": game_id,
            "unit": "mudos-game-test",
            "state": "running",
            "frozen": False,
            "started": 1.0,
            "pointer": pointer,
            "quiet": [r"^ProtonFixes"],
            "stage": "Launching",
            "detail": "",
            "gamepadProfile": SETUP_POINTER if pointer else BUILTIN_GAMEPAD,
        }
        return launcher, pushes

    def test_the_shell_is_told_how_an_emulators_own_menu_opens(self):
        launcher, _ = self._make_launcher()
        self.assertEqual(launcher.state()["emulatorMenu"], [])
        launcher.current["optionSystem"] = "ps5"
        self.assertEqual(launcher.state()["emulatorMenu"], ["select", "start"])

    def test_switches_to_setup_pointer_and_restores_across_sequential_modals(self):
        launcher, pushes = self._make_launcher()
        # Simulate two sequential "Nexus - Cloud saves" dialogs (container 1, then common).
        no_match = procutil.CommandError(["xdotool"], 1, "")
        sequence = [
            no_match,                       # no modal yet
            "1001\n",                       # modal 1 opens
            "1001\n",                       # modal 1 still visible (no duplicate push)
            no_match,                       # modal 1 dismissed
            "1002\n",                       # modal 2 opens
            no_match,                       # modal 2 dismissed
        ]
        idx = 0

        async def fake_run(argv, **kwargs):
            nonlocal idx
            self.assertEqual(argv[:4], ["xdotool", "search", "--onlyvisible", "--name"])
            self.assertEqual(argv[4], r"^Nexus - Cloud saves$")
            val = sequence[idx]
            idx += 1
            if isinstance(val, Exception):
                raise val
            return val

        async def fake_sleep(_delay):
            if idx >= len(sequence):
                launcher.current = None

        with (
            patch("mudosd.launcher.shutil.which", return_value="/usr/bin/xdotool"),
            patch("mudosd.launcher.procutil.run", side_effect=fake_run),
            patch("mudosd.launcher.asyncio.sleep", side_effect=fake_sleep),
        ):
            asyncio.run(launcher._watch_pointer_windows("xodus:9PK087LNGJC5", (r"^Nexus - Cloud saves$",)))

        self.assertEqual(len(pushes), 4)
        self.assertTrue(pushes[0]["pointer"])
        self.assertEqual(pushes[0]["gamepadProfile"], SETUP_POINTER)
        self.assertEqual(pushes[0]["quiet"], [r"^ProtonFixes"])
        self.assertFalse(pushes[1]["pointer"])
        self.assertEqual(pushes[1]["gamepadProfile"], BUILTIN_GAMEPAD)
        self.assertTrue(pushes[2]["pointer"])
        self.assertEqual(pushes[2]["gamepadProfile"], SETUP_POINTER)
        self.assertFalse(pushes[3]["pointer"])
        self.assertEqual(pushes[3]["gamepadProfile"], BUILTIN_GAMEPAD)

    def test_does_not_clobber_existing_pointer_mode(self):
        launcher, pushes = self._make_launcher(pointer=True)
        sequence = ["1001\n", procutil.CommandError(["xdotool"], 1, "")]
        idx = 0

        async def fake_run(_argv, **_kwargs):
            nonlocal idx
            val = sequence[idx]
            idx += 1
            if isinstance(val, Exception):
                raise val
            return val

        async def fake_sleep(_delay):
            if idx >= len(sequence):
                launcher.current = None

        with (
            patch("mudosd.launcher.shutil.which", return_value="/usr/bin/xdotool"),
            patch("mudosd.launcher.procutil.run", side_effect=fake_run),
            patch("mudosd.launcher.asyncio.sleep", side_effect=fake_sleep),
        ):
            asyncio.run(launcher._watch_pointer_windows("xodus:9PK087LNGJC5", (r"^Nexus - Cloud saves$",)))

        self.assertEqual(pushes, [])

    def test_noop_without_xdotool(self):
        launcher, pushes = self._make_launcher()
        with patch("mudosd.launcher.shutil.which", return_value=None):
            asyncio.run(launcher._watch_pointer_windows("xodus:9PK087LNGJC5", (r"^Nexus - Cloud saves$",)))
        self.assertEqual(pushes, [])
        self.assertFalse(launcher.current["pointer"])

    def test_exits_cleanly_when_game_closes_while_modal_visible(self):
        launcher, pushes = self._make_launcher()
        calls = 0

        async def fake_run(_argv, **_kwargs):
            nonlocal calls
            calls += 1
            return "1001\n"

        async def fake_sleep(_delay):
            launcher.current = None

        with (
            patch("mudosd.launcher.shutil.which", return_value="/usr/bin/xdotool"),
            patch("mudosd.launcher.procutil.run", side_effect=fake_run),
            patch("mudosd.launcher.asyncio.sleep", side_effect=fake_sleep),
        ):
            asyncio.run(launcher._watch_pointer_windows("xodus:9PK087LNGJC5", (r"^Nexus - Cloud saves$",)))

        self.assertEqual(len(pushes), 1)
        self.assertTrue(pushes[0]["pointer"])
        self.assertIsNone(launcher.current)

    def test_restores_active_profile_over_saved_game_profile(self):
        from mudosd.launcher import _LaunchHandle

        custom_session_profile = {"id": "kbm", "name": "Keyboard and mouse", "mode": "kbm"}
        launcher, pushes = self._make_launcher()
        launcher.current["gamepadProfile"] = custom_session_profile
        handle = _LaunchHandle(launcher, "xodus:9PK087LNGJC5", launcher.session_env)

        handle.reveal_launcher((r"^Nexus - Cloud saves$",))
        self.assertTrue(launcher.current["pointer"])
        self.assertEqual(launcher.current["gamepadProfile"], SETUP_POINTER)

        # Repeated reveal while already in pointer mode must not overwrite saved profile.
        handle.reveal_launcher((r"^Nexus - Cloud saves$",))

        handle.restore_gamepad()
        self.assertFalse(launcher.current["pointer"])
        self.assertEqual(launcher.current["gamepadProfile"], custom_session_profile)
        self.assertEqual(pushes[-1]["gamepadProfile"], custom_session_profile)
        self.assertNotIn("_savedGamepadProfile", pushes[-1])

    def test_main_qml_preserves_shell_profile_across_pointer_modal(self):
        import os
        import subprocess
        import tempfile
        from pathlib import Path

        qml_src = (Path(__file__).resolve().parents[2] / "shell/qml/Main.qml").read_text(encoding="utf-8")

        def extract_block(marker: str) -> str:
            start = qml_src.index(marker)
            brace = qml_src.index("{", start)
            depth = 0
            for idx in range(brace, len(qml_src)):
                if qml_src[idx] == "{":
                    depth += 1
                elif qml_src[idx] == "}":
                    depth -= 1
                    if depth == 0:
                        return qml_src[start:idx + 1]
            raise AssertionError(f"unclosed block for {marker}")

        apply_fn = extract_block("function applyGamepadProfile(prof)")
        remember_fn = extract_block("function rememberGameControls(result)")
        cycle_fn = "\n".join(extract_block(f"function {name}") for name in (
            "inputTypeName(type)", "cycleGamepadMode()", "useInputType(type)", "takeGamepadProfile(next)"))
        running_changed = extract_block("onRunningChanged:")

        qml_test = f"""
import QtQuick
import QtTest
import "."

Item {{
    id: home
    readonly property var gamepadProfiles: [
        {{ id: "gamepad", name: "Gamepad", mode: "gamepad" }},
        {{ id: "kbm", name: "Keyboard and mouse", mode: "kbm" }},
        {{ id: "custom", name: "Custom", mode: "custom" }}
    ]
    property var activeGamepadProfile: gamepadProfiles[0]
    property string activeGamepadProfileId: "gamepad"
    property var gameControls: null
    property bool managedLauncherRunning: false
    property string announcedProfileId: ""
    property bool announcedPointer: false
    property var profileBeforePointer: null
    property var running: null
    readonly property string runningId: running && running.gameId ? running.gameId : ""
    function toast(_msg, _kind) {{}}

    {apply_fn}
    {remember_fn}
    {cycle_fn}
    {running_changed}

    onRunningIdChanged: {{
        gameControls = null
        profileBeforePointer = null
        announcedPointer = !!(running && running.pointer)
        if (runningId) {{
            const prof = (running && running.gamepadProfile) ? running.gamepadProfile : gamepadProfiles[0]
            announcedProfileId = running.gamepadProfile ? prof.id : ""
            applyGamepadProfile(prof)
        }} else {{
            announcedProfileId = ""
            applyGamepadProfile(gamepadProfiles[0])
        }}
    }}

    TestCase {{
        name: "PointerModalProfiles"

        function test_preserves_pre_modal_and_in_modal_profile_changes() {{
            const setupPointer = {{ id: "setup_pointer", name: "Pointer", mode: "pointer" }}
            // Start game with default gamepad profile.
            home.running = {{ gameId: "xodus:1", pointer: false, gamepadProfile: home.gamepadProfiles[0] }}
            compare(home.activeGamepadProfileId, "gamepad")

            // Cycle to kbm before modal opens; modal open -> dismiss restores kbm.
            home.cycleGamepadMode()
            compare(home.activeGamepadProfileId, "kbm")
            home.running = {{ gameId: "xodus:1", pointer: true, gamepadProfile: setupPointer }}
            compare(home.activeGamepadProfileId, "setup_pointer")
            // Duplicate pointer=true update must not clobber saved profile.
            home.running = {{ gameId: "xodus:1", pointer: true, gamepadProfile: setupPointer }}
            home.running = {{ gameId: "xodus:1", pointer: false, gamepadProfile: home.gamepadProfiles[0] }}
            compare(home.activeGamepadProfileId, "kbm")

            // Open modal, change the type twice while it is open, dismiss -> restores the last one,
            // which is what this game has mapped for that type.
            home.gameControls = {{ byType: {{ kbm: home.gamepadProfiles[2] }} }}
            home.running = {{ gameId: "xodus:1", pointer: true, gamepadProfile: setupPointer }}
            home.cycleGamepadMode()
            compare(home.activeGamepadProfileId, "gamepad")
            home.cycleGamepadMode()
            compare(home.activeGamepadProfileId, "custom")
            home.running = {{ gameId: "xodus:1", pointer: false, gamepadProfile: home.gamepadProfiles[0] }}
            compare(home.activeGamepadProfileId, "custom")

            // Open modal, save profile via rememberGameControls during modal, dismiss -> restores saved choice.
            const saved = {{ id: "saved_ctrl", name: "Saved", mode: "custom" }}
            home.running = {{ gameId: "xodus:1", pointer: true, gamepadProfile: setupPointer }}
            home.rememberGameControls({{ gameId: "xodus:1", profile: saved }})
            compare(home.activeGamepadProfileId, "saved_ctrl")
            home.running = {{ gameId: "xodus:1", pointer: false, gamepadProfile: home.gamepadProfiles[0] }}
            compare(home.activeGamepadProfileId, "saved_ctrl")
        }}
    }}
}}
"""
        runner = "/usr/lib/qt6/bin/qmltestrunner"
        self.assertTrue(Path(runner).exists(), "qmltestrunner is required to test Main.qml behavior")
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "qmldir").write_text("singleton Gamescope 1.0 Gamescope.qml\nsingleton Gamepad 1.0 Gamepad.qml\n", encoding="utf-8")
            (td / "Gamescope.qml").write_text("pragma Singleton\nimport QtQuick\nQtObject { property var quietWindows: [] }\n", encoding="utf-8")
            (td / "Gamepad.qml").write_text("pragma Singleton\nimport QtQuick\nQtObject { property var profile: null }\n", encoding="utf-8")
            path = td / "tst_pointer_modal_profiles.qml"
            path.write_text(qml_test, encoding="utf-8")
            env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
            res = subprocess.run([runner, "-input", str(path)], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"{res.stdout}\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
