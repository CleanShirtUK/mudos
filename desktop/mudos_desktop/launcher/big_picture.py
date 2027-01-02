"""Big Picture session launcher for Mudos Desktop (nested gamescope with safe fallback).

When ``gamescope`` is installed, Big Picture launches ``mudos-shell --desktop``
inside a nested fullscreen ``gamescope -e`` compositor matching the active
monitor geometry and refresh rate. Inside that compositor, ``mudos-shell`` hands
its nested ``DISPLAY`` / ``GAMESCOPE_WAYLAND_DISPLAY`` to ``mudosd`` via
``session.hello``, so launched games automatically appear inside the same
Big Picture window alongside the Guide overlay.

When ``gamescope`` is unavailable, ``mudos-shell --desktop`` runs directly on
the host display with ``MUDOS_TARGET_SCREEN`` set to the active monitor
connector. In both modes, the host desktop session environment is restored via
``session.hello`` as soon as Big Picture exits.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, Mapping

HOST_ENV_KEYS = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "PULSE_SERVER", "PIPEWIRE_REMOTE")


@dataclass(frozen=True)
class MonitorSpec:
    width: int = 1920
    height: int = 1080
    refresh_hz: int = 60
    connector: str = ""


def host_session_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Capture host display/audio environment keys to restore after Big Picture exits."""
    src = os.environ if base_env is None else base_env
    return {k: str(src[k]) for k in HOST_ENV_KEYS if src.get(k)}


def detect_monitor_spec(window: Any = None) -> MonitorSpec:
    """Detect active monitor geometry, refresh rate, and connector from a GTK window."""
    if window is None:
        return MonitorSpec()
    try:
        display = window.get_display()
        surface = window.get_surface()
        if display is None or surface is None:
            return MonitorSpec()
        monitor = display.get_monitor_at_surface(surface)
        if monitor is None:
            return MonitorSpec()
        geom = monitor.get_geometry()
        width = int(getattr(geom, "width", 0) or 0) or 1920
        height = int(getattr(geom, "height", 0) or 0) or 1080
        refresh_mhz = int(monitor.get_refresh_rate() or 0)
        hz = round(refresh_mhz / 1000) if refresh_mhz > 0 else 60
        hz = max(30, min(360, hz))
        connector = str(monitor.get_connector() or "")
        return MonitorSpec(width=width, height=height, refresh_hz=hz, connector=connector)
    except Exception:  # noqa: BLE001 - safe fallback when GTK/display is unavailable
        return MonitorSpec()


def build_big_picture_command(
    shell_bin: str,
    monitor: MonitorSpec | None = None,
    *,
    gamescope_bin: str | None = None,
    socket_path: str = "",
) -> tuple[list[str], dict[str, str], bool]:
    """Build ``(argv, env_overrides, is_nested)`` for launching Big Picture Mode."""
    mon = monitor or MonitorSpec()
    env_over: dict[str, str] = {"MUDOS_DESKTOP_MODE": "1"}
    if socket_path:
        env_over["MUDOS_SOCKET"] = str(socket_path)
    if gamescope_bin:
        argv = [
            gamescope_bin,
            "-e",
            "-f",
            "-W", str(mon.width),
            "-H", str(mon.height),
            "-r", str(mon.refresh_hz),
            "--",
            shell_bin,
            "--desktop",
        ]
        return argv, env_over, True
    if mon.connector:
        env_over["MUDOS_TARGET_SCREEN"] = mon.connector
    return [shell_bin, "--desktop"], env_over, False


class BigPictureSession:
    """Lifecycle wrapper for launching Big Picture and restoring the host session env."""

    def __init__(
        self,
        daemon: Any,
        shell_bin: str,
        *,
        parent_window: Any = None,
        gamescope_bin: str | None = None,
        popen: Callable[..., Any] = subprocess.Popen,
        base_env: Mapping[str, str] | None = None,
    ) -> None:
        self.daemon = daemon
        self.shell_bin = shell_bin
        self.parent_window = parent_window
        self.gamescope_bin = gamescope_bin
        self._popen = popen
        self._base_env = base_env
        self.host_env: dict[str, str] = {}
        self.monitor: MonitorSpec = MonitorSpec()
        self.nested: bool = False
        self.proc: Any = None
        self._restored: bool = False

    def start(self) -> tuple[Any, bool]:
        self.host_env = host_session_env(self._base_env)
        self.monitor = detect_monitor_spec(self.parent_window)
        gs = self.gamescope_bin if self.gamescope_bin is not None else shutil.which("gamescope")
        sock = str(getattr(self.daemon, "sock_path", "") or "")
        argv, env_over, nested = build_big_picture_command(
            self.shell_bin,
            self.monitor,
            gamescope_bin=gs,
            socket_path=sock,
        )
        env = dict(os.environ if self._base_env is None else self._base_env)
        env.update(env_over)
        self.proc = self._popen(argv, env=env)
        self.nested = nested
        self._restored = False
        return self.proc, nested

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def restore_host_session(self) -> None:
        """Send the saved host session env back to mudosd after Big Picture exits."""
        if self._restored or not self.host_env or self.daemon is None:
            return
        self._restored = True
        self.daemon.call("session.hello", {"env": dict(self.host_env)}, lambda *_a: None)
