"""Cancellation shared by the USB Creator's download and writer stages."""

from __future__ import annotations

import subprocess
import threading
from typing import TextIO

WRITER_CANCELLED = 130


class Cancelled(Exception):
    pass


class FlashCancellation:
    def __init__(self) -> None:
        self.event = threading.Event()
        self._lock = threading.Lock()
        self._writer: TextIO | None = None

    def check(self) -> None:
        if self.event.is_set():
            raise Cancelled()

    def cancel(self) -> None:
        with self._lock:
            if self.event.is_set():
                return
            self.event.set()
            self._close_writer()

    def watch_writer(self, process: subprocess.Popen[str]) -> None:
        with self._lock:
            self._writer = process.stdin
            if self.event.is_set():
                self._close_writer()

    def close(self) -> None:
        with self._lock:
            self._close_writer()

    def _close_writer(self) -> None:
        if self._writer is not None:
            # EOF works through pkexec even when the helper is running as root.
            self._writer.close()
            self._writer = None
