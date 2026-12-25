"""Mudos Desktop's launcher window: a store that failed, a very long name."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop"))

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Gtk
    from mudos_desktop.launcher import cards, window
except (ImportError, ValueError):       # no PyGObject, GTK 4 or libadwaita
    window = None


@unittest.skipUnless(window, "requires GTK 4 and libadwaita")
class Store(unittest.TestCase):
    def test_a_store_that_failed_is_read_again_and_says_why(self):
        view = SimpleNamespace(store_loaded=False, _clear=Mock(), store_box=Mock(), _render_store=Mock())
        with patch.object(window.Adw, "StatusPage") as page:
            window.LauncherWindow._on_store_loaded(view, None, "No connection & <more>")
        self.assertFalse(view.store_loaded)
        self.assertEqual(page.call_args.kwargs["description"], "No connection &amp; &lt;more&gt;")
        window.LauncherWindow._on_store_loaded(view, {"sections": []}, None)
        self.assertTrue(view.store_loaded)


@unittest.skipUnless(window and Gtk.init_check(), "requires a display")
class LongName(unittest.TestCase):
    def test_a_long_unbroken_name_does_not_widen_the_window(self):
        card = cards.GameCardWidget({"title": "Some_Very_Long_Rom_File_Name" * 8}, Mock())
        self.assertLess(card.measure(Gtk.Orientation.HORIZONTAL, -1)[0], 260)


if __name__ == "__main__":
    unittest.main()
