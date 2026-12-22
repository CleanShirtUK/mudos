"""Online compatibility tuning database & common runner options (F3).

Combines:
1. Canonical ``umu-protonfixes`` / ``umu-database`` game-fix detection so users
   can see when upstream community fixes are active for any Steam/Epic/GOG/Xodus
   game.
2. Community performance presets (ShareDeck API + curated per-profile presets
   for Handheld, BC-250, and Desktop/PC) applied in one click via
   ``tuning.applyRecommended``.
3. Structured translation of common controller-friendly toggles (Wayland, HDR,
   NTSYNC/FSYNC/ESYNC, WineD3D, GameMode, Proton Log, Emulator scaling/backend)
   into runtime env vars and launch wrappers.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .context import Context
    from .providers.base import LaunchSpec

log = logging.getLogger("mudosd.tuning")

UMU_API = "https://umu.openwinecomponents.org/umu_api.php?store={store}&codename={codename}"
SHAREDECK_API = "https://sharedeck.games/api/v1/reports?app_id={app_id}"
PROTONFIXES_RAW = "https://raw.githubusercontent.com/Open-Wine-Components/umu-protonfixes/master/gamefixes-steam/{app_id}.py"

STORE_MAP = {"steam": "steam", "epic": "egs", "gog": "gog", "xodus": "xbox"}
CACHE_TTL = 7 * 86400.0

LOCAL_PROTONFIXES_DIRS = (
    Path("/usr/share/umu/protonfixes"),
    Path("/usr/lib/umu/protonfixes"),
)


def _http_json(url: str, timeout: float = 6.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "mudos"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _http_exists(url: str, timeout: float = 5.0) -> bool:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "mudos"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:  # noqa: BLE001
        return False


class TuningDatabase:
    """Provides community compatibility fixes, recommended presets, and runner toggle translation."""

    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self._cache_path = ctx.paths.data / "tuning-cache.json"
        self._cache: dict[str, dict[str, Any]] = self._load_cache()

    def _load_cache(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._cache_path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_cache(self) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._cache, indent=2))
            tmp.replace(self._cache_path)
        except OSError:
            pass

    def _local_protonfix_exists(self, app_id: str) -> bool:
        home_dirs = [
            self.ctx.paths.home / ".local/share/umu/protonfixes",
            self.ctx.paths.home / ".cache/umu-protonfixes",
        ]
        for base in (*LOCAL_PROTONFIXES_DIRS, *home_dirs):
            for sub in ("gamefixes-steam", "gamefixes-umu", "gamefixes-egs", "gamefixes-gog"):
                if (base / sub / f"{app_id}.py").is_file():
                    return True
        return False

    async def _resolve_umu(self, game: dict) -> tuple[str, str]:
        """Return (umu_id, steam_app_id)."""
        provider = game.get("provider", "")
        extra = game.get("extra") or {}
        if provider == "steam":
            aid = str(extra.get("appId") or game.get("key") or "")
            return (f"umu-{aid}" if aid else ""), aid
        store = STORE_MAP.get(provider)
        if not store:
            return "", ""
        codename = str(extra.get("appName") or extra.get("gogId") or game.get("key") or "")
        if not codename:
            return "", ""
        try:
            rows = await asyncio.to_thread(
                _http_json,
                UMU_API.format(store=urllib.parse.quote(store), codename=urllib.parse.quote(codename)),
            )
            if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                uid = str(rows[0].get("umu_id") or "")
                aid = uid[4:] if uid.startswith("umu-") and uid[4:].isdigit() else ""
                return uid, aid
        except Exception:  # noqa: BLE001
            pass
        return "", ""

    def _fetch_sharedeck(self, app_id: str) -> dict[str, Any] | None:
        if not app_id or not app_id.isdigit():
            return None
        try:
            data = _http_json(SHAREDECK_API.format(app_id=app_id), timeout=5.0)
        except Exception:  # noqa: BLE001
            return None
        reports = data if isinstance(data, list) else (data.get("reports") if isinstance(data, dict) else None)
        if not isinstance(reports, list) or not reports:
            return None
        # Pick highest-rated / most recent report with FPS or TDP data
        best = max(reports, key=lambda r: int((r or {}).get("favourites_count") or 0))
        if not isinstance(best, dict):
            return None
        fps = best.get("framerate_limit") or best.get("average_framerate")
        tdp = best.get("tdp_limit")
        proton = best.get("proton_version") or ""
        parts = []
        if fps:
            parts.append(f"{fps} FPS target")
        if tdp:
            parts.append(f"{tdp}W TDP")
        if proton:
            parts.append(str(proton))
        if not parts:
            return None
        return {
            "source": "ShareDeck",
            "fps": fps,
            "tdp": tdp,
            "protonHint": str(proton),
            "summary": "Community handheld preset: " + " · ".join(parts),
        }

    def _recommended_preset(self, game: dict, sharedeck: dict[str, Any] | None) -> dict[str, Any]:
        provider = game.get("provider", "")
        profile = getattr(self.ctx, "profile", "pc")
        toggles: dict[str, Any] = {}
        env: dict[str, str] = {}
        notes: list[str] = []

        if provider in ("romm", "emulation"):
            sys_id = ((game.get("extra") or {}).get("system") or game.get("platform") or "").lower()
            if sys_id in ("ps2", "gc", "wii", "psp", "dreamcast", "n64"):
                toggles["emuBackend"] = "vulkan"
                toggles["emuScale"] = "2x" if profile == "handheld" else "3x"
                toggles["widescreen"] = True
                notes.append(f"Vulkan · {toggles['emuScale']} upscale · Widescreen")
            elif sys_id in ("nes", "snes", "gb", "gbc", "gba", "megadrive", "ps1"):
                toggles["shader"] = "crt" if sys_id not in ("gb", "gbc", "gba") else "lcd"
                notes.append(f"{toggles['shader'].upper()} retro shader")
        elif provider == "xodus":
            toggles["sync"] = "ntsync"
            toggles["gamemode"] = True
            notes.append("Proton-XO · NTSYNC · GameMode")
        elif provider in ("steam", "epic", "gog", "local") and (game.get("platform") or "").lower() != "linux":
            toggles["sync"] = "ntsync"
            toggles["gamemode"] = True
            if profile == "bc250":
                toggles["wayland"] = True
                notes.append("BC-250: Wayland + NTSYNC + GameMode")
            elif profile == "handheld":
                if sharedeck:
                    notes.append(sharedeck["summary"])
                else:
                    notes.append("Handheld: NTSYNC + GameMode")
            else:
                notes.append("PC: NTSYNC + GameMode")

        return {
            "label": " · ".join(notes),
            "toggles": toggles,
            "env": env,
            "sharedeck": sharedeck,
        }

    # ---- runtime env & wrapper translation ---------------------------------
    def env_for(self, game: dict) -> dict[str, str]:
        """Translate per-game F3 runner toggles into launch environment variables."""
        if not hasattr(self.ctx, "runners"):
            return {}
        opts = self.ctx.runners.game_options(game["id"])
        toggles = opts.get("toggles") or {}
        env: dict[str, str] = {}

        if toggles.get("wayland"):
            env["PROTON_ENABLE_WAYLAND"] = "1"
        if toggles.get("hdr"):
            env["PROTON_ENABLE_HDR"] = "1"
            env["ENABLE_HDR_WSI"] = "1"
        sync = str(toggles.get("sync") or "").lower()
        if sync == "ntsync":
            env["PROTON_USE_NTSYNC"] = "1"
        elif sync == "fsync":
            env["PROTON_USE_NTSYNC"] = "0"
            env["PROTON_NO_FSYNC"] = "0"
        elif sync == "esync":
            env["PROTON_USE_NTSYNC"] = "0"
            env["PROTON_NO_FSYNC"] = "1"
            env["PROTON_NO_ESYNC"] = "0"
        elif sync == "none":
            env["PROTON_USE_NTSYNC"] = "0"
            env["PROTON_NO_FSYNC"] = "1"
            env["PROTON_NO_ESYNC"] = "1"
        if toggles.get("wined3d"):
            env["PROTON_USE_WINED3D"] = "1"
        if toggles.get("protonLog"):
            env["PROTON_LOG"] = "1"

        # Emulator tuning hints
        if toggles.get("emuBackend") and toggles["emuBackend"] != "auto":
            env["MUDOS_EMU_BACKEND"] = str(toggles["emuBackend"])
        if toggles.get("emuScale") and toggles["emuScale"] != "auto":
            env["MUDOS_EMU_SCALE"] = str(toggles["emuScale"])
        if toggles.get("widescreen"):
            env["MUDOS_EMU_WIDESCREEN"] = "1"
        if toggles.get("shader") and toggles["shader"] != "auto":
            env["MUDOS_EMU_SHADER"] = str(toggles["shader"])
        return env

    def wrap_spec(self, game: dict, spec: "LaunchSpec") -> None:
        """Apply wrapper commands requested by F3 toggles (e.g. gamemoderun)."""
        if not hasattr(self.ctx, "runners") or not spec.argv or spec.detached:
            return
        toggles = (self.ctx.runners.game_options(game["id"]) or {}).get("toggles") or {}
        if toggles.get("gamemode"):
            gm = shutil.which("gamemoderun")
            if gm and Path(spec.argv[0]).name != "gamemoderun":
                spec.argv = [gm, *spec.argv]

    # ---- RPC surface -------------------------------------------------------
    async def rpc_for_game(self, game_id: str, force: bool = False) -> dict[str, Any]:
        game = self.ctx.library.game(game_id)
        cached = self._cache.get(game_id)
        if not force and cached and (time.time() - float(cached.get("fetched") or 0)) < CACHE_TTL:
            return cached["data"]

        umu_id, app_id = await self._resolve_umu(game)
        has_fix = False
        if app_id:
            has_fix = self._local_protonfix_exists(app_id)
            if not has_fix:
                has_fix = await asyncio.to_thread(_http_exists, PROTONFIXES_RAW.format(app_id=app_id))
        sharedeck = await asyncio.to_thread(self._fetch_sharedeck, app_id) if app_id else None
        recommended = self._recommended_preset(game, sharedeck)

        parts = []
        if has_fix:
            parts.append(f"Automatic umu-protonfixes patch active ({umu_id})")
        elif umu_id:
            parts.append(f"Mapped to {umu_id} via UMU-Database")
        if sharedeck:
            parts.append(sharedeck["summary"])

        data = {
            "gameId": game_id,
            "umuId": umu_id,
            "steamAppId": app_id,
            "hasFix": has_fix,
            "recommended": recommended,
            "summary": " · ".join(parts),
        }
        self._cache[game_id] = {"fetched": time.time(), "data": data}
        self._save_cache()
        return data

    async def rpc_apply_recommended(self, game_id: str) -> dict[str, Any]:
        info = await self.rpc_for_game(game_id)
        rec = info.get("recommended") or {}
        toggles = dict(rec.get("toggles") or {})
        env = dict(rec.get("env") or {})
        cur = self.ctx.runners.game_options(game_id)
        merged_toggles = {**cur.get("toggles", {}), **toggles}
        merged_env = {**cur.get("env", {}), **env}
        return self.ctx.runners.rpc_set_game(game_id, toggles=merged_toggles, env=merged_env)
