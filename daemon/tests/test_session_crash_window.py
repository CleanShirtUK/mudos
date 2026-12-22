"""P2-27: mudos-session hands over to recovery after 5 crashes in 10 minutes,
even when each run lasted longer than the quick-failure limit; exits the shell
marks clean (a restart, an update) do not count."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SESSION = Path(__file__).resolve().parents[2] / "system/lib/mudos-session"


class CrashWindow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.state = self.root / "state"
        self.count = self.root / "runs"
        self.count.write_text("0")
        self.clock = self.root / "clock"
        self.clock.write_text("1000")
        self.fake("systemctl", "exit 0")
        self.fake("sleep", "exit 0")
        # Each call moves the clock on 40 s: every run lasts 40 s (> 30).
        self.fake("date", 't=$(cat "$CLOCK"); echo $((t + 40)) > "$CLOCK"; echo "$t"')

    def fake(self, name, body):
        p = self.bin / name
        p.write_text("#!/bin/sh\n" + body + "\n")
        p.chmod(0o755)

    def run_session(self):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", HOME=str(self.root),
                   XDG_STATE_HOME=str(self.state.parent / "xdg"), CLOCK=str(self.clock), RUNS=str(self.count))
        r = subprocess.run(["sh", str(SESSION)], env=env, capture_output=True, text=True, timeout=30, check=False)
        return r, self.state.parent / "xdg/mudos"

    def test_five_crashes_in_ten_minutes_show_recovery(self):
        self.fake("gamescope", 'n=$(cat "$RUNS"); echo $((n + 1)) > "$RUNS"; exit 0')
        r, state = self.run_session()
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.count.read_text().strip(), "5")
        self.assertTrue((state / "recovery-next").exists())
        self.assertIn("keeps crashing", r.stderr)

    def test_clean_exits_do_not_count(self):
        # Clean restarts, then a stop from systemd (SIGTERM to the script).
        self.fake("gamescope", 'n=$(cat "$RUNS"); echo $((n + 1)) > "$RUNS"; '
                               ': > "$XDG_STATE_HOME/mudos/clean-exit"; '
                               '[ "$n" -ge 7 ] && kill -TERM "$PPID"; exit 0')
        r, state = self.run_session()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertGreaterEqual(int(self.count.read_text()), 8)
        self.assertFalse((state / "recovery-next").exists())


if __name__ == "__main__":
    unittest.main()
