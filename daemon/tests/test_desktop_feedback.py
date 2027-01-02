"""Mudos Desktop says a press at once and never starts an install twice."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"
sys.path.insert(0, str(DESKTOP))

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from mudos_desktop import feedback
    from mudos_desktop.launcher import detail, window
except (ImportError, ValueError):
    feedback = detail = window = None


class Button:
    def __init__(self, label="Install"):
        self.label, self.on = label, True

    def get_label(self):
        return self.label

    def set_label(self, text):
        self.label = text

    def set_sensitive(self, on):
        self.on = on


class Daemon:
    """Answers when told to, so a test sees what shows meanwhile."""

    def __init__(self):
        self.calls = []
        self.last = {}

    def call(self, method, params=None, callback=None):
        self.calls.append((method, callback))
        self.last = params or {}

    def answer(self, result=None, err=None):
        _method, callback = self.calls.pop(0)
        callback(result, err)


@unittest.skipIf(feedback is None, "needs GTK 4 and libadwaita")
class Press(unittest.TestCase):
    def test_says_it_and_takes_no_second_press(self):
        b = Button()
        back = feedback.press(b, "Installing…")
        self.assertEqual((b.label, b.on), ("Installing…", False))
        back()
        self.assertEqual((b.label, b.on), ("Install", True))

    def test_words_a_refresh_gave_it_stay(self):
        b = Button()
        back = feedback.press(b, "Installing…")
        b.set_label("Open")
        back()
        self.assertEqual((b.label, b.on), ("Open", True))


@unittest.skipIf(feedback is None, "needs GTK 4 and libadwaita")
class Install(unittest.TestCase):
    def page(self):
        me = SimpleNamespace(daemon=Daemon(), game={"title": "Star Ferry"}, game_id="steam:1", _gone=False,
                             _install_btn=Button(), _install_back=None, on_toast=Mock(), close=Mock())
        for name in ("_install", "_choose_drive", "_start_install", "_install_started", "_install_failed", "_install_ready", "_done", "set_job"):
            setattr(me, name, getattr(detail.GameDetailDialog, name).__get__(me))
        return me

    def to_install(self, me):
        me._install()
        me.daemon.answer({"builds": []})
        me.daemon.answer({"drives": [{"id": "internal", "ready": True}], "defaultId": "internal"})
        self.assertEqual(me.daemon.calls[0][0], "library.install")

    def test_shown_at_once_and_closes_when_it_has_begun(self):
        me = self.page()
        me._install()
        self.assertEqual((me._install_btn.label, me._install_btn.on), ("Installing…", False))
        me.daemon.answer({"builds": []})
        me.daemon.answer({"drives": [], "defaultId": "internal"})
        me.close.assert_not_called()
        me.daemon.answer({})
        me.close.assert_called_once()

    def test_two_versions_are_asked_about(self):
        me = self.page()
        with patch.object(detail.Adw, "AlertDialog") as dialog:
            me._install()
            me.daemon.answer({"builds": ["windows", "linux"], "chosen": ""})
        self.assertEqual(me.daemon.calls, [])
        dlg = dialog.return_value
        dlg.set_default_response.assert_called_once_with("windows")
        dlg.connect.call_args.args[1](dlg, "linux")
        me.daemon.answer({"drives": [], "defaultId": "internal"})
        self.assertEqual(me.daemon.last["platform"], "linux")

    def test_a_failure_is_said_and_install_comes_back(self):
        me = self.page()
        self.to_install(me)
        me.daemon.answer(err="Not enough space")
        self.assertFalse(me._install_btn.on)      # not before the jobs say so
        me.daemon.answer([{"gameId": "steam:2", "kind": "install", "state": "running"}])
        me.on_toast.assert_called_once_with("Not enough space")
        self.assertEqual((me._install_btn.label, me._install_btn.on), ("Install", True))
        me.close.assert_not_called()

    def test_no_answer_but_it_started_is_not_offered_again(self):
        me = self.page()
        self.to_install(me)
        me.daemon.answer(err="Lost connection to mudosd")
        me.daemon.answer([{"gameId": "steam:1", "kind": "install", "state": "queued"}])
        self.assertFalse(me._install_btn.on)
        me.close.assert_called_once()

    def test_jobs_unreadable_keeps_it_off_and_asks_again(self):
        me = self.page()
        self.to_install(me)
        me.daemon.answer(err="Lost connection to mudosd")
        with patch.object(detail.GLib, "timeout_add") as later:
            me.daemon.answer(err="Mudos service is starting…")
        self.assertFalse(me._install_btn.on)
        later.call_args.args[1]()
        self.assertEqual(me.daemon.calls[0][0], "jobs.list")

    def test_drives_unreadable_does_not_install_anywhere(self):
        me = self.page()
        me._install()
        me.daemon.answer(err="builds unknown")      # then there is nothing to ask
        me.daemon.answer(err="disk trouble")
        self.assertEqual([m for m, _ in me.daemon.calls], ["jobs.list"])

    def test_follows_the_job_while_open(self):
        me = self.page()
        me.set_job({"kind": "install", "state": "running"})
        self.assertFalse(me._install_btn.on)
        me.set_job({"kind": "install", "state": "failed"})
        self.assertEqual((me._install_btn.label, me._install_btn.on), ("Install", True))


@unittest.skipIf(feedback is None, "needs GTK 4 and libadwaita")
class Launch(unittest.TestCase):
    def win(self, running=None):
        me = SimpleNamespace(daemon=Daemon(), running_game=running, toast=Mock(), shown=[])

        def banner(state):
            me.running_game = state
            me.shown.append(state and state["gameId"])
        me._update_running_banner = banner
        me.launch = lambda g: window.LauncherWindow._launch(me, g)
        return me

    def test_banner_on_the_press_and_down_with_the_error(self):
        me = self.win()
        me.launch({"id": "gog:1", "title": "Star Ferry"})
        self.assertEqual(me.shown, ["gog:1"])
        me.daemon.answer(err="Its saves changed in two places")
        me.toast.assert_called_once()
        self.assertEqual(me.shown[-1], None)

    def test_a_running_game_keeps_its_banner(self):
        me = self.win({"gameId": "gog:2"})
        me.launch({"id": "gog:1", "title": "Star Ferry"})
        self.assertEqual(me.shown, [])
        me.daemon.answer(err="gog:2 is already running")
        me.daemon.answer({"gameId": "gog:2"})
        self.assertEqual(me.shown[-1], "gog:2")


class Row:
    """A row with one property, saying so when it changes (GObject's notify)."""

    def __init__(self, value):
        self.value, self.heard = value, []

    def connect(self, _signal, cb):
        self.heard.append(cb)

    def get_property(self, _name):
        return self.value

    def set_property(self, _name, value):
        if value != self.value:
            self.value = value
            for cb in self.heard:
                cb(self, None)


@unittest.skipIf(feedback is None, "needs GTK 4 and libadwaita")
class Setting(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.row = Row(0)
        self.setting = feedback.Setting(self.row, "selected", lambda v, done: self.sent.append((v, done)))

    def test_nothing_sent_before_or_by_showing_what_is_stored(self):
        self.row.set_property("selected", 2)
        self.setting.show(1)
        self.assertEqual(self.sent, [])

    def test_a_failure_goes_back_to_what_is_stored(self):
        self.setting.show(1)
        self.row.set_property("selected", 3)
        self.sent[0][1]("no")
        self.assertEqual((self.row.value, len(self.sent)), (1, 1))

    def test_a_late_failure_leaves_a_newer_choice(self):
        self.setting.show(0)
        self.row.set_property("selected", 1)
        self.row.set_property("selected", 2)
        self.sent[0][1]("no")
        self.assertEqual(self.row.value, 2)
        self.sent[1][1](None)
        self.row.set_property("selected", 3)
        self.sent[2][1]("no")
        self.assertEqual(self.row.value, 2)


if __name__ == "__main__":
    unittest.main()
