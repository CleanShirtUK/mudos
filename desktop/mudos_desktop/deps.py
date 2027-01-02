"""Desktop feature selection, dependency detection, and in-app tool/package installation."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BundledTool:
    id: str
    name: str
    description: str
    url: str
    sha256: str
    dest_rel: str          # relative to libexec root (e.g. "bin/legendary")
    archive_kind: str = "" # "", "targz", "tarxz", "zip", "zip_dir", "mako_pkg"
    archive_member: str = ""
    executable: bool = True
    # Shipped in this checkout instead of downloaded (relative to the
    # repository root, or to the installed lib dir): url/sha256 stay empty.
    local_source: str = ""
    sha512: str = ""       # optional alternative to sha256 (e.g. nexus-backend)
    symlink_rel: str = ""  # optional symlink created inside libexec root
    check_files: tuple[str, ...] = ()  # optional absolute/user paths that satisfy installation


@dataclass(frozen=True)
class SystemPackage:
    id: str
    name: str
    description: str
    pacman: str
    dnf: str
    apt: str
    check_bins: tuple[str, ...] = ()
    check_files: tuple[str, ...] = ()
    check_flatpak: str = ""
    check_modules: tuple[str, ...] = ()   # Python modules this package provides
    # On Arch, a package only the AUR has: never in the pacman -S line (one
    # unknown name aborts the whole transaction: P2-40), but a manual note.
    aur: str = ""


@dataclass(frozen=True)
class FeatureSpec:
    id: str
    title: str
    subtitle: str
    default_enabled: bool
    bundled: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()


BUNDLED_TOOLS: dict[str, BundledTool] = {
    "aurelia": BundledTool(
        id="aurelia",
        name="Aurelia",
        description="Lightweight Steam CLI/daemon (QR sign-in, owned library, and Steam achievements)",
        url="https://github.com/Drackrath/Aurelia/releases/download/v0.5.8/aurelia_linux_x86_64",
        sha256="86fd987f57b95bd9ad3ca3edd4235074e29995483e8597de3e48a5ab6ab53ba9",
        dest_rel="bin/aurelia",
    ),
    "legendary": BundledTool(
        id="legendary",
        name="Legendary",
        description="Open-source Epic Games Store CLI (sign-in, library, downloads, launches)",
        url="https://github.com/derrod/legendary/releases/download/0.21.1/legendary_linux_x64",
        sha256="dbed33bbe96031e65858233e4badf0a1d401bb6cb0cc995d1237cf3a0c826a45",
        dest_rel="bin/legendary",
    ),
    "gogdl": BundledTool(
        id="gogdl",
        name="gogdl",
        description="Heroic's GOG downloader & launcher CLI",
        url="https://github.com/Heroic-Games-Launcher/heroic-gogdl/releases/download/v1.4.1/gogdl_linux_x86_64",
        sha256="685d550ee0ccc509e368da375822a44226206ffe39c5ed1bb8967014aab3dd2c",
        dest_rel="bin/gogdl",
    ),
    "comet": BundledTool(
        id="comet",
        name="Comet (GOG Galaxy Bridge)",
        description="Enables GOG Galaxy achievements & stats",
        url="https://github.com/imLinguin/comet/releases/download/v0.4.1/comet-x86_64-unknown-linux-gnu",
        sha256="868dd0b510f2c1c63a524b8e0466dd92bb2aecdb697217a690bf9effd04d3a5a",
        dest_rel="bin/comet",
    ),
    "comet_galaxy": BundledTool(
        id="comet_galaxy",
        name="Comet Galaxy Service",
        description="Windows stub service paired with Comet for GOG achievements",
        url="https://github.com/imLinguin/comet/releases/download/v0.4.1/dummy-service.zip",
        sha256="e89e837fb33d11e4757fe4ff46255ea35d95e1ed32750ef804a28bee8ef7de53",
        dest_rel="comet/GalaxyCommunication.exe",
        archive_kind="zip",
        archive_member="GalaxyCommunication.exe",
        executable=False,
    ),
    # Pinned exactly as install.sh pins them for the console (P1-20).
    "optima_cli": BundledTool(
        id="optima_cli",
        name="optima-cli",
        description="Ubisoft Connect CLI: sign-in, ownership-backed library and CDN downloads",
        url="https://github.com/Starkka15/Optima/releases/download/v0.4.0/optima-cli-linux-x86_64",
        sha256="76b9ccbd15d47a7e4337723c86e9c04fa5e389d9ae51b94d9ac843e9c08aa952",
        dest_rel="bin/optima-cli",
    ),
    "maxima_cli": BundledTool(
        id="maxima_cli",
        name="maxima-cli",
        description="EA app CLI: sign-in, EA Play library, CDN downloads and game launch",
        url="https://github.com/Starkka15/Maxima/releases/download/v0.14.4/maxima-cli-linux-x86_64",
        sha256="46a467cd0ad4d01eb401ec7c6e6ef159865f396c9e631b1388233ed8090e2aaf",
        dest_rel="bin/maxima-cli",
    ),
    "maxima_bootstrap": BundledTool(
        id="maxima_bootstrap",
        name="maxima-bootstrap",
        description="Mudos's launch shim maxima-cli runs EA games through (umu-run)",
        url="",
        sha256="",
        dest_rel="bin/maxima-bootstrap",
        local_source="system/lib/mudos-maxima-bootstrap",
    ),
    "maxima_umu_run": BundledTool(
        id="maxima_umu_run",
        name="maxima-umu-run",
        description="Mudos's umu-run wrapper for maxima-cli (skips repeat registry imports)",
        url="",
        sha256="",
        dest_rel="bin/maxima-umu-run",
        local_source="system/lib/mudos-maxima-umu-run",
    ),
    "xodus_cli": BundledTool(
        id="xodus_cli",
        name="xodus-cli",
        description="Xbox PC / Game Pass GDK/MSIXVC downloader & launcher CLI (nexus-backend 0.2.16)",
        url="https://github.com/domsvoboda/nexus-backend/releases/download/backend-v0.2.16/xodus-nexus-backend-0.2.16-linux-x86_64.tar.xz",
        sha256="",
        sha512="6010c0ffbc3b56768119981a39485af9aa6932e0837e0140f4ce754467f6eecaa09907efeaa8142be1d405108319b14cb8d4d80f67b2b43ee0126feda9a21473",
        dest_rel="bin/xodus-cli",
        archive_kind="tarxz",
        archive_member="xodus-cli",
    ),
    "xodus_service": BundledTool(
        id="xodus_service",
        name="xodus-service",
        description="Xbox PC / Game Pass runtime service daemon (nexus-backend 0.2.16)",
        url="https://github.com/domsvoboda/nexus-backend/releases/download/backend-v0.2.16/xodus-nexus-backend-0.2.16-linux-x86_64.tar.xz",
        sha256="",
        sha512="6010c0ffbc3b56768119981a39485af9aa6932e0837e0140f4ce754467f6eecaa09907efeaa8142be1d405108319b14cb8d4d80f67b2b43ee0126feda9a21473",
        dest_rel="bin/xodus-service",
        archive_kind="tarxz",
        archive_member="xodus-service",
    ),
    "nile": BundledTool(
        id="nile",
        name="Nile",
        description="Amazon Games / Prime Gaming CLI (v1.2.0)",
        url="https://github.com/imLinguin/nile/releases/download/v1.2.0/nile_linux_x86_64",
        sha256="d73519514df9d52c50c6feec629373cc3a0d9504e087b6c7372a8ca8a95e7bfe",
        dest_rel="bin/nile",
    ),
    "butler": BundledTool(
        id="butler",
        name="Butler",
        description="itch.io download, patching, and install CLI",
        url="https://broth.itch.zone/butler/linux-amd64-head/14520a9ce53420f46d9f79860c166aefe7f7b47a/archive/default",
        sha256="847dca3f2723541fb44e30664026d8ab7c0a0589f7e1d15b0f021abc09277c1f",
        dest_rel="butler/butler",
        archive_kind="zip_dir",
        archive_member="butler",
        symlink_rel="bin/butler",
    ),
    "orbis": BundledTool(
        id="orbis",
        name="Orbis CLI",
        description="PlayStation 4 .pkg / FPKG unpacker AppImage (v0.6.0)",
        url="https://github.com/Antti/orbis/releases/download/v0.6.0/orbis-cli-0.6.0-linux-x86_64.AppImage",
        sha256="698328815d4ffc3395bb4364b65095598c06bef34d900ac4bfe5b30fd77efbdd",
        dest_rel="bin/orbis",
    ),
    "mako_renderer": BundledTool(
        id="mako_renderer",
        name="MAKO Renderer",
        description="Post-processing Vulkan layer (frame generation, scaling, Anti-Lag, and vkBasalt shaders)",
        url="https://github.com/eugeniosegala/MAKO/releases/download/render-v5.9.0/mako-renderer-bin-5.9.0-1-x86_64.pkg.tar.zst",
        sha256="69ca7532cfc08ffe181a0310ae324d7cbf292c92529749cc525f8284aa7f3d59",
        dest_rel="mako-render/.version",
        archive_kind="mako_pkg",
        executable=False,
        check_files=(
            "/usr/share/vulkan/implicit_layer.d/VkLayer_MAKO_render.json",
            "~/.local/share/vulkan/implicit_layer.d/VkLayer_MAKO_render.json",
        ),
    ),
    "ludusavi": BundledTool(
        id="ludusavi",
        name="Ludusavi",
        description="Finds & backs up PC game saves using PCGamingWiki's manifest",
        url="https://github.com/mtkennerly/ludusavi/releases/download/v0.31.0/ludusavi-v0.31.0-linux.tar.gz",
        sha256="7322ff45d41eae7ae064a80d8c9ecccc5b8fb6fc090a603a66369cd4b054068d",
        dest_rel="bin/ludusavi",
        archive_kind="targz",
        archive_member="ludusavi",
    ),
}

SYSTEM_PACKAGES: dict[str, SystemPackage] = {
    "steam": SystemPackage(
        id="steam",
        name="Steam Client",
        description="Native Linux Steam client for discovering and launching Steam games",
        pacman="steam",
        dnf="steam",
        apt="steam-installer",
        check_bins=("steam",),
        check_files=(
            "~/.local/share/Steam/steamapps",
            "~/.steam/steam/steamapps",
            "~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps",
        ),
        check_flatpak="com.valvesoftware.Steam",
    ),
    "umu-launcher": SystemPackage(
        id="umu-launcher",
        name="umu-launcher",
        description="Runs Windows games from Epic Games & GOG with GE-Proton & protonfixes",
        pacman="umu-launcher",
        dnf="umu-launcher",
        apt="",
        check_bins=("umu-run",),
    ),
    "retroarch": SystemPackage(
        id="retroarch",
        name="RetroArch",
        description="Multi-system emulator backend for local ROMs and RomM games",
        pacman="retroarch",
        dnf="retroarch",
        apt="retroarch",
        check_bins=("retroarch",),
        check_flatpak="org.libretro.RetroArch",
    ),
    "lsfg-vk": SystemPackage(
        id="lsfg-vk",
        name="lsfg-vk",
        description="Lossless Scaling Vulkan frame generation implicit layer",
        pacman="lsfg-vk",
        dnf="",
        apt="",
        check_files=(
            "/usr/share/vulkan/implicit_layer.d/VkLayer_LSFGVK_frame_generation.json",
            "/etc/vulkan/implicit_layer.d/VkLayer_LSFGVK_frame_generation.json",
            "~/.local/share/vulkan/implicit_layer.d/VkLayer_LSFGVK_frame_generation.json",
        ),
    ),
    "archiso": SystemPackage(
        id="archiso",
        name="archiso",
        description="Builds local bootable Mudos OS ISOs (PC, BC-250, Handheld) on Arch/CachyOS",
        pacman="archiso",
        dnf="",
        apt="",
        check_bins=("mkarchiso",),
    ),
    "mangohud": SystemPackage(
        id="mangohud",
        name="MangoHud",
        description="In-game FPS and hardware telemetry performance overlay",
        pacman="mangohud",
        dnf="mangohud",
        apt="mangohud",
        check_bins=("mangohud",),
    ),
    "rclone": SystemPackage(
        id="rclone",
        name="rclone",
        description="Syncs Ludusavi game save backups over SFTP to your home server",
        pacman="rclone",
        dnf="rclone",
        apt="rclone",
        check_bins=("rclone",),
    ),
    "xodus": SystemPackage(
        id="xodus",
        name="Xodus CLI (xodus-gaming/xodus)",
        description="Xbox PC / Game Pass GDK/MSIXVC downloader & runtime (build from source via cargo or AUR xodus-git)",
        pacman="",
        aur="xodus-git",
        dnf="",
        apt="",
        check_bins=("xodus-cli",),
    ),
    "cryptography": SystemPackage(
        id="cryptography",
        name="Python cryptography",
        description="Encrypts the accounts the USB creator puts on a stick (AES-256-GCM with your PIN)",
        pacman="python-cryptography",
        dnf="python3-cryptography",
        apt="python3-cryptography",
        check_modules=("cryptography",),
    ),
    "xvfb": SystemPackage(
        id="xvfb",
        name="Xvfb",
        description="Invisible display Battle.net installs its games on, in the background",
        pacman="xorg-server-xvfb",
        dnf="xorg-x11-server-Xvfb",
        apt="xvfb",
        check_bins=("Xvfb",),
    ),
    "xdotool": SystemPackage(
        id="xdotool",
        name="xdotool",
        description="Confirms Battle.net's install dialog on that invisible display",
        pacman="xdotool",
        dnf="xdotool",
        apt="xdotool",
        check_bins=("xdotool",),
    ),
    "curl": SystemPackage(
        id="curl",
        name="curl",
        description="Downloads the Ubisoft Connect and Battle.net Windows clients",
        pacman="curl",
        dnf="curl",
        apt="curl",
        check_bins=("curl",),
    ),
    "webkit": SystemPackage(
        id="webkit",
        name="WebKitGTK 6",
        description="Shows Microsoft's sign-in page for Xbox / Game Pass (and Epic, GOG) inside Mudos",
        pacman="webkitgtk-6.0",
        dnf="webkitgtk6.0",
        apt="gir1.2-webkit-6.0",
        check_files=("/usr/lib/girepository-1.0/WebKit-6.0.typelib",
                     "/usr/lib64/girepository-1.0/WebKit-6.0.typelib",
                     "/usr/lib/x86_64-linux-gnu/girepository-1.0/WebKit-6.0.typelib"),
    ),
    "qrencode": SystemPackage(
        id="qrencode",
        name="qrencode",
        description="Renders QR codes for Steam and companion mobile sign-in dialogs",
        pacman="qrencode",
        dnf="qrencode",
        apt="qrencode",
        check_bins=("qrencode",),
    ),
    "waydroid": SystemPackage(
        id="waydroid",
        name="Waydroid",
        description="Android container runtime for installing and launching Android apps (APK / XAPK)",
        pacman="waydroid",
        dnf="waydroid",
        apt="waydroid",
        check_bins=("waydroid",),
    ),
    "gamescope": SystemPackage(
        id="gamescope",
        name="gamescope (optional)",
        description="Nested Wayland compositor so Big Picture Mode keeps launched games and the Guide overlay in one window",
        pacman="gamescope",
        dnf="gamescope",
        apt="gamescope",
        check_bins=("gamescope",),
    ),
    "aurelia": SystemPackage(
        id="aurelia",
        name="Aurelia (optional, AUR)",
        description="Hybrid Steam QR sign-in for owned uninstalled games and Steam achievements without a Web API key",
        pacman="",
        aur="aurelia-bin",
        dnf="",
        apt="",
        check_bins=("aurelia",),
    ),
}

FEATURES: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        id="steam",
        title="Desktop Steam",
        subtitle="Auto-detect installed Steam games across all drives + Aurelia QR sign-in and achievements",
        default_enabled=True,
        bundled=("aurelia",),
        packages=("steam", "qrencode"),
    ),
    FeatureSpec(
        id="epic",
        title="Epic Games Store",
        subtitle="Browse, install, and launch Epic games directly via Legendary and GE-Proton",
        default_enabled=True,
        bundled=("legendary",),
        packages=("umu-launcher",),
    ),
    FeatureSpec(
        id="gog",
        title="GOG",
        subtitle="DRM-free GOG installs via gogdl with Comet achievements and GE-Proton",
        default_enabled=True,
        bundled=("gogdl", "comet", "comet_galaxy"),
        packages=("umu-launcher",),
    ),
    FeatureSpec(
        id="itchio",
        title="itch.io",
        subtitle="DRM-free indie games and Butler installs from itch.io",
        default_enabled=False,
        bundled=("butler",),
        packages=("umu-launcher", "webkit"),
    ),
    FeatureSpec(
        id="amazon",
        title="Amazon Games",
        subtitle="Prime Gaming &amp; Amazon Games library via Nile and GE-Proton",
        default_enabled=False,
        bundled=("nile",),
        packages=("umu-launcher", "webkit"),
    ),
    FeatureSpec(
        id="xodus",
        title="Xbox / Game Pass",
        subtitle="Modern GDK / MSIXVC Xbox PC &amp; Game Pass games via xodus-cli, xgameruntime, and Proton-XO",
        default_enabled=False,
        bundled=("xodus_cli", "xodus_service"),
        packages=("umu-launcher", "webkit"),
    ),
    FeatureSpec(
        id="ea",
        title="EA app",
        subtitle="Your EA and EA Play library via maxima-cli and GE-Proton (no EA app needed)",
        default_enabled=False,
        bundled=("maxima_cli", "maxima_bootstrap", "maxima_umu_run"),
        packages=("umu-launcher", "webkit"),
    ),
    FeatureSpec(
        id="ubisoft",
        title="Ubisoft Connect",
        subtitle="Your Ubisoft library via optima-cli; the Ubisoft Connect app signs in once",
        default_enabled=False,
        bundled=("optima_cli",),
        packages=("umu-launcher", "curl"),
    ),
    FeatureSpec(
        id="battlenet",
        title="Battle.net",
        subtitle="Your Battle.net games through the Battle.net app, installed in the background",
        default_enabled=False,
        packages=("umu-launcher", "curl", "xvfb", "xdotool", "webkit"),
    ),
    FeatureSpec(
        id="emulation",
        title="Emulation &amp; RomM",
        subtitle="Play local ROMs or connect a self-hosted RomM server with RetroAchievements and PS4 .pkg support",
        default_enabled=True,
        bundled=("orbis",),
        packages=("retroarch",),
    ),
    FeatureSpec(
        id="lsfg",
        title="Post-processing (MAKO &amp; LSFG-VK)",
        subtitle="MAKO frame generation, scaling, Anti-Lag, and ReShade shaders (with lsfg-vk fallback)",
        default_enabled=True,
        bundled=("mako_renderer",),
        packages=("lsfg-vk",),
    ),
    FeatureSpec(
        id="big_picture",
        title="Big Picture Mode (Nested Compositor)",
        subtitle="Runs Big Picture and launched games inside one nested gamescope window",
        default_enabled=True,
        packages=("gamescope",),
    ),
    FeatureSpec(
        id="android",
        title="Android Apps (Waydroid)",
        subtitle="Install and run Android TV apps, APKs, and XAPKs via Waydroid",
        default_enabled=False,
        packages=("waydroid",),
    ),
    FeatureSpec(
        id="mangohud",
        title="Performance Overlay (MangoHud)",
        subtitle="5-level FPS, frametime, CPU/GPU temp, and clock speed overlay",
        default_enabled=True,
        packages=("mangohud",),
    ),
    FeatureSpec(
        id="homesaves",
        title="Home Server Save Backups",
        subtitle="Automatically back up PC and emulator saves to your NAS/server over SFTP",
        default_enabled=False,
        bundled=("ludusavi",),
        packages=("rclone",),
    ),
    FeatureSpec(
        id="usb_accounts",
        title="Pre-Seed Accounts on USB Sticks",
        subtitle="Sign a new console in to your stores from here: the USB creator encrypts the sign-ins with a PIN",
        default_enabled=True,
        # EA and Ubisoft sign in through their CLIs in the staging daemon too.
        bundled=("maxima_cli", "maxima_bootstrap", "optima_cli"),
        packages=("cryptography", "webkit"),
    ),
    FeatureSpec(
        id="iso_builder",
        title="Local OS ISO Builder",
        subtitle="Build bootable Mudos OS (PC, BC-250, Handheld) ISOs locally on Arch/CachyOS",
        default_enabled=False,
        packages=("archiso",),
    ),
)

FEATURES_BY_ID: dict[str, FeatureSpec] = {f.id: f for f in FEATURES}


def user_libexec_dir() -> Path:
    """User-writable libexec root where bundled desktop tools are stored."""
    if env := os.environ.get("MUDOS_LIBEXEC"):
        p = Path(env)
        if os.access(p, os.W_OK) or not p.exists():
            return p
    return Path.home() / ".local/lib/mudos"


def _libexec_search_dirs() -> list[Path]:
    dirs: list[Path] = []
    if env := os.environ.get("MUDOS_LIBEXEC"):
        dirs.append(Path(env))
    dirs.extend([Path.home() / ".local/lib/mudos", Path("/usr/lib/mudos")])
    return dirs


def _local_source(spec: BundledTool) -> Path | None:
    """A tool this repository checkout ships, e.g. maxima-bootstrap
    (install-desktop.sh installs it with the app, downloads or not)."""
    if not spec.local_source:
        return None
    cand = Path(__file__).resolve().parents[2] / spec.local_source
    return cand if cand.is_file() else None


def is_bundled_installed(tool_id: str) -> bool:
    spec = BUNDLED_TOOLS[tool_id]
    for raw in spec.check_files:
        if Path(raw).expanduser().exists():
            return True
    for root in _libexec_search_dirs():
        dest = root / spec.dest_rel
        if dest.is_file() and (not spec.executable or os.access(dest, os.X_OK)):
            return True
    return bool(spec.executable and spec.dest_rel.startswith("bin/") and shutil.which(Path(spec.dest_rel).name))


def find_tool(name: str) -> str:
    """A tool on $PATH, or in Mudos's own tool folders (install.sh and
    install-desktop.sh put xodus-cli in <prefix>/lib/mudos/bin, not on $PATH)."""
    if found := shutil.which(name):
        return found
    for root in _libexec_search_dirs():
        exe = root / "bin" / name
        if exe.is_file() and os.access(exe, os.X_OK):
            return str(exe)
    return ""


def is_package_installed(pkg_id: str) -> bool:
    spec = SYSTEM_PACKAGES[pkg_id]
    for b in spec.check_bins:
        if find_tool(b):
            return True
    for raw in spec.check_files:
        if Path(raw).expanduser().exists():
            return True
    for mod in spec.check_modules:
        if importlib.util.find_spec(mod) is not None:
            return True
    return bool(spec.check_flatpak) and flatpak_installed(spec.check_flatpak)


# flatpak info answers, kept for a moment: one refresh of the install step
# asked about the same app for every feature, each a 0.2-0.4 s process on
# GTK's thread (P2-35). forget_installed() after installing anything.
_FLATPAK_SEEN: dict[str, tuple[float, bool]] = {}
FLATPAK_CACHE_SECONDS = 30.0


def flatpak_installed(app_id: str) -> bool:
    hit = _FLATPAK_SEEN.get(app_id)
    if hit and time.monotonic() - hit[0] < FLATPAK_CACHE_SECONDS:
        return hit[1]
    found = False
    if shutil.which("flatpak"):
        try:
            found = subprocess.run(["flatpak", "info", app_id], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, check=False, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            found = False
    _FLATPAK_SEEN[app_id] = (time.monotonic(), found)
    return found


def forget_installed() -> None:
    """After an install: the next check asks flatpak again."""
    _FLATPAK_SEEN.clear()


def requirements_for_features(selected_ids: set[str]) -> tuple[list[str], list[str]]:
    """Return deduplicated ordered `(bundled_ids, package_ids)` needed for selected features."""
    bundled: list[str] = []
    packages: list[str] = []
    for feat in FEATURES:
        if feat.id not in selected_ids:
            continue
        for b in feat.bundled:
            if b not in bundled:
                bundled.append(b)
        for p in feat.packages:
            if p not in packages:
                packages.append(p)
    return bundled, packages


def missing_for_features(selected_ids: set[str]) -> tuple[list[str], list[str]]:
    """Return `(missing_bundled_ids, missing_package_ids)` for the selected features."""
    bundled, packages = requirements_for_features(selected_ids)
    return (
        [b for b in bundled if not is_bundled_installed(b)],
        [p for p in packages if not is_package_installed(p)],
    )


def feature_missing_names(feat_id: str) -> list[str]:
    """Human-readable names of missing tools/packages for one feature."""
    miss_b, miss_p = missing_for_features({feat_id})
    out = [BUNDLED_TOOLS[b].name for b in miss_b if b != "comet_galaxy"]
    out.extend(SYSTEM_PACKAGES[p].name for p in miss_p)
    return out


def detect_package_manager() -> str:
    """Detect host package manager: 'pacman', 'dnf', 'apt', 'zypper', 'rpm-ostree', or ''."""
    for pm, exe in (
        ("pacman", "pacman"),
        ("rpm-ostree", "rpm-ostree"),
        ("dnf", "dnf"),
        ("apt", "apt-get"),
        ("zypper", "zypper"),
    ):
        if shutil.which(exe):
            return pm
    return ""


def package_install_command(package_ids: list[str], *, for_pkexec: bool = False) -> tuple[list[str], str]:
    """Return `(argv, shell_display_cmd)` to install the given system package IDs across Linux distros."""
    pm = detect_package_manager()
    names: list[str] = []
    manual_notes: list[str] = []
    for pid in package_ids:
        spec = SYSTEM_PACKAGES[pid]
        attr = "dnf" if pm in ("dnf", "rpm-ostree", "zypper") else (pm or "pacman")
        pkg = getattr(spec, attr, "")
        if pkg:
            if pkg not in names:
                names.append(pkg)
                if pm == "pacman" and pid == "mangohud":
                    names.append("lib32-mangohud")
        else:
            if pid == "umu-launcher":
                manual_notes.append("umu-launcher (install latest release from github.com/Open-Wine-Components/umu-launcher)")
            elif pid == "lsfg-vk":
                manual_notes.append("lsfg-vk (install latest release from github.com/PancakeTAS/lsfg-vk)")
            elif pid == "archiso":
                manual_notes.append("archiso (Arch/CachyOS only)")
            elif spec.aur and pm == "pacman":
                manual_notes.append(f"{spec.aur} (from the AUR, e.g. paru -S {spec.aur})")
            elif spec.aur:
                manual_notes.append(f"{spec.name} (build it from source with cargo)")

    if not names:
        note = "; ".join(manual_notes) if manual_notes else "no native packages required"
        return [], f"# Manual install needed on this distro: {note}"

    if pm == "pacman":
        base = ["pacman", "-S", "--needed", "--noconfirm", *names]
        pretty = "sudo pacman -S --needed " + " ".join(names)
    elif pm == "dnf":
        base = ["dnf", "install", "-y", *names]
        pretty = "sudo dnf install -y " + " ".join(names)
        if "steam" in names:
            pretty += "  # (requires RPM Fusion nonfree repo)"
    elif pm == "rpm-ostree":
        base = ["rpm-ostree", "install", "--idempotent", *names]
        pretty = "rpm-ostree install " + " ".join(names)
    elif pm == "zypper":
        base = ["zypper", "--non-interactive", "install", *names]
        pretty = "sudo zypper install -y " + " ".join(names)
    elif pm == "apt":
        base = ["env", "DEBIAN_FRONTEND=noninteractive", "sh", "-c",
                "apt-get update && apt-get install -y " + " ".join(names)]
        pretty = "sudo apt-get update && sudo apt-get install -y " + " ".join(names)
    else:
        return [], "# Install via your distribution's package manager or Flatpak: " + " ".join(names)

    if manual_notes:
        pretty += "  # Also install manually: " + "; ".join(manual_notes)

    if for_pkexec:
        pkexec = shutil.which("pkexec")
        argv = ([pkexec] if pkexec and os.geteuid() != 0 else []) + base
        return argv, pretty
    return (["sudo", *base] if pm != "rpm-ostree" else base), pretty


def _extract_mako_user_pkg(pkg_path: Path, lib_root: Path) -> Path:
    """Extract MAKO Renderer `.pkg.tar.zst` user-locally and rewrite layer manifest paths."""
    mako_lib = lib_root / "mako-render"
    share_root = Path.home() / ".local" / "share"
    mako_share = share_root / "mako-render"
    layer_dir = share_root / "vulkan" / "implicit_layer.d"
    with tempfile.TemporaryDirectory(prefix="mudos-mako-x-") as work:
        extracted = Path(work) / "x"
        extracted.mkdir(parents=True, exist_ok=True)
        if shutil.which("bsdtar"):
            subprocess.run(["bsdtar", "-xf", str(pkg_path), "-C", str(extracted)], check=True)
        else:
            subprocess.run(["tar", "--zstd", "-xf", str(pkg_path), "-C", str(extracted)], check=True)
        shutil.rmtree(mako_lib, ignore_errors=True)
        shutil.rmtree(mako_share, ignore_errors=True)
        mako_lib.mkdir(parents=True, exist_ok=True)
        mako_share.mkdir(parents=True, exist_ok=True)
        layer_dir.mkdir(parents=True, exist_ok=True)
        if (extracted / "usr/lib").is_dir():
            shutil.copytree(extracted / "usr/lib", mako_lib / "lib", symlinks=True)
        if (extracted / "usr/lib32").is_dir():
            shutil.copytree(extracted / "usr/lib32", mako_lib / "lib32", symlinks=True)
        if (extracted / "usr/share/mako-render").is_dir():
            shutil.copytree(extracted / "usr/share/mako-render", mako_share, symlinks=True)
        if (extracted / "usr/share/vulkan/implicit_layer.d").is_dir():
            shutil.copytree(extracted / "usr/share/vulkan/implicit_layer.d", layer_dir, symlinks=True, dirs_exist_ok=True)

    manifests = list(layer_dir.glob("*.json"))
    vk_dir = mako_share / "vulkan" / "vkbasalt.d"
    if vk_dir.is_dir():
        manifests.extend(vk_dir.glob("*.json"))
    for mf in manifests:
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        layer = data.get("layer")
        if not isinstance(layer, dict):
            continue
        lib_path = str(layer.get("library_path") or "")
        if not lib_path or lib_path.startswith("/"):
            continue
        arch = str(layer.get("library_arch") or "64")
        base = mako_lib / ("lib32" if arch == "32" else "lib")
        matches = list(base.rglob(Path(lib_path).name)) if base.is_dir() else []
        if matches:
            layer["library_path"] = str(matches[0])
            mf.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    stamp = mako_lib / ".version"
    stamp.write_text("5.9.0\n", encoding="utf-8")
    return stamp


def install_bundled_tool(
    tool_id: str,
    on_progress: Callable[[float, str], None] | None = None,
) -> Path:
    """Download, checksum-verify, and install one bundled tool into `~/.local/lib/mudos/`."""
    spec = BUNDLED_TOOLS[tool_id]
    lib_root = user_libexec_dir()
    dest = lib_root / spec.dest_rel
    dest.parent.mkdir(parents=True, exist_ok=True)

    if spec.local_source:
        src = _local_source(spec)
        if src is None:
            raise RuntimeError(f"{spec.name} is not in this Mudos copy; run desktop/install-desktop.sh again")
        tmp_dest = dest.with_suffix(dest.suffix + ".tmp")
        shutil.copyfile(src, tmp_dest)
        os.chmod(tmp_dest, 0o755 if spec.executable else 0o644)
        tmp_dest.replace(dest)
        if on_progress:
            on_progress(1.0, f"Installed {spec.name}")
        return dest

    if on_progress:
        on_progress(0.05, f"Downloading {spec.name}…")

    req = urllib.request.Request(spec.url, headers={"User-Agent": "mudos-desktop/1.0"})
    with tempfile.NamedTemporaryFile(prefix=f"mudos-{tool_id}-", delete=False) as tmp_fh:
        tmp_path = Path(tmp_fh.name)
    try:
        algo = "sha512" if spec.sha512 else "sha256"
        expected = spec.sha512 or spec.sha256
        h = hashlib.new(algo)
        with urllib.request.urlopen(req, timeout=120) as resp, tmp_path.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while chunk := resp.read(256 * 1024):
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if on_progress and total > 0:
                    on_progress(0.05 + 0.80 * min(1.0, done / total), f"Downloading {spec.name}…")

        if on_progress:
            on_progress(0.88, f"Verifying {algo.upper()} checksum for {spec.name}…")
        digest = h.hexdigest()
        if digest != expected:
            raise RuntimeError(
                f"{spec.name} checksum mismatch (got {digest[:12]}…, expected {expected[:12]}…)"
            )

        if on_progress:
            on_progress(0.94, f"Installing {spec.name}…")

        if spec.archive_kind == "mako_pkg":
            result = _extract_mako_user_pkg(tmp_path, lib_root)
            if on_progress:
                on_progress(1.0, f"Installed {spec.name}")
            return result

        if spec.archive_kind == "zip_dir":
            target_dir = dest.parent
            shutil.rmtree(target_dir, ignore_errors=True)
            target_dir.mkdir(parents=True, exist_ok=True)
            resolved_dir = target_dir.resolve()
            with zipfile.ZipFile(tmp_path, "r") as zf:
                for info in zf.infolist():
                    mode = info.external_attr >> 16
                    if (mode & 0o170000) == 0o120000:
                        raise RuntimeError(f"Unsafe symlink in {spec.name} archive")
                    out_path = (resolved_dir / info.filename).resolve()
                    if not out_path.is_relative_to(resolved_dir):
                        raise RuntimeError(f"Unsafe path in {spec.name} archive")
                    if info.is_dir():
                        out_path.mkdir(parents=True, exist_ok=True)
                        continue
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, out_path.open("wb") as out:
                        shutil.copyfileobj(src, out)
            os.chmod(dest, 0o755 if spec.executable else 0o644)
            if spec.symlink_rel:
                link_path = lib_root / spec.symlink_rel
                link_path.parent.mkdir(parents=True, exist_ok=True)
                link_path.unlink(missing_ok=True)
                link_path.symlink_to(os.path.relpath(dest, link_path.parent))
            if on_progress:
                on_progress(1.0, f"Installed {spec.name}")
            return dest

        tmp_dest = dest.with_suffix(dest.suffix + ".tmp")
        if spec.archive_kind in ("targz", "tarxz"):
            tar_mode = "r:gz" if spec.archive_kind == "targz" else "r:xz"
            with tarfile.open(tmp_path, tar_mode) as tf:
                member = next(
                    (m for m in tf.getmembers() if Path(m.name).name == spec.archive_member),
                    None,
                )
                if not member:
                    raise RuntimeError(f"{spec.archive_member} not found in {spec.name} archive")
                extracted = tf.extractfile(member)
                if not extracted:
                    raise RuntimeError(f"Could not extract {spec.archive_member}")
                with tmp_dest.open("wb") as out:
                    shutil.copyfileobj(extracted, out)
        elif spec.archive_kind == "zip":
            with zipfile.ZipFile(tmp_path, "r") as zf:
                member_name = next(
                    (n for n in zf.namelist() if Path(n).name == spec.archive_member),
                    None,
                )
                if not member_name:
                    raise RuntimeError(f"{spec.archive_member} not found in {spec.name} zip")
                with zf.open(member_name) as src, tmp_dest.open("wb") as out:
                    shutil.copyfileobj(src, out)
        else:
            shutil.copyfile(tmp_path, tmp_dest)

        os.chmod(tmp_dest, 0o755 if spec.executable else 0o644)
        tmp_dest.replace(dest)
        if spec.symlink_rel:
            link_path = lib_root / spec.symlink_rel
            link_path.parent.mkdir(parents=True, exist_ok=True)
            link_path.unlink(missing_ok=True)
            link_path.symlink_to(os.path.relpath(dest, link_path.parent))
        if on_progress:
            on_progress(1.0, f"Installed {spec.name}")
        return dest
    finally:
        tmp_path.unlink(missing_ok=True)
