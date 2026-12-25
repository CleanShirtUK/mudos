"""P1-7: during a factory restore the next start returns to the on-disk
installer (BootNext = BootCurrent) until the restore has finished."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

REPO = Path(__file__).resolve().parents[2]


def _load():
    path = REPO / "builds/common/mudos-live-installer"
    loader = importlib.machinery.SourceFileLoader("mudos_live_installer_retry", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class RetryBoot(unittest.TestCase):
    def setUp(self):
        self.mod = _load()

    def test_arms_current_entry_then_disarms(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        listing = "BootCurrent: 0003\nTimeout: 1 seconds\nBootOrder: 0001,0003\nBoot0001* Limine\nBoot0003* Mudos Installer\n"
        with mock.patch.object(self.mod.subprocess, "check_output", return_value=listing), \
             mock.patch.object(self.mod.subprocess, "run", run):
            entry = self.mod.arm_retry_boot()
            self.assertEqual(entry, "0003")
            self.assertEqual(calls, [["efibootmgr", "--bootnext", "0003"]])
            self.mod.disarm_retry_boot(entry)
            self.assertEqual(calls[-1], ["efibootmgr", "--delete-bootnext"])

    def test_no_firmware_answer_is_harmless(self):
        with mock.patch.object(self.mod.subprocess, "check_output", side_effect=OSError("no efivars")), \
             mock.patch.object(self.mod.subprocess, "run") as run:
            self.assertEqual(self.mod.arm_retry_boot(), "")
            self.mod.disarm_retry_boot("")
            run.assert_not_called()

    def test_reinstall_arms_before_formatting_and_disarms_last(self):
        src = (REPO / "builds/common/mudos-live-installer").read_text()
        body = src.split("def reinstall(", 1)[1].split("\ndef ", 1)[0]
        self.assertLess(body.index("arm_retry_boot()"), body.index("partition_and_format("))
        self.assertGreater(body.index("disarm_retry_boot(retry_entry)"), body.index('run(["sync"])'))


if __name__ == "__main__":
    unittest.main()
