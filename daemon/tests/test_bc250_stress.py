import asyncio
import os
import sys
import textwrap
import unittest

from mudosd.hardware.bc250 import _spawn_group, _stop_group


class StressGroupTest(unittest.TestCase):
    """memtest_vulkan re-runs itself as a worker; stopping the test must end both."""

    def test_stop_kills_children_too(self):
        async def run():
            # A parent that starts a long-lived child (like memtest_vulkan's worker)
            # and ignores SIGTERM in the child, so only SIGKILL of the group ends it.
            script = textwrap.dedent("""
                import os, signal, subprocess, sys, time
                child = subprocess.Popen([sys.executable, "-c",
                    "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])
                print(child.pid, flush=True)
                time.sleep(60)
            """)
            proc = await _spawn_group([sys.executable, "-c", script], 1)
            # _spawn_group discards stdout; find the child through the process group instead.
            await asyncio.sleep(0.8)
            pgid = proc.pid
            members = [int(p) for p in os.listdir("/proc") if p.isdigit() and _pgid(int(p)) == pgid]
            self.assertGreaterEqual(len(members), 2)
            await _stop_group(proc)
            await asyncio.sleep(0.3)   # let init reap the killed worker
            leftovers = [p for p in members if _exists(p)]
            self.assertEqual(leftovers, [])
        asyncio.run(run())

    def test_stop_none_and_finished(self):
        async def run():
            await _stop_group(None)
            proc = await _spawn_group([sys.executable, "-c", "pass"], 1)
            await proc.wait()
            await _stop_group(proc)
            self.assertIsNone(await _spawn_group(None, 1))
        asyncio.run(run())


def _pgid(pid: int):
    try:
        return os.getpgid(pid)
    except OSError:
        return None


def _exists(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


if __name__ == "__main__":
    unittest.main()
