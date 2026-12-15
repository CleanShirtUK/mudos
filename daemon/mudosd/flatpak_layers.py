"""MangoHud for flatpak apps (emulators, flatpak games).

The performance overlay is MangoHud, a Vulkan layer. A flatpak app sees only
its runtime, not the host's MangoHud, so the overlay needs the
org.freedesktop.Platform.VulkanLayer.MangoHud extension, in the branch the
app's runtime asks for. The runtime's metadata names that branch, under
[Extension org.freedesktop.Platform.VulkanLayer] version=...; KDE runtimes
ask for their freedesktop base (KDE 6.10 and 6.11 both want 25.08).

Extensions marked no-autodownload are not pulled in with the app, and a
runtime that moves to a new base after an update wants a new branch: check
after every install and update.
"""
from __future__ import annotations

import configparser
import logging

from . import procutil

log = logging.getLogger("mudosd.flatpak_layers")

MANGOHUD = "org.freedesktop.Platform.VulkanLayer.MangoHud"
_SECTION = "Extension org.freedesktop.Platform.VulkanLayer"


def vulkan_layer_branch(metadata: str) -> str:
    """The VulkanLayer branch a runtime's metadata asks for; "" if none."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(metadata)
    except configparser.Error:
        return ""
    return parser.get(_SECTION, "version", fallback="").strip()


async def _runtime_branch(app: str) -> str:
    runtime = (await procutil.run(["flatpak", "info", "--user", "--show-runtime", app], timeout=30)).strip()
    if not runtime:
        return ""
    name, _arch, branch = (runtime.split("/") + ["", ""])[:3]
    meta = await procutil.run(["flatpak", "info", "--user", "--show-metadata", f"{name}//{branch}"], timeout=30)
    return vulkan_layer_branch(meta)


async def _installed(ref: str) -> bool:
    try:
        await procutil.run(["flatpak", "info", "--user", ref], timeout=30)
        return True
    except procutil.CommandError:
        return False


async def ensure_mangohud(*apps: str) -> None:
    """Install the MangoHud layer each app's runtime needs, if missing.
    Never fails the caller: without it the game runs, only without the overlay."""
    branches: set[str] = set()
    for app in apps:
        try:
            if branch := await _runtime_branch(app):
                branches.add(branch)
        except (procutil.CommandError, OSError) as err:
            log.info("no runtime for %s: %s", app, err)
    for branch in sorted(branches):
        ref = f"{MANGOHUD}//{branch}"
        try:
            if not await _installed(ref):
                log.info("installing %s for the performance overlay", ref)
                await procutil.run(["flatpak", "install", "--user", "--noninteractive", "-y",
                                    "flathub", ref], timeout=600)
        except (procutil.CommandError, OSError) as err:
            log.warning("%s not installed: %s", ref, err)


async def ensure_mangohud_all() -> None:
    """The layer for every installed flatpak app (after updates)."""
    try:
        out = await procutil.run(["flatpak", "list", "--user", "--app", "--columns=application"], timeout=60)
    except (procutil.CommandError, OSError):
        return
    await ensure_mangohud(*[line.strip() for line in out.splitlines() if line.strip()])
