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
                    self.assertRegex(re.sub("//.*", "", path.read_text()), r"\b(PanelSurface|OptionsSheet)\s*\{")   # (that one is made of it)
        self.assertIn("SubPage {", (qml / "DownloadsPage.qml").read_text())
        self.assertIn('Theme.part("Frame")', (qml / "SubPage.qml").read_text())

    def test_words_read_on_every_blade(self):
        """Blades' pages are strongly coloured: words need 4.5 to 1 where a page is darkest, and white on its bands."""
        root = Path(__file__).resolve().parents[2] / "shell"
        theme = json.loads((root / "themes/blades/theme.json").read_text())
        shader = (root / "shaders/bladepage.frag").read_text()

        def read(pattern):
            found = re.search(pattern, shader)
            self.assertIsNotNone(found, pattern)
            return [float(x) for x in found.groups()]
        pale, = read(r"vec3 c = mix\(tint\.rgb, vec3\(1\.0\), ([\d.]+) \* swirl\)")
        lift, gain = read(r"vec3 light = mix\(c, vec3\(1\.0\), ([\d.]+)\) \* ([\d.]+)")
        power, scale = read(r"vec3 deep = pow\(c, vec3\(([\d.]+)\)\) \* ([\d.]+)")
        least, = read(r"ring \* [\d.]+ \+ ([\d.]+)")
        grey, much = read(r"vec3 body = mix\(col, vec3\(([\d.]+)\), ([\d.]+) \* bands\)")
        bandPower, bandScale = read(r"vec3 dark = mix\(pow\(col, vec3\(([\d.]+)\)\) \* ([\d.]+)")

        def rgba(value):
            value = value.lstrip("#").rjust(8, "f")
            a, *rgb = (int(value[i:i + 2], 16) / 255 for i in range(0, 8, 2))
            return rgb, a

        def over(rgb, a, under):
            return [c * a + u * (1 - a) for c, u in zip(rgb, under)]

        def light(rgb):
            return sum(k * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
                       for k, c in zip((0.2126, 0.7152, 0.0722), rgb))

        def mix(a, b, k):
            return [x * (1 - k) + y * k for x, y in zip(a, b)]

        white = [1.0] * 3
        for blade in theme["blades"]["colors"]:
            face = mix(rgba(blade)[0], white, pale)
            bright = [x * gain for x in mix(face, white, lift)]
            dim = mix([x ** power * scale for x in face], bright, least)
            page = mix(dim, [grey] * 3, much)
            for name in ("text", "textDim", "good", "warn", "bad", "accentText"):
                with self.subTest(blade=blade, words=name):
                    ink = over(*rgba(theme["colors"][name]), page)
                    self.assertGreaterEqual((light(page) + 0.05) / (light(ink) + 0.05), 4.5)
            with self.subTest(blade=blade, words="on its bands"):
                band = [x ** bandPower * bandScale for x in dim]
                self.assertGreaterEqual(1.05 / (light(band) + 0.05), 4.5)
