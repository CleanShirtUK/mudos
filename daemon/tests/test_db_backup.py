"""Tests for Database backup refresh and _aside fallback when runtime dir is full."""

from __future__ import annotations

import errno
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import db as db_mod  # noqa: E402
from mudosd.db import Database  # noqa: E402


class DatabaseBackupAndAsideTests(unittest.TestCase):
    def test_refresh_backup_updates_bak_when_saved_and_skips_when_unsaved(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "library.db"
            bak = path.with_name("library.db.bak")
            db = Database(path)
            self.addCleanup(db.conn.close)
            self.assertEqual(db._backup_path, bak)
            self.assertTrue(bak.is_file())

            db.set_setting("companion.devices", {"d1": {"name": "Phone"}})
            db.refresh_backup()
            with sqlite3.connect(bak) as conn:
                val = conn.execute("SELECT value FROM settings WHERE key='companion.devices'").fetchone()[0]
            self.assertIn("d1", val)

            db.set_setting("companion.devices", {})
            db.unsaved = True
            db.refresh_backup()
            with sqlite3.connect(bak) as conn:
                val = conn.execute("SELECT value FROM settings WHERE key='companion.devices'").fetchone()[0]
            self.assertIn("d1", val)

            db.unsaved = False
            db.refresh_backup()
            with sqlite3.connect(bak) as conn:
                val = conn.execute("SELECT value FROM settings WHERE key='companion.devices'").fetchone()[0]
            self.assertEqual(val, "{}")

    def test_aside_falls_back_from_runtime_dir_to_temp_and_parent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir = root / "run"
            tmp_dir = root / "tmp"
            db_dir = root / "db"
            for d in (run_dir, tmp_dir, db_dir):
                d.mkdir()
            db_path = db_dir / "library.db"
            db_path.write_bytes(b"sqlite-data")

            # Simulate XDG_RUNTIME_DIR failing mid-copy (ENOSPC); partial temp dir must be cleaned up.
            real_copyfile = shutil.copyfile
            attempts: list[Path] = []

            def fail_in_run(src, dst):
                dst_path = Path(dst)
                attempts.append(dst_path.parent)
                if run_dir in dst_path.parents:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return real_copyfile(src, dst)

            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(run_dir)}), \
                 mock.patch("tempfile.gettempdir", return_value=str(tmp_dir)), \
                 mock.patch("mudosd.db.shutil.copyfile", side_effect=fail_in_run):
                with db_mod._aside(db_path) as copy:
                    self.assertEqual(copy.read_bytes(), b"sqlite-data")
                    self.assertIn(tmp_dir, copy.parents)
            self.assertEqual(list(run_dir.iterdir()), [])
            self.assertEqual(list(tmp_dir.iterdir()), [])

            # Simulate both XDG_RUNTIME_DIR and gettempdir failing -> falls back to path.parent.
            def fail_run_and_tmp(src, dst):
                dst_path = Path(dst)
                if run_dir in dst_path.parents or tmp_dir in dst_path.parents:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return real_copyfile(src, dst)

            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(run_dir)}), \
                 mock.patch("tempfile.gettempdir", return_value=str(tmp_dir)), \
                 mock.patch("mudosd.db.shutil.copyfile", side_effect=fail_run_and_tmp):
                with db_mod._aside(db_path) as copy:
                    self.assertEqual(copy.read_bytes(), b"sqlite-data")
                    self.assertIn(db_dir, copy.parents)
            self.assertEqual(list(run_dir.iterdir()), [])
            self.assertEqual(list(tmp_dir.iterdir()), [])
            self.assertEqual([p.name for p in db_dir.iterdir()], ["library.db"])

    def test_damaged_library_recovers_when_runtime_dir_is_full(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            run_dir = root / "run"
            run_dir.mkdir()
            db_path = root / "library.db"
            db = Database(db_path)
            db.set_setting("kept", "yes")
            db.refresh_backup()
            db.conn.close()

            # Corrupt main DB so _recover -> _carry_over -> _aside runs.
            db_path.write_bytes(b"not a sqlite database" * 100)
            real_mkdtemp = tempfile.mkdtemp

            def full_runtime(dir=None, **kw):
                if dir and Path(dir) == run_dir:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return real_mkdtemp(dir=dir, **kw)

            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(run_dir)}), \
                 mock.patch("mudosd.db.tempfile.mkdtemp", side_effect=full_runtime):
                recovered = Database(db_path)
                self.addCleanup(recovered.conn.close)
            self.assertEqual(recovered.setting("kept"), "yes")

    def test_revoked_device_not_resurrected_when_backup_fails(self):
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "library.db"
            db = Database(path)
            tok_hash = "sha256:" + hashlib.sha256(b"secret-token-1").hexdigest()
            db.set_setting("companion.devices", {
                "dev-old": {"name": "Old Phone", "token": tok_hash},
                "dev-keep": {"name": "New Phone", "token": "sha256:" + hashlib.sha256(b"secret-token-2").hexdigest()},
            })
            # Backup captures BOTH devices (simulating refresh_backup failing later on removal).
            db.refresh_backup()
            db.record_revoked_device("dev-old", tok_hash)
            # File must be private (0600).
            self.assertEqual(db._revoked_path.stat().st_mode & 0o777, 0o600)
            db.conn.close()

            # Corrupt library.db so startup recovers from the stale .bak.
            path.write_bytes(b"corrupt" * 100)
            recovered = Database(path)
            self.addCleanup(recovered.conn.close)
            devices = recovered.setting("companion.devices", {})
            self.assertNotIn("dev-old", devices)
            self.assertIn("dev-keep", devices)

    def test_unreadable_or_corrupt_revocations_fail_closed_on_recovery(self):
        import hashlib
        for bad_kind in ("corrupt_json", "bad_schema", "invalid_utf8", "unreadable"):
            with self.subTest(bad_kind=bad_kind), tempfile.TemporaryDirectory() as td:
                path = Path(td) / "library.db"
                db = Database(path)
                db.set_setting("companion.devices", {
                    "dev-1": {"name": "Phone", "token": "sha256:" + hashlib.sha256(b"tok").hexdigest()},
                })
                db.refresh_backup()
                rev_path = db._revoked_path
                db.conn.close()
                if bad_kind == "corrupt_json":
                    rev_path.write_text("{not valid json", encoding="utf-8")
                elif bad_kind == "bad_schema":
                    rev_path.write_text('["wrong", "type"]', encoding="utf-8")
                elif bad_kind == "invalid_utf8":
                    rev_path.write_bytes(b"\xff\xfe\x00bad")
                else:
                    rev_path.write_text("{}", encoding="utf-8")
                path.write_bytes(b"corrupt" * 100)
                if bad_kind == "unreadable":
                    real_read = Path.read_text

                    def fail_revoked(self_path, *args, **kw):
                        if self_path == rev_path:
                            raise OSError(errno.EIO, "Input/output error")
                        return real_read(self_path, *args, **kw)

                    with mock.patch.object(Path, "read_text", fail_revoked), \
                         self.assertLogs("mudosd.db", level="ERROR"):
                        recovered = Database(path)
                else:
                    with self.assertLogs("mudosd.db", level="ERROR"):
                        recovered = Database(path)
                self.addCleanup(recovered.conn.close)
                self.assertEqual(recovered.setting("companion.devices", {}), {})


if __name__ == "__main__":
    unittest.main()
