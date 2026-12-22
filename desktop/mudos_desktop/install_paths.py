"""Where this copy of Mudos Desktop keeps its own daemon and helpers.

The running install is searched first, so a stale `--user` install never
supplies the code or the root helper of a system one (P2-3): the USB writer
runs through pkexec, and one in `~/.local` is user-writable. Other locations
are only tried from a repository checkout.

Layouts:
  checkout   <repo>/desktop/mudos_desktop, <repo>/desktop/bin, <repo>/daemon
  installed  <prefix>/lib/mudos/desktop/mudos_desktop, <prefix>/lib/mudos/daemon,
             <prefix>/lib/mudos/mudos-usb-writer
"""

from __future__ import annotations

from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
SYSTEM_LIB = Path("/usr/lib/mudos")


def _package() -> Path:
    return PACKAGE


def running_from_checkout() -> bool:
    # Installs copy mudos_desktop but not desktop/bin.
    return (_package().parent / "bin" / "mudos-usb-writer").is_file()


def own_lib() -> Path:
    """The checkout's root, or the install's <prefix>/lib/mudos."""
    return _package().parents[1]


def lib_dirs() -> list[Path]:
    dirs = [own_lib()]
    if running_from_checkout():
        dirs.append(Path.home() / ".local/lib/mudos")
    dirs.append(SYSTEM_LIB)
    out: list[Path] = []
    for d in dirs:
        if d not in out:
            out.append(d)
    return out


def daemon_dirs() -> list[Path]:
    return [d / "daemon" for d in lib_dirs()]


def usb_writer() -> Path | None:
    candidates = []
    if running_from_checkout():
        candidates.append(_package().parent / "bin" / "mudos-usb-writer")
    candidates += [d / "mudos-usb-writer" for d in lib_dirs()]
    candidates.append(Path("/usr/bin/mudos-usb-writer"))
    for p in candidates:
        if p.is_file():
            return p
    return None


def add_daemon_to_path(module: str) -> None:
    """Put the first daemon directory holding mudosd/<module>.py on sys.path."""
    import sys
    for p in daemon_dirs():
        if (p / "mudosd" / f"{module}.py").is_file():
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))
            return
