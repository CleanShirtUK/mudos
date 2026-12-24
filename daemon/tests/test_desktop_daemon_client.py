"""Mudos Desktop's client starts its service again when it stops."""

from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop"))

try:
    from mudos_desktop import daemon
except (ImportError, ValueError):       # no PyGObject
    daemon = None

SERVICE = """import socket, sys
s = socket.socket(socket.AF_UNIX)
import os
path = sys.argv[sys.argv.index("--socket") + 1]
if os.path.exists(path): os.unlink(path)
s.bind(path); s.listen()
while True:
    c, _ = s.accept()
    while c.recv(4096): pass
"""


@unittest.skipUnless(daemon, "requires PyGObject")
class ServiceStops(unittest.TestCase):
    def test_a_service_that_was_killed_is_started_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "mudosd").mkdir()
            (Path(tmp) / "mudosd/__main__.py").write_text(SERVICE)
            client = daemon.DaemonClient(Path(tmp) / "s.sock")
            with patch.object(daemon, "_daemon_pythonpath", return_value=tmp), \
                    patch.object(daemon, "RESPAWN_S", 0.2, create=True):
                client.start()
                try:
                    self.assertTrue(self.until(lambda: client.connected))
                    first = client._proc
                    first.kill()
                    first.wait()
                    self.assertTrue(self.until(lambda: client._proc is not first and client.connected))
                finally:
                    client.stop()
                    client._thread.join(5)

    @staticmethod
    def until(done, seconds=10):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if done():
                return True
            time.sleep(0.05)
        return False


if __name__ == "__main__":
    unittest.main()
