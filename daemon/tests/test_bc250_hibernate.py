"""Tests for BC-250 opt-in experimental hibernate and USB 3.0 controller wake."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import system as sys_mod
from mudosd.hardware import bc250


class Bc250HibernateTest(unittest.TestCase):
    def test_hibernate_status_defaults_and_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            state = tmp / "hib.json"
            failed = tmp / "failed.json"
            bios_bak = tmp / "bios.bin"
            usb_rule = tmp / "usb.rules"
            bios_ver = tmp / "bios_version"

            st = bc250.hibernate_status(state, failed, bios_bak, usb_rule, bios_ver)
            self.assertFalse(st["enabled"])
            self.assertFalse(st["biosCompatible"])
            self.assertFalse(st["biosBackedUp"])
            self.assertFalse(st["usbWake"])
            self.assertIsNone(st["failedLast"])

            state.write_text(json.dumps({"enabled": True}))
            failed.write_text(json.dumps({"at": "2027-01-02T00:00:00Z", "message": "failed"}))
            bios_bak.write_bytes(b"BIOS")
            usb_rule.write_text("# rules")
            bios_ver.write_text("P3.00\n")

            st2 = bc250.hibernate_status(state, failed, bios_bak, usb_rule, bios_ver)
            self.assertTrue(st2["enabled"])
            self.assertTrue(st2["biosCompatible"])
            self.assertEqual(st2["biosVersion"], "P3.00")
            self.assertTrue(st2["biosBackedUp"])
            self.assertTrue(st2["usbWake"])
            self.assertEqual(st2["failedLast"]["message"], "failed")

    def test_bc250_hibernate_rpcs_call_helper(self):
        mgr = object.__new__(bc250.Bc250Hardware)
        calls = []

        async def fake_helper(action):
            calls.append(action)

        mgr._run_helper = fake_helper
        mgr._push = mock.Mock()
        mgr.rpc_status = mock.Mock(return_value={"ok": True})

        asyncio.run(mgr.rpc_set_hibernate(True))
        asyncio.run(mgr.rpc_set_hibernate(False))
        asyncio.run(mgr.rpc_set_hibernate_usb_wake(True))
        asyncio.run(mgr.rpc_set_hibernate_usb_wake(False))
        asyncio.run(mgr.rpc_restore_hibernate_bios())

        self.assertEqual(
            calls,
            [
                "bc250-hibernate:enable",
                "bc250-hibernate:disable",
                "bc250-hibernate:usb-wake-on",
                "bc250-hibernate:usb-wake-off",
                "bc250-hibernate:restore-bios",
            ],
        )

    def test_helper_timeout_and_diagnostics(self):
        manager = object.__new__(bc250.Bc250Hardware)
        with mock.patch.object(bc250.procutil, "run_helper", new_callable=mock.AsyncMock) as run:
            asyncio.run(manager._run_helper("bc250-hibernate:enable"))
            run.assert_awaited_once_with("bc250-hibernate:enable", timeout=180)
            asyncio.run(manager._run_helper("bc250-hibernate:disable"))
            run.assert_awaited_with("bc250-hibernate:disable", timeout=45)
            output = "creating swap\nswapon: Invalid argument\n"
            run.side_effect = bc250.procutil.CommandError(["systemctl"], 2, output)
            with self.assertLogs(bc250.log, level="ERROR") as logged, self.assertRaisesRegex(
                    bc250.RpcError, "swapon: Invalid argument"):
                asyncio.run(manager.rpc_set_hibernate(True))
            self.assertIn(output.strip(), logged.output[0])
            run.side_effect = bc250.procutil.CommandError(["systemctl"], -1, "timed out")
            with self.assertLogs(bc250.log), self.assertRaisesRegex(bc250.RpcError, "180 seconds"):
                asyncio.run(manager.rpc_set_hibernate(True))

    def test_console_can_read_both_streams_without_system_journal_access(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            helper = Path(__file__).resolve().parents[2] / "system/lib/mudos-helper"
            tool = root / "hibernate"
            tool.write_text("#!/bin/bash\necho allocation\necho 'disk full' >&2\nexit 6\n")
            tool.chmod(0o755)
            script = helper.read_text().replace("/usr/lib/mudos/bc250-hibernate", str(tool))
            script = script.replace("/run/mudos-bc250-hibernate-", str(root / "mudos-bc250-hibernate-"))
            manager = object.__new__(bc250.Bc250Hardware)

            def run(action, timeout):
                result = subprocess.run(["bash", "-s", "--", action], input=script, text=True,
                                        capture_output=True, check=False, timeout=timeout, cwd=root)
                self.assertEqual(result.returncode, 6, result.stderr)
                self.assertEqual(result.stdout, "allocation\ndisk full\n")
                raise bc250.procutil.CommandError(["systemctl"], 6, "unit failed")

            with (
                mock.patch.object(bc250, "HIBERNATE_LOG_DIR", root),
                mock.patch.object(bc250.procutil, "run_helper", mock.AsyncMock(side_effect=run)),
                self.assertLogs(bc250.log) as logged,
                self.assertRaisesRegex(bc250.RpcError, "disk full"),
            ):
                asyncio.run(manager.rpc_set_hibernate(True))
            self.assertIn("allocation\ndisk full", logged.output[0])

    def test_system_sleep_uses_hibernate_only_on_bc250_when_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "hib.json"
            state.write_text(json.dumps({"enabled": True}))
            with mock.patch("mudosd.system._is_bc250", return_value=True):
                self.assertTrue(sys_mod._bc250_hibernate_enabled(state))
            with mock.patch("mudosd.system._is_bc250", return_value=False):
                self.assertFalse(sys_mod._bc250_hibernate_enabled(state))

        svc = object.__new__(sys_mod.System)
        saves = SimpleNamespace(flush=mock.AsyncMock())
        svc.ctx = SimpleNamespace(saves=saves)
        svc._power = mock.AsyncMock()
        with (
            mock.patch("mudosd.system._can_suspend", return_value=False),
            mock.patch("mudosd.system._bc250_hibernate_enabled", return_value=True),
            mock.patch("mudosd.system.shutil.which", return_value="/usr/lib/mudos/mudos-helper"),
            mock.patch("mudosd.system.procutil.run", new=mock.AsyncMock()) as run_mock,
            mock.patch("mudosd.system.os.sync") as sync_mock,
        ):
            asyncio.run(svc.rpc_sleep())
        saves.flush.assert_awaited_once()
        sync_mock.assert_called_once()
        run_mock.assert_awaited_once_with(["/usr/lib/mudos/mudos-helper", "bc250-hibernate:prepare"], timeout=15)
        svc._power.assert_awaited_once_with("hibernate")


class HibernateScriptTest(unittest.TestCase):
    """Run the real shell entry point with a private filesystem and fake hardware tools."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.commands = self.root / "calls"
        self.commands.touch()
        self.swap = self.root / "swap/mudos-hibernate.swap"
        self.swaps = self.root / "proc/swaps"
        self.efi = self.root / "sys/firmware/efi/efivars"
        self.state = self.root / "var/lib/mudos/bc250-hibernate.json"
        self.sleep = self.root / "etc/systemd/sleep.conf.d/10-mudos-bc250-nosuspend.conf"
        for path in ("proc", "sys/class/dmi/id", "sys/power", "etc/systemd/system", "bin", "swap"):
            (self.root / path).mkdir(parents=True, exist_ok=True)
        (self.root / "sys/class/dmi/id/bios_version").write_text("P3.00")
        (self.root / "proc/meminfo").write_text("MemTotal: 16777216 kB\n")
        (self.root / "sys/power/resume").write_text("0:0")
        (self.root / "sys/power/resume_offset").write_text("0")
        self.swaps.write_text("Filename Type Size Used Priority\n")
        source = Path(__file__).resolve().parents[2] / "builds/bc250/bc250-hibernate"
        script = source.read_text()
        for prefix in ("/var/", "/etc/", "/boot/", "/sys/", "/proc/", "/swap/", "/usr/share/"):
            script = script.replace(prefix, str(self.root) + prefix)
        self.script = self.root / "hibernate"
        self.script.write_text(script)
        self.env = {**os.environ, "PATH": str(self.root / "bin") + os.pathsep + os.environ["PATH"],
                    "CALLS": str(self.commands), "SWAPS": str(self.swaps)}
        self.stub("df", "echo Available; echo 125000000000")
        self.stub("stat", 'echo "${FS:-btrfs}"')
        self.stub("systemctl", 'exit "${SYSTEMCTL_RC:-0}"')
        self.stub("systemd-escape", 'echo swap-test.swap')
        self.stub("btrfs", """
case "$1" in
    filesystem) touch "$5" ;;
    inspect-internal) echo "${OFFSET:-1234}" ;;
esac""")
        self.stub("swapon", """
if [[ -n "$FAIL_SWAP" ]]; then echo "swapon: Invalid argument" >&2; exit 2; fi
echo "$1 file 16778236 0 -2" >>"$SWAPS" """)
        for tool in ("mkswap", "swapoff", "fallocate", "udevadm"):
            self.stub(tool, "exit 0")

    def stub(self, command, body):
        tool = self.root / "bin" / command
        tool.write_text('#!/bin/bash\necho "${0##*/} $*" >>"$CALLS"\n' + body + "\n")
        tool.chmod(0o755)

    def run_action(self, action, success=True, **env):
        result = subprocess.run(["bash", str(self.script), action], capture_output=True, text=True,
                                env={**self.env, **env}, timeout=10, check=False, cwd=self.root)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result

    def status(self):
        return json.loads(self.run_action("status").stdout)

    def test_reported_board_reuses_existing_disk_swap_without_efi_variable(self):
        self.swaps.write_text(self.swaps.read_text() + "/dev/mock-nvme-swap partition 18000000 0 -2\n")
        self.assertTrue(self.status()["swapReady"])
        self.run_action("enable")
        st = self.status()
        self.assertTrue(st["enabled"])
        self.assertFalse(st["biosBackedUp"])
        self.assertNotIn("swapon", self.commands.read_text())
        self.assertIn("AllowHibernation=yes", self.sleep.read_text())
        self.assertIn("AllowSuspend=no", self.sleep.read_text())

    def test_btrfs_with_only_zram_or_fragmented_capacity(self):
        self.swaps.write_text(self.swaps.read_text() + "/dev/zram0 partition 32000000 0 99\n"
                              "/dev/mock-swap-a partition 10000000 0 0\n/dev/mock-swap-b partition 10000000 0 0\n")
        self.assertFalse(self.status()["swapReady"])
        self.run_action("enable")
        calls = self.commands.read_text()
        self.assertIn(f"btrfs filesystem mkswapfile --size 16385M {self.swap}", calls)
        self.assertIn(f"btrfs inspect-internal map-swapfile -r {self.swap}", calls)
        self.assertIn(f"swapon {self.swap}", calls)
        self.assertNotIn("fallocate", calls)
        self.assertTrue(self.status()["swapReady"])
        self.run_action("enable")
        self.assertEqual(self.commands.read_text().count("swapon "), 1)
        self.run_action("disable")
        self.assertFalse(self.swap.exists())
        self.assertFalse(self.status()["enabled"])

    def test_reuse_installer_btrfs_file_and_backup_once(self):
        existing = self.root / "swap/swapfile"
        existing.touch()
        self.swaps.write_text(self.swaps.read_text() + f"{existing} file 17000000 0 -2\n")
        self.efi.mkdir(parents=True)
        var = self.efi / "AmdSetup-other-guid"
        var.write_bytes(b"original")
        self.run_action("enable")
        self.assertIn(f"map-swapfile -r {existing}", self.commands.read_text())
        self.assertFalse(self.swap.exists())
        var.write_bytes(b"changed")
        self.run_action("enable")
        backup = self.state.parent / "bc250-bios-before.bin"
        self.assertEqual(backup.read_bytes(), b"original")
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertTrue(self.status()["biosBackedUp"])

    def test_backup_failure_is_actionable(self):
        self.efi.mkdir(parents=True)
        (self.efi / "AmdSetup-guid").touch()
        self.stub("install", 'echo "Read-only file system" >&2; exit 1')
        result = self.run_action("enable", False)
        self.assertIn("Could not back up", result.stderr)
        self.assertIn("Read-only file system", result.stderr)
        self.assertFalse(self.state.exists())

    def test_non_btrfs_and_swapon_failure(self):
        result = self.run_action("enable", False, FS="ext4", FAIL_SWAP="yes")
        self.assertIn("swapon: Invalid argument", result.stderr)
        self.assertIn("fallocate -l", self.commands.read_text())
        self.assertIn(f"mkswap {self.swap}", self.commands.read_text())
        self.assertFalse(self.sleep.exists())
        self.assertFalse(self.state.exists())
        self.assertFalse(self.swap.exists())

    def test_map_failure_and_service_failure_do_not_enable_sleep(self):
        result = self.run_action("enable", False, OFFSET="invalid")
        self.assertIn("Invalid Btrfs resume offset", result.stderr)
        self.assertFalse(self.sleep.exists())
        result = self.run_action("enable", False, SYSTEMCTL_RC="5")
        self.assertIn("systemctl enable", result.stderr)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.swap.exists())
        self.assertIn(f"swapoff {self.swap}", self.commands.read_text())

    def test_explicit_resume_offset_mismatch(self):
        (self.root / "sys/power/resume").write_text("259:2")
        (self.root / "sys/power/resume_offset").write_text("999")
        result = self.run_action("enable", False)
        self.assertIn("resume_offset", result.stderr)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.swap.exists())

    def test_space_and_version_errors(self):
        self.stub("df", "echo Available; echo 1024")
        self.assertIn("Not enough space", self.run_action("enable", False).stderr)
        (self.root / "sys/class/dmi/id/bios_version").write_text("P2.00")
        self.assertIn("P2.00", self.run_action("enable", False).stderr)
        self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()
