"""An image's prebuilt shell and RetroArch are used only beside their libraries."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "builds/common/prebuilt.sh"


class PrebuiltCheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        fake = self.dir / "pacman"
        # pacman -Q <pkg>: what this "console" has installed.
        fake.write_text('#!/bin/sh\ncase "$2" in qt6-base) echo "qt6-base 6.12.1-2";; '
                        'ffmpeg) echo "ffmpeg 2:9.1-4";; *) exit 1;; esac\n')
        fake.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{self.dir}:{os.environ['PATH']}"}

    def check(self, deps: str) -> int:
        f = self.dir / "deps"
        f.write_text(deps)
        return subprocess.run(["bash", str(SCRIPT), "check", str(f)], env=self.env,
                              capture_output=True).returncode

    def test_the_same_versions_pass(self):
        self.assertEqual(self.check("qt6-base 6.12.1-2\nffmpeg 2:9.1-4\n"), 0)

    def test_another_version_or_a_missing_package_fails(self):
        self.assertNotEqual(self.check("qt6-base 6.12.0-1\n"), 0)
        self.assertNotEqual(self.check("qt6-base 6.12.1-2\njack2 1.9.22-2\n"), 0)

    def test_an_empty_record_fails(self):
        self.assertNotEqual(self.check(""), 0)


class InstallUsesThemOnlyForTheirSourceTest(unittest.TestCase):
    def test_install_compares_the_source_and_the_packages(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn('cmp -s "$SRC/prebuilt/source" "$SRC/.mudos-release"', text)
        self.assertIn('prebuilt.sh" check "$SRC/prebuilt/deps"', text)
        self.assertIn('if [[ $BUILD == 1 && $PREBUILT == 0 ]]; then', text)

    def test_retroarch_links_no_jack(self):
        self.assertIn("--disable-jack", (ROOT / "builds/common/retroarch/build.sh").read_text())


if __name__ == "__main__":
    unittest.main()
