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
from pathlib import Path

SHELL = Path(__file__).resolve().parents[2] / "shell"
PAGES = SHELL / "tests" / "pages"
RUNNER = shutil.which("qmltestrunner", path=os.environ.get("PATH", "") + ":/usr/lib/qt6/bin")


def module(folder: Path) -> None:
    """The Mudos module: every QML file of the shell, with stand-ins for what is
    C++ on a console."""
    shutil.copytree(SHELL / "qml", folder)
    for stub in (PAGES / "stub").glob("*.qml"):
        shutil.copy(stub, folder)
    tokens = json.loads((SHELL / "themes/aqua-glass/theme.json").read_text())
    (folder / "Themes.qml").write_text(
        "pragma Singleton\nimport QtQuick\nQtObject {\n    property var available: []\n    property string current: \"aqua-glass\"\n"
        f"    readonly property var tokens: ({json.dumps(tokens)})\n"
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
    def test_all(self):
        with tempfile.TemporaryDirectory(prefix="mudos-pages-") as tmp:
            module(Path(tmp) / "Mudos")
            env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORMTHEME")}
            env.update(HOME=tmp, XDG_CONFIG_HOME=f"{tmp}/config", QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                       QT_FORCE_STDERR_LOGGING="1", PULSE_SERVER="none")
            run = subprocess.run([RUNNER, "-import", tmp, "-input", f"{tmp}/Mudos/checks.qml"], env=env, timeout=170,
                                 capture_output=True, text=True, errors="replace", check=False)
        told = run.stdout + run.stderr
        failed = "\n".join(re.findall(r"^FAIL!.*(?:\n   .*)*", told, re.MULTILINE))
        self.assertEqual(run.returncode, 0, failed or told[-6000:])
        self.assertIn("Pages", run.stdout)


if __name__ == "__main__":
    unittest.main()
