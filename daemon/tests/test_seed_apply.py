"""First-boot seed ownership, secret staging and daemon retry."""

import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

path = Path(__file__).resolve().parents[2] / "builds/common/mudos-seed-apply"
loader = importlib.machinery.SourceFileLoader("seed_apply", str(path))
spec = importlib.util.spec_from_loader(loader.name, loader)
seed = importlib.util.module_from_spec(spec)
loader.exec_module(seed)


class SeedApplyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "console-home"
        self.home.mkdir()
        self.user = SimpleNamespace(pw_name="custom", pw_dir=str(self.home), pw_uid=1234, pw_gid=4321)
        self.runtime = self.root / "runtime"
        self.local = self.root / "seed.json"
        self.stamp = self.root / "state" / "seed-applied"
        self.data = {"wifi": {"psk": "fixture-password"}, "metadata": {"sgdbKey": "fixture-key"}}
        self.ownership = []
        self.enterContext(patch.object(seed, "RUNTIME_DIR", self.runtime))
        self.enterContext(patch.object(seed, "LOCAL_SEED", self.local))
        self.enterContext(patch.object(seed, "APPLIED_STAMP", self.stamp))
        self.etc_accounts = self.root / "etc-accounts.enc"
        self.accounts_stamp = self.root / "state" / "accounts-handed-over"
        self.enterContext(patch.object(seed, "ETC_ACCOUNTS", self.etc_accounts))
        self.enterContext(patch.object(seed, "ACCOUNTS_STAMP", self.accounts_stamp))
        self.enterContext(patch.object(seed.os, "fchown", side_effect=self.record_owner))
        self.window = self.root / "state" / "seed-window"
        self.boot_id = self.root / "boot_id"
        self.boot_id.write_text("boot-one\n")
        self.enterContext(patch.object(seed, "SEED_WINDOW", self.window))
        self.enterContext(patch.object(seed, "BOOT_ID", self.boot_id))
        self.enterContext(patch.object(seed, "PREPARED_STAMP", self.root / "state" / "seed-prepared"))
        self.enterContext(patch.object(seed, "STAGING", self.root / "state" / "seed-staging"))
        self.enterContext(patch.object(seed, "TRIES", self.root / "tries"))
        self.enterContext(patch.object(seed, "SEED_LABEL", self.root / "no-such-label"))
        self.nm = self.root / "system-connections"
        self.enterContext(patch.object(seed, "NM_CONNECTIONS", self.nm))

    def record_owner(self, fd, uid, gid):
        self.ownership.append((Path(os.readlink(f"/proc/self/fd/{fd}")), uid, gid))

    def test_resolve_configured_user_and_fallback(self):
        with patch.dict(os.environ, {"MUDOS_USER": "custom"}), \
             patch.object(seed.pwd, "getpwnam", return_value=self.user) as lookup:
            self.assertIs(seed.target_user(), self.user)
            lookup.assert_called_once_with("custom")
        with patch.dict(os.environ, {"MUDOS_USER": "missing"}), \
             patch.object(seed.pwd, "getpwnam", side_effect=[KeyError("missing"), self.user]) as lookup, \
             self.assertLogs(seed.log, "WARNING"):
            self.assertIs(seed.target_user(), self.user)
            self.assertEqual([call.args[0] for call in lookup.call_args_list], ["missing", "mudos"])

    def test_appearance_creates_and_owns_both_config_directories(self):
        seed.apply_appearance({"theme": "liquid", "flavour": "dark"}, self.user)
        config = self.home / ".config"
        mudos = config / "mudos"
        conf = mudos / "mudos-shell.conf"
        self.assertIn("theme=liquid", conf.read_text())
        self.assertIn((config, self.user.pw_uid, self.user.pw_gid), self.ownership)
        self.assertIn((mudos, self.user.pw_uid, self.user.pw_gid), self.ownership)
        self.assertTrue(any(p.parent == mudos and uid == self.user.pw_uid and gid == self.user.pw_gid
                            for p, uid, gid in self.ownership))
        # Existing configuration is preserved while legacy directory ownership
        # is repaired again.
        conf.write_text(conf.read_text() + "\n[other]\nvalue=kept\n")
        self.ownership.clear()
        seed.apply_appearance({"theme": "blades"}, self.user)
        self.assertIn("theme=blades", conf.read_text())
        self.assertIn("value=kept", conf.read_text())
        self.assertIn((config, self.user.pw_uid, self.user.pw_gid), self.ownership)

    def test_appearance_refuses_directory_symlink(self):
        other = self.root / "other"
        other.mkdir()
        (self.home / ".config").symlink_to(other)
        with self.assertRaises(OSError):
            seed.apply_appearance({"theme": "liquid"}, self.user)
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual(self.ownership, [])

    def test_seed_file_permissions_before_first_write_and_cleanup(self):
        dump = json.dump

        def checked_dump(data, stream):
            fd = stream.fileno()
            self.assertEqual(stat.S_IMODE(os.fstat(fd).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.runtime.stat().st_mode), 0o750)
            self.assertIn((Path(os.readlink(f"/proc/self/fd/{fd}")), self.user.pw_uid, self.user.pw_gid), self.ownership)
            self.assertIn((self.runtime, 0, self.user.pw_gid), self.ownership)
            dump(data, stream)

        with patch.object(seed.json, "dump", side_effect=checked_dump), \
             self.assertRaisesRegex(RuntimeError, "daemon failed"), \
             seed.private_seed_copy(self.data, self.user) as copy:
            self.assertEqual(json.loads(copy.read_text()), self.data)
            self.assertEqual(copy.parent, self.runtime)
            raise RuntimeError("daemon failed")
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_copy_removed_if_serialization_fails(self):
        with patch.object(seed.json, "dump", side_effect=OSError("disk full")), \
             self.assertRaises(OSError), seed.private_seed_copy(self.data, self.user):
            self.fail("incomplete file was passed to the daemon")
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_accounts_handed_to_console_user_once(self):
        self.etc_accounts.write_bytes(b'{"header": {}}')
        self.etc_accounts.chmod(0o600)
        seed.hand_over_accounts(self.user)
        dst = self.home / ".config/mudos/seed/accounts.enc"
        self.assertEqual(dst.read_bytes(), b'{"header": {}}')
        self.assertEqual(stat.S_IMODE(dst.stat().st_mode), 0o600)
        self.assertTrue(any(p.parent == dst.parent and uid == self.user.pw_uid and gid == self.user.pw_gid
                            for p, uid, gid in self.ownership))
        self.assertFalse(self.etc_accounts.exists())
        self.assertTrue(self.accounts_stamp.exists())
        # Unlocked (deleted by the daemon): a copy turning up again is not handed over.
        dst.unlink()
        self.etc_accounts.write_bytes(b"again")
        seed.hand_over_accounts(self.user)
        self.assertFalse(dst.exists())
        self.assertFalse(self.etc_accounts.exists())

    def test_main_retains_protected_seed_on_failure_then_removes_on_success(self):
        self.local.write_text(json.dumps(self.data))
        self.local.chmod(0o600)

        def fail(copy, user):
            self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o600)
            self.assertIs(user, self.user)
            return False

        with patch.object(seed, "target_user", return_value=self.user), \
             patch.object(seed, "store_wifi", return_value=""), patch.object(seed, "apply_appearance"), \
             patch.object(seed, "call_mudosd_apply", side_effect=fail), self.assertLogs(seed.log, "ERROR"):
            self.assertEqual(seed.main(), 1)
        self.assertTrue(self.local.exists())
        self.assertFalse(self.stamp.exists())
        self.assertEqual(list(self.runtime.iterdir()), [])
        self.runtime.rmdir()  # systemd removes the runtime directory on a failed run
        with patch.object(seed, "target_user", return_value=self.user), \
             patch.object(seed, "store_wifi", return_value=""), patch.object(seed, "apply_appearance"), \
             patch.object(seed, "call_mudosd_apply", return_value=True):
            self.assertEqual(seed.main(), 0)
        self.assertTrue(self.stamp.exists())
        self.assertFalse(self.local.exists())
        self.assertEqual(list(self.runtime.iterdir()), [])
        # Recover a previous run interrupted after writing the success stamp.
        self.local.write_text(json.dumps(self.data))
        self.assertEqual(seed.main(), 0)
        self.assertFalse(self.local.exists())

    def test_a_refused_seed_sets_the_theme_and_wifi_once_then_waits_for_the_next_start(self):
        self.local.write_text(json.dumps({"appearance": {"theme": "blades"}, "wifi": {"ssid": "Home"}}))
        conf = self.home / ".config/mudos/mudos-shell.conf"
        with patch.object(seed, "target_user", return_value=self.user), \
             patch.object(seed, "store_wifi", return_value="") as wifi, \
             patch.object(seed, "call_mudosd_apply", return_value=False), self.assertLogs(seed.log, "ERROR"):
            self.assertEqual(seed.main(), 1)
            self.assertIn("theme=blades", conf.read_text())
            conf.write_text("[appearance]\ntheme=liquid\n")       # the player picks another
            tries = []
            for _ in range(seed.MAX_TRIES - 1):
                self.runtime.rmdir()        # as systemd does after a failed run
                tries.append(seed.main())
        self.assertIn("theme=liquid", conf.read_text())
        wifi.assert_called_once()
        self.assertEqual(tries, [1] * (seed.MAX_TRIES - 2) + [0])   # systemd stops restarting it
        self.assertTrue(self.local.exists())

    def test_a_damaged_seed_is_dropped_not_tried_for_ever(self):
        for damaged in (b'{"wifi": {"ssi', b"\xff\xfe", b"[]", b""):
            self.local.write_bytes(damaged)
            with patch.object(seed, "target_user", return_value=self.user), \
                 self.assertLogs(seed.log, "ERROR"), patch.object(seed, "call_mudosd_apply") as call:
                self.assertEqual(seed.main(), 1)       # once more: a good stick may be in
                call.assert_not_called()
            self.assertFalse(self.local.exists())
            self.assertEqual(seed.main(), 0)

    def test_sections_of_the_wrong_kind_are_skipped(self):
        self.local.write_text(json.dumps({"appearance": "blades", "wifi": ["Home"]}))
        with patch.object(seed, "target_user", return_value=self.user), \
             patch.object(seed, "call_mudosd_apply", return_value=True):
            self.assertEqual(seed.main(), 0)
        self.assertTrue(self.stamp.exists())

    def test_daemon_wait_retries_connection_and_uses_target_uid(self):
        first = MagicMock()
        first.__enter__.return_value = first
        first.connect.side_effect = ConnectionRefusedError()
        second = MagicMock()
        second.__enter__.return_value = second
        second.makefile.return_value = io.StringIO('{"result":{"ok":true}}\n')
        with patch.object(seed.socket, "socket", side_effect=[first, second]), patch.object(seed.time, "sleep"):
            self.assertTrue(seed.call_mudosd_apply(self.local, self.user))
        second.connect.assert_called_once_with("/run/user/1234/mudos.sock")
        request = json.loads(second.sendall.call_args.args[0])
        self.assertEqual(request["params"]["path"], str(self.local))

    def test_notifications_before_the_reply_are_skipped(self):
        # B31: the daemon pushes notifications to every client; the first
        # line was taken as the answer and the seed copy deleted too early.
        conn = MagicMock()
        conn.__enter__.return_value = conn
        conn.makefile.return_value = io.StringIO(
            '{"jsonrpc":"2.0","method":"provider.changed","params":{"id":"epic"}}\n'
            '{"jsonrpc":"2.0","method":"game.state","params":null}\n'
            '{"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n')
        with patch.object(seed.socket, "socket", return_value=conn):
            self.assertTrue(seed.call_mudosd_apply(self.local, self.user))

    def test_daemon_timeout_reports_failure(self):
        with patch.object(seed, "SOCKET_WAIT", 0), self.assertLogs(seed.log, "ERROR") as messages:
            self.assertFalse(seed.call_mudosd_apply(self.local, self.user))
        self.assertIn("socket was unavailable", messages.output[0])


