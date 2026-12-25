import json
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

    def test_words_read_on_every_blade(self):
        """Blades' pages are strongly coloured: every colour used for words needs 4.5 to 1 on the smoked page."""
        root = Path(__file__).resolve().parents[2] / "shell"
        theme = json.loads((root / "themes/blades/theme.json").read_text())
        smoke = re.search(r"Qt\.darker\(stack\.colour, (\d+)\), ([\d.]+)\)", (root / "qml/layouts/blades/BladeStack.qml").read_text())
        self.assertIsNotNone(smoke, "the page is smoked in its blade's colour")
        darker, alpha = float(smoke[1]), float(smoke[2])

        def rgba(value):
            value = value.lstrip("#").rjust(8, "f")
            a, *rgb = (int(value[i:i + 2], 16) / 255 for i in range(0, 8, 2))
            return rgb, a

        def over(rgb, a, under):
            return [c * a + u * (1 - a) for c, u in zip(rgb, under)]

        def light(rgb):
            return sum(k * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
                       for k, c in zip((0.2126, 0.7152, 0.0722), rgb))

        for blade in [*theme["blades"]["colors"], theme["blades"]["page"], *(f["color"] for f in theme["flavours"])]:
            face = rgba(blade)[0]
            page = over([c / darker for c in face], alpha, face)
            for name in ("text", "textDim", "good", "warn", "bad", "accentText"):
                with self.subTest(blade=blade, words=name):
                    ink = over(*rgba(theme["colors"][name]), page)
                    self.assertGreaterEqual((light(ink) + 0.05) / (light(page) + 0.05), 4.5)
