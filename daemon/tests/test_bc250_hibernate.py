"""Tests for BC-250 opt-in experimental hibernate and USB 3.0 controller wake."""

from __future__ import annotations

import asyncio
import json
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


if __name__ == "__main__":
    unittest.main()
