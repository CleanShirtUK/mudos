"""Portable Mudos OS seed payload (`mudos-seed.json`).

Written by the Desktop App's USB Stick Creator onto the `MUDOS-SEED` partition
of an installer USB stick, and consumed automatically on first boot by the
3 hardware OS builds (Standard PC, BC-250, Handheld).

Only portable, non-live-token keys and preferences belong here — device-bound
OAuth/Steam login tokens are NEVER exported or copied.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .context import Context

from .system import current_zone  # noqa: E402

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
    romm_token: str = "",
    romm_username: str = "",
    romm_password: str = "",
    ra_username: str = "",
    ra_api_key: str = "",
    ra_token: str = "",
    homesaves_host: str = "",
    homesaves_port: int = 22,
    homesaves_user: str = "",
    homesaves_path: str = "",
    homesaves_password: str = "",
    homesaves_key: dict | None = None,
    wifi_ssid: str = "",
    wifi_psk: str = "",
    theme: str = "liquid",
    flavour: str = "",
    perf_overlay_level: int = 0,
    framegen_enabled: bool = False,
    framegen_multiplier: int = 2,
    timezone: str = "",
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
            "token": romm_token.strip(),
            "username": romm_username.strip(),
            "password": romm_password,
        },
        "retroachievements": {
            "username": ra_username.strip(),
            "apiKey": ra_api_key.strip(),
            "token": ra_token.strip(),
        },
        "homesaves": {
            "host": homesaves_host.strip(),
            "port": int(homesaves_port or 22),
            "user": homesaves_user.strip(),
            "path": homesaves_path.strip(),
            "password": homesaves_password,
            # A key made for this console and already on the server (B12):
            # {key, publicKey, knownHosts}; Home Saves then needs no password.
            **({"consoleKey": dict(homesaves_key)} if homesaves_key and homesaves_key.get("key") else {}),
        },
        "wifi": {
            "ssid": wifi_ssid.strip(),
            "psk": wifi_psk,
        },
        # The seeding machine's zone (B23): a seeded console skips the step.
        "timezone": timezone.strip(),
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
        romm_dir = self.ctx.paths.provider_config("romm")
        romm = _read_json(romm_dir / "auth.json") or _read_json(romm_dir / "config.json")
        hs = _read_json(cfg / "home-saves/settings.json") or _read_json(cfg / "homesaves.json")
        fg = self.ctx.db.setting("framegen", {}) or {}
        po = self.ctx.db.setting("perfoverlay", {}) or {}
        return build_seed_payload(
            build="pc",
            igdb_client_id=str(meta.get("igdb_client_id") or meta.get("igdbClientId") or ""),
            igdb_client_secret=str(meta.get("igdb_client_secret") or meta.get("igdbClientSecret") or ""),
            sgdb_key=str(meta.get("sgdb_key") or meta.get("sgdbKey") or ""),
            romm_url=str(romm.get("url") or ""),
            romm_token=str(romm.get("token") or ""),
            romm_username=str(romm.get("username") or ""),
            romm_password=str(romm.get("password") or ""),
            ra_username=str(ra.get("username") or ""),
            ra_api_key=str(ra.get("api_key") or ra.get("apiKey") or ""),
            ra_token=str(ra.get("token") or ""),
            homesaves_host=str(hs.get("host") or ""),
            homesaves_port=int(hs.get("port") or 22),
            homesaves_user=str(hs.get("user") or ""),
            homesaves_path=str(hs.get("folder") or hs.get("path") or ""),
            perf_overlay_level=int(po.get("level") or 0),
            framegen_enabled=bool(fg.get("enabled", False)),
            framegen_multiplier=int(fg.get("multiplier") or 2),
            timezone=current_zone(),
        )

    @staticmethod
    def _write_secret_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(path)

    async def rpc_apply_file(self, path: str) -> dict[str, Any]:
        """Apply a `mudos-seed.json` file to this Mudos installation (used on OS first boot).

        Writes pre-verified portable keys directly to config offline so early-boot
        DNS/Wi-Fi timing never causes seed keys to be skipped or lost.
        """
        seed_path = Path(path)
        if not seed_path.is_file():
            raise FileNotFoundError(f"Seed file not found: {path}")
        seed = _read_json(seed_path)
        cfg = self.ctx.paths.config
        applied: list[str] = []

        # 1. Metadata API keys (IGDB / SteamGridDB) — write directly offline, then trigger refresh
        meta = seed.get("metadata") or {}
        if any(meta.get(k) for k in ("igdbClientId", "igdbClientSecret", "sgdbKey")):
            existing = _read_json(cfg / "metadata.json")
            for k in ("igdbClientId", "igdbClientSecret", "sgdbKey"):
                if v := str(meta.get(k) or "").strip():
                    existing[k] = v
            self._write_secret_json(cfg / "metadata.json", existing)
            if hasattr(self.ctx, "metadata"):
                try:
                    self.ctx.metadata.schedule()
                except Exception:  # noqa: BLE001
                    pass
            applied.append("metadata")

        # 2. RomM server (prefer modern url + token; fall back to legacy username/password)
        romm = seed.get("romm") or {}
        romm_url = str(romm.get("url") or "").strip().rstrip("/")
        romm_token = str(romm.get("token") or "").strip()
        if romm_url and romm_token:
            romm_auth = self.ctx.paths.provider_config("romm") / "auth.json"
            self._write_secret_json(romm_auth, {"url": romm_url, "token": romm_token})
            if hasattr(self.ctx, "library"):
                self.ctx.library.refresh("romm")
            applied.append("romm")
        elif romm_url and romm.get("username") and romm.get("password"):
            prov = self.ctx.library.providers.get("romm") if hasattr(self.ctx, "library") else None
            if prov and hasattr(prov, "sign_in"):
                try:
                    await prov.sign_in(
                        url=romm_url,
                        username=str(romm["username"]),
                        password=str(romm["password"]),
                    )
                    applied.append("romm")
                except Exception as err:  # noqa: BLE001
                    log.warning("seed: romm sign-in skipped: %s", err)

        # 3. RetroAchievements — write directly offline (preserving emulator token when supplied)
        ra = seed.get("retroachievements") or {}
        ra_user = str(ra.get("username") or "").strip()
        ra_key = str(ra.get("apiKey") or "").strip()
        ra_tok = str(ra.get("token") or "").strip()
        if ra_user and (ra_key or ra_tok):
            existing_ra = _read_json(cfg / "retroachievements.json")
            existing_ra["username"] = ra_user
            if ra_key:
                existing_ra["apiKey"] = ra_key
            if ra_tok:
                existing_ra["token"] = ra_tok
            self._write_secret_json(cfg / "retroachievements.json", existing_ra)
            if hasattr(self.ctx, "achievements") and hasattr(self.ctx.achievements, "_reload_retro"):
                try:
                    self.ctx.achievements._reload_retro()
                except Exception:  # noqa: BLE001
                    pass
            applied.append("retroachievements")

        # 4. Home Saves host/user/folder metadata (passwordless SSH key setup still runs on-device if needed)
        hs = seed.get("homesaves") or {}
        if hs.get("host") and hs.get("user"):
            hs_file = cfg / "home-saves/settings.json"
            existing_hs = _read_json(hs_file)
            if not existing_hs.get("on"):
                existing_hs.update({
                    "host": str(hs.get("host") or "").strip(),
                    "port": int(hs.get("port") or 22),
                    "user": str(hs.get("user") or "").strip(),
                    "folder": str(hs.get("folder") or hs.get("path") or "mudos-saves").strip(),
                })
                self._write_secret_json(hs_file, existing_hs)
                applied.append("homesaves")
                # With a key made for this console: finished without a
                # password, once the server answers (B12).
                ck = hs.get("consoleKey") or {}
                home = getattr(getattr(self.ctx, "saves", None), "home", None)
                if ck.get("key") and ck.get("publicKey") and ck.get("knownHosts") and home is not None:
                    try:
                        home.install_key(str(ck["key"]), str(ck["publicKey"]), str(ck["knownHosts"]))
                        asyncio.get_running_loop().create_task(home.finish_from_seed())
                        applied.append("homesaves-key")
                    except OSError as err:
                        log.warning("seed: home saves key skipped: %s", err)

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

        # 5. Time zone (B23): the seeding machine's, so onboarding skips the step.
        if (zone := str(seed.get("timezone") or "").strip()) and hasattr(self.ctx, "system"):
            self.ctx.db.set_setting("timezone_seed", zone)
            try:
                await self.ctx.system.rpc_set_timezone(zone)
                applied.append("timezone")
            except Exception as err:  # noqa: BLE001
                log.warning("seed: time zone skipped: %s", err)

        return {"ok": True, "applied": applied, "build": seed.get("build", "pc")}
