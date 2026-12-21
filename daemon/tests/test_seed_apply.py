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
            self.assertEqual(stat.S_IMODE(os.fstat(fd).st_mode), 0o640)
            self.assertEqual(stat.S_IMODE(self.runtime.stat().st_mode), 0o750)
            self.assertIn((Path(os.readlink(f"/proc/self/fd/{fd}")), 0, self.user.pw_gid), self.ownership)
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
            self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o640)
            self.assertIs(user, self.user)
            return False

        with patch.object(seed, "target_user", return_value=self.user), \
             patch.object(seed, "apply_wifi"), patch.object(seed, "apply_appearance"), \
             patch.object(seed, "call_mudosd_apply", side_effect=fail), self.assertLogs(seed.log, "ERROR"):
            self.assertEqual(seed.main(), 1)
        self.assertTrue(self.local.exists())
        self.assertFalse(self.stamp.exists())
        self.assertEqual(list(self.runtime.iterdir()), [])
        self.runtime.rmdir()  # systemd removes the runtime directory on a failed run
        with patch.object(seed, "target_user", return_value=self.user), \
             patch.object(seed, "apply_wifi"), patch.object(seed, "apply_appearance"), \
             patch.object(seed, "call_mudosd_apply", return_value=True):
            self.assertEqual(seed.main(), 0)
        self.assertTrue(self.stamp.exists())
        self.assertFalse(self.local.exists())
        self.assertEqual(list(self.runtime.iterdir()), [])
        # Recover a previous run interrupted after writing the success stamp.
        self.local.write_text(json.dumps(self.data))
        self.assertEqual(seed.main(), 0)
        self.assertFalse(self.local.exists())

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

    def test_daemon_timeout_reports_failure(self):
        with patch.object(seed, "SOCKET_WAIT", 0), self.assertLogs(seed.log, "ERROR") as messages:
            self.assertFalse(seed.call_mudosd_apply(self.local, self.user))
        self.assertIn("socket was unavailable", messages.output[0])
