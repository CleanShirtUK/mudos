"""Console-only polkit caller classification."""

import importlib.machinery
import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

path = Path(__file__).resolve().parents[2] / "system/lib/mudos-polkit-caller"
loader = importlib.machinery.SourceFileLoader("polkit_caller", str(path))
spec = importlib.util.spec_from_loader(loader.name, loader)
caller = importlib.util.module_from_spec(spec)
loader.exec_module(caller)


class PolkitTests(unittest.TestCase):
    user = "/user.slice/user-1000.slice/"
    manager = user + "user@1000.service/"

    def allowed(self, path):
        return caller.allowed(f"0::{path}\n", "1000")

    def test_console_units(self):
        for path in ("/system.slice/mudos-session.service", "/system.slice/mudos-recovery.service",
                     self.manager + "app.slice/mudosd.service", self.manager + "mudosd.service"):
            self.assertTrue(self.allowed(path), path)

    def test_untrusted_units(self):
        for path in (self.manager + "app.slice/mudos-game-test.scope",
                     self.manager + "app.slice/app-flatpak-emulator.scope",
                     self.manager + "app.slice/evil.service/mudosd.service",
                     self.manager + "app.slice/mudosd.service/mudos-game-test.scope",
                     "/system.slice/sshd.service", "/system.slice/mudosd.service",
                     "/user.slice/user-1001.slice/user@1001.service/app.slice/mudosd.service"):
            self.assertFalse(self.allowed(path), path)
        self.assertFalse(caller.allowed("1:name=systemd:/system.slice/mudos-session.service", "1000"))
        self.assertFalse(caller.allowed("0::/system.slice/mudos-session.service\n0::/other", "1000"))

    def test_pam_session_requires_console_service_leader(self):
        scope = "session-c1.scope"
        for service, leader, allowed in (("sshd", "123", False), ("login", "123", False),
                                         ("mudos-session", "999", False), ("mudos-session", "123", True),
                                         ("mudos-session", "456", True)):
            with patch.object(caller, "properties", side_effect=lambda args, service=service, leader=leader: (
                {"Service": service, "Leader": leader, "Scope": scope} if "show-session" in args else
                {"MainPID": "123" if "mudos-session.service" in args else "456"}
            )):
                self.assertEqual(self.allowed(self.user + scope), allowed)

    def test_cli_fails_closed(self):
        result = subprocess.run(["python3", str(path), "not-pid"],
                                capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
