"""The themes a console offers: which there are, that each names a layout that
exists, and that what is written about them elsewhere agrees. (That the shell
falls back from one that has gone is run in test_shell_load.py.)"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
THEMES = {p.parent.name: json.loads(p.read_text()) for p in sorted((SHELL / "themes").glob("*/theme.json"))}
OFFERED = {"neubrutalism", "crossbar", "blades", "liquid"}


class ShellThemes(unittest.TestCase):
    def test_what_is_offered(self):
        self.assertEqual({name for name, theme in THEMES.items() if not theme.get("archived")}, OFFERED)
        self.assertEqual({name for name, theme in THEMES.items() if theme.get("archived")}, {"aqua-glass", "teletext"})
        header = (SHELL / "src/themes.h").read_text()
        self.assertIn('defaultId = QStringLiteral("neubrutalism")', header)
        self.assertIn('schemaBaseId = QStringLiteral("aqua-glass")', header)

    def test_every_theme_has_its_layout(self):
        qml = (SHELL / "qml/Theme.qml").read_text()
        known = dict(re.findall(r'^        (\w+): +\{ file: "(\w+)"', qml, re.MULTILINE))
        self.assertEqual(set(known), {p.name for p in (SHELL / "qml/layouts").iterdir()})
        for name, theme in THEMES.items():
            with self.subTest(theme=name):
                self.assertIn(theme["layout"], known)

    def test_metalheart_is_gone(self):
        self.assertFalse((SHELL / "themes/metalheart").exists())
        self.assertFalse((SHELL / "qml/layouts/dashboard").exists())
        for path in [*(SHELL / "qml").rglob("*.qml"), *(SHELL / "src").iterdir()]:
            self.assertNotRegex(path.read_text(), re.compile("metalheart|dashboard", re.IGNORECASE), path.name)

    def test_neubrutalism_is_flat_and_hard_edged(self):
        theme = THEMES["neubrutalism"]
        self.assertFalse(theme["shape"]["pill"])
        self.assertTrue(4 <= theme["shape"]["radius"] <= theme["shape"]["radiusLarge"] <= 8)
        self.assertIn(theme["surface"]["rimWidth"], (2, 3))
        self.assertEqual((theme["focus"]["offset"], theme["focus"]["glowWidth"]), (6, 0))
        for name in ("fill", "fillLight"):
            self.assertRegex(theme["surface"][name], "^#(ff)?[0-9a-f]{6}$")      # nothing shows through
        # What it looks like is in its theme.json, never in the shell by name.
        for path in (SHELL / "qml").rglob("*.qml"):
            self.assertNotIn("neubrutalism", path.read_text().lower(), path.name)

    def test_the_usb_creator_offers_the_same(self):
        sys.path.insert(0, str(ROOT / "daemon"))
        source = (ROOT / "desktop/mudos_desktop/usb_creator/view.py").read_text()
        listed = re.findall(r'^    \("([^"]+)", "([a-z-]+)"\),$', source.split("THEMES = [")[1].split("\n]")[0], re.MULTILINE)
        self.assertEqual(listed, [("Neubrutalism (Default)", "neubrutalism"), ("Crossbar", "crossbar"),
                                  ("Blades", "blades"), ("Liquid", "liquid")])
        from mudosd import seed
        self.assertEqual(seed.build_seed_payload()["appearance"]["theme"], "neubrutalism")


if __name__ == "__main__":
    unittest.main()
