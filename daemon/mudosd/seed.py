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
import os
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .context import Context

from . import seed_accounts  # noqa: E402
from .system import current_zone  # noqa: E402

log = logging.getLogger("mudosd.seed")

SEED_VERSION = 1
VALID_BUILDS = ("pc", "bc250", "handheld")
# The installer copies MUDOS-SEED/mudos-accounts.enc here; the first-boot
# applier (root) hands it to the console user's config, where the daemon can
# delete it once unlocked.
ETC_ACCOUNTS = Path("/etc/mudos/accounts.enc")
# Wrong PINs: three free tries, then 30 s doubling up to an hour.
UNLOCK_FREE_TRIES = 3
UNLOCK_BASE_DELAY = 30
UNLOCK_MAX_DELAY = 3600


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
    theme: str = "neubrutalism",
    flavour: str = "",
    perf_overlay_level: int = 0,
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
            # As it is: a network's name may start or end with a space.
            "ssid": wifi_ssid if wifi_ssid.strip() else "",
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
            # No frameGenEnabled: frame generation is turned on per game (B34).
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
            framegen_multiplier=int(fg.get("multiplier") or 2),
            timezone=current_zone(),
        )

    @staticmethod
    def _write_secret_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Private from its first moment, and on the disk before it counts.
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise

    async def rpc_apply_file(self, path: str) -> dict[str, Any]:
        """Apply a `mudos-seed.json` file to this Mudos installation (used on OS first boot).

        Writes pre-verified portable keys directly to config offline so early-boot
        DNS/Wi-Fi timing never causes seed keys to be skipped or lost.
        """
        seed_path = Path(path)
        if not seed_path.is_file():
            raise FileNotFoundError(f"Seed file not found: {path}")
        seed = _read_json(seed_path)
        return await self._apply_seed(seed)

    async def _apply_seed(self, seed: dict[str, Any]) -> dict[str, Any]:
        cfg = self.ctx.paths.config
        applied: list[str] = []
        failed: list[str] = []          # sections to be kept for another try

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
                    failed.append("romm")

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
            # P15: tell the shell (onboarding's and System's account rows),
            # which otherwise reads it as not signed in until reopened.
            achievements = getattr(self.ctx, "achievements", None)
            if achievements is not None and hasattr(achievements, "rpc_retro_status"):
                try:
                    self.ctx.rpc.notify("achievements.retroChanged", achievements.rpc_retro_status())
                except Exception as err:  # noqa: BLE001 - only a status
                    log.info("RetroAchievements status after the seed: %s", err)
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
                        failed.append("homesaves")

        # 4. Defaults (PerfOverlay, FrameGen)
        defaults = seed.get("defaults") or {}
        if "perfOverlayLevel" in defaults and hasattr(self.ctx, "perfoverlay"):
            try:
                await self.ctx.perfoverlay.rpc_set(level=int(defaults["perfOverlayLevel"]), live_only=False)
                applied.append("perfoverlay")
            except Exception as err:  # noqa: BLE001
                log.warning("seed: perfoverlay skipped: %s", err)
        # An older stick's frameGenEnabled is not applied: frame generation
        # is turned on per game (B34); its multiplier is kept.
        if "frameGenMultiplier" in defaults and hasattr(self.ctx, "framegen"):
            try:
                self.ctx.framegen.rpc_set(multiplier=int(defaults.get("frameGenMultiplier") or 2))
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

        return {"ok": True, "applied": applied, "failed": failed, "build": seed.get("build", "pc")}

    # ---- the PIN-encrypted accounts bundle (mudos-accounts.enc) ----------------
    def _bundle_paths(self) -> list[Path]:
        return [self.ctx.paths.config / "seed" / "accounts.enc", ETC_ACCOUNTS]

    def _bundle(self) -> tuple[Path | None, dict[str, Any]]:
        for path in self._bundle_paths():
            try:
                return path, seed_accounts.bundle_header(path.read_bytes())
            except (OSError, ValueError):
                continue
        return None, {}

    def _unlock_state_path(self) -> Path:
        return self.ctx.paths.config / "seed" / "unlock.json"

    def _unlock_state(self) -> dict[str, Any]:
        return _read_json(self._unlock_state_path())

    @staticmethod
    def _retry_in(state: dict[str, Any]) -> int:
        return max(0, int(float(state.get("until") or 0) - time.time() + 0.999))

    def rpc_status(self) -> dict[str, Any]:
        """Whether a seed left accounts waiting for their PIN, and which."""
        path, header = self._bundle()
        state = self._unlock_state()
        ids = [str(a) for a in header.get("accounts") or []]
        return {
            "pendingAccounts": path is not None,
            "accounts": [{"id": a, "name": seed_accounts.NAMES.get(a, a)} for a in ids],
            "failures": int(state.get("failures") or 0),
            "retryIn": self._retry_in(state),
            "runtimesPending": seed_accounts.pending_runtimes(self.ctx.paths.config),
        }

    async def rpc_unlock_accounts(self, pin: str) -> dict[str, Any]:
        """Open the seeded accounts with their 6-digit PIN and sign this console in."""
        path, _header = self._bundle()
        if path is None:
            return {"ok": False, "reason": "none", "message": "There are no accounts waiting to be unlocked."}
        state = self._unlock_state()
        if (wait := self._retry_in(state)) > 0:
            return {"ok": False, "reason": "wait", "retryIn": wait,
                    "message": f"Too many tries. Try again in {wait} seconds."}
        pin = str(pin or "").strip()
        try:
            payload = await asyncio.to_thread(seed_accounts.decrypt_bundle, path.read_bytes(), pin)
        except seed_accounts.BadPin:
            failures = int(state.get("failures") or 0) + 1
            delay = 0 if failures < UNLOCK_FREE_TRIES else min(
                UNLOCK_MAX_DELAY, UNLOCK_BASE_DELAY * 2 ** (failures - UNLOCK_FREE_TRIES))
            self._write_secret_json(self._unlock_state_path(), {**state, "failures": failures, "until": time.time() + delay})
            log.warning("seed: wrong accounts PIN (%d)", failures)
            return {"ok": False, "reason": "pin", "failures": failures, "retryIn": delay,
                    "message": "That PIN does not match the one Mudos Desktop showed."}
        except (OSError, ValueError, KeyError) as err:
            log.error("seed: accounts bundle unreadable (%s)", type(err).__name__)
            return {"ok": False, "reason": "bad", "message": "The accounts on the USB stick could not be read."}
        # What an earlier try stored: the player may have signed in anew since.
        done = [str(a) for a in state.get("done") or []]
        accounts = payload.get("accounts") if isinstance(payload.get("accounts"), dict) else {}
        payload = {**payload, "accounts": {a: e for a, e in accounts.items() if a not in done}}
        if "settings" in done:
            payload.pop("settings", None)
        result = await self._apply_accounts(payload)
        await asyncio.to_thread(os.sync)        # on the disk before the only other copy goes
        if again := [a for a, why in result["failed"].items() if why == "store"]:
            done += [a for a in (*accounts, "settings") if a not in again and a not in done]
            self._write_secret_json(self._unlock_state_path(), {"done": done})
            names = ", ".join(seed_accounts.NAMES.get(a, a) for a in again)
            return {"ok": False, "reason": "store", **result,
                    "message": f"Not everything could be stored yet: {names}. Enter the PIN again to try once more."}
        # Applied: the bundle and its attempt count go at once.
        self._forget_bundle()
        return {"ok": True, **result}

    def rpc_discard_accounts(self) -> dict[str, Any]:
        """Forget the seeded accounts (the PIN is lost): sign in to each store instead."""
        self._forget_bundle()
        return {"ok": True}

    def _forget_bundle(self) -> None:
        for p in self._bundle_paths():
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        self._unlock_state_path().unlink(missing_ok=True)

    async def _apply_accounts(self, payload: dict[str, Any]) -> dict[str, Any]:
        roots = seed_accounts.Roots.from_paths(self.ctx.paths)
        applied: list[str] = []
        failed: dict[str, str] = {}
        accounts = payload.get("accounts") if isinstance(payload.get("accounts"), dict) else {}
        for aid, entry in accounts.items():
            if not isinstance(entry, dict):
                continue
            try:
                if aid in seed_accounts.RUNTIMES:
                    seed_accounts.stash_runtime(self.ctx.paths.config, aid, entry)
                    applied.append(aid)
                    continue
                if aid not in seed_accounts.ACCOUNT_FILES:
                    continue
                if aid == "xodus":
                    stored = await asyncio.to_thread(seed_accounts.apply_keyring, entry)
                    if stored < len(seed_accounts.XODUS_KEYRING_ITEMS):
                        raise OSError("the keyring did not take the Xbox sign-in")
                if seed_accounts.apply_account_files(roots, aid, entry):
                    applied.append(aid)
            except Exception as err:  # noqa: BLE001 - one account never stops the others
                log.warning("seed: %s account not applied (%s)", aid, type(err).__name__)
                # Damaged data never gets better; a full disk or a locked keyring does.
                failed[aid] = "store" if isinstance(err, OSError) else type(err).__name__
        if isinstance(payload.get("settings"), dict) and payload["settings"]:
            try:
                res = await self._apply_seed(payload["settings"])
                applied += [f"settings:{a}" for a in res.get("applied", [])]
                if res.get("failed"):
                    failed["settings"] = "store"
            except Exception as err:  # noqa: BLE001
                log.warning("seed: seeded settings not applied (%s)", type(err).__name__)
                failed["settings"] = "store" if isinstance(err, OSError) else type(err).__name__
        self.apply_pending_runtimes()
        library = getattr(self.ctx, "library", None)
        if library is not None and hasattr(library, "refresh"):
            for aid in applied:
                if aid in seed_accounts.ACCOUNT_FILES and aid in getattr(library, "providers", {}):
                    try:
                        library.refresh(aid)
                    except Exception:  # noqa: BLE001
                        pass
        social = getattr(self.ctx, "social", None)
        if social is not None and hasattr(social, "refresh") and any(a in ("discord", "fluxer") for a in applied):
            for net in (getattr(social, "networks", None) or {}).values():
                if hasattr(net, "reload_session"):
                    net.reload_session()   # Fluxer reads its session only at start
            asyncio.get_running_loop().create_task(social.refresh())
        log.info("seed: accounts applied: %s", ", ".join(applied) or "none")
        return {"applied": applied, "failed": failed,
                "runtimesPending": seed_accounts.pending_runtimes(self.ctx.paths.config)}

    def apply_pending_runtimes(self, only: str | None = None) -> list[str]:
        """Put seeded launcher sign-ins into their prefixes once those exist
        (on unlock, at start, after Connect's setup, before Battle.net starts)."""
        roots = seed_accounts.Roots.from_paths(self.ctx.paths)
        done = []
        for rid in seed_accounts.pending_runtimes(self.ctx.paths.config):
            if only and rid != only:
                continue
            try:
                if seed_accounts.apply_pending_runtime(roots, rid):
                    done.append(rid)
                    log.info("seed: %s signed in from the seed", rid)
            except (OSError, ValueError, KeyError) as err:
                log.warning("seed: %s not applied yet (%s)", rid, type(err).__name__)
        return done


