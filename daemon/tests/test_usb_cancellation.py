"""Check the Desktop cancellation paths with files and a loopback download."""

from __future__ import annotations

import concurrent.futures
import http.server
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"
sys.path.insert(0, str(DESKTOP))

from mudos_desktop.usb_creator import releases  # noqa: E402
from mudos_desktop.usb_creator.cancel import Cancelled, FlashCancellation  # noqa: E402


class UsbCancellationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    @unittest.skipUnless(shutil.which("curl"), "requires curl")
    def test_cancel_stalled_download_preserves_cached_iso(self):
        started = threading.Event()
        release = threading.Event()
        cancelled = threading.Event()

        class StalledDownload(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.endswith(".sha256"):
                    body = ("0" * 64 + "  mudos-pc-test.iso\n").encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(2 << 20))
                self.end_headers()
                self.wfile.write(b"test")
                self.wfile.flush()
                started.set()
                release.wait(5)

            def log_message(self, *args):
                pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), StalledDownload) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            dst = self.root / "mudos-pc-test.iso"
            dst.write_bytes(b"previous ISO")
            asset = {"name": dst.name, "size": 2 << 20, "url": f"http://127.0.0.1:{server.server_port}/image",
                     "sha256Url": f"http://127.0.0.1:{server.server_port}/image.sha256"}
            try:
                with (patch.object(releases, "iso_cache_dir", return_value=self.root),
                      concurrent.futures.ThreadPoolExecutor() as executor):
                    future = executor.submit(releases.download_iso, asset, lambda *_: None, cancelled)
                    try:
                        self.assertTrue(started.wait(4))
                    finally:
                        cancelled.set()
                    with self.assertRaises(Cancelled):
                        future.result(timeout=3)
                self.assertEqual(dst.read_bytes(), b"previous ISO")
                self.assertEqual(list(self.root.glob("*.part")), [])
            finally:
                release.set()
                server.shutdown()
                thread.join()

    def test_writer_receives_eof_if_cancelled_before_it_starts(self):
        cancel = FlashCancellation()
        cancel.cancel()
        with subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.exit(130 if not sys.stdin.read() else 1)"],
            stdin=subprocess.PIPE, text=True,
        ) as process:
            cancel.watch_writer(process)
            self.assertEqual(process.wait(timeout=3), 130)

    def test_cancelling_a_write_flushes_completed_blocks(self):
        writer = runpy.run_path(str(DESKTOP / "bin/mudos-usb-writer"))
        source = self.root / "source.iso"
        target = self.root / "drive"
        block = b"x" * (1 << 20)
        source.write_bytes(block + b"tail")
        calls = 0

        def check():
            nonlocal calls
            calls += 1
            if calls == 3:
                raise writer["WriteCancelled"]()

        fsync = writer["os"].fsync
        with patch.object(writer["os"], "fsync", wraps=fsync) as flush:
            with self.assertRaises(writer["WriteCancelled"]):
                writer["write_iso"](source, str(target), check)
            flush.assert_called_once()
        self.assertEqual(target.read_bytes(), block)

    def test_cancelling_verification_does_not_create_seed_or_eject(self):
        writer = runpy.run_path(str(DESKTOP / "bin/mudos-usb-writer"))
        source = self.root / "source.iso"
        source.write_bytes(b"image")
        main = writer["main"]
        argv = ["mudos-usb-writer", "--iso", str(source), "--device", "/dev/test",
                "--seed", "seed.json", "--cancel-on-stdin"]
        with (patch.object(sys, "argv", argv), patch.object(writer["os"], "geteuid", return_value=0),
              patch.dict(main.__globals__, {"check_cancelled": lambda: None}),
              patch.dict(main.__globals__, {
                  "check_image": lambda *_: None, "verify_usb_target": lambda *_: None,
                  "unmount_children": lambda *a, **k: None,
                  "open_target": lambda *_: os.open(os.devnull, os.O_RDWR),
                  "write_iso": lambda *_: (5, "digest"),
              })):
            verify = Mock(side_effect=writer["WriteCancelled"])
            seed = Mock()
            eject = Mock()
            events = Mock()
            with patch.dict(main.__globals__, {
                "verify_written_iso": verify, "write_seed_partition": seed, "eject_usb": eject, "emit": events,
            }):
                self.assertEqual(main(), 130)
            verify.assert_called_once()
            seed.assert_not_called()
            eject.assert_not_called()
            self.assertEqual(events.call_args.args[0], "Cancelled")
