"""PlayStation 4 package (.pkg) inspection and unpacking via pinned Orbis CLI.

Both shadPS4 (via RomM) and PS4 native ports require an unpacked directory
containing ``eboot.bin``. Orbis 0.6.0 reads decrypted dumps and fake packages
(FPKGs), merges full-file updates into a base game folder, uses no network,
and runs no child processes. Retail encrypted packages cannot be unpacked and
raise a clear error leaving original files untouched.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import tempfile
from pathlib import Path

from . import procutil
from .providers.base import ProviderError

log = logging.getLogger("mudosd.ps4_pkg")

ORBIS_VERSION = "0.6.0"
ORBIS_URL = f"https://github.com/Antti/orbis/releases/download/v{ORBIS_VERSION}/orbis-cli-{ORBIS_VERSION}-linux-x86_64.AppImage"
ORBIS_SHA256 = "698328815d4ffc3395bb4364b65095598c06bef34d900ac4bfe5b30fd77efbdd"

_MAX_ORBIS_BYTES = 64 * 1024 * 1024
_SPACE_OVERHEAD_RATIO = 1.15
_SPACE_OVERHEAD_BYTES = 256 << 20
_RETAIL_ERROR_HINTS = (
    "passcode",
    "missing key",
    "missing_key",
    "no key",
    "lacks key",
    "encrypted",
    "retail",
    "cannot read filesystem",
    "filesystem is unavailable",
    "unavailable key",
    "unsupported drm",
    "drm",
    "pfs",
)
_RETAIL_MSG = (
    "This PlayStation 4 package is an encrypted retail copy and cannot be unpacked. "
    "Only decrypted dumps or fake packages (FPKG) can be unpacked on the console."
)
_UPDATE_NAME_RE = re.compile(r"(?<![a-z0-9])(upd|update|patch)(?![a-z0-9])|[-_]a0[1-9]\d{2}|[-_]v0[1-9]\d{2}", re.IGNORECASE)
_ADDON_NAME_RE = re.compile(r"(?<![a-z0-9])dlc(?![a-z0-9])", re.IGNORECASE)
_SKIPPED_ENTRY_RE = re.compile(r"warning:\s+skipped\s+([^:\r\n]+):", re.IGNORECASE)


def orbis_binary(paths) -> Path:
    """Path to the pinned Orbis CLI AppImage (or ``MUDOS_ORBIS_BIN`` override)."""
    override = os.environ.get("MUDOS_ORBIS_BIN", "").strip()
    if override:
        return Path(override)
    libexec = getattr(paths, "libexec", None)
    if isinstance(libexec, (str, os.PathLike)):
        bundled = Path(libexec) / "bin" / "orbis"
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return bundled
    return paths.data / "tools" / "orbis" / ORBIS_SHA256 / "orbis.AppImage"


def _verify_appimage(path: Path, expected_sha256: str) -> None:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected_sha256:
        raise ProviderError("The PS4 package unpacker failed its checksum.")
    with path.open("rb") as stream:
        header = stream.read(12)
    if not header.startswith(b"\x7fELF") or header[8:11] not in (b"AI\x01", b"AI\x02"):
        raise ProviderError("The PS4 package unpacker download is not an AppImage.")


async def ensure_orbis(paths, job=None) -> Path:
    """Ensure the pinned Orbis CLI binary is installed and verified."""
    override = os.environ.get("MUDOS_ORBIS_BIN", "").strip()
    if override:
        target = Path(override)
        if not target.is_file():
            raise ProviderError("The configured PS4 package unpacker could not be found.")
        return target
    target = orbis_binary(paths)
    if target.is_file():
        return target
    if job is not None:
        job.update(stage="Downloading PS4 package unpacker", progress=-1, force=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        downloaded = Path(work) / "orbis.AppImage"
        try:
            await procutil.run(
                [
                    "curl", "--user-agent", "mudos", "--fail", "--silent", "--show-error",
                    "--location", "--proto", "=https", "--proto-redir", "=https",
                    "--connect-timeout", "30", "--speed-limit", "1000", "--speed-time", "60",
                    "--max-filesize", str(_MAX_ORBIS_BYTES),
                    "--output", str(downloaded), ORBIS_URL,
                ],
                timeout=300,
            )
            await asyncio.to_thread(_verify_appimage, downloaded, ORBIS_SHA256)
            downloaded.chmod(0o700)
            downloaded.replace(target)
        except ProviderError:
            raise
        except (procutil.CommandError, OSError) as err:
            raise ProviderError("Could not download the PS4 package unpacker.") from err
    return target


def check_free_space(pkgs: list[Path], dest: Path) -> None:
    """Check that ``dest``'s filesystem has room for unpacking alongside originals."""
    total_pkg = sum(p.stat().st_size for p in pkgs)
    needed = int(total_pkg * _SPACE_OVERHEAD_RATIO) + _SPACE_OVERHEAD_BYTES
    probe = dest if dest.exists() else dest.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < needed:
        need_gb = needed / (1024 ** 3)
        free_gb = free / (1024 ** 3)
        raise ProviderError(
            f"Not enough free space to unpack this PlayStation 4 game. "
            f"Needs about {need_gb:.1f} GiB free, but only {free_gb:.1f} GiB is available."
        )


