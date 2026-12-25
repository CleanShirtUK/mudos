"""Loads every QML file of the shell (shell/tests/cpp/tst_load.cpp), off screen
and with a fake console service: a page that can't load, or that uses a name
that doesn't exist, fails here instead of on a console.

Alone: python3 -m unittest -v daemon/tests/test_shell_load.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
sys.path.insert(0, str(ROOT / "tools" / "shell_fuzz"))


def missing() -> str:
    """What this PC lacks to build the shell ("" for nothing)."""
    lacks = [tool for tool in ("cmake", "ninja", "c++", "pkg-config") if not shutil.which(tool)]
    lib = [Path("/usr/lib/cmake"), Path("/usr/lib64/cmake"), *Path("/usr/lib").glob("*-linux-gnu/cmake")]
    for package in ("Qt6Quick", "Qt6QuickControls2", "Qt6Svg", "Qt6WebEngineQuick", "Qt6ShaderTools", "SDL3"):
        if not any((d / package).exists() for d in lib):
            lacks.append(package)
    if "pkg-config" not in lacks:
        for package in ("xcb-xtest", "xcb-keysyms", "libqrencode"):
            if subprocess.run(["pkg-config", "--exists", package], check=False).returncode:
                lacks.append(package)
    return ", ".join(lacks)


def load(source: Path) -> tuple[int, str, str]:
    """Build and run it for a copy of shell/ (or shell/ itself)."""
    from fuzz import Daemon
    with tempfile.TemporaryDirectory(prefix="mudos-load-") as tmp:
        build = f"{tmp}/build"
        for step in (["cmake", "-S", str(source), "-B", build, "-G", "Ninja", "-DMUDOS_LOAD_TEST=ON"],
                     ["ninja", "-C", build, "mudos-shell"]):
            run = subprocess.run(step, capture_output=True, text=True, timeout=900, check=False)
            if run.returncode:
                raise AssertionError("the shell does not build:\n" + (run.stdout + run.stderr)[-6000:])
        service = Daemon(f"{tmp}/s")
        service.start()
        service.up.wait(10)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("XDG_", "QT_", "MUDOS_")) and k not in ("DISPLAY", "WAYLAND_DISPLAY", "GAMESCOPE_WAYLAND_DISPLAY")}
        env.update(HOME=tmp, XDG_RUNTIME_DIR=tmp, MUDOS_SOCKET=f"{tmp}/s", MUDOS_READONLY="1", MUDOS_NO_GAMEPAD="1",
                   MUDOS_NO_INPUT_ENGINE="1", SDL_AUDIODRIVER="dummy", PULSE_SERVER="none", QT_QPA_PLATFORM="offscreen",
                   QT_QUICK_BACKEND="software", QT_FORCE_STDERR_LOGGING="1", QTWEBENGINE_DISABLE_SANDBOX="1")
        # A network of its own, with nothing in it: no page reaches the internet.
        alone = ["unshare", "-cn"]
        if not shutil.which("unshare") or subprocess.run([*alone, "true"], capture_output=True, check=False).returncode:
            alone = []
        try:
            run = subprocess.run([*alone, f"{build}/mudos-shell", str(source / "qml")], env=env, capture_output=True,
                                 text=True, errors="replace", timeout=400, check=False)
        finally:
            service.down()
        return run.returncode, run.stdout, run.stderr


class ShellLoad(unittest.TestCase):
    def test_every_file_loads(self):
        if lacks := missing():
            print(f"\nNOT TESTED: the shell's QML files were not loaded. Not installed here: {lacks}", file=sys.stderr)
            self.skipTest(f"to load the shell's QML files, install: {lacks}")
        code, out, err = load(SHELL)
        faults = "\n".join(re.findall(r"^FAULT (.*(?:\n(?!FAULT|tried).*)*)", out, re.MULTILINE))
        self.assertEqual(code, 0, faults or (out + err)[-6000:])
        self.assertIn(f"tried {len(list((SHELL / 'qml').rglob('*.qml')))} files", out)


if __name__ == "__main__":
    unittest.main()
