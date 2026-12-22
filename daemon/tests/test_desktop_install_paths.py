"""P2-3: Mudos Desktop uses its own install's daemon and USB writer; a
stale --user copy never runs (as root, through pkexec) for a system install."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"
sys.path.insert(0, str(DESKTOP))

from mudos_desktop import install_paths


def _tree(root: Path, *files: str) -> None:
    for f in files:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("")


class InstallPaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.system = self.root / "usr/lib/mudos"
        _tree(self.home, ".local/lib/mudos/mudos-usb-writer", ".local/lib/mudos/daemon/mudosd/seed.py")
        _tree(self.system, "mudos-usb-writer", "daemon/mudosd/seed.py", "desktop/mudos_desktop/__init__.py")
        self.enterContext(patch.object(install_paths, "SYSTEM_LIB", self.system))
        self.enterContext(patch.object(install_paths.Path, "home", lambda: self.home))

    def test_system_install_never_uses_the_user_copy(self):
        with patch.object(install_paths, "_package", lambda: self.system / "desktop/mudos_desktop"):
            self.assertFalse(install_paths.running_from_checkout())
            self.assertEqual(install_paths.usb_writer(), self.system / "mudos-usb-writer")
            self.assertEqual(install_paths.daemon_dirs(), [self.system / "daemon"])

    def test_user_install_uses_its_own_then_the_system_one(self):
        user = self.home / ".local/lib/mudos"
        with patch.object(install_paths, "_package", lambda: user / "desktop/mudos_desktop"):
            self.assertEqual(install_paths.usb_writer(), user / "mudos-usb-writer")
            self.assertEqual(install_paths.daemon_dirs(), [user / "daemon", self.system / "daemon"])

    def test_checkout_prefers_its_own_writer_then_falls_back(self):
        repo = self.root / "repo"
        _tree(repo, "desktop/bin/mudos-usb-writer", "desktop/mudos_desktop/__init__.py")
        with patch.object(install_paths, "_package", lambda: repo / "desktop/mudos_desktop"):
            self.assertTrue(install_paths.running_from_checkout())
            self.assertEqual(install_paths.usb_writer(), repo / "desktop/bin/mudos-usb-writer")
            self.assertEqual(install_paths.daemon_dirs(),
                             [repo / "daemon", self.home / ".local/lib/mudos/daemon", self.system / "daemon"])


if __name__ == "__main__":
    unittest.main()
