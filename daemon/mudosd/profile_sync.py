"""Sync just the emulator choices, independently of a game's store saves."""
from __future__ import annotations

import json
import time

from . import emulator_settings as profiles, procutil


def checked(text, system):
    data = json.loads(text)
    choices = profiles.OPTIONS[system]
    if not isinstance(data, dict) or any(
        k not in choices or not isinstance(v, str) or v not in choices[k][3] for k, v in data.items()
    ):
        raise ValueError("Unknown emulator settings")
    return data


async def sync(cloud, game, upload):
    """Keep both copies on disagreement. An empty object is a synced reset."""
    home = cloud.home
    system = profiles.system_for(game)
    path = profiles.profile_path(cloud.ctx.paths, game["id"])
    baseline = home.config.parent / "profiles" / path.name
    local = checked(path.read_text(), system) if path.exists() else None
    previous = checked(baseline.read_text(), system) if baseline.exists() else None
    if upload and (local is None or local == previous):
        return
    folder = home.settings()["folder"].rstrip("/")
    remote = f"home:{folder}/profiles/{path.name}"
    command = [home._rclone_bin(), "--config", str(home.rclone_conf), "--user-agent", "mudos",
               "--retries", "1", "--low-level-retries", "1"]
    try:
        text = await procutil.run([*command, "cat", remote, "--count", "8193"], timeout=10)
        if len(text.encode()) > 8192:
            raise ValueError("Oversized profile")
        other = checked(text, system)
    except procutil.CommandError as err:
        if err.code not in (3, 4):  # rclone directory/file missing
            raise
        other = None
    if other == local:
        if local is None:
            return
    elif other is not None and (local is None or local == previous):
        if upload:
            return  # fetch the new remote before next play
        if local is not None:
            cloud.snapshot(game["id"] + "-profile", [path])
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".download")
        tmp.write_text(json.dumps(other))
        tmp.replace(path)
        local = other
    elif other is None or other == previous:
        if not upload:
            return
        # Keep the previous remote even if another console just wrote it.
        backup = f"home:{folder}/profile-history/{time.time_ns()}"
        await procutil.run([*command, "copyto", str(path), remote, "--ignore-times",
                            "--backup-dir", backup], timeout=20)
    else:
        raise ValueError("Profiles changed on both consoles")
    baseline.parent.mkdir(parents=True, exist_ok=True)
    tmp = baseline.with_suffix(".tmp")
    tmp.write_text(json.dumps(local))
    tmp.replace(baseline)
