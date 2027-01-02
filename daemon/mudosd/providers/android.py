"""Local apps in an existing Waydroid session. No runtime provisioning."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from .. import procutil
from ..rpc import RpcError
from .base import LaunchSpec, Provider, ProviderError

log = logging.getLogger("mudosd.android")

PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
SHA256_HEX = re.compile(r"[0-9a-fA-F]{64}")

WAYDROID_CFG = Path("/var/lib/waydroid/waydroid.cfg")
WAYDROID_OBB = Path.home() / ".local" / "share" / "waydroid" / "data" / "media" / "0" / "Android" / "obb"

ALLOWED_APK_HOSTS = (
    "f-droid.org",
    "github.com",
    "githubusercontent.com",
    "archive.org",
)

TV_MODE_PROPS = (
    ("persist.waydroid.multi_windows", "false"),
    ("persist.waydroid.uevent", "true"),
    ("persist.waydroid.Suspend", "false"),
)

_SESSION_STRIP_ENV = ("INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET", "LISTEN_FDS", "LISTEN_PID")
_MAX_REMOTE_APK_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB safety cap

_GAME_PREFIXES = (
    "com.unity3d.", "com.epicgames.", "com.supercell.", "com.mojang.",
    "com.roblox.", "com.activision.", "com.ea.gp.", "com.nintendo.",
    "com.mihoyo.", "com.hoyoverse.", "com.riotgames.", "com.valvesoftware.",
    "com.rockstargames.", "com.sega.", "com.square_enix.", "com.capcom.",
    "com.bandainamco.", "com.gameloft.", "com.king.", "com.rovio.",
    "com.innersloth.", "com.playdead.", "com.devolverdigital.",
    "com.feralinteractive.", "com.aspyr.", "com.chucklefish.",
    "com.kleientertainment.", "com.poncle.", "com.retroarch",
    "org.ppsspp.", "org.dolphinemu.", "xyz.aethersx2.", "org.citra.", "org.yuzu.",
)
_MEDIA_PREFIXES = (
    "com.google.android.youtube", "com.netflix.", "com.spotify.",
    "com.plexapp.", "org.jellyfin.", "tv.twitch.", "com.amazon.avod.",
    "com.disney.", "com.hbo.", "org.videolan.vlc", "org.xbmc.kodi",
    "com.soundcloud.", "com.crunchyroll.",
)
_SOCIAL_PREFIXES = (
    "com.discord", "org.telegram.", "com.whatsapp", "org.thoughtcrime.securesms",
    "com.slack", "com.reddit.", "com.twitter.", "com.instagram.",
    "com.zhiliaoapp.musically", "com.facebook.orca",
)
_BROWSER_PREFIXES = (
    "com.android.chrome", "org.mozilla.firefox", "com.brave.browser",
    "com.opera.", "com.microsoft.emmx", "com.duckduckgo.", "org.chromium.",
)
_UTILITY_PREFIXES = (
    "com.android.settings", "com.android.documentsui", "com.android.calculator",
    "com.android.gallery", "com.android.contacts", "com.android.deskclock",
    "com.android.vending", "org.fdroid.", "com.aurora.", "com.termux",
    "com.google.android.apps.docs", "com.google.android.apps.photos",
)


def classify_android_app(package: str, title: str = "", categories: list[str] | None = None) -> tuple[bool, str]:
    """Return ``(is_game, category)`` for an Android package."""
    pkg = package.lower()
    cats = [str(c).strip().lower() for c in (categories or []) if str(c).strip()]
    if any(c.endswith(".game") or c == "game" or "category.game" in c for c in cats):
        return True, "Game"
    segments = pkg.split(".")
    if pkg.startswith(_GAME_PREFIXES) or "game" in segments or "games" in segments:
        return True, "Game"
    if pkg.startswith(_MEDIA_PREFIXES):
        return False, "Media"
    if pkg.startswith(_SOCIAL_PREFIXES):
        return False, "Social"
    if pkg.startswith(_BROWSER_PREFIXES):
        return False, "Browser"
    if pkg.startswith(_UTILITY_PREFIXES):
        return False, "Utility"
    return False, "App"


def _package(key: str) -> str:
    # ADB passes the final arguments through an Android shell.
    if not isinstance(key, str) or not PACKAGE.fullmatch(key):
        raise ProviderError("Invalid Android app name")
    return key


def _detail_from(text: str, limit: int = 240) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    joined = " ".join(lines[-2:])
    return joined[:limit]


def _validate_remote_apk_url(url: str) -> str:
    clean = str(url or "").strip()
    parts = urlsplit(clean)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ProviderError("Only HTTPS download links from allowlisted hosts are supported.")
    if parts.username or parts.password:
        raise ProviderError("Download links must not contain embedded credentials.")
    host = parts.hostname.lower().rstrip(".")
    if not any(host == base or host.endswith("." + base) for base in ALLOWED_APK_HOSTS):
        raise ProviderError(f"Download host '{host}' is not allowlisted for Android apps.")
    return clean


def _validate_zip_member(info: zipfile.ZipInfo) -> PurePosixPath:
    raw = info.filename
    if "\x00" in raw or "\\" in raw or raw.startswith("/"):
        raise ProviderError("Unsafe path inside XAPK archive.")
    if stat.S_ISLNK(info.external_attr >> 16):
        raise ProviderError("Symlinks are not allowed inside XAPK archives.")
    rel = PurePosixPath(raw)
    if rel.is_absolute() or ".." in rel.parts:
        raise ProviderError("Path traversal detected inside XAPK archive.")
    if rel.parts and ":" in rel.parts[0]:
        raise ProviderError("Unsafe drive prefix inside XAPK archive.")
    return rel


class _AllowlistedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_remote_apk_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class AndroidProvider(Provider):
    id = "android"
    name = "Android"
    kind = "system"

    def _session_env(self) -> dict[str, str]:
        launcher = getattr(self.ctx, "launcher", None)
        raw_env = getattr(launcher, "session_env", None)
        session_env = raw_env if isinstance(raw_env, dict) else {}
        env = {**os.environ, **session_env}
        for key in _SESSION_STRIP_ENV:
            env.pop(key, None)
        return env

    def _notify_apps_changed(self, package_name: str = "") -> None:
        rpc = getattr(self.ctx, "rpc", None)
        notify = getattr(rpc, "notify", None)
        if callable(notify):
            payload = {"provider": self.id}
            if package_name:
                payload["packageName"] = package_name
            notify("apps.changed", payload)

    async def available(self) -> tuple[bool, str]:
        if self.ctx.db.setting("android_enabled", False) is not True:
            return False, "Android is off"
        if not shutil.which("waydroid"):
            return False, "Waydroid is missing"
        return True, ""

    async def _ready(self) -> None:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)

    async def _apply_tv_mode(self) -> None:
        """Apply controller-friendly landscape TV Waydroid properties (best-effort)."""
        if not shutil.which("waydroid"):
            return
        for key, value in TV_MODE_PROPS:
            try:
                await procutil.run(["waydroid", "prop", "set", key, value], timeout=10)
            except (OSError, procutil.CommandError) as err:
                log.debug("waydroid prop set %s=%s skipped: %s", key, value, err)

    async def _ensure_session(self, timeout: float = 15.0) -> None:
        """Auto-start the Waydroid user session if initialized and currently stopped."""
        if not WAYDROID_CFG.is_file() or not shutil.which("waydroid"):
            return
        try:
            status = await procutil.run(["waydroid", "status"], timeout=10, said=[])
        except (OSError, procutil.CommandError):
            return
        if re.search(r"^Session:\s*RUNNING\s*$", status, re.MULTILINE | re.IGNORECASE):
            return
        if not re.search(r"^Session:\s*STOPPED\s*$", status, re.MULTILINE | re.IGNORECASE):
            return
        env = self._session_env()
        try:
            await asyncio.create_subprocess_exec(
                "waydroid", "session", "start",
                env=env,
                start_new_session=True,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as err:
            raise ProviderError(f"Could not start Waydroid session: {err}") from None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await asyncio.sleep(0.5)
            try:
                status = await procutil.run(["waydroid", "status"], timeout=10, said=[])
            except (OSError, procutil.CommandError):
                continue
            if re.search(r"^Session:\s*RUNNING\s*$", status, re.MULTILINE | re.IGNORECASE):
                await self._apply_tv_mode()
                return
        raise ProviderError("Waydroid session did not finish starting in time.")

    async def _waydroid_adb_target(self) -> str:
        status = await self._run(["waydroid", "status"])
        # Only address Waydroid's default bridge. Never use the default ADB device.
        match = re.search(r"^IP address:\s*192\.168\.240\.([0-9]{1,3})\s*$", status, re.MULTILINE)
        if not match or not 2 <= int(match[1]) <= 254 or not shutil.which("adb"):
            raise ProviderError("Connect ADB to Waydroid first")
        return f"192.168.240.{int(match[1])}:5555"

    async def _run(self, argv: list[str]) -> str:
        await self._ready()
        errors: list[str] = []
        try:
            output = await procutil.run(argv, timeout=60, said=errors)
        except procutil.CommandError as err:
            detail = _detail_from(err.output)
            raise ProviderError(f"Android command failed: {detail}" if detail else str(err)) from None
        except OSError as err:
            raise ProviderError(f"Could not run {argv[0]}: {err}") from None
        stderr_text = errors[0] if errors else ""
        # Waydroid logs some D-Bus failures but still exits successfully.
        if (re.search(r"failed|session is stopped|not initialized|error:", stderr_text, re.IGNORECASE)
                or output.lower().startswith(("waydroid is not initialized", "error:", "failed"))):
            detail = _detail_from(stderr_text) or _detail_from(output)
            raise ProviderError(f"Android is not ready: {detail}" if detail else "Check that Android is running")
        return output

    async def catalogue(self) -> list[dict]:
        await self._ready()
        await self._ensure_session()
        output = await self._run(["waydroid", "app", "list"])
        apps: dict[str, dict] = {}
        app_categories: dict[str, list[str]] = {}
        title = None
        last_key: str | None = None
        in_categories = False
        for raw_line in output.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                continue
            field, sep, value = stripped.partition(":")
            if sep and field == "Name":
                if title is not None:
                    raise ProviderError("Could not read the Android app list")
                title = value.strip().replace("\N{MIDDLE DOT}", "-")
                in_categories = False
            elif sep and field == "packageName":
                key = _package(value.strip())
                apps[key] = {"key": key, "title": title or key, "platform": "android",
                             "installed": True}
                app_categories[key] = []
                last_key = key
                title = None
                in_categories = False
            elif sep and field == "categories":
                in_categories = True
                inline = value.strip()
                if inline and last_key is not None:
                    app_categories[last_key].append(inline)
            elif in_categories and last_key is not None and not sep:
                app_categories[last_key].append(stripped)
            elif sep:
                in_categories = False
        if title is not None or (output.strip() and not apps):
            raise ProviderError("Could not read the Android app list")
        for key, entry in apps.items():
            cats = app_categories.get(key, [])
            is_game, category = classify_android_app(key, entry["title"], cats)
            entry["isGame"] = is_game
            entry["category"] = category
            entry["extra"] = {"isGame": is_game, "category": category, "categories": cats}
        return list(apps.values())

    async def launch(self, game: dict) -> LaunchSpec:
        await self._ready()
        await self._ensure_session()
        # The CLI hands off to Android and exits immediately.
        return LaunchSpec(["waydroid", "app", "launch", _package(game["key"])], detached=True)

    async def stop(self, game: dict) -> None:
        package = _package(game["key"])
        target = await self._waydroid_adb_target()
        await self._run(["adb", "-s", target, "shell", "am", "force-stop", package])

    async def _install_xapk(self, xapk: Path) -> None:
        try:
            zf = zipfile.ZipFile(xapk, "r")
        except (zipfile.BadZipFile, OSError) as err:
            raise ProviderError(f"Could not open XAPK file: {err}") from None
        with zf, tempfile.TemporaryDirectory(prefix="mudos-xapk-") as tmp_dir:
            tmp_root = Path(tmp_dir).resolve()
            extracted_files: list[tuple[PurePosixPath, Path]] = []
            for info in zf.infolist():
                rel = _validate_zip_member(info)
                if info.is_dir() or not rel.parts:
                    continue
                dest = (tmp_root / Path(*rel.parts)).resolve()
                if not dest.is_relative_to(tmp_root):
                    raise ProviderError("Unsafe path inside XAPK archive.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, dest.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted_files.append((rel, dest))

            manifest_apks: list[str] = []
            manifest_pkg = ""
            manifest_path = next((p for rel, p in extracted_files if rel.as_posix().lower() == "manifest.json"), None)
            if manifest_path is not None:
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8", errors="replace"))
                    if isinstance(manifest, dict):
                        raw_pkg = str(manifest.get("package_name") or "").strip()
                        if PACKAGE.fullmatch(raw_pkg):
                            manifest_pkg = raw_pkg
                        splits = manifest.get("split_apks")
                        if isinstance(splits, list):
                            base_items: list[str] = []
                            other_items: list[str] = []
                            for item in splits:
                                if not isinstance(item, dict):
                                    continue
                                fname = str(item.get("file") or "").strip()
                                if not fname:
                                    continue
                                if str(item.get("id") or "").lower() == "base":
                                    base_items.append(fname)
                                else:
                                    other_items.append(fname)
                            manifest_apks = [*base_items, *other_items]
                except (OSError, ValueError):
                    pass

            all_apks = [(rel, p) for rel, p in extracted_files if rel.suffix.lower() == ".apk"]
            if not all_apks:
                raise ProviderError("The XAPK file does not contain any APK files.")

            by_rel = {rel.as_posix(): p for rel, p in all_apks}
            by_name: dict[str, Path] = {}
            for rel, p in all_apks:
                by_name.setdefault(rel.name, p)

            ordered_apks: list[Path] = []
            seen_paths: set[Path] = set()
            for fname in manifest_apks:
                candidate = by_rel.get(fname) or by_name.get(PurePosixPath(fname).name)
                if candidate is not None and candidate not in seen_paths:
                    ordered_apks.append(candidate)
                    seen_paths.add(candidate)

            remaining = [(rel, p) for rel, p in all_apks if p not in seen_paths]
            remaining.sort(key=lambda pair: (
                0 if pair[0].name.lower() == "base.apk"
                else 1 if (manifest_pkg and pair[0].stem == manifest_pkg)
                else 2,
                pair[0].as_posix().casefold(),
            ))
            ordered_apks.extend(p for _, p in remaining)

            await self._ensure_session()
            if len(ordered_apks) == 1:
                await self._run(["waydroid", "app", "install", str(ordered_apks[0])])
            else:
                target = await self._waydroid_adb_target()
                await self._run(["adb", "connect", target])
                await self._run(["adb", "-s", target, "install-multiple", "-r", *(str(p) for p in ordered_apks)])

            # Copy OBB expansion files when Waydroid's OBB directory exists and is writable.
            obb_files = [
                (rel, p) for rel, p in extracted_files
                if len(rel.parts) >= 4
                and rel.parts[0] == "Android"
                and rel.parts[1] == "obb"
                and PACKAGE.fullmatch(rel.parts[2])
                and rel.suffix.lower() == ".obb"
            ]
            if obb_files and WAYDROID_OBB.is_dir() and os.access(WAYDROID_OBB, os.W_OK):
                obb_root = WAYDROID_OBB.resolve()
                for rel, src_path in obb_files:
                    dest_obb = (obb_root / Path(*rel.parts[2:])).resolve()
                    if not dest_obb.is_relative_to(obb_root):
                        continue
                    try:
                        dest_obb.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_path, dest_obb)
                    except OSError as err:
                        log.warning("Could not copy OBB file %s: %s", rel.as_posix(), err)

    async def install_apk(self, path: str | Path) -> None:
        await self._ready()
        apk = Path(path).expanduser()
        suffix = apk.suffix.lower()
        if not apk.is_absolute() or suffix not in (".apk", ".xapk") or not apk.is_file():
            raise ProviderError("Choose an APK or XAPK file")
        if suffix == ".xapk":
            await self._install_xapk(apk)
            return
        await self._ensure_session()
        await self._run(["waydroid", "app", "install", str(apk)])

    def preflight_status(self) -> dict:
        enabled = self.ctx.db.setting("android_enabled", False) is True
        waydroid = bool(shutil.which("waydroid"))
        binder = Path("/dev/binderfs").exists() or Path("/dev/binder").exists()
        if not binder:
            try:
                binder = "binder" in Path("/proc/filesystems").read_text(encoding="utf-8", errors="replace")
            except OSError:
                binder = False
        initialized = WAYDROID_CFG.is_file()
        reason = ""
        setup_hint = ""
        if not waydroid:
            reason = "Waydroid is not installed on this console."
            setup_hint = "Install Waydroid and run 'sudo waydroid init' to enable Android apps and APK/XAPK installs."
        elif not binder:
            reason = "This kernel does not have Android Binder support enabled."
            setup_hint = "Boot a kernel with Android binderfs support enabled before using Waydroid."
        elif not initialized:
            reason = "Waydroid has not been initialized yet." if enabled else "Android apps are turned off and Waydroid is not initialized."
            setup_hint = "Run 'sudo waydroid init' once to download the Android image, then turn Android apps on."
        elif not enabled:
            reason = "Android apps are turned off."
            setup_hint = "Turn on Android apps to list installed Waydroid apps or install APK/XAPK files."
        else:
            setup_hint = "Waydroid is ready. Launch installed Android apps or install an APK or XAPK file."
        return {
            "enabled": enabled,
            "waydroidInstalled": waydroid,
            "binderAvailable": binder,
            "initialized": initialized,
            "tvMode": True,
            "ready": bool(enabled and waydroid and binder and initialized),
            "reason": reason,
            "setupHint": setup_hint,
        }

    def rpc_status(self) -> dict:
        return self.preflight_status()

    async def rpc_apps(self) -> dict:
        """List installed Android apps with game/app classification and status."""
        status = self.rpc_status()
        if not status["enabled"] or not status["waydroidInstalled"]:
            return {"apps": [], "status": status}
        try:
            entries = await self.catalogue()
        except ProviderError as err:
            return {"apps": [], "status": status, "error": str(err)}
        items = [
            {
                "id": f"{self.id}:{a['key']}",
                "key": a["key"],
                "packageName": a["key"],
                "title": a["title"],
                "platform": "android",
                "installed": True,
                "isGame": bool(a.get("isGame", False)),
                "category": str(a.get("category") or "App"),
            }
            for a in entries
        ]
        # Non-game Android apps first, then Android games, each sorted alphabetically.
        items.sort(key=lambda a: (1 if a["isGame"] else 0, a["title"].casefold()))
        return {"apps": items, "status": status}

    async def rpc_launch(self, package: str) -> dict:
        try:
            pkg = _package(package)
            spec = await self.launch({"key": pkg})
        except ProviderError as err:
            raise RpcError(str(err)) from None
        env = {**self._session_env(), **spec.env}
        try:
            await asyncio.create_subprocess_exec(
                *spec.argv,
                env=env,
                start_new_session=True,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as err:
            raise RpcError(f"Could not launch Android app: {err}") from None
        return {"launched": True, "packageName": pkg}

    async def rpc_stop(self, package: str) -> dict:
        try:
            pkg = _package(package)
            await self.stop({"key": pkg})
        except ProviderError as err:
            raise RpcError(str(err)) from None
        return {"stopped": True, "packageName": pkg}

    async def rpc_set_enabled(self, enabled: bool) -> dict:
        self.ctx.db.set_setting("android_enabled", bool(enabled))
        if not enabled and hasattr(self.ctx.db, "games") and hasattr(self.ctx.db, "sync_provider"):
            if self.ctx.db.games(self.id):
                self.ctx.db.sync_provider(self.id, [])
        elif enabled:
            await self._apply_tv_mode()
            if hasattr(self.ctx, "library"):
                lib = self.ctx.library
                if hasattr(lib, "refresh_provider"):
                    await lib.refresh_provider(self.id)
        self._notify_apps_changed()
        return self.rpc_status()

    async def rpc_install_apk(self, path: str) -> dict:
        st = self.preflight_status()
        if not st["enabled"] and st["waydroidInstalled"] and st["initialized"]:
            self.ctx.db.set_setting("android_enabled", True)
            await self._apply_tv_mode()
        try:
            await self.install_apk(path)
        except ProviderError as err:
            raise RpcError(str(err)) from None
        if hasattr(self.ctx, "library") and hasattr(self.ctx.library, "refresh_provider"):
            await self.ctx.library.refresh_provider(self.id)
        self._notify_apps_changed()
        return {"installed": True}

    def _download_remote(self, url: str, dest: Path, expected_sha256: str, job) -> None:
        opener = urllib.request.build_opener(_AllowlistedRedirectHandler())
        req = urllib.request.Request(url, headers={"User-Agent": "Mudos/1.0"})
        token = job.run_token() if job is not None and hasattr(job, "run_token") else None
        digest = hashlib.sha256()
        downloaded = 0
        started = time.monotonic()
        try:
            with opener.open(req, timeout=60) as resp:
                _validate_remote_apk_url(resp.geturl())
                raw_len = resp.headers.get("Content-Length") or "0"
                total = int(raw_len) if raw_len.isdigit() else 0
                if total > _MAX_REMOTE_APK_BYTES:
                    raise ProviderError("Remote Android package exceeds the size limit.")
                with dest.open("wb") as out:
                    while True:
                        if job is not None and hasattr(job, "check_stop"):
                            job.check_stop(token)
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        downloaded += len(chunk)
                        if downloaded > _MAX_REMOTE_APK_BYTES:
                            raise ProviderError("Remote Android package exceeds the size limit.")
                        digest.update(chunk)
                        out.write(chunk)
                        if job is not None and hasattr(job, "update"):
                            elapsed = max(0.001, time.monotonic() - started)
                            progress = downloaded / total if total > 0 else -1
                            job.update(
                                stage="Downloading",
                                progress=progress,
                                downloaded=downloaded,
                                total=total,
                                rate=downloaded / elapsed,
                            )
        except urllib.error.HTTPError as err:
            raise ProviderError(f"Download failed (HTTP {err.code}).") from None
        except urllib.error.URLError as err:
            raise ProviderError(f"Download failed: {err.reason}") from None
        except OSError as err:
            raise ProviderError(f"Could not save downloaded package: {err}") from None
        if expected_sha256 and digest.hexdigest().lower() != expected_sha256.lower():
            raise ProviderError("Downloaded package checksum does not match.")

    async def rpc_install_remote(
        self,
        url: str,
        title: str = "",
        package_name: str = "",
        sha256: str = "",
    ) -> dict:
        try:
            clean_url = _validate_remote_apk_url(url)
            clean_sha = str(sha256 or "").strip()
            if clean_sha and not SHA256_HEX.fullmatch(clean_sha):
                raise ProviderError("Invalid SHA-256 checksum.")
            clean_pkg = _package(package_name) if package_name else ""
        except ProviderError as err:
            raise RpcError(str(err)) from None

        url_path = PurePosixPath(urlsplit(clean_url).path)
        ext = ".xapk" if url_path.suffix.lower() == ".xapk" else ".apk"
        slug = clean_pkg or re.sub(r"[^A-Za-z0-9._-]+", "_", url_path.stem or "app")[:64]
        label = str(title or "").strip() or clean_pkg or url_path.name or "Android app"
        game_id = f"{self.id}:{slug}"

        async def work(job) -> None:
            st = self.preflight_status()
            if not st["enabled"] and st["waydroidInstalled"] and st["initialized"]:
                self.ctx.db.set_setting("android_enabled", True)
                await self._apply_tv_mode()
            await self._ready()
            with tempfile.TemporaryDirectory(prefix="mudos-apk-dl-") as tmp_dir:
                dest = Path(tmp_dir) / f"package{ext}"
                if job is not None:
                    job.update(stage="Downloading", progress=-1, force=True)
                await asyncio.to_thread(self._download_remote, clean_url, dest, clean_sha, job)
                if job is not None:
                    job.update(stage="Installing", progress=1.0, force=True)
                await self.install_apk(dest)
            if hasattr(self.ctx, "library") and hasattr(self.ctx.library, "refresh_provider"):
                await self.ctx.library.refresh_provider(self.id)
            self._notify_apps_changed(clean_pkg)

        jobs = getattr(self.ctx, "jobs", None)
        if jobs is not None and hasattr(jobs, "submit"):
            job = jobs.submit(game_id, label, "install", work)
            return {"queued": True, "jobId": job.id, "gameId": game_id, "packageName": clean_pkg}
        try:
            await work(None)
        except ProviderError as err:
            raise RpcError(str(err)) from None
        return {"installed": True, "packageName": clean_pkg}
