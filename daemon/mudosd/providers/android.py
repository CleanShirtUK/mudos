"""Local apps in an existing Waydroid session. No runtime provisioning."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
from pathlib import Path

from .. import procutil
from ..rpc import RpcError
from .base import LaunchSpec, Provider, ProviderError

PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")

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


class AndroidProvider(Provider):
    id = "android"
    name = "Android"
    kind = "system"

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

    async def _run(self, argv: list[str]) -> str:
        await self._ready()
        errors = []
        try:
            output = await procutil.run(argv, timeout=60, said=errors)
        except (OSError, procutil.CommandError):
            raise ProviderError("Could not run the Android command") from None
        # Waydroid logs some D-Bus failures but still exits successfully.
        if (re.search(r"failed|session is stopped|not initialized|error:", errors[0], re.IGNORECASE)
                or output.lower().startswith(("waydroid is not initialized", "error:", "failed"))):
            raise ProviderError("Check that Android is running")
        return output

    async def catalogue(self) -> list[dict]:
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
        # The CLI hands off to Android and exits immediately.
        return LaunchSpec(["waydroid", "app", "launch", _package(game["key"])], detached=True)

    async def stop(self, game: dict) -> None:
        package = _package(game["key"])
        status = await self._run(["waydroid", "status"])
        # Only address Waydroid's default bridge. Never use the default ADB device.
        match = re.search(r"^IP address:\s*192\.168\.240\.([0-9]{1,3})\s*$", status, re.MULTILINE)
        if not match or not 2 <= int(match[1]) <= 254 or not shutil.which("adb"):
            raise ProviderError("Connect ADB to Waydroid first")
        target = f"192.168.240.{int(match[1])}:5555"
        await self._run(["adb", "-s", target, "shell", "am", "force-stop", package])

    async def install_apk(self, path: str | Path) -> None:
        await self._ready()
        apk = Path(path)
        if not apk.is_absolute() or apk.suffix.lower() != ".apk" or not apk.is_file():
            raise ProviderError("Choose an APK file")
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
        initialized = Path("/var/lib/waydroid/waydroid.cfg").is_file()
        reason = ""
        setup_hint = ""
        if not waydroid:
            reason = "Waydroid is not installed on this console."
            setup_hint = "Install Waydroid and run 'sudo waydroid init' to enable Android apps and APK installs."
        elif not binder:
            reason = "This kernel does not have Android Binder support enabled."
            setup_hint = "Boot a kernel with Android binderfs support enabled before using Waydroid."
        elif not initialized:
            reason = "Waydroid has not been initialized yet." if enabled else "Android apps are turned off and Waydroid is not initialized."
            setup_hint = "Run 'sudo waydroid init' once to download the Android image, then turn Android apps on."
        elif not enabled:
            reason = "Android apps are turned off."
            setup_hint = "Turn on Android apps to list installed Waydroid apps or install APK files."
        else:
            setup_hint = "Waydroid is ready. Launch installed Android apps or install an APK file."
        return {
            "enabled": enabled,
            "waydroidInstalled": waydroid,
            "binderAvailable": binder,
            "initialized": initialized,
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
        launcher = getattr(self.ctx, "launcher", None)
        raw_env = getattr(launcher, "session_env", None)
        session_env = raw_env if isinstance(raw_env, dict) else {}
        env = {**os.environ, **session_env, **spec.env}
        for key in ("INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET", "LISTEN_FDS", "LISTEN_PID"):
            env.pop(key, None)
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
        elif enabled and hasattr(self.ctx, "library"):
            lib = self.ctx.library
            if hasattr(lib, "refresh_provider"):
                await lib.refresh_provider(self.id)
        return self.rpc_status()

    async def rpc_install_apk(self, path: str) -> dict:
        try:
            await self.install_apk(path)
        except ProviderError as err:
            raise RpcError(str(err)) from None
        if hasattr(self.ctx, "library") and hasattr(self.ctx.library, "refresh_provider"):
            await self.ctx.library.refresh_provider(self.id)
        return {"installed": True}
