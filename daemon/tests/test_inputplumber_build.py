"""Mudos's patched InputPlumber: started only for the package it was built for."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "builds/common/inputplumber"
WRAPPER = HERE / "mudos-inputplumber"


class WrapperTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "pacman").write_text('#!/bin/sh\necho "inputplumber 0.86.1-1.1"\n')
        for name in ("patched", "stock"):
            (self.dir / name).write_text(f'#!/bin/sh\necho "{name} $*"\n')
        for f in self.dir.iterdir():
            f.chmod(0o755)

    def run_wrapper(self, version: str | None) -> subprocess.CompletedProcess:
        stamp = self.dir / "patched.version"
        if version is None:
            stamp.unlink(missing_ok=True)
        else:
            stamp.write_text(version + "\n")
        env = {**os.environ, "PATH": f"{self.dir}:{os.environ['PATH']}",
               "MUDOS_INPUTPLUMBER": str(self.dir / "patched"),
               "MUDOS_INPUTPLUMBER_STOCK": str(self.dir / "stock")}
        return subprocess.run(["sh", str(WRAPPER), "--flag"], check=False, env=env,
                              capture_output=True, text=True)

    def test_the_patched_build_runs_for_its_own_package(self):
        self.assertEqual(self.run_wrapper("0.86.1-1.1").stdout, "patched --flag\n")

    def test_another_package_version_runs_the_packages_own(self):
        result = self.run_wrapper("0.86.0-1")
        self.assertEqual(result.stdout, "stock --flag\n")
        self.assertIn("0.86.0-1", result.stderr)

    def test_no_patched_build_runs_the_packages_own(self):
        self.assertEqual(self.run_wrapper(None).stdout, "stock --flag\n")


class PatchesTest(unittest.TestCase):
    def test_the_patches_are_numbered_and_only_touch_the_unified_gamepad(self):
        patches = sorted((HERE / "patches").glob("*.patch"))
        self.assertEqual([p.name[:4] for p in patches], ["0001", "0002", "0003"])
        for p in patches:
            touched = set(re.findall(r"^diff --git a/(\S+)", p.read_text(), re.MULTILINE))
            self.assertTrue(touched)
            self.assertTrue(all("unified_gamepad" in path for path in touched), touched)


class InstallTest(unittest.TestCase):
    def test_inputplumber_runs_on_every_console_build_through_the_wrapper(self):
        text = (ROOT / "install.sh").read_text()
        self.assertNotIn("systemctl disable --now inputplumber", text)
        self.assertIn("systemctl enable inputplumber.service", text)
        self.assertIn("inputplumber.service.d/mudos.conf", text)
        self.assertIn("DEPS+=(inputplumber)", text)
        dropin = (ROOT / "system/systemd/system/inputplumber-mudos.conf").read_text()
        self.assertIn("ExecStart=\nExecStart=/usr/lib/mudos/bin/mudos-inputplumber", dropin)

    def test_the_installed_system_gets_the_package(self):
        self.assertIn('"inputplumber"', (ROOT / "builds/common/mudos-live-installer").read_text())


if __name__ == "__main__":
    unittest.main()
