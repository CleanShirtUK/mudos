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
                              selected_disk=None,
                              step_pill=Mock(), step_prog=Mock(), stack=Mock(), _render_hints=Mock(),
                              _set_focusables=Mock(), _set_confirm_go=Mock())
        win.stack.get_visible_child_name.return_value = screen
        return win

    def test_a_plan_for_a_screen_already_left_is_dropped(self):
        win = self.window()
        win._set_more = Mock()
        ui.InstallerWindow._fill_plan(win, 3, True, self.PLAN)
        win.confirm_body.set_text.assert_not_called()   # it may be the Erase confirmation by now
        win._set_confirm_go.assert_not_called()
        ui.InstallerWindow._fill_plan(win, 4, True, self.PLAN)
        self.assertIn("Windows", win._set_more.call_args[0][0])

    def test_what_is_lost_is_never_in_the_part_that_scrolls(self):
        win = self.window()
        win._set_more = Mock()
        ui.InstallerWindow._fill_plan(win, 4, True, {**self.PLAN, "resize": ["Windows: 465 GiB → 337 GiB"],
                                                     "remove": ["MUDOS-ROOT"], "notes": ["A note."]})
        shown, more = win.confirm_body.set_text.call_args[0][0], win._set_more.call_args[0][0]
        self.assertIn("465 GiB → 337 GiB", shown)
        self.assertIn("MUDOS-ROOT", shown)
        self.assertIn("A note.", more)
        self.assertNotIn("ⓘ", shown + more)         # not in the image's fonts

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
class PlainWords(unittest.TestCase):
    def test_drives_go_by_make_and_size(self):
        tb = 1000204886016
        disks = [{"path": f"/dev/mudostest{i}", "model": m, "size": s, "size_gb": 1.0, "serial": n, "tran": t}
                 for i, (m, s, n, t) in enumerate((("Samsung SSD 990", tb, "A1", "nvme"), ("Samsung SSD 990", tb, "B2", "nvme"),
                                                   ("WD Blue", 500107862016, "C3", "sata"),
                                                   ("Disk", tb, "", "virt"), ("Disk", tb, "", "virt")))]
        ui.name_drives(disks)
        self.assertEqual([d["name"] for d in disks],
                         ["Samsung SSD 990, 1 TB, serial number A1", "Samsung SSD 990, 1 TB, serial number B2",
                          "WD Blue, 500 GB", "Disk, 1 TB, no serial number, /dev/mudostest3",
                          "Disk, 1 TB, no serial number, /dev/mudostest4"])
        self.assertEqual(disks[2]["about"], "SATA drive, serial number C3")
        ui.name_drives(two := [disks[0], {**disks[1], "serial": ""}])
        self.assertEqual([d["name"] for d in two],
                         ["Samsung SSD 990, 1 TB, serial number A1", "Samsung SSD 990, 1 TB, no serial number"])

    def test_the_last_screen_names_only_what_was_copied(self):
        for copied, words in (([], ""), (["Wi-Fi"], "your Wi-Fi."), (["settings", "sign-ins"], "your settings and sign-ins."),
                              (["Wi-Fi", "settings", "sign-ins"], "your Wi-Fi, settings and sign-ins.")):
            text = ui.done_text(copied)
            self.assertIn(words, text)
            self.assertIn("unplug", text)
            self.assertEqual("PIN" in text, "sign-ins" in copied)
            self.assertEqual("opied" in text, bool(copied))
        self.assertTrue(ui.done_text(["Wi-Fi"], "Delete the file.").endswith("Delete the file."))

    def failed(self, detail, args=()):
        win = SimpleNamespace(installing=True, install_args=list(args), selected_disk={}, _render_hints=Mock(),
                              _set_focusables=Mock(),
                              **{name: Mock() for name in ("inst_stage", "inst_detail", "inst_clock", "inst_bar", "inst_panel",
                                                           "inst_fail_icon", "inst_actions", "step_pill", "step_prog",
                                                           "btn_inst_retry", "btn_inst_off")})
        win._set_failed = lambda failed: ui.InstallerWindow._set_failed(win, failed)
        ui.InstallerWindow._finish_install(win, False, detail)
        return win

    def test_after_a_failure_nothing_says_do_not_power_off(self):
        win = self.failed("The download stopped.")
        self.assertNotIn("power off", str(win._render_hints.call_args))
        self.assertFalse(ui.InstallerWindow._show_clock(win))

    def test_a_failure_does_not_look_like_a_finished_install(self):
        """RC2-6: a bar at 90% and one button; it was taken for done."""
        win = self.failed("Installation stopped: The download stopped.")
        win.inst_stage.set_text.assert_called_once_with("Installation did not finish \u2014 Mudos is not installed yet")
        win.inst_detail.set_text.assert_called_once_with("The download stopped.")
        for shown in (win.inst_fail_icon, win.inst_actions):
            shown.set_visible.assert_called_once_with(True)
        for hidden in (win.inst_bar, win.inst_clock, win.step_prog):
            hidden.set_visible.assert_called_once_with(False)
        win.inst_stage.add_css_class.assert_called_once_with("mudos-fail-title")
        win._set_focusables.assert_called_once_with([win.btn_inst_retry, win.btn_inst_off], 0)
        # And the next try starts as any other.
        ui.InstallerWindow._set_failed(win, False)
        win.inst_actions.set_visible.assert_called_with(False)
        win.inst_bar.set_visible.assert_called_with(True)
        win.inst_stage.remove_css_class.assert_called_with("mudos-fail-title")

    def test_a_failure_says_what_did_not_happen(self):
        self.assertIn("could not be removed", ui.failure_text("x", True)[0])
        whole = ui.failure_text("Installation stopped: Mudos is installed, but this PC did not take it.", False)
        self.assertNotIn("not installed", whole[0])
        self.assertTrue(whole[1].startswith("Mudos is installed"))
        self.assertTrue(ui.failure_text("", False)[1])

    def test_the_log_of_a_failure_scrolls(self):
        win = SimpleNamespace(stack=Mock(), _focusables=["retry", "off"], _focus_idx=0, _apply_focus=Mock(),
                              log_scroll=Mock(), _scroll=Mock())
        win.stack.get_visible_child_name.return_value = "installing"
        ui.InstallerWindow._on_gamepad_action(win, "down")
        win._scroll.assert_called_once_with(win.log_scroll, True)
        self.assertEqual(win._focus_idx, 0)
        ui.InstallerWindow._on_gamepad_action(win, "right")
        self.assertEqual(win._focus_idx, 1)

    def test_reinstall_buttons_are_in_the_order_of_the_screen(self):
        win = LateAnswers.window(self)
        win.btn_begin, win.btn_cancel_reinstall, win.btn_poweroff = "drive", "restart", "off"
        with patch.object(ui, "ON_DISK_RECOVERY", True):
            ui.InstallerWindow._show_screen(win, "welcome")
        win._set_focusables.assert_called_with(["drive", "restart", "off"], 1)      # the harmless one is chosen
        text = UI.read_text()
        build = text[text.index("def _build_welcome"):text.index("def _build_network")]
        order = [build.index(f"panel.append({b})") for b in ("self.btn_begin", "back", "self.btn_poweroff")]
        self.assertEqual(order, sorted(order))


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
