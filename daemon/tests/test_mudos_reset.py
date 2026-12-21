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

    def test_factory_leaves_a_fresh_console(self):
        self.run_reset("factory")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".bashrc"])
        self.assertEqual(list((self.root / "etc/NetworkManager/system-connections").iterdir()), [])
        adapter = self.root / "var/lib/bluetooth/AA:AA:AA:AA:AA:AA"
        self.assertEqual(sorted(p.name for p in adapter.iterdir()), ["settings"])
        self.assertEqual(os.readlink(self.root / "etc/localtime"), "../usr/share/zoneinfo/UTC")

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


if __name__ == "__main__":
    unittest.main()
