"""The shell's C++ tests (shell/tests/cpp), where Qt's development files are installed."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parents[2] / "shell" / "tests" / "cpp"


@unittest.skipUnless(shutil.which("cmake") and shutil.which("ninja") and Path("/usr/lib/cmake/Qt6Quick").exists(),
                     "Qt's development files are not installed")
class ShellCpp(unittest.TestCase):
    def test_all(self):
        with tempfile.TemporaryDirectory(prefix="mudos-shell-cpp-") as build:
            for step in (["cmake", "-S", str(TESTS), "-B", build, "-G", "Ninja"], ["ninja", "-C", build],
                         ["ctest", "--test-dir", build, "--output-on-failure"]):
                run = subprocess.run(step, capture_output=True, text=True, timeout=300, check=False)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
