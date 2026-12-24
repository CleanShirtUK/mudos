"""The library setup screen has no way back, so it must hear that the build is over
(shell/qml/LibrarySetupPage.qml) even when the service restarted as it ended."""
import unittest
from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / "shell/qml/LibrarySetupPage.qml"


class LibrarySetup(unittest.TestCase):
    def test_it_keeps_asking_until_done(self):
        text = PAGE.read_text()
        self.assertRegex(text, r"Timer \{[^}]*repeat: true; running: !page\.done; onTriggered: page\.ask\(\)")
        self.assertIn("function ask() { Backend.call(\"library.setupStatus\"", text)


if __name__ == "__main__":
    unittest.main()
