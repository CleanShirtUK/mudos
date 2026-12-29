"""Mudos OS build catalog & GitHub Releases ISO downloader with SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import iso_cache_dir
from .cancel import Cancelled

GITHUB_RELEASES_API = "https://api.github.com/repos/CleanShirtUK/mudos/releases"
# Pages of 100 releases looked through for the newest matching ISO: dev
# pre-releases pile up, and the stable release fell off one page of 25
# within weeks of v1 (v1 review P1-19).
RELEASE_PAGES = 5
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class ReleaseLookupError(RuntimeError):
    """GitHub could not be asked (offline, rate-limited, an error): not the
    same as "no such release has been published"."""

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
        tagline="Generic x86_64 PCs, AMD, Intel & NVIDIA",
        description="Full CachyOS-based Mudos console distribution with Gamescope, Limine/Snapper rollback snapshots, "
                    "and automatic GPU driver setup for living-room PCs.",
        asset_prefix="mudos-pc-",
    ),
    BuildSpec(
        id="bc250",
        name="ASRock BC-250 Build",
        tagline="BC-250 Kernel, CU Unlock, SMU OC, Fan Curve, MemCfg",
        description="Purpose-built for ASRock BC-250 hardware: automates CU unlock & stress testing, CPU/GPU SMU "
                    "overclocking & validation, adaptive nct6686 fan curve, TTM memory config, and native tuning UI.",
        asset_prefix="mudos-bc250-",
    ),
    BuildSpec(
        id="handheld",
        name="Handheld Build (Steam Deck)",
        tagline="Steam Deck LCD/OLED, InputPlumber, Touch UI, TDP Controls",
        description="CachyOS handheld build tailored for Steam Deck with Jupiter hardware support, InputPlumber "
                    "(no Lizard Mode traps), scx_lavd scheduler, full touch screen support, and TDP/brightness sliders.",
        asset_prefix="mudos-handheld-",
    ),
]


def _is_rc(rel: dict) -> bool:
    tag = str(rel.get("tag_name") or "").strip().lower()
    return "-rc" in tag and "-dev" not in tag


def _is_stable(rel: dict) -> bool:
    is_pre = bool(rel.get("prerelease"))
    target = str(rel.get("target_commitish") or "").strip().lower()
    tag = str(rel.get("tag_name") or "").strip().lower()
    return (not is_pre) and target != "dev" and ("-dev" not in tag) and ("-rc" not in tag)


def _matches_channel(rel: dict, channel: str, *, allow_rc: bool = False) -> bool:
    if rel.get("draft"):
        return False
    if not str(rel.get("tag_name") or "").startswith("v"):
        return False   # bc250-repo: the BC-250 package repository, not a release
    is_pre = bool(rel.get("prerelease"))
    target = str(rel.get("target_commitish") or "").strip().lower()
    tag = str(rel.get("tag_name") or "").strip().lower()
    if channel == "dev":
        return is_pre or target == "dev" or "-dev" in tag or "-rc" in tag
    # Default: main (stable, or -rc when explicitly allowed as fallback before stable)
    return _is_stable(rel) or (allow_rc and _is_rc(rel))


def fetch_latest_iso_asset(build_id: str, channel: str = "main") -> dict | None:
    """Query GitHub Releases for the latest ISO asset matching `build_id` on `channel` ('main' or 'dev').

    On 'main', prefers a full stable release; if none exists across the fetched pages,
    falls back to the newest matching -rc pre-release (never -dev).
    """
    spec = next((b for b in BUILDS if b.id == build_id), None)
    if not spec:
        return None
    rc_fallback: dict | None = None
    for page in range(1, RELEASE_PAGES + 1):
        releases = _releases_page(page)
        found = _pick_iso(releases, spec, channel)
        if found:
            return found
        if channel == "main" and rc_fallback is None:
            rc_fallback = _pick_iso(releases, spec, channel, allow_rc=True)
        if len(releases) < 100:
            break
    return rc_fallback


def _releases_page(page: int) -> list:
    req = urllib.request.Request(
        f"{GITHUB_RELEASES_API}?per_page=100&page={page}",
        headers={"User-Agent": "mudos", "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            releases = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as err:
        if err.code in (403, 429):
            raise ReleaseLookupError("GitHub is limiting requests from this network right now. "
                                     "Try again in an hour, or select a local .iso.") from err
        raise ReleaseLookupError(f"GitHub Releases answered with an error ({err.code}). Try again later.") from err
    except (urllib.error.URLError, OSError) as err:
        raise ReleaseLookupError("Could not reach GitHub to look for Mudos releases. "
                                 "Check the internet connection, or select a local .iso.") from err
    except ValueError as err:
        raise ReleaseLookupError("GitHub's release list could not be read. Try again later.") from err
    if isinstance(releases, dict):
        releases = [releases]
    return releases if isinstance(releases, list) else []


def _pick_iso(releases: list, spec: BuildSpec, channel: str, *, allow_rc: bool = False) -> dict | None:
    for rel in releases:
        if not isinstance(rel, dict) or not _matches_channel(rel, channel, allow_rc=allow_rc):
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


SPARE_BYTES = 200 << 20         # left free on the PC beside the download


def _no_space(need: int, folder: Path) -> str:
    return (f"This PC has too little free space: the download needs {need / 1000 ** 3:.1f} GB and "
            f"{shutil.disk_usage(folder).free / 1000 ** 3:.1f} GB is free. Make some room, then try again.")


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
    # The full tag in the cache name: every dev build of a day shares an ISO
    # name, and a stale same-size one used to be flashed (P1-15).
    tag = re.sub(r"[^A-Za-z0-9._-]", "_", str(asset.get("tag") or ""))
    dst = iso_cache_dir() / (f"{tag}--{asset['name']}" if tag else asset["name"])
    # A release ISO is verified, always: a missing or unreadable checksum is
    # an error, not a reason to skip the check (P1-15).
    if not asset.get("sha256Url"):
        raise ValueError(f"The release publishes no SHA-256 checksum for {asset['name']}, so it can't be "
                         "verified. Select a local .iso instead.")
    try:
        req = urllib.request.Request(asset["sha256Url"], headers={"User-Agent": "mudos"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            expected_sha = resp.read(4096).decode("utf-8", errors="replace").strip().split()[0].lower()
    except (urllib.error.URLError, OSError, IndexError) as err:
        raise ValueError("Could not download the ISO's SHA-256 checksum from GitHub. Try again.") from err
    if not SHA256_RE.fullmatch(expected_sha):
        raise ValueError("The release's SHA-256 checksum file is not valid.")

    asset["sha256"] = expected_sha      # the writer checks what it writes against it
    check()
    if dst.is_file() and dst.stat().st_size == asset.get("size", -1):
        on_progress(1.0, f"Checking cached {dst.name}…")
        if _sha256(dst, check) == expected_sha:
            check()
            on_progress(1.0, f"Using cached {dst.name}")
            return dst

    total = int(asset.get("size") or 0)
    if total and shutil.disk_usage(dst.parent).free < total + SPARE_BYTES:
        raise ValueError(_no_space(total, dst.parent))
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
        on_progress(1.0, f"Verifying {dst.name}…")
        if _sha256(tmp, check) != expected_sha:
            raise ValueError("Downloaded ISO checksum did not match GitHub Release SHA-256.")
        check()
        tmp.replace(dst)
        prune_iso_cache(dst)
        return dst
    finally:
        tmp.unlink(missing_ok=True)


# Each ISO is about 2 GB, and every one downloaded used to stay (P2-43).
PART_STALE_SECONDS = 600


def _build_of(name: str) -> str:
    """Which build a cached ISO is of ("" if none): its name is
    <tag>--<asset> or <asset>, the asset starting with the build's prefix."""
    asset = name.split("--", 1)[-1]
    return next((b.asset_prefix for b in BUILDS if asset.startswith(b.asset_prefix)), "")


def prune_iso_cache(keep: Path) -> None:
    """Keep only the ISO just verified of its build: older downloads of the
    same build go. Other builds' ISOs and local files stay."""
    build = _build_of(keep.name)
    if not build:
        return
    for other in keep.parent.glob("*.iso"):
        if other != keep and other.is_file() and _build_of(other.name) == build:
            other.unlink(missing_ok=True)


def sweep_partial_downloads(folder: Path | None = None) -> None:
    """At start: a download stopped by a crash or a kill left its .part.
    Only ones untouched for a while: never a download running now."""
    folder = folder or iso_cache_dir()
    now = time.time()
    for part in folder.glob("*.part"):
        try:
            if part.is_file() and now - part.stat().st_mtime > PART_STALE_SECONDS:
                part.unlink()
        except OSError:
            pass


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
            if process.returncode == 23:        # could not write what arrived
                raise RuntimeError(_no_space(total, dst.parent))
            if process.returncode in (5, 6, 7, 18, 28, 35, 52, 55, 56):     # the connection
                raise RuntimeError("The download stopped. Check the internet connection, then try again.")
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
