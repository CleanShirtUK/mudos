"""Regression checks for atomic small-file writes in builds/bc250/setup-bc250.sh."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "builds/bc250/setup-bc250.sh"


def _helpers_snippet() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("write_atomic() {")
    end = text.index("# 0. [mudos-bc250]:")
    return text[start:end]


class Bc250SetupAtomicTests(unittest.TestCase):
    def test_script_syntax_and_no_in_place_writes(self) -> None:
        res = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*sed\s+-i\b", text, re.MULTILINE), "found bare sed -i")
        self.assertIsNone(re.search(r">+\s*/(?:etc|usr|boot)/", text), "found direct redirection to system path")
        self.assertIsNone(re.search(r"^\s*install\s+-D?m", text, re.MULTILINE), "found non-atomic install -m")

    def test_write_install_and_commit_helpers(self) -> None:
        snippet = _helpers_snippet()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "sub/conf.d/test.conf"
            src = root / "source.bin"
            src.write_bytes(b"new-binary-data")
            # write_atomic creates parent dirs, writes content with exact mode, leaves no temp files.
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\nprintf 'hello\\n' | write_atomic 644 '{dest}'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(dest.read_text(), "hello\n")
            self.assertEqual(os.stat(dest).st_mode & 0o777, 0o644)
            self.assertEqual([p.name for p in dest.parent.iterdir()], ["test.conf"])

            # install_atomic replaces atomically with exact mode.
            bin_dest = root / "bin/tool"
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\ninstall_atomic 755 '{src}' '{bin_dest}'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(bin_dest.read_bytes(), b"new-binary-data")
            self.assertEqual(os.stat(bin_dest).st_mode & 0o777, 0o755)
            self.assertEqual([p.name for p in bin_dest.parent.iterdir()], ["tool"])

            # commit_temp_atomic preserves original mode and replaces cleanly.
            cfg = root / "cfg.toml"
            cfg.write_text("old\n")
            os.chmod(cfg, 0o640)
            tmp = root / ".cfg.tmp"
            tmp.write_text("updated\n")
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\ncommit_temp_atomic '{tmp}' '{cfg}'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(cfg.read_text(), "updated\n")
            self.assertEqual(os.stat(cfg).st_mode & 0o777, 0o640)
            self.assertFalse(tmp.exists())

            # Failure during install_atomic cleans up temp file and leaves destination intact.
            missing = root / "does-not-exist"
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\ninstall_atomic 755 '{missing}' '{bin_dest}'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(bin_dest.read_bytes(), b"new-binary-data")
            self.assertEqual([p.name for p in bin_dest.parent.iterdir()], ["tool"])


if __name__ == "__main__":
    unittest.main()
