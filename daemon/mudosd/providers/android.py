"""Local apps in an existing Waydroid session. No runtime provisioning."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .. import procutil
from .base import LaunchSpec, Provider, ProviderError

PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")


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
        apps = {}
        title = None
        for line in output.splitlines():
            field, _, value = line.strip().partition(":")
            if field == "Name":
                if title is not None:
                    raise ProviderError("Could not read the Android app list")
                title = value.strip().replace("\N{MIDDLE DOT}", "-")
            elif field == "packageName":
                key = _package(value.strip())
                apps[key] = {"key": key, "title": title or key, "platform": "android",
                             "installed": True}
                title = None
        if title is not None or (output.strip() and not apps):
            raise ProviderError("Could not read the Android app list")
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
        if not enabled:
            reason = "Android apps are turned off."
        elif not waydroid:
            reason = "Waydroid is not installed on this console."
        elif not binder:
            reason = "This kernel does not have Android Binder support enabled."
        elif not initialized:
            reason = "Waydroid has not been initialized yet."
        return {
            "enabled": enabled,
            "waydroidInstalled": waydroid,
            "binderAvailable": binder,
            "initialized": initialized,
            "ready": bool(enabled and waydroid and binder and initialized),
            "reason": reason,
        }

    def rpc_status(self) -> dict:
        return self.preflight_status()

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
        await self.install_apk(path)
        if hasattr(self.ctx, "library") and hasattr(self.ctx.library, "refresh_provider"):
            await self.ctx.library.refresh_provider(self.id)
        return {"installed": True}
