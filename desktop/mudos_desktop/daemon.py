"""GLib-integrated JSON-RPC client and lifecycle manager for `mudosd --mode desktop`."""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gi.repository import GLib

from . import install_paths

log = logging.getLogger("mudos_desktop.daemon")


RESPAWN_S = 5.0
RESPAWN_MAX_S = 60.0


def default_socket_path() -> Path:
    if env := os.environ.get("MUDOS_DESKTOP_SOCKET"):
        return Path(env)
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    return runtime / "mudos-desktop.sock"


def _daemon_pythonpath() -> str:
    """Locate the shared `daemon/` directory (works from repo checkout or /usr/lib/mudos/daemon)."""
    # The running install's daemon only, then the system one (P2-3).
    candidates = install_paths.daemon_dirs()
    parts = [str(p) for p in candidates if (p / "mudosd").is_dir()][:1]
    if existing := os.environ.get("PYTHONPATH"):
        parts.append(existing)
    return ":".join(parts)


class DaemonClient:
    """Thread-safe async JSON-RPC client dispatching callbacks on the GTK main thread."""

    def __init__(self, sock_path: Path | None = None, *, env: dict[str, str] | None = None,
                 die_with_parent: bool = False) -> None:
        self.sock_path = sock_path or default_socket_path()
        # Extra environment for a daemon this client starts (the USB creator's
        # staging daemon has a home of its own).
        self.env = dict(env or {})
        # The daemon this client starts stops itself when this app goes
        # away without stopping it (a crash, kill -9: MUDOS_PARENT_PID): the
        # staging daemon holds sign-ins (v1 review P1-18).
        self.die_with_parent = die_with_parent
        self._proc: subprocess.Popen | None = None
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, Callable[[Any, str | None], None]] = {}
        self._listeners: list[Callable[[str, Any], None]] = []
        self._connected_cbs: list[Callable[[bool], None]] = []
        self._connected = False
        self._closing = False
        self._thread: threading.Thread | None = None

    @property
    def connected(self) -> bool:
        return self._connected

    def on_notification(self, cb: Callable[[str, Any], None]) -> None:
        self._listeners.append(cb)

    def off_notification(self, cb: Callable[[str, Any], None]) -> None:
        if cb in self._listeners:
            self._listeners.remove(cb)

    def on_connected(self, cb: Callable[[bool], None]) -> None:
        self._connected_cbs.append(cb)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._closing = False
        self._thread = threading.Thread(target=self._run, name="mudos-rpc", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._closing = True
        with self._lock:
            sock, self._sock = self._sock, None
        if sock:
            try:
                sock.close()
            except OSError:
                pass
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                # It ends its helpers first (B25): seconds at worst, usually ms.
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None

    def _spawn_daemon(self) -> None:
        if self._proc and self._proc.poll() is None:
            return
        env = {**os.environ, "PYTHONPATH": _daemon_pythonpath()}
        if not env.get("MUDOS_LIBEXEC"):
            for cand in (Path.home() / ".local/lib/mudos", Path("/usr/lib/mudos")):
                if (cand / "bin").is_dir():
                    env["MUDOS_LIBEXEC"] = str(cand)
                    break
        if libexec := env.get("MUDOS_LIBEXEC"):
            libexec_bin = str(Path(libexec) / "bin")
            path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
            if libexec_bin not in path_parts:
                env["PATH"] = os.pathsep.join([libexec_bin, *path_parts])
        env.update(self.env)
        cmd = [sys.executable, "-m", "mudosd", "--mode", "desktop", "--socket", str(self.sock_path)]
        log.info("starting desktop daemon: %s", " ".join(cmd))
        if self.die_with_parent:
            env["MUDOS_PARENT_PID"] = str(os.getpid())
        self._proc = subprocess.Popen(cmd, env=env)

    def _set_connected(self, value: bool) -> None:
        if self._connected != value:
            self._connected = value
            for cb in list(self._connected_cbs):
                GLib.idle_add(cb, value)

    def _run(self) -> None:
        # Started at once, and again when it stops later (it crashed, or was
        # killed): the window stayed on "starting" until the app was closed.
        # One that keeps stopping is tried less and less often.
        spawn_at = 0.0
        wait = RESPAWN_S
        while not self._closing:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                sock.connect(str(self.sock_path))
            except OSError:
                sock.close()
                if not self._closing and time.monotonic() >= spawn_at:
                    self._spawn_daemon()
                    spawn_at = time.monotonic() + wait
                    wait = min(wait * 2, RESPAWN_MAX_S)
                time.sleep(0.35)
                continue

            with self._lock:
                self._sock = sock
            self._set_connected(True)
            since = time.monotonic()
            # Hand over desktop display env
            env = {k: os.environ[k] for k in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
                                              "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP",
                                              "PULSE_SERVER", "PIPEWIRE_REMOTE") if os.environ.get(k)}
            self.call("session.hello", {"env": env, "version": "0.2.0"})

            try:
                rf = sock.makefile("r", encoding="utf-8", errors="replace")
                for line in rf:
                    if self._closing:
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if "method" in msg:
                        method, params = msg["method"], msg.get("params")
                        for cb in list(self._listeners):
                            GLib.idle_add(cb, method, params)
                    elif "id" in msg:
                        rid = msg["id"]
                        with self._lock:
                            cb = self._pending.pop(rid, None)
                        if cb:
                            err = (msg.get("error") or {}).get("message") if "error" in msg else None
                            GLib.idle_add(cb, msg.get("result"), err)
            except OSError:
                pass
            finally:
                with self._lock:
                    if self._sock is sock:
                        self._sock = None
                    pending = dict(self._pending)
                    self._pending.clear()
                try:
                    sock.close()
                except OSError:
                    pass
                for cb in pending.values():
                    GLib.idle_add(cb, None, "Mudos stopped answering. It is starting again: try once more in a moment.")
                self._set_connected(False)
                if time.monotonic() - since > RESPAWN_MAX_S:
                    wait = RESPAWN_S
                # A service being restarted by someone else is back by then.
                spawn_at = max(spawn_at, time.monotonic() + RESPAWN_S)
                if not self._closing:
                    time.sleep(1.0)

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        callback: Callable[[Any, str | None], None] | None = None,
    ) -> None:
        with self._lock:
            sock = self._sock
            if not sock:
                if callback:
                    GLib.idle_add(callback, None, "Mudos service is starting…")
                return
            rid = self._next_id
            self._next_id += 1
            if callback:
                self._pending[rid] = callback
            payload = (json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}) + "\n").encode()
        try:
            sock.sendall(payload)
        except OSError as err:
            with self._lock:
                self._pending.pop(rid, None)
            if callback:
                GLib.idle_add(callback, None, str(err))