class SeedStickHardeningTests(SeedApplyTests):
    """P2-1: the stick is read on the first boot only, safely, and the Wi-Fi
    passphrase stays off the command line."""

    def test_stick_window_is_the_first_boot_only(self):
        self.assertTrue(seed.stick_window_open())
        self.assertEqual(self.window.read_text().strip(), "boot-one")
        self.assertTrue(seed.stick_window_open())          # a service restart in the same boot
        self.boot_id.write_text("boot-two\n")
        self.assertFalse(seed.stick_window_open())
        self.boot_id.write_text("boot-one\n")
        seed.close_stick_window()
        self.assertFalse(seed.stick_window_open())

    def test_closed_window_does_not_mount_the_stick(self):
        label = self.root / "label"
        label.touch()
        with patch.object(seed, "SEED_LABEL", label), patch.object(seed.subprocess, "run") as run:
            seed.stage_from_stick(window_open=False)
        run.assert_not_called()

    def test_stick_is_mounted_without_links_devices_or_programs(self):
        label = self.root / "label"
        label.touch()
        with patch.object(seed, "SEED_LABEL", label), \
             patch.object(seed.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
            mnt = seed.mount_stick()
            seed.unmount_stick(mnt)
        options = run.call_args_list[0].args[0][2].split(",")
        self.assertEqual(sorted(options), ["nodev", "noexec", "nosuid", "nosymfollow", "ro"])

    def test_read_regular_refuses_links_specials_and_large_files(self):
        target = self.root / "shadow"
        target.write_bytes(b"secret")
        link = self.root / "mudos-accounts.enc"
        link.symlink_to(target)
        with self.assertRaises(OSError):
            seed.read_regular(link, 1024)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        with self.assertRaises(OSError):
            seed.read_regular(fifo, 1024)
        with self.assertRaises(OSError):
            seed.read_regular(target, 3)
        self.assertEqual(seed.read_regular(target, 6), b"secret")

    def test_wifi_passphrase_goes_to_a_private_keyfile_not_argv(self):
        with patch.object(seed.subprocess, "run") as run, patch.object(seed.time, "sleep"):
            seed.connect_wifi(seed.store_wifi({"ssid": "Home; Net", "psk": "fixture password\\"}))
        files = list(self.nm.iterdir())
        self.assertEqual(len(files), 1)
        self.assertEqual(stat.S_IMODE(files[0].stat().st_mode), 0o600)
        text = files[0].read_text()
        self.assertIn("psk=fixture\\spassword\\\\\n", text)
        self.assertIn("ssid=" + "".join(f"{b};" for b in b"Home; Net") + "\n", text)
        for call in run.call_args_list:
            self.assertFalse(any("fixture" in str(arg) for arg in call.args[0]))
        # Applying again replaces the same connection.
        with patch.object(seed.subprocess, "run"), patch.object(seed.time, "sleep"):
            seed.store_wifi({"ssid": "Home; Net", "psk": "other"})
        self.assertEqual(len(list(self.nm.iterdir())), 1)

    def stick(self, **files):
        """A MUDOS-SEED stick that is in: its files, by their stem."""
        folder = Path(tempfile.mkdtemp(dir=self.root))
        for name, data in {"mudos-seed.json": files.get("seed"), "mudos-accounts.enc": files.get("accounts")}.items():
            if data is not None:
                (folder / name).write_bytes(data)
        self.mounts = 0

        def mount():
            self.mounts += 1
            return folder
        self.enterContext(patch.object(seed, "mount_stick", mount))
        self.enterContext(patch.object(seed, "unmount_stick", lambda _mnt: None))
        self.enterContext(patch.object(seed, "target_user", return_value=self.user))
        return folder

    def run_main(self, daemon=True):
        if self.runtime.exists():
            self.runtime.rmdir()            # as systemd does after each run
        with patch.object(seed, "call_mudosd_apply", side_effect=lambda copy, _user:
                          (self.given.append(json.loads(copy.read_text())), daemon)[1]), \
             patch.object(seed.subprocess, "run"), patch.object(seed.time, "sleep"):
            return seed.main()

    given = ()

    def test_both_files_come_from_one_look_at_the_stick(self):
        self.given = []
        self.stick(seed=json.dumps(self.data).encode(), accounts=b"bundle")
        self.assertEqual(self.run_main(daemon=False), 1)
        self.assertEqual(self.mounts, 1)
        self.assertEqual(json.loads(self.local.read_text()), self.data)
        self.assertEqual(stat.S_IMODE(self.local.stat().st_mode), 0o600)
        self.assertEqual((self.home / ".config/mudos/seed/accounts.enc").read_bytes(), b"bundle")
        self.boot_id.write_text("boot-two\n")                 # and from then on without it
        self.assertEqual(self.run_main(), 0)
        self.assertEqual((self.mounts, self.given), (1, [self.data, self.data]))
        self.assertFalse(self.local.exists())

    def test_a_stick_that_can_not_be_read_is_not_an_empty_one(self):
        self.given = []
        self.stick(seed=json.dumps(self.data).encode())
        with patch.object(seed, "read_regular", side_effect=OSError(5, "Input/output error")):
            self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.given, [self.data])

    def test_a_stick_that_does_not_mount_is_tried_again(self):
        label = self.root / "label"
        label.touch()
        with patch.object(seed, "SEED_LABEL", label), patch.object(seed, "target_user", return_value=self.user), \
             patch.object(seed.subprocess, "run", return_value=SimpleNamespace(returncode=32)):
            self.assertEqual(seed.main(), 1)

    def test_a_cut_anywhere_loses_nothing_of_the_stick(self):
        """The power goes at the n-th replace, unlink or sync; the console
        starts again, as often as it takes."""
        class Cut(BaseException):
            pass
        data = {**self.data, "wifi": {"ssid": " Home ", "psk": "x"}}
        accounts = self.home / ".config/mudos/seed/accounts.enc"
        for n in range(1, 60):
            with self.subTest(n=n):
                for f in (self.local, self.stamp, self.etc_accounts, self.accounts_stamp, self.window, seed.STAGING,
                          seed.PREPARED_STAMP, accounts, *(self.nm.iterdir() if self.nm.exists() else ())):
                    f.unlink(missing_ok=True)
                self.boot_id.write_text("boot-one\n")
                self.given = []
                self.stick(seed=json.dumps(data).encode(), accounts=b"bundle")
                left = [n]

                def cutting(real):
                    def call(*args, **kw):
                        left[0] -= 1
                        if left[0] == 0:
                            raise Cut
                        return real(*args, **kw)
                    return call
                try:
                    with patch.object(seed.os, "replace", cutting(os.replace)), patch.object(seed.os, "fsync", cutting(os.fsync)), \
                         patch.object(seed.os, "sync", cutting(lambda: None)):
                        self.run_main()
                except Cut:
                    pass
                staged = seed.STAGING.exists() or self.local.exists() or self.stamp.exists()
                self.boot_id.write_text("boot-two\n" if staged else "boot-one\n")
                self.assertEqual(self.run_main(), 0)
                self.assertEqual(self.given[-1], data)
                self.assertEqual(accounts.read_bytes(), b"bundle")
                self.assertEqual(len([f for f in self.nm.iterdir() if f.suffix == ".nmconnection"]), 1)
                self.assertFalse(self.local.exists() or self.etc_accounts.exists() or seed.STAGING.exists())
            if left[0] > 0:
                break
        self.assertGreater(n, 15)

    def test_wifi_that_could_not_be_stored_is_tried_again(self):
        self.given = []
        self.stick(seed=json.dumps({"wifi": {"ssid": "Home", "psk": "x"}, "appearance": {"theme": "blades"}, "romm": {"url": "u"}}).encode())
        with patch.object(seed, "store_wifi", side_effect=OSError("disk full")):
            self.assertEqual(self.run_main(), 1)
        self.assertEqual(sorted(json.loads(self.local.read_text())), ["appearance", "wifi"])
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(len(list(self.nm.iterdir())), 1)
        self.assertFalse(self.local.exists())

    def test_wifi_that_does_not_connect_is_stored_all_the_same(self):
        self.local.write_text(json.dumps({"wifi": {"ssid": "Home", "psk": "x"}}))
        with patch.object(seed, "target_user", return_value=self.user), patch.object(seed.time, "sleep"), \
             patch.object(seed.subprocess, "run", side_effect=seed.subprocess.TimeoutExpired("nmcli", 1)), \
             patch.object(seed, "call_mudosd_apply", return_value={"ok": True}):
            self.assertEqual(seed.main(), 0)
        self.assertEqual(len(list(self.nm.iterdir())), 1)

    def test_only_what_the_daemon_could_not_store_is_kept(self):
        self.given = []
        self.stick(seed=json.dumps({"romm": {"url": "u"}, "metadata": {"sgdbKey": "k"}}).encode())
        self.assertEqual(self.run_main(daemon={"ok": True, "failed": ["romm"]}), 1)
        self.assertEqual(json.loads(self.local.read_text()), {"romm": {"url": "u"}})
        self.assertFalse(self.stamp.exists())

    def test_accounts_that_could_not_be_handed_over_are_tried_again(self):
        self.stick(accounts=b"bundle")
        with patch.object(seed, "write_user_file", side_effect=OSError("disk full")):
            self.assertEqual(seed.main(), 1)
        self.assertTrue(self.etc_accounts.exists())
        self.boot_id.write_text("boot-two\n")
        self.assertEqual(seed.main(), 0)
        self.assertEqual((self.home / ".config/mudos/seed/accounts.enc").read_bytes(), b"bundle")

    def test_a_network_name_keeps_its_spaces(self):
        seed.store_wifi({"ssid": " Home ", "psk": ""})
        self.assertIn("ssid=32;72;111;109;101;32;\n", next(self.nm.iterdir()).read_text())
