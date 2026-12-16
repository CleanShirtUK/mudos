"""Mudos OS build catalog & GitHub Releases ISO downloader with SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import iso_cache_dir
from .cancel import Cancelled

GITHUB_RELEASES_API = "https://api.github.com/repos/CleanShirtUK/mudos/releases?per_page=25"

CHANNELS: list[tuple[str, str]] = [
    ("Main (Stable)", "main"),
    ("Dev (Pre-release)", "dev"),
]


@dataclass(frozen=True)
class BuildSpec:
    id: str
    name: str
    tagline: str
    description: str
    asset_prefix: str


BUILDS: list[BuildSpec] = [
    BuildSpec(
        id="pc",
        name="Standard PC Build",
        tagline="Generic x86_64 PCs · AMD, Intel & NVIDIA",
        description="Full CachyOS-based Mudos console distribution with Gamescope, Limine/Snapper rollback snapshots, "
                    "and automatic GPU driver setup for living-room PCs.",
        asset_prefix="mudos-pc-",
    ),
    BuildSpec(
        id="bc250",
        name="ASRock BC-250 Build",
        tagline="BC-250 Kernel · CU Unlock · SMU OC · Fan Curve · MemCfg",
        description="Purpose-built for ASRock BC-250 hardware: automates CU unlock & stress testing, CPU/GPU SMU "
                    "overclocking & validation, adaptive nct6686 fan curve, TTM memory config, and native tuning UI.",
        asset_prefix="mudos-bc250-",
    ),
    BuildSpec(
        id="handheld",
        name="Handheld Build (Steam Deck)",
        tagline="Steam Deck LCD/OLED · InputPlumber · Touch UI · TDP Controls",
        description="CachyOS handheld build tailored for Steam Deck with Jupiter hardware support, InputPlumber "
                    "(no Lizard Mode traps), scx_lavd scheduler, full touch screen support, and TDP/brightness sliders.",
        asset_prefix="mudos-handheld-",
    ),
]


def _matches_channel(rel: dict, channel: str) -> bool:
    if rel.get("draft"):
        return False
    if not str(rel.get("tag_name") or "").startswith("v"):
        return False   # bc250-repo: the BC-250 package repository, not a release
    is_pre = bool(rel.get("prerelease"))
    target = str(rel.get("target_commitish") or "").strip().lower()
    tag = str(rel.get("tag_name") or "").strip().lower()
    if channel == "dev":
        return is_pre or target == "dev" or "-dev" in tag
    # Default: main (stable)
    return (not is_pre) and target != "dev" and ("-dev" not in tag)


def fetch_latest_iso_asset(build_id: str, channel: str = "main") -> dict | None:
    """Query GitHub Releases for the latest ISO asset matching `build_id` on `channel` ('main' or 'dev')."""
    spec = next((b for b in BUILDS if b.id == build_id), None)
    if not spec:
        return None
    req = urllib.request.Request(
        GITHUB_RELEASES_API,
        headers={"User-Agent": "mudos", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            releases = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, OSError, ValueError):
        return None

    if isinstance(releases, dict):
        releases = [releases]
    if not isinstance(releases, list):
        return None

    for rel in releases:
        if not isinstance(rel, dict) or not _matches_channel(rel, channel):
            continue
        assets = rel.get("assets") or []
        iso = next((a for a in assets if str(a.get("name", "")).startswith(spec.asset_prefix)
                    and str(a.get("name", "")).endswith(".iso")), None)
        if not iso:
            continue
        sha_asset = next((a for a in assets if a.get("name") == iso["name"] + ".sha256"), None)
        return {
            "tag": str(rel.get("tag_name") or ""),
            "channel": channel,
            "name": str(iso["name"]),
            "url": str(iso["browser_download_url"]),
            "size": int(iso.get("size") or 0),
            "sha256Url": str(sha_asset["browser_download_url"]) if sha_asset else "",
        }
    return None


def download_iso(
    asset: dict,
    on_progress: Callable[[float, str], None],
    cancelled: threading.Event | None = None,
) -> Path:
    """Download an ISO into the cache dir and verify SHA-256 if published."""
    def check() -> None:
        if cancelled is not None and cancelled.is_set():
            raise Cancelled()

    check()
    dst = iso_cache_dir() / asset["name"]
    expected_sha = ""
    if asset.get("sha256Url"):
        try:
            req = urllib.request.Request(asset["sha256Url"], headers={"User-Agent": "mudos"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                expected_sha = resp.read().decode("utf-8", errors="replace").strip().split()[0].lower()
        except (urllib.error.URLError, OSError, IndexError):
            expected_sha = ""

    check()
    if dst.is_file() and dst.stat().st_size == asset.get("size", -1):
        if not expected_sha or _sha256(dst, check) == expected_sha:
            check()
            on_progress(1.0, f"Using cached {dst.name}")
            return dst

    total = int(asset.get("size") or 0)
    with tempfile.NamedTemporaryFile(dir=dst.parent, prefix=dst.name + ".", suffix=".part", delete=False) as part:
        tmp = Path(part.name)

    def progress(size: int, length: int) -> None:
        on_progress(size / length if length else 0.0, f"Downloading {dst.name}… {size / (1024**2):.0f} MB")

    try:
        curl = shutil.which("curl") if cancelled is not None else None
        if curl and cancelled is not None:
            _download_cancellable(curl, asset["url"], tmp, total, progress, cancelled)
        else:
            req = urllib.request.Request(asset["url"], headers={"User-Agent": "mudos"})
            with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:
                total = total or int(resp.headers.get("Content-Length") or 0)
                while True:
                    check()
                    if not (chunk := resp.read(1 << 20)):
                        break
                    out.write(chunk)
                    progress(out.tell(), total)
        check()
        if total and tmp.stat().st_size != total:
            raise ValueError("The downloaded ISO is incomplete.")
        if expected_sha:
            on_progress(1.0, f"Verifying {dst.name}…")
            if _sha256(tmp, check) != expected_sha:
                raise ValueError("Downloaded ISO checksum did not match GitHub Release SHA-256.")
        check()
        tmp.replace(dst)
        return dst
    finally:
        tmp.unlink(missing_ok=True)


def _download_cancellable(curl: str, url: str, dst: Path, total: int,
                          progress: Callable[[int, int], None], cancelled: threading.Event) -> None:
    """Keep cancellation responsive even while the server has stalled."""
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        [curl, "--fail", "--silent", "--show-error", "--location", "--user-agent", "mudos",
         "--connect-timeout", "20", "--speed-time", "60", "--speed-limit", "1",
         "--output", str(dst), "--url", url],
        stdout=subprocess.DEVNULL, stderr=errors,
    ) as process:
        try:
            while process.poll() is None:
                if cancelled.wait(0.2):
                    raise Cancelled()
                progress(dst.stat().st_size, total)
            if cancelled.is_set():
                raise Cancelled()
            if process.returncode:
                errors.seek(0)
                raise RuntimeError(errors.read(4096).decode(errors="replace").strip() or "ISO download failed.")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()


def _sha256(path: Path, check: Callable[[], None]) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            check()
            h.update(chunk)
    return h.hexdigest().lower()
