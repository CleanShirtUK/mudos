"""library.installState: what the shell asks when an Install went unanswered,
before the player may press it again."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.library import Library


def ask(installed=False, jobs=(), running=None, launcher=""):
    game = {"id": "steam:1", "installed": installed, "extra": {"partnerLauncher": launcher} if launcher else {}}
    lib = Library.__new__(Library)
    lib.game = lambda game_id: game
    lib.ctx = SimpleNamespace(jobs=SimpleNamespace(active=lambda: list(jobs)),
                              launcher=SimpleNamespace(current=running))
    return lib.rpc_install_state("steam:1")


class InstallState(unittest.TestCase):
    def test_nothing_started(self):
        self.assertEqual(ask(), {"installed": False, "job": None, "opening": False})

    def test_a_job_for_it(self):
        for state in ("queued", "running", "paused"):
            self.assertTrue(ask(jobs=[{"gameId": "steam:1", "state": state}])["job"], state)

    def test_other_jobs_do_not_count(self):
        jobs = [{"gameId": "steam:2", "state": "running"}, {"gameId": "steam:1", "state": "failed"}]
        self.assertIsNone(ask(jobs=jobs)["job"])

    def test_its_launcher_is_opening(self):
        running = {"gameId": "system:ubisoft-install"}
        self.assertTrue(ask(running=running, launcher="ubisoft")["opening"])
        self.assertFalse(ask(running=running, launcher="ea")["opening"])
        self.assertFalse(ask(running=running)["opening"])


if __name__ == "__main__":
    unittest.main()
