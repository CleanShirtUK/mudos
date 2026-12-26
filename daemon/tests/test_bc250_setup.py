"""Regression checks for atomic small-file writes in builds/bc250/setup-bc250.sh."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "builds/bc250/setup-bc250.sh"
SIGNED_REPO = Path(__file__).resolve().parents[2] / "builds/bc250/pkgs/configure-signed-repo.sh"


def _helpers_snippet() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("CLEANUP_FILES=()")
    end = text.index("# 0. [mudos-bc250]:")
    return text[start:end]


class Bc250SetupAtomicTests(unittest.TestCase):
    def test_script_syntax_and_no_in_place_writes(self) -> None:
        for script in (SCRIPT, SIGNED_REPO):
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, res.stderr)
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*sed\s+-i\b", text, re.MULTILINE), "found bare sed -i")
        self.assertIsNone(re.search(r">+\s*/(?:etc|usr|boot)/", text), "found direct redirection to system path")
        self.assertIsNone(re.search(r"^\s*install\s+-D?m", text, re.MULTILINE), "found non-atomic install -m")
        self.assertIn("LIMINE_PENDING=/var/lib/mudos/bc250-limine-pending", text)
        self.assertIn("swap_dir_atomic /usr/lib/bc250-smu-oc.new /usr/lib/bc250-smu-oc", text)
        self.assertIn("mv -fT --", text)
        self.assertIn("chown --reference=", text)
        signed = SIGNED_REPO.read_text(encoding="utf-8")
        self.assertIn("os.fsync(tmp.fileno())", signed)
        self.assertIn("os.fsync(dir_fd)", signed)

    def test_write_install_commit_and_failure_cleanup(self) -> None:
        snippet = _helpers_snippet()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "sub/conf.d/test.conf"
            src = root / "source.bin"
            src.write_bytes(b"new-binary-data")
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\nwrite_atomic 644 '{dest}' <<<'hello'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(dest.read_text(), "hello\n")
            self.assertEqual(os.stat(dest).st_mode & 0o777, 0o644)
            self.assertEqual([p.name for p in dest.parent.iterdir()], ["test.conf"])

            # Refuses overwriting a directory destination (mv -fT).
            existing_dir = root / "is_a_dir"
            existing_dir.mkdir()
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\nwrite_atomic 644 '{existing_dir}' <<<'bad'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(list(existing_dir.iterdir()), [])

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

            # Failure during install_atomic cleans up temp file via EXIT trap.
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

            # commit_temp_atomic resolves symlinks and preserves target mode.
            real_cfg = root / "real.toml"
            real_cfg.write_text("old\n")
            os.chmod(real_cfg, 0o640)
            link_cfg = root / "link.toml"
            link_cfg.symlink_to(real_cfg)
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\nstage_copy_atomic '{link_cfg}'\nprintf 'updated\\n' > \"$STAGED_TMP\"\ncommit_temp_atomic \"$STAGED_TMP\" '{link_cfg}'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(link_cfg.is_symlink())
            self.assertEqual(real_cfg.read_text(), "updated\n")
            self.assertEqual(os.stat(real_cfg).st_mode & 0o777, 0o640)
            self.assertFalse(any(p.name.startswith(".mudos-tmp.") for p in root.iterdir()))

            # swap_dir_atomic replaces live dir without leaving .new or .old behind.
            live = root / "smu-oc"
            live.mkdir()
            (live / "old.py").write_text("v1")
            staged = root / "smu-oc.new"
            staged.mkdir()
            (staged / "new.py").write_text("v2")
            run = subprocess.run(
                [
                    "bash", "-euo", "pipefail", "-c",
                    f"{snippet}\nswap_dir_atomic '{staged}' '{live}'\n",
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue((live / "new.py").is_file())
            self.assertFalse((live / "old.py").exists())
            self.assertFalse(staged.exists())
            self.assertFalse((root / "smu-oc.old").exists())


if __name__ == "__main__":
    unittest.main()
