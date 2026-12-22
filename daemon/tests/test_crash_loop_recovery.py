"""P1-4: a crash-looping mudosd is always restarted (with backoff), the
splash confirms a start only once the services answered, and a minute
without them brings up the recovery menu."""

import configparser
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class CrashLoopRecovery(unittest.TestCase):
    def test_unit_never_hits_the_start_limit(self):
        unit = configparser.ConfigParser(strict=False, interpolation=None)
        unit.optionxform = str
        unit.read(REPO / "system/systemd/user/mudosd.service")
        self.assertEqual(unit["Unit"]["StartLimitIntervalSec"], "0")
        self.assertEqual(unit["Service"]["Restart"], "on-failure")
        self.assertEqual(unit["Service"]["RestartSteps"], "5")
        self.assertEqual(unit["Service"]["RestartMaxDelaySec"], "30")

    def test_splash_confirms_only_when_connected(self):
        qml = (REPO / "shell/qml/BootSplash.qml").read_text()
        finish = qml.split("function finish()", 1)[1].split("\n    }\n", 1)[0]
        self.assertIn("if (Backend.connected) Boot.finished()", finish)
        self.assertNotIn("\n        Boot.finished()\n", finish)
        self.assertIn("splash.bootUnconfirmed = true", finish)
        self.assertIn("function onConnectedChanged()", qml)

    def test_recovery_after_a_minute_and_restart_resets_failed(self):
        main = (REPO / "shell/qml/Main.qml").read_text()
        self.assertIn("running: !Backend.connected && !bootSplash.showRecovery", main)
        boot = (REPO / "shell/src/boot.cpp").read_text()
        self.assertIn("systemctl --user reset-failed mudosd.service", boot)


if __name__ == "__main__":
    unittest.main()
