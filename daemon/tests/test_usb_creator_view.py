"""The USB creator's window: which stick is chosen, and closing mid-write.

The methods run on a stand-in for the view, so no display is needed."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from mudos_desktop.usb_creator import view
    from mudos_desktop.usb_creator.cancel import FlashCancellation
    from mudos_desktop.usb_creator.disks import UsbDrive
except (ImportError, ValueError):       # no PyGObject, GTK 4 or libadwaita
    view = None


def stick(path, serial):
    return UsbDrive(path, "Stick", "Acme", 16_000_000_000, "usb", [], serial)


@unittest.skipUnless(view, "requires GTK 4 and libadwaita")
class ChosenStick(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = stick("/dev/sdzzx", "A"), stick("/dev/sdzzy", "B"), stick("/dev/sdzzz", "C")
        self.at = 1
        row = SimpleNamespace(get_selected=lambda: self.at,
                              set_selected=lambda n: setattr(self, "at", n))
        v = self.view = SimpleNamespace(_drive_scan=1, drives=[self.a, self.b], drive_combo=row, _choose_again=False,
                                        _last_chosen=None)
        v._chosen_drive = lambda: view.UsbCreatorView._chosen_drive(v)
        v._fill_drive_combo = lambda: setattr(self, "at", 0)        # a new list starts at its first row

    def show(self, *drives):
        view.UsbCreatorView._show_drives(self.view, 1, list(drives))
        return self.view._chosen_drive()

    def test_another_stick_plugged_in_keeps_the_choice(self):
        self.assertEqual(self.show(self.c, self.a, self.b), self.b)

    def test_the_chosen_stick_unplugged_chooses_nothing(self):
        self.assertIsNone(self.show(self.a, self.c))
        self.at = 2
        self.assertEqual(self.view._chosen_drive(), self.c)
        self.assertEqual(self.show(self.a, self.c), self.c)

    def test_every_stick_out_for_a_moment_chooses_nothing_new(self):
        """The list came back with the first stick in it chosen, a backup drive."""
        self.assertIsNone(self.show())
        self.assertIsNone(self.show(self.a))
        self.assertEqual(self.show(self.a, self.b), self.b)     # the same one is back

    def test_a_stick_without_a_serial_put_back_is_chosen_again_by_hand(self):
        one = replace(stick("/dev/sdzzx", ""), diskseq="4")
        self.assertEqual(view.same_as(one, [one]), 0)
        self.assertIsNone(view.same_as(one, [replace(one, diskseq="5")]))

    def test_another_stick_under_the_same_name_is_not_the_choice(self):
        self.assertIsNone(self.show(self.a, stick("/dev/sdzzy", "OTHER")))


@unittest.skipUnless(view, "requires GTK 4 and libadwaita")
class ClosingMidWrite(unittest.TestCase):
    def test_asks_before_it_stops(self):
        cancel = FlashCancellation()
        v = SimpleNamespace(_pin_dialog=None, _flash_cancel=cancel, _stop_dialog=None, _close_after_flash=False,
                            _cancel_flash=cancel.cancel, parent_win=Mock())
        with patch.object(view.Adw, "AlertDialog") as dialog:
            self.assertTrue(view.UsbCreatorView._close_during_flash(v, Mock()))
            self.assertFalse(cancel.event.is_set())
            answered = dialog.return_value.connect.call_args.args[1]
            answered(None, "back")
            self.assertFalse(cancel.event.is_set() or v._close_after_flash)
            answered(None, "stop")
            self.assertTrue(cancel.event.is_set() and v._close_after_flash)


if __name__ == "__main__":
    unittest.main()
