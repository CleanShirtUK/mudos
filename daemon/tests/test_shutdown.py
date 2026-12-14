"""Stopping never waits on a worker thread stuck on the network (a RomM
download on a slow server): mudosd ignored SIGTERM until systemd killed it."""
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STUCK = """
import asyncio, time
from mudosd.__main__ import {fn}

async def main():
    loop = asyncio.get_running_loop()
    loop.create_task(asyncio.to_thread(time.sleep, 8))   # a download that never returns
    async def stubborn():
        while True:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                await asyncio.sleep(0.1)      # tidies up, then ends
                raise
    loop.create_task(stubborn())
    await asyncio.sleep(0.2)
    print("stopping", flush=True)

{fn}(main(), grace=2)
"""


class StopTest(unittest.TestCase):
    def _run(self, fn):
        start = time.monotonic()
        out = subprocess.run([sys.executable, "-c", STUCK.format(fn=fn)], cwd=ROOT,
                             capture_output=True, text=True, timeout=60)
        return out, time.monotonic() - start

    def test_exits_at_once_with_a_thread_stuck(self):
        out, took = self._run("run_then_exit")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("stopping", out.stdout)
        self.assertLess(took, 5)

    def test_plain_asyncio_run_would_wait(self):
        """The bug itself: asyncio.run waits for the thread (here 8 s)."""
        code = STUCK.replace("from mudosd.__main__ import {fn}", "").replace("{fn}(main(), grace=2)", "asyncio.run(main())")
        start = time.monotonic()
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, timeout=60)
        self.assertGreater(time.monotonic() - start, 7)


if __name__ == "__main__":
    unittest.main()
