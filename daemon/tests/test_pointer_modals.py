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
        from pathlib import Path

        qml = (Path(__file__).resolve().parents[2] / "shell/qml/Main.qml").read_text(encoding="utf-8")
        self.assertIn("property bool announcedPointer: false", qml)
        self.assertIn("property var profileBeforePointer: null", qml)
        self.assertIn("if (runningId && isPointer && !announcedPointer)", qml)
        self.assertIn("profileBeforePointer = activeGamepadProfile", qml)
        self.assertIn("const leavingPointer = runningId && !isPointer && announcedPointer", qml)
        self.assertIn("applyGamepadProfile(restore || prof || gamepadProfiles[0])", qml)


if __name__ == "__main__":
    unittest.main()