# Keys and servers that are secrets: with an accounts PIN they travel in the
# encrypted bundle, and mudos-seed.json keeps only what the installer and the
# first boot need before anyone is at the console (Wi-Fi, time zone, look).
SECRET_SECTIONS = ("metadata", "romm", "retroachievements", "homesaves")


# What may travel in a plain (unencrypted) mudos-seed.json of each secret
# section: where the server is and who signs in, never a key, token,
# password or SSH private key (v1 review P1-2). The console asks for the rest.
PLAIN_SAFE_FIELDS = {
    "metadata": (),
    "romm": ("url", "username"),
    "retroachievements": ("username",),
    "homesaves": ("host", "port", "user", "path"),
}


def strip_secrets(payload: dict[str, Any]) -> dict[str, Any]:
    """A copy of a seed with every secret removed, for a stick with no
    accounts PIN: a lost or lent installer stick then carries no
    credential (Wi-Fi stays: the installer needs it unattended)."""
    out = {k: v for k, v in payload.items() if k not in SECRET_SECTIONS}
    for section, keep in PLAIN_SAFE_FIELDS.items():
        src = payload.get(section)
        if isinstance(src, dict):
            kept = {k: src[k] for k in keep if k in src}
            if any(v not in ("", None) for v in kept.values()):
                out[section] = kept
    return out


def split_seed(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(plain mudos-seed.json, secret settings for mudos-accounts.enc)."""
    plain = {k: v for k, v in payload.items() if k not in SECRET_SECTIONS}
    secret = {k: payload[k] for k in SECRET_SECTIONS if k in payload}
    return plain, secret
