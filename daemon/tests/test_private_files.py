"""Files with sign-ins are their owner's only from the first moment, and those
of earlier versions are put right at the start."""

from __future__ import annotations

import os
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mudosd import seed_accounts
from mudosd.db import Database
from mudosd.metadata import Keys
from mudosd.paths import Paths
from mudosd.providers.emulation import EmulationProvider


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class PrivateFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)

    def test_a_new_library_is_never_open_to_others(self):
        path = self.dir / "library.db"
        seen = []
        real = sqlite3.connect

        def connect(target, *args, **kwargs):
            if isinstance(target, Path) and target.name.startswith("library.db"):
                seen.append((target.name, mode(target)))       # there before SQLite writes to it
            return real(target, *args, **kwargs)
        with patch("mudosd.db.sqlite3.connect", connect):
            db = Database(path)
        db.set_setting("x", 1)
        self.assertIn(("library.db", 0o600), seen)
        self.assertIn(("library.db.bak.tmp", 0o600), seen)
        files = sorted(self.dir.glob("library.db*"))
        self.assertIn("library.db-wal", [f.name for f in files])
        self.assertEqual({f.name: oct(mode(f)) for f in files}, {f.name: "0o600" for f in files})
        db.conn.close()

    def test_an_earlier_library_is_put_right(self):
        path = self.dir / "library.db"
        db = Database(path)
        db.set_setting("kept", "yes")
        db.conn.close()
        (self.dir / "library.db.damaged").write_bytes(b"old")
        for f in self.dir.glob("library.db*"):
            f.chmod(0o644)
        db = Database(path)
        self.assertEqual(db.setting("kept"), "yes")
        self.assertEqual({mode(f) for f in self.dir.glob("library.db*")}, {0o600})
        db.conn.close()

    def test_a_recovered_library_is_private(self):
        path = self.dir / "library.db"
        db = Database(path)
        db.conn.close()
        path.write_bytes(b"not a database" * 500)
        path.chmod(0o644)
        with self.assertLogs("mudosd.db"):
            db = Database(path)
        self.assertEqual({mode(f) for f in self.dir.glob("library.db*")}, {0o600})
        db.conn.close()

    def test_pcsx2_settings_with_a_token(self):
        ini = self.dir / "PCSX2.ini"
        ini.write_text("[UI]\nTheme = dark\n")
        merge = EmulationProvider._mkdir_and_merge_ini
        merge(ini, {"UI": {"SettingsVersion": "1"}})
        merge(ini, {"Achievements": {"Enabled": "true", "Username": "player", "Token": "fake-token"}})
        self.assertEqual(mode(ini), 0o600)
        self.assertIn("fake-token", ini.read_text())
        fresh = self.dir / "new" / "PCSX2.ini"
        merge(fresh, {"Achievements": {"Token": "fake-token"}})
        self.assertEqual(mode(fresh), 0o600)

    def test_pcsx2_settings_survive_a_failure(self):
        ini = self.dir / "PCSX2.ini"
        ini.write_text("[UI]\nTheme = dark\n")
        merge = EmulationProvider._mkdir_and_merge_ini
        change = {"Achievements": {"Token": "fake-token"}}
        with patch.object(seed_accounts.os, "replace", side_effect=OSError(28, "No space left on device")), \
             self.assertLogs("mudosd.emulation", "WARNING"):
            merge(ini, change)
        real = open

        def denied(path, *args, **kwargs):
            if path == ini:
                raise PermissionError(13, "Permission denied")
            return real(path, *args, **kwargs)
        with patch("mudosd.providers.emulation.open", denied, create=True), \
             self.assertLogs("mudosd.emulation", "WARNING"):
            merge(ini, change)
        self.assertEqual(ini.read_text(), "[UI]\nTheme = dark\n")
        self.assertEqual(sorted(f.name for f in self.dir.iterdir()), ["PCSX2.ini"])

    def test_pcsx2_settings_that_are_a_link(self):
        """A player who keeps the file elsewhere keeps the link."""
        kept = self.dir / "elsewhere.ini"
        kept.write_text("[UI]\nTheme = dark\n")
        ini = self.dir / "PCSX2.ini"
        ini.symlink_to(kept)
        EmulationProvider._mkdir_and_merge_ini(ini, {"Achievements": {"Token": "fake-token"}})
        self.assertTrue(ini.is_symlink())
        self.assertIn("fake-token", kept.read_text())
        self.assertEqual(mode(kept), 0o600)

    def test_a_file_of_somebody_else_is_used_and_reported(self):
        path = self.dir / "library.db"
        db = Database(path)
        db.set_setting("kept", "yes")
        db.conn.close()
        path.chmod(0o664)
        with patch.object(Path, "chmod", side_effect=PermissionError(1, "Operation not permitted")), \
             self.assertLogs("mudosd.paths", "WARNING") as logs:
            db = Database(path)
        self.assertEqual(db.setting("kept"), "yes")
        self.assertIn("library.db can be read by others", logs.output[0])
        db.conn.close()

    def test_pcsx2_settings_of_an_earlier_version(self):
        paths = Paths(home=self.dir / "home", runtime=self.dir / "run")
        ini = paths.home / ".var/app/net.pcsx2.PCSX2/config/PCSX2/inis/PCSX2.ini"
        ini.parent.mkdir(parents=True)
        ini.write_text("[Achievements]\nToken = fake-token\n")
        paths.ensure()
        self.assertEqual(mode(ini), 0o600)

    def test_a_key_file_has_no_open_moment(self):
        """Its temporary file too: an old one with a wide mode is not reused."""
        path = self.dir / "metadata.json"
        (self.dir / "metadata.tmp").write_text("old")
        modes = []
        real = os.replace

        def replace(src, dst):
            modes.append(mode(Path(src)))
            real(src, dst)
        with patch.object(seed_accounts.os, "replace", replace):
            keys = Keys.__new__(Keys)
            keys.path = path
            keys.save({"sgdbKey": "fake"})
        self.assertEqual(modes, [0o600])
        self.assertEqual(mode(path), 0o600)


if __name__ == "__main__":
    unittest.main()
