import importlib.util
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("deck", Path(__file__).resolve().parents[2] / "tools/deck_stress.py")
deck = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deck)


class Guards(unittest.TestCase):
    def test_session(self):
        for name, expected in (("gamescope", "session_crash"), ("mudos-shell", "session_crash"), ("game", "pass")):
            rec = {"status": "pass"}
            with patch.object(deck.subprocess, "check_output", return_value='{"COREDUMP_COMM":"' + name + '"}'):
                deck.check_session(rec, 10)
            self.assertEqual(rec["status"], expected)

    def test_no_frame(self):
        rpc = Mock(events=[])
        rpc.call.side_effect = [{}, {}, {"result": {"gameId": "a", "phase": "running"}}, {}]
        game = dict(installed=True, title="Demo", provider="demo", platform="linux")
        with patch.multiple(deck, db_game=lambda _: game, focused_app=lambda: deck.gamescope_app_id("a"),
                            retroarch_get_status=lambda: "", game_unit_errors=lambda *a, **kw: "",
                            sample_gpu_frame=lambda: None, journal_tail=lambda _: ""):
            rec = deck.test_game(rpc, "a", "", 0, 3, 3, False)
        self.assertEqual(rec["status"], "launch_fail")
        self.assertIn("no frame", rec["launchError"])
