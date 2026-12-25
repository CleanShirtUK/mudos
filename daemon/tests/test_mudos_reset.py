"""F23: mudos-reset, on a stand-in root."""
import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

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

    def keys(self, name="library.db"):
        con = sqlite3.connect(self.home / ".local/share/mudos" / name)
        try:
            return sorted(r[0] for r in con.execute("SELECT key FROM settings"))
        finally:
            con.close()

    def test_settings_keeps_data_and_clears_preferences(self):
        data = self.home / ".local/share/mudos"
        shutil.copy(data / "library.db", data / "library.db.bak")
        self.run_reset("settings")
        for name in ("library.db", "library.db.bak"):
            self.assertEqual(self.keys(name), ["accounts", "library_built", "saves:steam:400"], name)
        self.assertFalse((self.home / ".config/mudos/mudos-shell.conf").exists())
        self.assertTrue((self.home / "Games/saves/x.sav").exists())
        self.assertTrue((self.root / "etc/NetworkManager/system-connections/Home.nmconnection").exists())

    def test_a_damaged_database_is_set_aside_so_the_console_can_start(self):
        db = self.home / ".local/share/mudos/library.db"
        db.write_bytes(b"not a database" * 1000)
        self.run_reset("settings")
        self.assertEqual(sorted(p.name for p in db.parent.iterdir()), ["library.db.damaged"])
        self.assertFalse((self.home / ".config/mudos/mudos-shell.conf").exists())

    def test_a_damaged_library_comes_back_from_its_copy_without_the_old_settings(self):
        data = self.home / ".local/share/mudos"
        shutil.copy(data / "library.db", data / "library.db.bak")
        (data / "library.db").write_bytes(b"not a database" * 1000)
        self.run_reset("settings")
        self.assertEqual(sorted(p.name for p in data.iterdir()), ["library.db.bak", "library.db.damaged"])
        self.assertEqual(self.keys("library.db.bak"), ["accounts", "library_built", "saves:steam:400"])
        (data / "library.db.bak").write_bytes(b"not a database" * 1000)      # no use to anybody
        self.run_reset("settings")
        self.assertFalse((data / "library.db.bak").exists())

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
        self.run_reset("erase")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".bashrc"])
        self.assertEqual(list((self.root / "etc/NetworkManager/system-connections").iterdir()), [])
        adapter = self.root / "var/lib/bluetooth/AA:AA:AA:AA:AA:AA"
        self.assertEqual(sorted(p.name for p in adapter.iterdir()), ["settings"])
        self.assertEqual(os.readlink(self.root / "etc/localtime"), "../usr/share/zoneinfo/UTC")

    def test_factory_forgets_a_seed_that_was_still_waiting(self):
        (self.root / "etc/mudos").mkdir()
        for name in ("seed.json", "accounts.enc", "profile"):
            (self.root / "etc/mudos" / name).write_text("x")
        self.run_reset("erase")
        self.assertEqual([p.name for p in (self.root / "etc/mudos").iterdir()], ["profile"])

    def snapshot(self):
        return {str(p.relative_to(self.root)): os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
                for p in self.root.rglob("*")}

    def test_what_promises_the_installer_never_erases(self):
        """"Reinstall Mudos" asked once, said the installer would ask again,
        and the home was erased where that installer is an old one."""
        marks = self.root / "usr/lib/mudos"
        marks.mkdir(parents=True)
        for installed in (False, True):
            for safe in (False, True):
                for name, there in (("recovery-installed", installed), ("recovery-boot-safe", safe)):
                    (marks / name).write_text("x\n") if there else (marks / name).unlink(missing_ok=True)
                before = self.snapshot()
                # "factory": an older shell, after that question or after the two for erasing.
                for mode in ("reinstall", "factory"):
                    r = subprocess.run([sys.executable, str(SCRIPT), mode], env={**os.environ, "ROOT": str(self.root)},
                                       capture_output=True, text=True)
                    starts = installed and safe and mode == "reinstall"
                    self.assertEqual(r.returncode, 0 if starts else 3, (mode, installed, safe, r.stderr))
                    self.assertEqual("would start the on-disk installer" in r.stdout, starts)
                    self.assertEqual(self.snapshot(), before, (mode, installed, safe))

    def test_erase_is_asked_for_by_name(self):
        """Older installs too: the shell asked twice, for exactly this."""
        (self.root / "usr/lib/mudos").mkdir(parents=True)
        (self.root / "usr/lib/mudos/recovery-installed").write_text("x\n")
        self.run_reset("erase")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".bashrc"])

    def load(self):
        import importlib.machinery
        import importlib.util
        from unittest.mock import patch
        loader = importlib.machinery.SourceFileLoader("mudos_reset_cut", str(SCRIPT))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("mudos_reset_cut", loader))
        with patch.dict(os.environ, {"ROOT": str(self.root)}):
            loader.exec_module(mod)
        return mod

    def test_an_erase_cut_off_anywhere_is_finished_at_the_next_start(self):
        """The power went partway: the console started with half a home, the
        Wi-Fi password and the pairings still on it."""
        import shutil
        from unittest.mock import patch
        mod = self.load()

        class PowerCut(BaseException):
            pass
        whole = Path(self.tmp.name + "-whole")
        shutil.copytree(self.root, whole, symlinks=True)
        self.addCleanup(shutil.rmtree, whole)
        mark = self.root / "var/lib/mudos/erase-started"
        real = {(shutil, "rmtree"): shutil.rmtree, (shutil, "copytree"): shutil.copytree,
                (Path, "unlink"): Path.unlink, (Path, "symlink_to"): Path.symlink_to}
        cut = 0
        while True:
            real[shutil, "rmtree"](self.root)
            real[shutil, "copytree"](whole, self.root, symlinks=True)
            done = [0]

            def step(fn):
                def call(*a, **k):
                    if done[0] == cut:
                        raise PowerCut
                    done[0] += 1
                    return fn(*a, **k)
                return call
            with contextlib.ExitStack() as patches:
                patches.enter_context(patch.object(mod.sys, "argv", ["mudos-reset", "erase"]))
                patches.enter_context(patch.object(mod, "run", lambda *_a: None))
                for (owner, name), fn in real.items():
                    patches.enter_context(patch.object(owner, name, step(fn)))
                try:
                    mod.main()
                    break
                except PowerCut:
                    pass
            self.assertTrue(mark.exists(), cut)
            self.run_reset("resume")
            cut += 1
            self.assertFalse(mark.exists())
            self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".bashrc"], cut)
            self.assertEqual(list((self.root / "etc/NetworkManager/system-connections").iterdir()), [])
            self.assertEqual(os.readlink(self.root / "etc/localtime"), "../usr/share/zoneinfo/UTC")
        self.assertGreater(cut, 5)
        self.assertFalse(mark.exists())

    def pre_start(self):
        """What root does before every start of the console, run on the stand-in root."""
        unit = (SCRIPT.parents[1] / "systemd/system/mudos-session.service").read_text()
        import re
        import shlex
        line, = re.findall(r"(?m)^ExecStartPre=\+(/bin/sh -c .*erase.*)$", unit)
        self.assertLess(unit.index(line), unit.index("\nExecStart="))
        return subprocess.run(shlex.split(line.replace("/var/lib/mudos", str(self.root / "var/lib/mudos"))), check=False).returncode

    def test_what_was_made_since_is_never_erased_without_asking(self):
        """Finishing the erase failed, the player got past recovery and
        played; a later start finished it, with the new saves."""
        from unittest.mock import patch
        new = self.home / "Games/saves/new.sav"
        started, ask = (self.root / "var/lib/mudos" / n for n in ("erase-started", "erase-unfinished"))
        self.assertEqual(self.pre_start(), 0)       # no such folder yet
        for way in ("failed", "never ran or was stopped"):
            started.parent.mkdir(parents=True, exist_ok=True)
            started.write_text("erase\n")
            self.assertEqual(self.load().ASK, "var/lib/mudos/erase-unfinished")
            if way == "failed":
                mod = self.load()
                with patch.object(mod.sys, "argv", ["mudos-reset", "resume"]), patch.object(mod, "run", lambda *_a: None), \
                        patch.object(mod.shutil, "rmtree", lambda *_a, **_k: None):
                    self.assertEqual(mod.main(), 1)
            else:
                self.assertEqual(self.pre_start(), 0)
            self.assertEqual((started.exists(), ask.exists()), (False, True), way)
            new.parent.mkdir(parents=True, exist_ok=True)
            new.write_text("made after")
            self.assertEqual(self.pre_start(), 0)
            self.run_reset("resume")
            self.assertTrue(new.exists(), way)
            self.assertTrue(ask.exists(), way)
            self.run_reset("erase")                 # asked again
            self.assertFalse(new.exists())
            self.assertFalse(ask.exists() or started.exists())
        before = self.snapshot()
        self.assertEqual(self.pre_start(), 0)       # an ordinary start
        self.assertEqual(self.snapshot(), before)

    def test_an_erase_that_cannot_finish_says_so_at_every_start(self):
        from unittest.mock import patch
        mod = self.load()
        for mode, rc in (("erase", 0), ("resume", 1)):      # the first one restarts, the second stays
            with patch.object(mod.sys, "argv", ["mudos-reset", mode]), patch.object(mod, "run", lambda *_a: None), \
                    patch.object(mod.shutil, "rmtree", lambda *_a, **_k: None):
                self.assertEqual(mod.main(), rc)
            self.assertEqual([p.name for p in (self.root / "var/lib/mudos").iterdir()],
                             ["erase-started" if mode == "erase" else "erase-unfinished"])
        session = SCRIPT.with_name("mudos-session").read_text()
        self.assertRegex(session, r"if \[ -e /var/lib/mudos/erase-unfinished \]; then\n(?:\s+#.*\n)+\s+MUDOS_RECOVERY=erase\n")
        menu = (SCRIPT.parents[2] / "shell/qml/RecoveryMenu.qml").read_text()
        self.assertIn("erase: qsTr(", menu)

    def test_an_ordinary_start_erases_nothing(self):
        before = self.snapshot()
        self.run_reset("resume")
        self.assertEqual(self.snapshot(), before)

    def test_the_session_waits_for_an_unfinished_erase(self):
        units = SCRIPT.parents[1] / "systemd/system"
        session = (units / "mudos-session.service").read_text()
        resume = (units / "mudos-reset-resume.service").read_text()
        self.assertRegex(session, r"(?m)^Wants=mudos-reset-resume\.service$")
        self.assertRegex(session, r"(?m)^After=.*mudos-reset-resume\.service")
        self.assertNotIn("ConditionPathExists=/var/lib/mudos/erase-started", resume)
        self.assertRegex(resume, r"(?m)^OnFailure=mudos-recovery\.service$")
        self.assertRegex(resume, r"(?m)^SuccessExitStatus=4$")

    def test_the_helper_takes_every_mode(self):
        helper = SCRIPT.with_name("mudos-helper").read_text()
        for mode in ("settings", "factory", "reinstall", "erase"):
            self.assertRegex(helper, rf"(?m)^mudos-reset:\S*(?<=mudos-reset:){mode}[|)]|^mudos-reset:\S*\|mudos-reset:{mode}[|)]")

    def test_the_helper_never_passes_on_factory(self):
        """A mudos-reset from before this, after an update that was cut off,
        would erase on "factory"."""
        lib = self.root / "lib"
        lib.mkdir()
        (lib / "mudos-reset").write_text('#!/bin/sh\necho "mode $1"\n')
        (lib / "mudos-reset").chmod(0o755)
        helper = lib / "helper"
        helper.write_text(SCRIPT.with_name("mudos-helper").read_text().replace("/usr/lib/mudos/", f"{lib}/"))
        ask = lambda mode: subprocess.run(["bash", str(helper), f"mudos-reset:{mode}"], capture_output=True, text=True,
                                          env={"PATH": disk_guard.safe_path(lib)}).stdout
        for installed in (False, True):
            if installed:
                (lib / "recovery-installed").write_text("x\n")
            self.assertEqual([ask(m) for m in ("factory", "reinstall", "erase", "settings")],
                             ["", "mode reinstall\n", "mode erase\n", "mode settings\n"])

    def test_what_is_mounted_inside_the_home_is_kept(self):
        """The erase went through a game drive mounted in there."""
        import shutil
        from unittest.mock import patch
        for name in ("Games/SD card/steam/game", ".local/share/other/file", "Games/internal"):
            (self.home / name).parent.mkdir(parents=True, exist_ok=True)
            (self.home / name).write_text("x")
        (self.root / "etc/skel/.local/share").mkdir(parents=True)
        info = self.root / "mountinfo"
        info.write_text("29 1 0:26 / / rw - btrfs /dev/x rw\n" + "".join(
            f"30 29 0:27 / {self.home}/{at} rw - ext4 /dev/y rw\n" for at in ("Games/SD\\040card", ".local/share/other")))
        mod = self.load()
        with patch.object(mod.sys, "argv", ["mudos-reset", "erase"]), patch.object(mod, "run", lambda *_a: None), \
                patch.object(mod, "MOUNTINFO", info):
            self.assertEqual(mod.main(), 0)
        self.assertEqual(sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*") if p.is_file()),
                         [".bashrc", ".local/share/other/file", "Games/SD card/steam/game"])
        given = []
        with patch.object(shutil, "chown", lambda path, *_a, **_k: given.append(str(path))):
            mod.give_to_user(self.home, {self.home / "Games/SD card", self.home / ".local/share/other"})
        self.assertIn(str(self.home / ".bashrc"), given)
        self.assertFalse([p for p in given if "SD card" in p or "other" in p])

    ENTRY = "    ////linux\n    cmdline: quiet rootflags=subvol=/@/.snapshots/{}/snapshot root=UUID=x\n"

    def with_earlier_versions(self, stuck=(), says_nothing=False):
        """Two earlier versions with the Wi-Fi password in them, and what
        btrfs and limine-snapper-sync do about them. → (the script, its calls)"""
        import shutil
        old = self.root / ".snapshots"
        for n in "1", "12":
            wifi = old / n / "snapshot/etc/NetworkManager/system-connections/Home.nmconnection"
            wifi.parent.mkdir(parents=True, exist_ok=True)
            wifi.write_text("psk=secret")
            (old / n / "info.xml").write_text("<snapshot/>")
        conf = self.root / "boot/limine.conf"
        conf.parent.mkdir(exist_ok=True)
        normal = "/+Arch\n    cmdline: rootflags=subvol=/@ root=UUID=x\n"
        conf.write_text(normal + "".join(self.ENTRY.format(n) for n in (1, 12)))
        mod, calls = self.load(), []

        def run(argv):
            calls.append(argv)
            if argv[:3] == ["btrfs", "subvolume", "delete"]:
                at = Path(argv[-1])
                self.assertTrue(at.is_relative_to(old), at)
                if at.parent.name not in stuck:
                    shutil.rmtree(at)
            elif argv == ["limine-snapper-sync"] and not says_nothing:
                left = [p.name for p in old.iterdir() if (p / "info.xml").exists()]
                if left or not any(old.iterdir()):      # it refuses when snapper lists none and there are some
                    conf.write_text(normal + "".join(self.ENTRY.format(n) for n in left))
        mod.run = run
        return mod, calls

    def erase(self, mod, mode="erase", mountinfo="29 1 0:26 /@ / rw - btrfs /dev/x rw\n"):
        from unittest.mock import patch
        info = Path(self.tmp.name + "-mountinfo")
        info.write_text(mountinfo)
        self.addCleanup(info.unlink, missing_ok=True)
        with patch.object(mod.sys, "argv", ["mudos-reset", mode]), patch.object(mod, "MOUNTINFO", info):
            return mod.main()

    def test_erase_takes_the_earlier_versions_with_it(self):
        """They held the old owner's Wi-Fi password, and could be started."""
        mod, _calls = self.with_earlier_versions()
        self.assertEqual(self.erase(mod), 0)
        self.assertEqual(list((self.root / ".snapshots").iterdir()), [])
        self.assertNotIn("snapshots", (self.root / "boot/limine.conf").read_text())
        self.assertIn("subvol=/@ ", (self.root / "boot/limine.conf").read_text())
        self.assertFalse((self.root / "var/lib/mudos/erase-started").exists())

    def test_an_earlier_version_that_stays_is_not_called_erased(self):
        for case in ({"stuck": ("1",)}, {"says_nothing": True}):
            mod, _calls = self.with_earlier_versions(**case)
            self.erase(mod)
            self.assertTrue((self.root / "var/lib/mudos/erase-started").exists(), case)
            self.assertEqual(self.erase(mod, "resume"), 1, case)
            self.assertTrue((self.root / "var/lib/mudos/erase-unfinished").exists(), case)
            # The rest is gone all the same, and no entry leads to one that went.
            self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".bashrc"])
            self.assertEqual(list((self.root / "etc/NetworkManager/system-connections").iterdir()), [])
            if "stuck" in case:
                conf = (self.root / "boot/limine.conf").read_text()
                self.assertIn("/1/snapshot", conf)
                self.assertNotIn("/12/snapshot", conf)

    def test_an_erase_cut_off_among_the_earlier_versions_is_finished(self):
        """The menu entries too, when only they were left."""
        import shutil
        for gone in ("1/snapshot",), ("1", "12/snapshot"), ("1", "12"):
            mod, _calls = self.with_earlier_versions()
            for name in gone:
                shutil.rmtree(self.root / ".snapshots" / name)
            mod.mark_started()
            self.assertEqual(self.erase(mod, "resume"), 0, gone)
            self.assertEqual(list((self.root / ".snapshots").iterdir()), [], gone)
            self.assertNotIn("snapshots", (self.root / "boot/limine.conf").read_text(), gone)
            self.assertFalse((self.root / "var/lib/mudos/erase-started").exists(), gone)

    def test_nothing_is_erased_while_an_earlier_version_runs(self):
        mod, calls = self.with_earlier_versions()
        before = self.snapshot()
        self.assertEqual(self.erase(mod, mountinfo="29 1 0:26 /@/.snapshots/1/snapshot / rw - btrfs /dev/x rw\n"
                                                   "30 29 0:26 /@home /home rw - btrfs /dev/x rw\n"), 4)
        self.assertEqual((self.snapshot(), calls), (before, []))
        # /.snapshots mounted beside the main system is an ordinary console.
        self.assertEqual(self.erase(mod, mountinfo="29 1 0:26 /@ / rw - btrfs /dev/x rw\n"
                                                   "30 29 0:26 /@/.snapshots/1/snapshot /mnt rw - btrfs /dev/x rw\n"), 0)
        self.assertIn("code === 4", (SCRIPT.parents[2] / "shell/qml/ResetFailure.qml").read_text())

    def test_resume_from_snapshot_downgrades_started_to_ask_without_erasing(self):
        import errno
        import shutil
        from unittest.mock import patch
        mod, calls = self.with_earlier_versions()
        live_root = Path(self.tmp.name + "-live-root")
        live_root.mkdir()
        self.addCleanup(shutil.rmtree, live_root, True)
        live_started, live_ask = live_root / mod.STARTED, live_root / mod.ASK
        live_started.parent.mkdir(parents=True, exist_ok=True)
        live_started.write_text("erase\n")
        started, ask = self.root / mod.STARTED, self.root / mod.ASK
        snap_with_live_rw = (
            "29 1 0:26 /@/.snapshots/1/snapshot / ro - btrfs /dev/x ro\n"
            f"30 29 0:26 /@ {live_root} rw - btrfs /dev/x rw\n"
            "31 29 0:26 /@home /home rw - btrfs /dev/x rw\n"
        )
        # (a) Snapshot lacks erase-started, live @ has it -> live @ is downgraded without erasing.
        self.assertFalse(started.exists())
        before = self.snapshot()
        self.assertEqual(self.erase(mod, mode="resume", mountinfo=snap_with_live_rw), 4)
        self.assertEqual((live_started.exists(), live_ask.exists()), (False, True))
        self.assertEqual((self.snapshot(), calls), (before, []))
        # Snapshot boot with no armed marker on live @ or snapshot returns 0 immediately.
        self.assertEqual(self.erase(mod, mode="resume", mountinfo=snap_with_live_rw), 0)
        self.assertEqual((self.snapshot(), calls), (before, []))

        # Writable snapshot that also carries its own copy disarms both live @ and snapshot.
        live_ask.unlink()
        live_started.write_text("erase\n")
        mod.mark_started()
        before = self.snapshot()
        expected = {k: v for k, v in before.items() if k != mod.STARTED}
        expected[mod.ASK] = before[mod.STARTED]
        self.assertEqual(self.erase(mod, mode="resume", mountinfo=snap_with_live_rw), 4)
        self.assertEqual((live_started.exists(), live_ask.exists()), (False, True))
        self.assertEqual((started.exists(), ask.exists()), (False, True))
        self.assertEqual((self.snapshot(), calls), (expected, []))

        # (b) Fail closed (exit 1) when live @ is mounted read-only or unavailable, or EROFS on replace.
        live_ask.unlink()
        live_started.write_text("erase\n")
        snap_with_live_ro = (
            "29 1 0:26 /@/.snapshots/1/snapshot / ro - btrfs /dev/x ro\n"
            f"30 29 0:26 /@ {live_root} ro - btrfs /dev/x ro\n"
        )
        snap_without_live = (
            "29 1 0:26 /@/.snapshots/1/snapshot / ro - btrfs /dev/x ro\n"
            "30 29 0:26 /@home /home rw - btrfs /dev/x rw\n"
        )
        self.assertEqual(self.erase(mod, mode="resume", mountinfo=snap_with_live_ro), 1)
        self.assertTrue(live_started.exists())
        self.assertEqual(self.erase(mod, mode="resume", mountinfo=snap_without_live), 1)
        self.assertTrue(live_started.exists())
        with patch.object(mod.os, "replace", side_effect=OSError(errno.EROFS, "Read-only file system")):
            self.assertEqual(self.erase(mod, mode="resume", mountinfo=snap_with_live_rw), 1)
        self.assertTrue(live_started.exists())

        # (c) Normal boot without erase-started exits 0 immediately and changes nothing.
        ask.unlink(missing_ok=True)
        before = self.snapshot()
        self.assertEqual(self.erase(mod, mode="resume"), 0)
        self.assertEqual((self.snapshot(), calls), (before, []))

        # (d) EIO during marker lookup fails closed (exit 1) instead of returning success.
        real_lstat = mod.os.lstat

        def eio_lstat(path, *a, **k):
            if Path(path) == live_started:
                raise OSError(errno.EIO, "Input/output error")
            return real_lstat(path, *a, **k)

        with patch.object(mod.os, "lstat", side_effect=eio_lstat):
            self.assertEqual(self.erase(mod, mode="resume", mountinfo=snap_with_live_rw), 1)
        self.assertTrue(live_started.exists())

        # (e) Failed umount after mounting live @ NEVER calls rmtree or deletes files, and fails closed (exit 1).
        temp_mnt = Path(self.tmp.name + "-live-mnt")
        temp_mnt.mkdir()
        self.addCleanup(shutil.rmtree, temp_mnt, True)
        sentinel = temp_mnt / "important-live-file"
        sentinel.write_text("do not delete")

        def fake_run(argv, **_k):
            class Res:
                def __init__(self, rc, err=""):
                    self.returncode, self.stdout, self.stderr = rc, "", err
            if argv[0] == "umount":
                return Res(32, "target is busy")
            return Res(0)

        with patch.object(mod, "REAL", True), \
                patch.object(mod.tempfile, "mkdtemp", return_value=str(temp_mnt)), \
                patch.object(mod.subprocess, "run", side_effect=fake_run), \
                patch.object(mod.shutil, "rmtree", side_effect=AssertionError("rmtree must not be called")):
            self.assertEqual(self.erase(mod, mode="resume", mountinfo=(
                "29 1 0:26 /@/.snapshots/1/snapshot / ro - btrfs /dev/nvme0n1p2 ro\n"
            )), 1)
        self.assertTrue(temp_mnt.exists())
        self.assertEqual(sentinel.read_text(), "do not delete")

    def test_no_login_session_is_waited_for(self):
        """The start after a power cut stood still for two minutes: runuser
        asks logind for a session, and that waits for this script."""
        code = "\n".join(ln.split("#")[0] for ln in SCRIPT.read_text().split('"""', 2)[2].splitlines())
        for word in ('"runuser"', '"su"', '"sudo"', '"machinectl"', '"systemd-run"'):
            self.assertNotIn(word, code)

    def test_a_home_that_leads_to_another_one_is_refused(self):
        other = self.root / "home/alice"
        self.home.rename(other)
        self.home.symlink_to(other)
        r = subprocess.run([sys.executable, str(SCRIPT), "erase"], env={**os.environ, "ROOT": str(self.root)},
                           capture_output=True, text=True)
        self.assertIn("unexpected home directory", r.stderr)
        self.assertTrue((other / "Games/saves/x.sav").exists())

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

    def test_old_installer_is_not_used(self):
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
        self.assertEqual(argv[:3], ["setpriv", "--reuid=mudos", "--regid=mudos"])
        self.assertIn("--init-groups", argv)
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