def _is_retail_encryption_error(returncode: int, stdout: str, stderr: str, warnings: list[str] | None = None) -> bool:
    hay = " ".join([stdout or "", stderr or "", " ".join(warnings or [])]).lower()
    if any(hint in hay for hint in _RETAIL_ERROR_HINTS):
        return True
    # Orbis exits 3 for incomplete reads (e.g. missing keys / unreadable SFO or PFS).
    return returncode == 3


def _skipped_entries(stdout: str, stderr: str) -> list[str]:
    out: list[str] = []
    for m in _SKIPPED_ENTRY_RE.finditer(f"{stdout}\n{stderr}"):
        entry = m.group(1).strip().replace("\\", "/").lstrip("/")
        if entry:
            out.append(entry)
    return out


def _is_nonessential_metadata_skip(returncode: int, stdout: str, stderr: str, staging: Path) -> bool:
    """Return True when Orbis exited 3 solely for skipped non-essential ``sce_sys/`` metadata (e.g. ``license.info``)."""
    if returncode != 3 or find_eboot(staging) is None:
        return False
    skipped = _skipped_entries(stdout, stderr)
    if not skipped:
        return False
    return all(e.lower().startswith("sce_sys/") and e.lower() != "sce_sys/param.sfo" for e in skipped)


def _isolated_env(scratch: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(scratch),
        "TMPDIR": str(scratch),
        "APPIMAGE_EXTRACT_AND_RUN": "1",
        "LC_ALL": "C.UTF-8",
    }


def _bwrap_cmd(
    orbis_path: Path,
    args: list[str],
    *,
    ro_dirs: list[Path],
    rw_dirs: list[Path],
    scratch: Path,
) -> list[str] | None:
    bwrap = shutil.which("bwrap")
    if not bwrap or os.environ.get("MUDOS_ORBIS_BIN"):
        return None
    cmd = [
        bwrap,
        "--ro-bind", "/usr", "/usr",
        "--ro-bind", "/lib", "/lib",
        "--ro-bind-try", "/lib64", "/lib64",
        "--ro-bind", "/bin", "/bin",
        "--ro-bind", "/etc", "/etc",
    ]
    seen_ro: set[str] = set()
    for d in [orbis_path.resolve().parent, *(p.resolve() for p in ro_dirs)]:
        s = str(d)
        if s not in seen_ro and d.exists():
            seen_ro.add(s)
            cmd.extend(["--ro-bind", s, s])
    seen_rw: set[str] = set()
    for d in [scratch.resolve(), *(p.resolve() for p in rw_dirs)]:
        s = str(d)
        if s not in seen_rw and d.exists():
            seen_rw.add(s)
            cmd.extend(["--bind", s, s])
    cmd.extend([
        "--dev", "/dev",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        "--unshare-net",
        "--new-session",
        "--die-with-parent",
        "--",
        str(orbis_path.resolve()),
        *args,
    ])
    return cmd


