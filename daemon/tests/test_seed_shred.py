"""P1-2: a one-time accounts bundle is overwritten on the stick before it
is unlinked (FAT keeps an unlinked file's clusters)."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

REPO = Path(__file__).resolve().parents[2]


def _load():
    path = REPO / "builds/common/mudos-live-installer"
    loader = importlib.machinery.SourceFileLoader("mudos_live_installer_shred", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Shred(unittest.TestCase):
    def test_overwrites_then_unlinks(self):
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mudos-accounts.enc"
            p.write_bytes(b"SECRET" * 20000)
            seen = {}
            real_unlink = Path.unlink

            def spy(self, *a, **k):
                seen["bytes"] = self.read_bytes()
                return real_unlink(self, *a, **k)

            Path.unlink = spy
            try:
                mod._shred(p)
            finally:
                Path.unlink = real_unlink
            self.assertFalse(p.exists())
            self.assertEqual(len(seen["bytes"]), 120000)
            self.assertEqual(seen["bytes"].strip(b"\0"), b"")

    def test_refuses_a_symlink(self):
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "elsewhere"
            target.write_bytes(b"keep")
            link = Path(td) / "mudos-accounts.enc"
            os.symlink(target, link)
            with self.assertRaises(OSError):
                mod._shred(link)
            self.assertEqual(target.read_bytes(), b"keep")


class StickCopy(unittest.TestCase):
    """P2-1: the live installer mounts the stick safely and copies only
    regular files of a bounded size."""

    def test_links_are_not_copied_and_mount_is_restricted(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stick, target = root / "stick", root / "target"
            stick.mkdir()
            target.mkdir()
            (root / "shadow").write_text("root:secret")
            os.symlink(root / "shadow", stick / "mudos-accounts.enc")
            (stick / "mudos-seed.json").write_text('{"wifi": {}}')
            label = root / "label"
            label.touch()
            calls = []

            def run(cmd, **kw):
                calls.append(cmd)
                return SimpleNamespace(returncode=0)

            real_exists = Path.exists
            with patch.object(mod, "MOUNT_ROOT", target), \
                 patch.object(mod.tempfile, "mkdtemp", return_value=str(stick)), \
                 patch.object(mod.subprocess, "run", side_effect=run), \
                 patch.object(mod.Path, "exists", lambda self: True if str(self).endswith("MUDOS-SEED")
                              else real_exists(self)):
                self.assertTrue(mod.copy_seed_if_present())
            self.assertEqual(sorted(calls[0][2].split(",")), ["nodev", "noexec", "nosuid", "nosymfollow", "ro"])
            seed = target / "etc/mudos/seed.json"
            self.assertEqual(seed.read_text(), '{"wifi": {}}')
            self.assertEqual(seed.stat().st_mode & 0o777, 0o600)
            self.assertFalse((target / "etc/mudos/accounts.enc").exists())

    def test_seed_read_at_the_start_survives_a_stick_that_drops_out(self):
        # P13: the stick was read when the install began; at the copy (92 %)
        # it is gone (a loose USB-C port). The seed and sign-ins still arrive.
        from types import SimpleNamespace
        from unittest.mock import patch
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stick, target = root / "stick", root / "target"
            stick.mkdir()
            target.mkdir()
            (stick / "mudos-seed.json").write_text('{"accountsOneTime": true}')
            (stick / "mudos-accounts.enc").write_bytes(b"MUDOSACC1 sealed")
            present = {"stick": True}
            real_exists = Path.exists
            run = lambda cmd, **kw: SimpleNamespace(returncode=0)
            with patch.object(mod, "MOUNT_ROOT", target), \
                 patch.object(mod.tempfile, "mkdtemp", return_value=str(stick)), \
                 patch.object(mod.subprocess, "run", side_effect=run), \
                 patch.object(mod.Path, "rmdir", lambda self: None), \
                 patch.object(mod.Path, "exists", lambda self: present["stick"] if str(self).endswith("MUDOS-SEED")
                              else real_exists(self)):
                mod.stage_seed()
                present["stick"] = False
                self.assertTrue(mod.copy_seed_if_present())
                # Out of reach, they were left on it without a word.
                self.assertIn("mudos-accounts.enc", mod.clear_one_time_accounts())
                # Another stick with that label: still the ones read first.
                present["stick"] = True
                (stick / "mudos-seed.json").write_text("{}")
                (stick / "mudos-accounts.enc").write_bytes(b"MUDOSACC1 other")
                self.assertTrue(mod.copy_seed_if_present())
            self.assertEqual((target / "etc/mudos/seed.json").read_text(), '{"accountsOneTime": true}')
            accounts = target / "etc/mudos/accounts.enc"
            self.assertEqual(accounts.read_bytes(), b"MUDOSACC1 sealed")
            self.assertEqual(accounts.stat().st_mode & 0o777, 0o600)

    def test_one_time_sign_ins_leave_the_stick_only_at_the_very_end(self):
        """An install that failed after the copy had already taken them off
        the stick, and the copy went with the partitions."""
        from types import SimpleNamespace
        from unittest.mock import patch
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stick, target = root / "stick", root / "target"
            stick.mkdir()
            target.mkdir()
            (stick / "mudos-seed.json").write_text('{"accountsOneTime": true}')
            accounts = stick / "mudos-accounts.enc"
            accounts.write_bytes(b"MUDOSACC1 sealed")
            real_exists = Path.exists
            with patch.object(mod, "MOUNT_ROOT", target), \
                 patch.object(mod.tempfile, "mkdtemp", return_value=str(stick)), \
                 patch.object(mod.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                 patch.object(mod.Path, "rmdir", lambda self: None), \
                 patch.object(mod.Path, "exists", lambda self: True if str(self).endswith("MUDOS-SEED")
                              else real_exists(self)):
                self.assertTrue(mod.copy_seed_if_present())
                self.assertEqual(accounts.read_bytes(), b"MUDOSACC1 sealed")
                accounts.write_bytes(b"another stick's")
                self.assertIn("mudos-accounts.enc", mod.clear_one_time_accounts())      # the player is told
                self.assertTrue(real_exists(accounts))
                accounts.write_bytes(b"MUDOSACC1 sealed")
                (stick / "mudos-seed.json").write_text("{}")        # a copy on a stick that keeps them
                self.assertIn("mudos-accounts.enc", mod.clear_one_time_accounts())
                self.assertTrue(real_exists(accounts))
                (stick / "mudos-seed.json").write_text('{"accountsOneTime": true}')
                self.assertEqual(mod.clear_one_time_accounts(), "")
                self.assertFalse(real_exists(accounts))
                # Without "one time" they stay.
                (stick / "mudos-seed.json").write_text("{}")
                accounts.write_bytes(b"MUDOSACC1 sealed")
                mod._STAGED_SEED = None
                self.assertTrue(mod.copy_seed_if_present())
                self.assertEqual(mod.clear_one_time_accounts(), "")
                self.assertTrue(real_exists(accounts))

    def test_oversized_file_is_refused(self):
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            big = Path(td) / "mudos-seed.json"
            big.write_bytes(b" " * 32)
            self.assertIsNone(mod._read_seed_file(big, 16))
            self.assertEqual(mod._read_seed_file(big, 32), b" " * 32)


if __name__ == "__main__":
    unittest.main()
