"""The live installer's window: late answers, hidden buttons, Wi-Fi errors.

The methods run on a stand-in for the window, so no display is needed."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

UI = Path(__file__).resolve().parents[2] / "builds/common/mudos-installer-ui"


def load_ui():
    loader = importlib.machinery.SourceFileLoader("mudos_installer_ui", str(UI))
    spec = importlib.util.spec_from_loader("mudos_installer_ui", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


try:
    ui = load_ui()
except (ImportError, ValueError):       # no PyGObject, GTK 4 or libadwaita
    ui = None


@unittest.skipUnless(ui, "requires GTK 4 and libadwaita")
class LateAnswers(unittest.TestCase):
    PLAN = {"slice_gib": 90, "disk": "/dev/vda", "keep": ["/dev/vda1, Windows"]}

    def window(self, screen="confirm"):
        win = SimpleNamespace(_screen_ticket=4, confirm_body=Mock(), btn_confirm_cancel=Mock(), btn_confirm_go=Mock(),
                              step_pill=Mock(), step_prog=Mock(), stack=Mock(), _render_hints=Mock(),
                              _set_focusables=Mock(), _set_confirm_go=Mock())
        win.stack.get_visible_child_name.return_value = screen
        return win

    def test_a_plan_for_a_screen_already_left_is_dropped(self):
        win = self.window()
        ui.InstallerWindow._fill_plan(win, 3, True, self.PLAN)
        win.confirm_body.set_text.assert_not_called()   # it may be the Erase confirmation by now
        win._set_confirm_go.assert_not_called()
        ui.InstallerWindow._fill_plan(win, 4, True, self.PLAN)
        self.assertIn("Windows", win.confirm_body.set_text.call_args[0][0])

    def test_a_new_screen_forgets_the_last_ones_buttons(self):
        win = self.window()
        ui.InstallerWindow._show_screen(win, "installing")
        win._set_focusables.assert_called_once_with([])
        self.assertEqual(win._screen_ticket, 5)

    def test_back_to_a_list_gives_the_controller_its_buttons_again(self):
        win = self.window()
        win._list_focus = {"mode": (["alongside", "erase", "back"], 0), "size": (["64", "128", "back"], 1)}
        for screen, focus in win._list_focus.items():
            ui.InstallerWindow._show_screen(win, screen)
            self.assertEqual(win._set_focusables.call_args.args, focus)

    def test_install_is_reachable_again_once_the_charger_is_in(self):
        win = self.window()
        win._confirm_go_allowed, win._focusables = True, [win.btn_confirm_cancel]
        win.confirm_power = Mock()
        ui.InstallerWindow._show_power(win, "confirm", False)
        win._set_focusables.assert_called_once_with([win.btn_confirm_cancel, win.btn_confirm_go], 0)


@unittest.skipUnless(ui, "requires GTK 4 and libadwaita")
class Wifi(unittest.TestCase):
    def test_spaces_around_a_name_are_part_of_it(self):
        said = "Home :70:WPA2:no\nHome:60:WPA2:no\n  :50::no\n::50::no\n"
        with patch.object(ui.subprocess, "run", return_value=SimpleNamespace(stdout=said, returncode=0)):
            self.assertEqual([n["ssid"] for n in ui.scan_wifi()], ["Home ", "Home"])

    def test_names_with_colons(self):
        self.assertEqual(ui.nmcli_fields(r"Caf\: 5G\\x:70:WPA2:no"), ["Caf: 5G\\x", "70", "WPA2", "no"])
        self.assertEqual(ui.nmcli_fields(":50::no"), ["", "50", "", "no"])

    def join(self, **kw):
        with patch.object(ui.subprocess, "run", **kw):
            return ui.join_wifi("Home", "secret-pass")

    def test_failures_are_told_plainly_and_never_raise(self):
        self.assertEqual(self.join(return_value=subprocess.CompletedProcess([], 0, "", "")), "")
        wrong = "Error: Connection activation failed: Secrets were required, but not provided."
        self.assertIn("password is not right",
                      self.join(return_value=subprocess.CompletedProcess([], 4, "", wrong)))
        self.assertIn("took too long", self.join(side_effect=subprocess.TimeoutExpired(["nmcli", "secret-pass"], 25)))
        self.assertNotIn("secret-pass", self.join(side_effect=subprocess.TimeoutExpired(["nmcli", "secret-pass"], 25)))
        self.assertIn("cable", self.join(side_effect=FileNotFoundError("nmcli")))

    def test_a_damaged_seed_is_said_not_a_crash(self):
        for bad in ([], "x", {"wifi": "Home"}, {"metadata": ["key"]}):
            self.assertEqual(ui.usable_seed(bad), {"unreadable": True}, bad)
        good = {"wifi": {"ssid": "Home"}, "romm": None}
        self.assertEqual(ui.usable_seed(good), good)


if __name__ == "__main__":
    unittest.main()
