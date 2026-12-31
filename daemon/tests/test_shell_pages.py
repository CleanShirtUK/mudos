"""The shell's real pages, off screen, with answers that come late, fail or
arrive in the wrong order (shell/tests/pages/checks.qml), where Qt's test
runner is installed."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SHELL = Path(__file__).resolve().parents[2] / "shell"
PAGES = SHELL / "tests" / "pages"
RUNNER = shutil.which("qmltestrunner", path=os.environ.get("PATH", "") + ":/usr/lib/qt6/bin")


# The themes a console offers (test_shell_themes.py: the rest are archived).
OFFERED = ("neubrutalism", "crossbar", "blades", "liquid")


def tokens_of(theme: str) -> dict:
    """A theme's values over the base theme's, as Themes::merge lays them."""
    def lay(base: dict, over: dict) -> dict:
        return {**base, **{k: lay(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
                           for k, v in over.items()}}
    base, own = (json.loads((SHELL / "themes" / t / "theme.json").read_text()) for t in ("aqua-glass", theme))
    return lay(base, own)


def module(folder: Path, theme: str) -> None:
    """The Mudos module: every QML file of the shell, with stand-ins for what is
    C++ on a console, in one of its themes."""
    shutil.copytree(SHELL / "qml", folder)
    for stub in (PAGES / "stub").glob("*.qml"):
        shutil.copy(stub, folder)
    (folder / "Themes.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n    property var available: []\n    property var problems: []\n"
        f"    property string current: \"{theme}\"\n    property var tokens: ({json.dumps(tokens_of(theme))})\n"
        "    function asset(path) { return \"\" }\n    function assetOrBase(path) { return \"\" }\n}\n")
    # What else is C++ there: no page tested here uses it.
    for name in ("CookieCapture", "GameModel", "RequestHeaders"):
        (folder / f"{name}.qml").write_text("import QtQuick\nQtObject {}\n")
    names = ["module Mudos"]
    for file in sorted(folder.rglob("*.qml")):
        single = re.search(r"^pragma Singleton", file.read_text(), re.MULTILINE)
        names.append(f"{'singleton ' if single else ''}{file.stem} 1.0 {file.relative_to(folder)}")
    (folder / "qmldir").write_text("\n".join(names) + "\n")
    shutil.copy(PAGES / "checks.qml", folder)


@unittest.skipUnless(RUNNER, "qmltestrunner is not installed")
class ShellPages(unittest.TestCase):
    def check(self, theme: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory(prefix="mudos-pages-") as tmp:
            module(Path(tmp) / "Mudos", theme)
            env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORMTHEME")}
            env.update(HOME=tmp, XDG_CONFIG_HOME=f"{tmp}/config", QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                       QT_FORCE_STDERR_LOGGING="1", PULSE_SERVER="none")
            run = subprocess.run([RUNNER, "-import", tmp, "-input", f"{tmp}/Mudos/checks.qml"], env=env, timeout=300,
                                 capture_output=True, text=True, errors="replace", check=False)
        return run.returncode, run.stdout + run.stderr

    def test_all(self):
        with ThreadPoolExecutor(len(OFFERED)) as pool:
            runs = dict(zip(OFFERED, pool.map(self.check, OFFERED)))
        for theme, (code, told) in runs.items():
            with self.subTest(theme=theme):
                failed = "\n".join(re.findall(r"^FAIL!.*(?:\n   .*)*", told, re.MULTILINE))
                self.assertEqual(code, 0, failed or told[-6000:])
                self.assertIn("Pages", told)


if __name__ == "__main__":
    unittest.main()
