"""The shell's logic tests (shell/tests/tst_*.qml), where Qt's test runner is installed."""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parents[2] / "shell" / "tests"
RUNNER = shutil.which("qmltestrunner", path=os.environ.get("PATH", "") + ":/usr/lib/qt6/bin")


@unittest.skipUnless(RUNNER, "qmltestrunner is not installed")
class ShellQml(unittest.TestCase):
    def test_all(self):
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_FORCE_STDERR_LOGGING": "1"}
        env.pop("QT_QPA_PLATFORMTHEME", None)
        run = subprocess.run([RUNNER, "-import", str(TESTS / "stub"), "-input", str(TESTS)], env=env, timeout=120,
                             capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        for name in ("BatteryAlerts", "Busy", "DownloadActions", "Nudge", "RowKeeper", "Sounds", "Ui"):
            self.assertIn(name, run.stdout)


if __name__ == "__main__":
    unittest.main()
