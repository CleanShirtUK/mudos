"""Starting, quitting and installing from the shell (shell/qml/Main.qml), as text: the behaviour
itself is played by tools/shell_fuzz/checks.py, which needs a build of the shell."""
import re
import unittest
from pathlib import Path

QML = Path(__file__).resolve().parents[2] / "shell/qml"
MAIN = (QML / "Main.qml").read_text()


def function(name):
    return re.search(rf"\n    function {name}\(.*?\n    }}\n", MAIN, re.S).group(0)


class RefusedQuit(unittest.TestCase):
    def test_the_game_gets_the_controller_back(self):
        for name in ("quitGame", "restartWithFrameGen", "restartGame"):
            self.assertRegex(function(name), r"if \(runningId === id\) resumeGame\(\)", name)


class InstallQuestions(unittest.TestCase):
    def test_one_at_a_time(self):
        self.assertEqual(MAIN.count("installChoice.choose("), 1)    # askChoice's: it waits for the one that is open
        self.assertIn("if (installChoice.visible) { choicesWaiting", function("askChoice"))
        self.assertIn("Qt.callLater(home.nextChoice)", MAIN)


if __name__ == "__main__":
    unittest.main()
