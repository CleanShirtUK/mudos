"""F23: mudos-reset, on a stand-in root."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "system/lib/mudos-reset"


class Reset(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = Path(self.tmp.name)
        self.home = r / "home/mudos"
        data = self.home / ".local/share/mudos"
        data.mkdir(parents=True)
        con = sqlite3.connect(data / "library.db")
        con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
        for k in ("onboarding_done", "framegen", "bc250.guideDone", "library_built", "saves:steam:400", "accounts"):
            con.execute("INSERT INTO settings VALUES (?, ?)", (k, json.dumps(True)))
        con.commit()
        con.close()
        (self.home / ".config/mudos").mkdir(parents=True)
        (self.home / ".config/mudos/mudos-shell.conf").write_text("[appearance]\ntheme=blades\n")
        (self.home / "Games/saves").mkdir(parents=True)
        (self.home / "Games/saves/x.sav").write_text("save")
        (r / "etc/NetworkManager/system-connections").mkdir(parents=True)
        (r / "etc/NetworkManager/system-connections/Home.nmconnection").write_text("psk")
        (r / "var/lib/bluetooth/AA:AA:AA:AA:AA:AA/11:22:33:44:55:66").mkdir(parents=True)
        (r / "var/lib/bluetooth/AA:AA:AA:AA:AA:AA/settings").write_text("x")
        (r / "etc/skel").mkdir(parents=True)
        (r / "etc/skel/.bashrc").write_text("# skel")
        (r / "etc/localtime").symlink_to("../usr/share/zoneinfo/Europe/London")

    def tearDown(self):
        self.tmp.cleanup()

    def run_reset(self, mode):
        return subprocess.run([sys.executable, str(SCRIPT), mode], env={**os.environ, "ROOT": str(self.root)},
                              capture_output=True, text=True, check=True)

    def keys(self):
        con = sqlite3.connect(self.home / ".local/share/mudos/library.db")
        try:
            return sorted(r[0] for r in con.execute("SELECT key FROM settings"))
        finally:
            con.close()

    def test_settings_keeps_data_and_clears_preferences(self):
        self.run_reset("settings")
        self.assertEqual(self.keys(), ["accounts", "library_built", "saves:steam:400"])
        self.assertFalse((self.home / ".config/mudos/mudos-shell.conf").exists())
        self.assertTrue((self.home / "Games/saves/x.sav").exists())
        self.assertTrue((self.root / "etc/NetworkManager/system-connections/Home.nmconnection").exists())

    def test_a_damaged_database_is_set_aside_so_the_console_can_start(self):
        db = self.home / ".local/share/mudos/library.db"
        db.write_bytes(b"not a database" * 1000)
        self.run_reset("settings")
        self.assertEqual(sorted(p.name for p in db.parent.iterdir()), ["library.db.damaged"])
        self.assertFalse((self.home / ".config/mudos/mudos-shell.conf").exists())

    def test_every_damaged_database_is_kept_with_what_was_not_in_it_yet(self):
        """A second reset replaced the first damaged copy, and the -wal, often
        the only good part, was deleted."""
        folder = self.home / ".local/share/mudos"
        db = folder / "library.db"
        for name in ("library.db.damaged", "library.db.damaged-2"):
            con = sqlite3.connect(db)
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
            con.execute("CREATE TABLE IF NOT EXISTS games (id TEXT)")
            con.commit()
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.execute("INSERT INTO games VALUES ('only in the wal')")
            con.commit()
            wal = (folder / "library.db-wal").read_bytes()
            con.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
            con.close()
            data = bytearray(db.read_bytes())
            data[4096:] = b"\xff" * (len(data) - 4096)
            db.write_bytes(data)
            self.run_reset("settings")
            self.assertFalse(db.exists())
            self.assertEqual((folder / name).read_bytes(), data)
            self.assertEqual((folder / f"{name}-wal").read_bytes(), wal)
        self.assertTrue((folder / "library.db.damaged").exists())

    def test_only_damage_sets_it_aside(self):
        db = self.home / ".local/share/mudos/library.db"
        con = sqlite3.connect(db)
        con.execute("DROP TABLE settings")
        con.commit()
        con.close()
        self.run_reset("settings")
        self.assertTrue(db.exists())
        from importlib.machinery import SourceFileLoader
        reset = SourceFileLoader("mudos_reset_damage", str(SCRIPT)).load_module()
        for code, damage in ((sqlite3.SQLITE_CORRUPT, True), (sqlite3.SQLITE_CORRUPT_INDEX, True),
                             (sqlite3.SQLITE_NOTADB, True), (sqlite3.SQLITE_IOERR_READ, False),
                             (sqlite3.SQLITE_BUSY, False), (sqlite3.SQLITE_CONSTRAINT, False), (None, False)):
            err = sqlite3.DatabaseError("x")
            err.sqlite_errorcode = code
            self.assertEqual(reset.is_damage(err), damage, code)

    def test_damage_outside_the_settings_is_found_too(self):
        db = self.home / ".local/share/mudos/library.db"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE games (id TEXT)")
        con.executemany("INSERT INTO games VALUES (?)", [("x" * 500,)] * 100)
        con.commit()
        page = con.execute("SELECT rootpage FROM sqlite_master WHERE name = 'games'").fetchone()[0]
        size = con.execute("PRAGMA page_size").fetchone()[0]
        con.close()
        data = bytearray(db.read_bytes())
        data[(page - 1) * size:page * size] = b"\xff" * size
        db.write_bytes(data)
        self.run_reset("settings")
        self.assertEqual(sorted(p.name for p in db.parent.iterdir()), ["library.db.damaged"])

    def test_factory_leaves_a_fresh_console(self):
        self.run_reset("factory")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".bashrc"])
        self.assertEqual(list((self.root / "etc/NetworkManager/system-connections").iterdir()), [])
        adapter = self.root / "var/lib/bluetooth/AA:AA:AA:AA:AA:AA"
        self.assertEqual(sorted(p.name for p in adapter.iterdir()), ["settings"])
        self.assertEqual(os.readlink(self.root / "etc/localtime"), "../usr/share/zoneinfo/UTC")

    def test_factory_forgets_a_seed_that_was_still_waiting(self):
        (self.root / "etc/mudos").mkdir()
        for name in ("seed.json", "accounts.enc", "profile"):
            (self.root / "etc/mudos" / name).write_text("x")
        self.run_reset("factory")
        self.assertEqual([p.name for p in (self.root / "etc/mudos").iterdir()], ["profile"])

    def test_unknown_mode_refused(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "everything"], env={**os.environ, "ROOT": str(self.root)},
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class OnDiskInstallerGateTest(unittest.TestCase):
    """Factory reset only hands over to an on-disk installer that retargets
    the restored boot entries (Steam Deck UAT 2026-12-21)."""

    def setUp(self):
        import importlib.machinery
        import importlib.util
        import tempfile
        loader = importlib.machinery.SourceFileLoader("mudos_reset_gate", str(SCRIPT))
        spec = importlib.util.spec_from_loader("mudos_reset_gate", loader)
        self.mod = importlib.util.module_from_spec(spec)
        loader.exec_module(self.mod)
        self.root = Path(tempfile.mkdtemp())
        (self.root / "usr/lib/mudos").mkdir(parents=True)

    def test_no_installer(self):
        self.assertFalse(self.mod.use_on_disk_installer(self.root))

    def test_old_installer_erases_in_place(self):
        (self.root / "usr/lib/mudos/recovery-installed").write_text("x\n")
        self.assertFalse(self.mod.use_on_disk_installer(self.root))

    def test_fixed_installer_is_used(self):
        (self.root / "usr/lib/mudos/recovery-installed").write_text("x\n")
        (self.root / "usr/lib/mudos/recovery-boot-safe").write_text("retarget_boot_entries\n")
        self.assertTrue(self.mod.use_on_disk_installer(self.root))


class RootStaysOutOfTheHome(unittest.TestCase):
    """P2-6 / P2-15: root never opens the user's database, and never empties
    a home that isn't one under /home."""

    def setUp(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("mudos_reset_root", str(SCRIPT))
        spec = importlib.util.spec_from_loader("mudos_reset_root", loader)
        self.mod = importlib.util.module_from_spec(spec)
        loader.exec_module(self.mod)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "home/mudos").mkdir(parents=True)

    def test_settings_reset_runs_as_the_console_user(self):
        from unittest.mock import patch
        with patch.object(self.mod, "REAL", True), patch.object(self.mod, "ROOT", self.root), \
                patch.object(self.mod.os, "geteuid", return_value=0), \
                patch.object(self.mod.pwd, "getpwnam", return_value=type("P", (), {"pw_dir": "/home/mudos"})), \
                patch.object(self.mod.subprocess, "run") as run, \
                patch.object(self.mod, "reset_settings") as direct, \
                patch.object(self.mod.sys, "argv", ["mudos-reset", "settings"]), \
                patch.dict(os.environ, {"MUDOS_NO_REBOOT": "1"}):
            self.assertEqual(self.mod.main(), 0)
        direct.assert_not_called()
        argv = run.call_args_list[0].args[0]
        self.assertEqual(argv[:4], ["runuser", "-u", "mudos", "--"])
        self.assertEqual(argv[-1], "settings-as-user")

    def test_home_must_be_below_home(self):
        from unittest.mock import patch
        with patch.object(self.mod, "ROOT", self.root):
            self.assertEqual(self.mod.checked_home(self.root / "home/mudos"), (self.root / "home/mudos").resolve())
            for bad in (self.root, self.root / "home", self.root / "home/..", self.root / "etc"):
                with self.assertRaises(SystemExit):
                    self.mod.checked_home(bad)
            (self.root / "home/link").symlink_to(self.root)
            with self.assertRaises(SystemExit):
                self.mod.checked_home(self.root / "home/link")


if __name__ == "__main__":
    unittest.main()
