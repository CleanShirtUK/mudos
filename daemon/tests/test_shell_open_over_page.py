"""What is open over the shell's pages keeps the controller (shell/qml/Main.qml).

The behaviour itself: tools/shell_fuzz/open_over_page.py, on a built shell."""
import unittest
from pathlib import Path

MAIN = Path(__file__).resolve().parents[2] / "shell/qml/Main.qml"


class OpenOverPage(unittest.TestCase):
    def test_quick_settings_and_install_questions_take_it_back(self):
        body = MAIN.read_text().split("function keepFocusOnTop()", 1)[1].split("\n    }\n", 1)[0]
        guard = body.split("stack.depth < 2", 1)[0]     # before anything about the pages
        for part in ("installChoice.visible", "quickOpen", "over.forceActiveFocus()"):
            self.assertIn(part, guard)

    def test_the_start_shield_goes_with_the_start(self):
        shield = MAIN.read_text().split("id: startShield", 1)[1].split("Keys.onPressed", 1)[0]
        self.assertIn("visible: home.startCover", shield)


if __name__ == "__main__":
    unittest.main()
