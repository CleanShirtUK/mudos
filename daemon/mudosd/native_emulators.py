"""Install versioned Linux emulator binaries when their first game is installed."""

from __future__ import annotations

import asyncio
import hashlib
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from . import procutil
from .providers.base import ProviderError


def binary(paths, system):
    package = system.emulator["native"]
    return paths.data / "emulators" / system.id / package["sha256"] / "emulator.AppImage"


def checked_package(system):
    package = system.emulator["native"]
    url = urlsplit(package.get("url", ""))
    if (url.scheme != "https" or url.netloc != "github.com"
            or not re.fullmatch(r"/[^/]+/[^/]+/releases/download/[^/]+/[^/]+", url.path)
            or not re.fullmatch(r"[0-9a-f]{64}", package.get("sha256", ""))):
        raise ProviderError("The emulator download is not pinned to a release and checksum.")
    return package


async def install(paths, system, job):
    package = checked_package(system)
    target = binary(paths, system)
    if target.is_file():
        return
    job.update(stage="Downloading emulator", progress=-1, force=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        downloaded = Path(work) / "download"
        try:
            await procutil.run(["curl", "--user-agent", "mudos", "--fail", "--silent", "--show-error",
                                "--location", "--proto", "=https", "--proto-redir", "=https",
                                "--connect-timeout", "30", "--speed-limit", "1000", "--speed-time", "60",
                                "--max-filesize", "536870912", "--output", str(downloaded), package["url"]],
                               timeout=900)
            await asyncio.to_thread(publish, downloaded, target, package)
        except (procutil.CommandError, OSError, zipfile.BadZipFile, KeyError) as err:
            raise ProviderError(f"Could not install the {system.title} emulator.") from err


def publish(downloaded: Path, target: Path, package: dict):
    with downloaded.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != package["sha256"]:
            raise ProviderError("The emulator download failed its checksum.")
    source = downloaded
    if member := package.get("member"):
        source = downloaded.with_name("executable")
        with zipfile.ZipFile(downloaded) as archive:
            entry = archive.getinfo(member)
            if entry.is_dir() or entry.file_size > 512 * 1024**2:
                raise ProviderError("The emulator archive has an invalid executable.")
            with archive.open(entry) as stream, source.open("xb") as out:
                while chunk := stream.read(1024 * 1024):
                    out.write(chunk)
    with source.open("rb") as stream:
        header = stream.read(12)
        if not header.startswith(b"\x7fELF") or header[8:11] not in (b"AI\x01", b"AI\x02"):
            raise ProviderError("The emulator release is not an AppImage.")
    source.chmod(0o700)
    source.replace(target)
