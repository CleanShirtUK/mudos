import re
import unittest
from pathlib import Path


class ShellMaterials(unittest.TestCase):
    def test_panels_use_theme_material(self):
        qml = Path(__file__).resolve().parents[2] / "shell/qml"
        for path in qml.glob("*.qml"):
            if path.stem.endswith(("Overlay", "Dialog", "Sheet", "Keyboard", "Toasts", "LaunchScreen")):
                with self.subTest(surface=path.name):
                    self.assertRegex(re.sub("//.*", "", path.read_text()), r"\bPanelSurface\s*\{")
        self.assertIn("SubPage {", (qml / "DownloadsPage.qml").read_text())
        self.assertIn('Theme.part("Frame")', (qml / "SubPage.qml").read_text())