async def _kill_group(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(proc.wait(), 5)
    except TimeoutError:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except TimeoutError:
            pass


async def _exec_process(cmd: list[str], env: dict[str, str], cwd: Path, job=None) -> tuple[int, str, str]:
    token = job.run_token() if job is not None and hasattr(job, "run_token") else None
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    out_task = asyncio.create_task(proc.stdout.read()) if proc.stdout else None
    err_task = asyncio.create_task(proc.stderr.read()) if proc.stderr else None
    try:
        while proc.returncode is None:
            if token is not None:
                job.check_stop(token)
            try:
                await asyncio.wait_for(proc.wait(), 0.25)
            except TimeoutError:
                pass
        stdout_b = await out_task if out_task else b""
        stderr_b = await err_task if err_task else b""
        return proc.returncode or 0, stdout_b.decode("utf-8", "replace"), stderr_b.decode("utf-8", "replace")
    except BaseException:
        await _kill_group(proc)
        for task in (out_task, err_task):
            if task and not task.done():
                task.cancel()
        raise


async def _run_orbis(
    orbis_path: Path,
    args: list[str],
    *,
    ro_dirs: list[Path],
    rw_dirs: list[Path],
    scratch: Path,
    job=None,
) -> tuple[int, str, str]:
    env = _isolated_env(scratch)
    bwrap = _bwrap_cmd(orbis_path, args, ro_dirs=ro_dirs, rw_dirs=rw_dirs, scratch=scratch)
    if bwrap is not None:
        rc, out, err = await _exec_process(bwrap, env, scratch, job=job)
        # If bubblewrap itself cannot set up user namespaces in this environment,
        # retry directly with the isolated env and new session.
        if rc != 0 and "bwrap:" in err and any(
            msg in err for msg in ("setting up uid map", "Creating new namespace failed", "Operation not permitted")
        ):
            log.warning("bwrap unavailable for orbis (%s); running directly", err.strip())
        else:
            return rc, out, err
    return await _exec_process([str(orbis_path.resolve()), *args], env, scratch, job=job)


def _version_tuple(version: str) -> tuple[int, ...]:
    nums = [int(n) for n in re.findall(r"\d+", version or "")]
    return tuple(nums) if nums else (0,)


def _classify_pkg(pkg: Path, info: dict) -> tuple[str, str, str]:
    """Return ``(kind, title_id, app_version)`` where ``kind`` is ``base``, ``update``, or ``dlc``."""
    meta = info.get("metadata") if isinstance(info.get("metadata"), dict) else {}
    app = info.get("application") if isinstance(info.get("application"), dict) else {}
    sfo = info.get("sfo") if isinstance(info.get("sfo"), dict) else {}

    def _sfo_str(key: str) -> str:
        val = sfo.get(key)
        if isinstance(val, dict):
            return str(val.get("value") or "")
        return str(val or "")

    title_id = str(app.get("title_id") or meta.get("title_id") or _sfo_str("TITLE_ID") or "")
    category = str(app.get("category") or _sfo_str("CATEGORY") or "").lower()
    content_type = str(meta.get("content_type_name") or meta.get("content_type") or "").lower()
    version = str(app.get("app_version") or _sfo_str("APP_VER") or meta.get("content_version") or "")
    content_id = str(meta.get("content_id") or "")

    if category in ("gp", "gpe") or "patch" in category or "patch" in content_type:
        kind = "update"
    elif category in ("ac",) or "additional" in content_type or "dlc" in content_type:
        kind = "dlc"
    elif category in ("gd", "gde") or "game" in content_type:
        kind = "base"
    elif _ADDON_NAME_RE.search(pkg.stem) or _ADDON_NAME_RE.fullmatch(pkg.parent.name):
        kind = "dlc"
    elif _UPDATE_NAME_RE.search(pkg.stem) or _UPDATE_NAME_RE.fullmatch(pkg.parent.name) or _UPDATE_NAME_RE.search(content_id):
        kind = "update"
    else:
        kind = "base"
    return kind, title_id, version


async def inspect_pkg(pkg: Path, orbis_path: Path, scratch: Path, job=None) -> dict:
    """Inspect a PS4 ``.pkg`` with ``orbis info --json`` and reject encrypted retail packages."""
    rc, out, err = await _run_orbis(
        orbis_path,
        ["info", str(pkg.resolve()), "--json"],
        ro_dirs=[pkg.resolve().parent],
        rw_dirs=[],
        scratch=scratch,
        job=job,
    )
    info: dict = {}
    if out.strip():
        try:
            parsed = json.loads(out)
            if isinstance(parsed, dict):
                info = parsed
        except json.JSONDecodeError:
            info = {}
    warnings = [str(w) for w in (info.get("warnings") or []) if w]
    if rc != 0:
        if _is_retail_encryption_error(rc, out, err, warnings):
            raise ProviderError(_RETAIL_MSG)
        detail = err.strip() or f"exit code {rc}"
        raise ProviderError(f"Could not read PlayStation 4 package {pkg.name}: {detail}")
    if not info:
        raise ProviderError(f"Could not read metadata from PlayStation 4 package {pkg.name}.")
    kind, title_id, version = _classify_pkg(pkg, info)
    return {
        "path": pkg,
        "kind": kind,
        "title_id": title_id,
        "version": version,
        "raw": info,
        "warnings": warnings,
    }


def find_eboot(folder: Path) -> Path | None:
    """Locate ``eboot.bin`` (case-insensitive) inside an unpacked PS4 folder."""
    if not folder.is_dir():
        return None
    direct = folder / "eboot.bin"
    if direct.is_file():
        return direct
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.name.lower() == "eboot.bin":
            return path
    return None


async def unpack_pkgs(pkgs: list[Path], dest: Path, paths, job=None) -> Path:
    """Unpack a base PS4 ``.pkg`` (and merge any update ``.pkg``s) into ``dest``.

    Checks free space before unpacking, stages into a sibling directory,
    verifies ``eboot.bin`` exists before publishing atomically to ``dest``,
    and never deletes the caller's ``.pkg`` files.
    """
    pkg_list = [Path(p) for p in pkgs if Path(p).is_file() and Path(p).suffix.lower() == ".pkg"]
    if not pkg_list:
        raise ProviderError("No PlayStation 4 package (.pkg) files were found to unpack.")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    check_free_space(pkg_list, dest)

    orbis_path = await ensure_orbis(paths, job=job)
    staging = dest.parent / f".{dest.name}.orbis-stage"
    scratch = dest.parent / f".{dest.name}.orbis-tmp"
    rollback = staging.parent / f".{staging.name}.orbis-install"

    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(scratch, ignore_errors=True)
    shutil.rmtree(rollback, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)

    try:
        if job is not None:
            job.update(stage="Inspecting PlayStation 4 package", progress=-1, force=True)
        inspected = [await inspect_pkg(p, orbis_path, scratch, job=job) for p in pkg_list]
        bases = [i for i in inspected if i["kind"] == "base"]
        updates = sorted(
            (i for i in inspected if i["kind"] == "update"),
            key=lambda i: (_version_tuple(i["version"]), i["path"].name),
        )
        if not bases:
            raise ProviderError(
                "Only a PlayStation 4 update package was found; a base game package is needed to unpack it."
            )
        # If multiple base-classified packages exist, pick the largest one.
        base = max(bases, key=lambda i: i["path"].stat().st_size)

        if job is not None:
            job.update(stage="Unpacking PlayStation 4 game", progress=-1, force=True)
        rc, out, err = await _run_orbis(
            orbis_path,
            ["extract", str(base["path"].resolve()), "--output", str(staging.resolve()), "--force", "--quiet"],
            ro_dirs=[base["path"].resolve().parent],
            rw_dirs=[staging.resolve()],
            scratch=scratch,
            job=job,
        )
        if rc != 0:
            if _is_nonessential_metadata_skip(rc, out, err, staging):
                log.warning(
                    "orbis skipped non-essential metadata in %s (%s); continuing",
                    base["path"].name,
                    ", ".join(_skipped_entries(out, err)),
                )
            elif _is_retail_encryption_error(rc, out, err):
                raise ProviderError(_RETAIL_MSG)
            else:
                detail = err.strip() or f"exit code {rc}"
                raise ProviderError(f"Could not unpack PlayStation 4 package {base['path'].name}: {detail}")

        for upd in updates:
            if job is not None:
                ver = upd["version"] or upd["path"].name
                job.update(stage=f"Applying PlayStation 4 update {ver}", progress=-1, force=True)
            rc, out, err = await _run_orbis(
                orbis_path,
                [
                    "install",
                    str(upd["path"].resolve()),
                    "--base",
                    str(staging.resolve()),
                    "--merge",
                    "--quiet",
                ],
                ro_dirs=[upd["path"].resolve().parent],
                rw_dirs=[staging.resolve(), staging.resolve().parent],
                scratch=scratch,
                job=job,
            )
            if rc != 0:
                if _is_nonessential_metadata_skip(rc, out, err, staging):
                    log.warning(
                        "orbis skipped non-essential metadata in %s (%s); continuing",
                        upd["path"].name,
                        ", ".join(_skipped_entries(out, err)),
                    )
                elif _is_retail_encryption_error(rc, out, err):
                    raise ProviderError(_RETAIL_MSG)
                else:
                    detail = err.strip() or f"exit code {rc}"
                    raise ProviderError(f"Could not apply PlayStation 4 update {upd['path'].name}: {detail}")
            shutil.rmtree(rollback, ignore_errors=True)

        if find_eboot(staging) is None:
            raise ProviderError(
                "The unpacked PlayStation 4 package did not contain eboot.bin and cannot be played."
            )

        backup = None
        if dest.exists():
            backup = dest.parent / f".{dest.name}.orbis-old"
            shutil.rmtree(backup, ignore_errors=True)
            dest.rename(backup)
        try:
            staging.rename(dest)
        except OSError:
            if backup is not None and backup.exists() and not dest.exists():
                backup.rename(dest)
            raise
        if backup is not None:
            await asyncio.to_thread(shutil.rmtree, backup, True)
        log.info("unpacked PS4 game (%d pkg%s) -> %s", 1 + len(updates), "s" if updates else "", dest)
        return dest
    finally:
        await asyncio.to_thread(shutil.rmtree, staging, True)
        await asyncio.to_thread(shutil.rmtree, scratch, True)
        await asyncio.to_thread(shutil.rmtree, rollback, True)
