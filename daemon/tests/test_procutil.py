"""Privileged helper failures include the unit's own diagnostics."""

import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch

from mudosd import procutil


class HelperTests(unittest.IsolatedAsyncioTestCase):
    unit = r"mudos-helper@storage\x2dmount:sdzzb1.service"
    argv = ("systemctl", "start", "--wait", unit)

    async def test_success_does_not_read_journal(self):
        with patch.object(procutil, "run", AsyncMock(side_effect=[self.unit + "\n", "done"])) as run:
            self.assertEqual(await procutil.run_helper("storage-mount:sdzzb1"), "done")
        self.assertEqual(run.await_count, 2)
        self.assertEqual(run.await_args_list[1].args[0], list(self.argv))

    async def test_failure_reads_only_this_units_recent_journal(self):
        failure = procutil.CommandError(self.argv, 1, "Job failed")
        lines = ["refusing system disk: /dev/sdzza"] + [f"systemd status {i}" for i in range(8)]
        journal = "\n".join(lines)
        with patch.object(procutil, "run", AsyncMock(side_effect=[self.unit, failure, "1\n", journal])) as run, \
             self.assertRaises(procutil.CommandError) as caught:
            await procutil.run_helper("storage-mount:sdzzb1")
        self.assertEqual(caught.exception.code, 1)
        self.assertIn("refusing system disk", str(caught.exception))
        self.assertIn("Job failed", caught.exception.output)
        self.assertEqual(run.await_args_list[2].args[0],
                         ["systemctl", "show", "-p", "ExecMainStatus", "--value", self.unit])
        query = run.await_args_list[3].args[0]
        self.assertEqual(query[:6], ["journalctl", "-u", self.unit, "-o", "cat", "--since"])
        datetime.strptime(query[6], "%Y-%m-%d %H:%M:%S.%f UTC")
        self.assertEqual(query[7:], ["-n", "20", "--no-pager"])
        self.assertEqual(run.await_args_list[3].kwargs["timeout"], 5)

    async def test_journal_failure_or_empty_output_preserves_original_error(self):
        failure = procutil.CommandError(self.argv, 1, "Job failed")
        for journal in ("", "-- No entries --", OSError("no journalctl"),
                        procutil.CommandError(["journalctl"], 1, "Permission denied")):
            with patch.object(procutil, "run", AsyncMock(side_effect=[self.unit, failure, "1\n", journal])), \
                 self.assertRaises(procutil.CommandError) as caught:
                await procutil.run_helper("storage-mount:sdzzb1")
            self.assertIs(caught.exception, failure)

    async def test_failure_propagates_unit_exec_main_status(self):
        failure = procutil.CommandError(self.argv, 1, "Job failed")
        with patch.object(procutil, "run", AsyncMock(side_effect=[self.unit, failure, "5\n", "post-restore"])), \
             self.assertRaises(procutil.CommandError) as caught:
            await procutil.run_helper("restore-snapshot:12")
        self.assertEqual(caught.exception.code, 5)
        self.assertIn("post-restore", caught.exception.output)
