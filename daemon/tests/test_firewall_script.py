"""P1-1: system/lib/mudos-firewall switches ufw on with a home-network-only
allow list, keeps SSH reachable when remote access is on, and never opens a
port to everyone. Run against stand-in ufw/systemctl commands."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "system/lib/mudos-firewall"


class FirewallScript(unittest.TestCase):
    def _run(self, action: str, sshd_enabled: bool) -> tuple[list[str], str]:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            log = tmp / "calls"
            conf = tmp / "ufw.conf"
            conf.write_text("ENABLED=no\nLOGLEVEL=low\n")
            (tmp / "ufw").write_text(f'#!/bin/sh\necho "ufw $*" >> "{log}"\n')
            (tmp / "systemctl").write_text(
                f'#!/bin/sh\necho "systemctl $*" >> "{log}"\n'
                f'case "$*" in *is-enabled*) exit {0 if sshd_enabled else 1};; esac\n')
            for f in ("ufw", "systemctl"):
                (tmp / f).chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "MUDOS_UFW_CONF": str(conf)}
            subprocess.run(["bash", str(SCRIPT), action], env=env, check=True, timeout=20)
            calls = log.read_text().splitlines() if log.exists() else []
            return calls, conf.read_text()

    def test_apply_enables_with_lan_only_rules(self):
        calls, conf = self._run("apply", sshd_enabled=False)
        self.assertIn("ufw default deny incoming", calls)
        self.assertIn("ENABLED=yes", conf)
        self.assertIn("systemctl enable ufw.service", calls)
        allows = [c for c in calls if c.startswith("ufw allow")]
        self.assertTrue(allows)
        for c in allows:
            self.assertIn(" from ", c, c)         # never "allow 8090" to anyone
            self.assertNotIn("from any", c)
        self.assertTrue(any("port 8090" in c and "192.168.0.0/16" in c for c in allows))
        self.assertTrue(any("port 8090" in c and "fd00::/8" in c for c in allows))
        self.assertFalse(any("port 22 " in c for c in allows))

    def test_apply_keeps_ssh_when_remote_access_is_on(self):
        calls, _ = self._run("apply", sshd_enabled=True)
        ssh = [c for c in calls if c.startswith("ufw allow") and "port 22 " in c]
        self.assertTrue(any("192.168.0.0/16" in c for c in ssh))
        # Rules come before the switch-on, so an update over SSH keeps its session.
        enable = next(i for i, c in enumerate(calls) if "--force enable" in c or "enable ufw.service" in c)
        self.assertLess(calls.index(ssh[0]), enable)

    def test_ssh_off_removes_only_ssh(self):
        calls, _ = self._run("ssh-off", sshd_enabled=False)
        self.assertTrue(calls)
        self.assertTrue(all(c.startswith("ufw delete allow proto tcp") and "port 22" in c for c in calls))


if __name__ == "__main__":
    unittest.main()
