"""Route console HTTP(S) requests to the shell's controller-driven browser."""

from __future__ import annotations

import logging
import os
import re
import shlex
import shutil
from pathlib import Path

from . import procutil

log = logging.getLogger(__name__)
DESKTOP_ID = "mudos-browser.desktop"


def url_spool(home: Path) -> Path:
    return home / ".cache/mudos/open-url"


def url_handler(home: Path) -> Path:
    # Keep the original path registered in existing Wine prefixes.
    path = home / ".local/share/mudos/open-url"
    spool = url_spool(home)
    script = (
        '#!/bin/sh\n'
        '# Hand a browser request to the console. OAuth URLs may contain secrets.\n'
        'case "${1:-}" in [Hh][Tt][Tt][Pp]://*|[Hh][Tt][Tt][Pp][Ss]://*) ;; *) exit 1 ;; esac\n'
        'umask 077\n'
        f'd={shlex.quote(str(spool))}\n'
        'mkdir -p "$d" && chmod 700 "$d" || exit 1\n'
        'f=$(mktemp "$d/.pending.XXXXXXXX") || exit 1\n'
        'trap \'rm -f "$f"\' EXIT\n'
        'printf "game=%s\\n%s\\n" "${MUDOS_GAME_ID:-}" "$1" > "$f" && '
        'mv "$f" "$d/$(date +%s%N)-${f##*.}.url"\n'
    )
    if not path.exists() or path.read_text() != script:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(script)
    path.chmod(0o755)
    return path


async def register_default(home: Path, handler: Path) -> None:
    """Set the console user's native HTTP/HTTPS handler (xdg-open, GIO, Wine)."""
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    desktop = data / "applications" / DESKTOP_ID
    desktop.parent.mkdir(parents=True, exist_ok=True)
    config.mkdir(parents=True, exist_ok=True)
    # The installed command has a stable, space-free path, so even xdg-open's
    # generic desktop parser (which splits on whitespace) can invoke it. A
    # developer running the service from source may use the per-user script.
    executable = str(handler)
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", executable):
        executable = (executable.replace("\\", "\\\\\\\\").replace('"', '\\\\"')
                      .replace("$", "\\\\$").replace("`", "\\\\`").replace("%", "%%"))
        executable = f'/bin/sh "{executable}"'
    desktop.write_text("[Desktop Entry]\nType=Application\nName=Mudos Browser\n"
                       f"Exec={executable} %u\n"
                       "NoDisplay=true\nTerminal=false\n"
                       "MimeType=x-scheme-handler/http;x-scheme-handler/https;\n")
    if not shutil.which("xdg-mime"):
        log.warning("xdg-mime is unavailable; applications can still use the browser command")
        return
    try:
        await procutil.run(["xdg-mime", "default", DESKTOP_ID, "x-scheme-handler/http", "x-scheme-handler/https"],
                           env={"XDG_DATA_HOME": str(data), "XDG_CONFIG_HOME": str(config),
                                "XDG_CURRENT_DESKTOP": "X-Generic"}, timeout=10)
    except (OSError, procutil.CommandError) as err:
        log.warning("Could not register the console browser: %s", err)
