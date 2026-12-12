"""Portable Mudos OS seed payload (`mudos-seed.json`).

Written by the Desktop App's USB Stick Creator onto the `MUDOS-SEED` partition
of an installer USB stick, and consumed automatically on first boot by the
3 hardware OS builds (Standard PC, BC-250, Handheld).

Only portable, non-live-token keys and preferences belong here — device-bound
OAuth/Steam login tokens are NEVER exported or copied.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.seed")

SEED_VERSION = 1
VALID_BUILDS = ("pc", "bc250", "handheld")


def build_seed_payload(
    *,
    build: str = "pc",
    igdb_client_id: str = "",
    igdb_client_secret: str = "",
    sgdb_key: str = "",
    romm_url: str = "",
    romm_username: str = "",
    romm_password: str = "",
    ra_username: str = "",
    ra_api_key: str = "",
    homesaves_host: str = "",
    homesaves_port: int = 22,
    homesaves_user: str = "",
    homesaves_path: str = "",
    homesaves_password: str = "",
    wifi_ssid: str = "",
    wifi_psk: str = "",
    theme: str = "",
    flavour: str = "",
    perf_overlay_level: int = 0,
    framegen_enabled: bool = False,
    framegen_multiplier: int = 2,
) -> dict[str, Any]:
    """Create a validated, portable mudos-seed.json dictionary."""
    b = build if build in VALID_BUILDS else "pc"
    return {
        "version": SEED_VERSION,
        "build": b,
        "metadata": {
            "igdbClientId": igdb_client_id.strip(),
            "igdbClientSecret": igdb_client_secret.strip(),
            "sgdbKey": sgdb_key.strip(),
        },
        "romm": {
            "url": romm_url.strip().rstrip("/"),
            "username": romm_username.strip(),
            "password": romm_password,
        },
        "retroachievements": {
            "username": ra_username.strip(),
            "apiKey": ra_api_key.strip(),
        },
        "homesaves": {
            "host": homesaves_host.strip(),
            "port": int(homesaves_port or 22),
            "user": homesaves_user.strip(),
            "path": homesaves_path.strip(),
            "password": homesaves_password,
        },
        "wifi": {
            "ssid": wifi_ssid.strip(),
            "psk": wifi_psk,
        },
        "appearance": {
            "theme": theme.strip(),
            "flavour": flavour.strip(),
        },
        "defaults": {
            "perfOverlayLevel": max(0, min(4, int(perf_overlay_level or 0))),
            "frameGenEnabled": bool(framegen_enabled),
            "frameGenMultiplier": int(framegen_multiplier) if int(framegen_multiplier or 2) in (2, 3, 4) else 2,
        },
    }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class SeedService:
    """Exports portable non-live-token keys from mudosd and applies seed files on first boot."""

    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx

    def rpc_export(self) -> dict[str, Any]:
        """Export all portable non-live-token keys currently configured on this machine."""
        cfg = self.ctx.paths.config
        meta = _read_json(cfg / "metadata.json")
        ra = _read_json(cfg / "retroachievements.json")
        romm = _read_json(self.ctx.paths.provider_config("romm") / "config.json")
        hs = _read_json(cfg / "homesaves.json")
        fg = self.ctx.db.setting("framegen", {}) or {}
        po = self.ctx.db.setting("perfoverlay", {}) or {}
        return build_seed_payload(
            build="pc",
            igdb_client_id=str(meta.get("igdb_client_id") or meta.get("igdbClientId") or ""),
            igdb_client_secret=str(meta.get("igdb_client_secret") or meta.get("igdbClientSecret") or ""),
            sgdb_key=str(meta.get("sgdb_key") or meta.get("sgdbKey") or ""),
            romm_url=str(romm.get("url") or ""),
            romm_username=str(romm.get("username") or ""),
            romm_password=str(romm.get("password") or ""),
            ra_username=str(ra.get("username") or ""),
            ra_api_key=str(ra.get("api_key") or ra.get("apiKey") or ""),
            homesaves_host=str(hs.get("host") or ""),
            homesaves_port=int(hs.get("port") or 22),
            homesaves_user=str(hs.get("user") or ""),
            homesaves_path=str(hs.get("path") or ""),
            perf_overlay_level=int(po.get("level") or 0),
            framegen_enabled=bool(fg.get("enabled", False)),
            framegen_multiplier=int(fg.get("multiplier") or 2),
        )

    async def rpc_apply_file(self, path: str) -> dict[str, Any]:
        """Apply a `mudos-seed.json` file to this Mudos installation (used on OS first boot)."""
        seed_path = Path(path)
        if not seed_path.is_file():
            raise FileNotFoundError(f"Seed file not found: {path}")
        seed = _read_json(seed_path)
        applied: list[str] = []

        # 1. Metadata API keys (IGDB / SteamGridDB)
        meta = seed.get("metadata") or {}
        if any(meta.get(k) for k in ("igdbClientId", "igdbClientSecret", "sgdbKey")):
            try:
                await self.ctx.metadata.rpc_set_keys(
                    igdb_client_id=str(meta.get("igdbClientId") or ""),
                    igdb_client_secret=str(meta.get("igdbClientSecret") or ""),
                    sgdb_key=str(meta.get("sgdbKey") or ""),
                )
                applied.append("metadata")
            except Exception as err:  # noqa: BLE001
                log.warning("seed: metadata keys skipped: %s", err)

        # 2. RomM server
        romm = seed.get("romm") or {}
        if romm.get("url") and romm.get("username") and romm.get("password"):
            prov = self.ctx.library.providers.get("romm")
            if prov and hasattr(prov, "sign_in"):
                try:
                    await prov.sign_in(
                        url=str(romm["url"]),
                        username=str(romm["username"]),
                        password=str(romm["password"]),
                    )
                    applied.append("romm")
                except Exception as err:  # noqa: BLE001
                    log.warning("seed: romm sign-in skipped: %s", err)

        # 3. RetroAchievements
        ra = seed.get("retroachievements") or {}
        if ra.get("username") and ra.get("apiKey"):
            try:
                await self.ctx.achievements.rpc_retro_sign_in(
                    str(ra["username"]), "", str(ra["apiKey"])
                )
                applied.append("retroachievements")
            except Exception as err:  # noqa: BLE001
                log.warning("seed: retroachievements skipped: %s", err)

        # 4. Defaults (PerfOverlay, FrameGen)
        defaults = seed.get("defaults") or {}
        if "perfOverlayLevel" in defaults and hasattr(self.ctx, "perfoverlay"):
            try:
                await self.ctx.perfoverlay.rpc_set(level=int(defaults["perfOverlayLevel"]), live_only=False)
                applied.append("perfoverlay")
            except Exception as err:  # noqa: BLE001
                log.warning("seed: perfoverlay skipped: %s", err)
        if "frameGenEnabled" in defaults and hasattr(self.ctx, "framegen"):
            try:
                self.ctx.framegen.rpc_set(
                    enabled=bool(defaults["frameGenEnabled"]),
                    multiplier=int(defaults.get("frameGenMultiplier") or 2),
                )
                applied.append("framegen")
            except Exception as err:  # noqa: BLE001
                log.warning("seed: framegen skipped: %s", err)

        return {"ok": True, "applied": applied, "build": seed.get("build", "pc")}
