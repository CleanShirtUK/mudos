"""Post-processing: MAKO Renderer (default) or lsfg-vk (fallback).

Covers Frame Generation (Fixed or Adaptive), spatial scaling, Anti-Lag,
GPU Headroom, HDR quality, built-in MAKO Shaders (vkBasalt), and per-game
public ReShade presets. Only one frame-generation Vulkan layer may load in a
game: each backend explicitly disables the other via environment variables.

MAKO ships its own built-in model (MAKO FG), scaler (MAKO Scaler), and
shaders, so no Lossless Scaling purchase is required by default. Optional
Lossless Scaling models (LSFG 3.1 / 4.0, LS1) and the lsfg-vk fallback use
Lossless.dll or lsfg-vk.dll from the player's own copy of Lossless Scaling
(Steam app 993090).
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import reshade
from .providers.base import ProviderError
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.framegen")

LAYER_FILES = [Path("/usr/share/vulkan/implicit_layer.d/VkLayer_LSFGVK_frame_generation.json"),
               Path("/etc/vulkan/implicit_layer.d/VkLayer_LSFGVK_frame_generation.json")]
MAKO_LAYER_FILES = [Path("/usr/share/vulkan/implicit_layer.d/VkLayer_MAKO_render.json"),
                    Path("/etc/vulkan/implicit_layer.d/VkLayer_MAKO_render.json")]
LOSSLESS_APP = "993090"
LOSSLESS_ID = f"steam:{LOSSLESS_APP}"
LOSSLESS_BRANCH = "lsfg-vk"   # the only build that ships lsfg-vk.dll
OWNED_TTL = 600.0             # how long Steam's answer on owning it is kept
BRANCH_FOLDER = "Lossless Scaling lsfg-vk"
PROFILE = "mudos"
BACKENDS = ["mako", "lsfg"]
MODELS = ["mako-fg", "lossless-scaling"]
LSFG_MODELS = ["lsfg-3.1", "lsfg-4.0"]
FG_MODES = ["fixed", "adaptive"]
GPU_HEADROOMS = [0, 5, 10, 15, 20]
HDR_QUALITIES = ["performance", "balanced", "quality"]
SCALING_METHODS = ["mako", "ls1", "native"]
SCALING_FACTORS = [1.25, 1.5, 1.75, 2.0]
MULTIPLIERS = [2, 3, 4]
TARGET_FPS_CHOICES = [0, 60, 90, 120]
# How post-processing runs, for each game it is turned on for. There is no
# console-wide on (UAT 2026-12-22): a game already at the screen's refresh
# rate only loses real frames, and an emulator slows down with it.
DEFAULTS = {
    "backend": "mako",
    "frameGenEnabled": True,
    "fgMode": "fixed",
    "targetFps": 0,
    "multiplier": 2,
    "flowScale": 0.8,
    "performance": True,
    "model": "mako-fg",
    "lsfgModel": "lsfg-3.1",
    "ultraPerformance": False,
    "antiLag": False,
    "gpuHeadroom": 0,
    "hdrQuality": "performance",
    "scaling": False,
    "scalingMethod": "mako",
    "scalingFactor": 1.5,
    "scalingSharpness": 0.8,
    "scalingAntiAliasing": False,
    "shaders": False,
    "shaderSharpening": "none",
    "shaderSharpness": 0.4,
    "shaderAntiAliasing": "none",
    "shaderEffects": [],
}


# Games an emulator runs (RomM's and the emulation library's), unless their
# platform is a PC's: their page warns that frame generation slows them.
EMULATED_PROVIDERS = frozenset({"romm", "emulation"})
PC_PLATFORMS = frozenset({"windows", "linux", "pc", "win"})


class FrameGen:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.active: dict | None = None   # settings the running game started with, or None
        self._active_backend: str | None = None
        self._active_game_id: str | None = None
        self._active_shaders_loaded: bool = False
        self._owned: tuple[float, bool | None] = (0.0, None)   # (when asked, answer) from Steam

    # ---- state -------------------------------------------------------------
    @property
    def config_file(self) -> Path:
        return self.ctx.paths.home / ".config/lsfg-vk/conf.toml"

    @property
    def mako_config_file(self) -> Path:
        return self.ctx.paths.home / ".config/mako-render/conf.toml"

    @property
    def vkbasalt_config_file(self) -> Path:
        return self.ctx.paths.home / ".config/mako-render/vkbasalt-mudos.conf"

    def mako_installed(self) -> bool:
        user_layer = self.ctx.paths.home / ".local/share/vulkan/implicit_layer.d/VkLayer_MAKO_render.json"
        return any(p.is_file() for p in (*MAKO_LAYER_FILES, user_layer))

    def lsfg_installed(self) -> bool:
        return any(p.is_file() for p in LAYER_FILES)

    def layer_installed(self) -> bool:
        return self.mako_installed() or self.lsfg_installed()

    def vkbasalt_installed(self) -> bool:
        return reshade.mako_vkbasalt_dir(self.ctx.paths.home) is not None

    def _lsfg_layer_available(self) -> bool:
        # Respect tests that monkeypatch layer_installed() directly.
        return self.lsfg_installed() or (self.layer_installed() and not self.mako_installed())

    def effective_backend(self, s: dict | None = None) -> str:
        """Choose the active backend: MAKO by default, falling back to lsfg-vk
        when MAKO is absent and lsfg-vk is available."""
        cfg = s if s is not None else self.settings()
        chosen = cfg.get("backend", "mako")
        if chosen == "lsfg":
            return "lsfg"
        if self.mako_installed():
            return "mako"
        if self._lsfg_layer_available():
            return "lsfg"
        return "mako"

    def lossless_dirs(self) -> list[Path]:
        """Where Lossless Scaling may be: any Steam library folder (including
        secondary drives from libraryfolders.vdf), or the console's own library."""
        from .providers.steam_desktop import steam_library_folders
        roots: list[Path] = [self.ctx.paths.home / ".local/share/Steam", self.ctx.paths.install_root("steam")]
        for extra in steam_library_folders(self.ctx.paths.home):
            if extra not in roots:
                roots.append(extra)
        out: list[Path] = []
        seen: set[Path] = set()
        for name in (BRANCH_FOLDER, "Lossless Scaling"):
            for root in roots:
                d = root / "steamapps/common" / name
                if d.is_dir() and d.resolve() not in seen:
                    seen.add(d.resolve())
                    out.append(d)
        return out

    def dll(self) -> Path | None:
        """lsfg-vk.dll, which only Lossless Scaling's "lsfg-vk" Steam branch
        ships. The public branch's Lossless.dll lacks lsfg-vk 2's shaders, and
        a game started with it fails to set up frame generation in a way that
        exhausts the console's memory, so it is never used."""
        for folder in self.lossless_dirs():
            for path in (folder / "lsfg-vk.dll", *folder.glob("*/lsfg-vk.dll")):
                if path.is_file():
                    return path
        return None

    def lossless_dll(self) -> Path | None:
        """Lossless.dll (public branch, supported by MAKO) or lsfg-vk.dll."""
        for folder in self.lossless_dirs():
            for name in ("Lossless.dll", "lsfg-vk.dll"):
                for path in (folder / name, *folder.glob(f"*/{name}")):
                    if path.is_file():
                        return path
        return None

    def settings(self) -> dict:
        saved = self.ctx.db.setting("framegen", {}) or {}
        merged = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
        merged["shaderEffects"] = list(merged.get("shaderEffects") or [])
        return merged

    def game_setting(self, game_id: str) -> str:
        """"default" (follow the console setting), "on" or "off"."""
        return (self.ctx.db.setting("framegen_games", {}) or {}).get(game_id, "default")

    def game_preset(self, game_id: str) -> str:
        """Active ReShade preset ID for ``game_id``, or ``""``."""
        return str((self.ctx.db.setting("reshade_presets", {}) or {}).get(game_id) or "")

    def _preset_dir_for(self, game_id: str, preset_id: str) -> Path | None:
        if not preset_id:
            return None
        for meta in reshade.list_presets(self.ctx.paths, game_id):
            if meta.get("id") == preset_id and meta.get("dir"):
                p = Path(meta["dir"])
                if p.is_dir():
                    return p
        return None

    def _shaders_active(self, s: dict, game_id: str | None = None) -> bool:
        if s.get("shaders") or s.get("shaderEffects"):
            return True
        if s.get("shaderSharpening", "none") != "none" or s.get("shaderAntiAliasing", "none") != "none":
            return True
        return bool(game_id and self.game_preset(game_id))

    def emulated(self, game_id: str) -> bool:
        """An emulator's game: it runs one emulated frame per frame it shows,
        so generated frames slow the game itself down (and starve its sound)
        instead of making it smoother; its page says so. Steam Deck UAT
        2026-12-22: RetroArch at half speed with crackling audio under 2x.
        A PC game in RomM is not."""
        provider, _, _ = game_id.partition(":")
        if provider not in EMULATED_PROVIDERS:
            return False
        try:
            game = self.ctx.db.game(game_id) or {}
        except Exception:  # noqa: BLE001 - no database: by its provider alone
            game = {}
        return str(game.get("platform") or "").lower() not in PC_PLATFORMS

    def enabled_for(self, game_id: str) -> bool:
        """Only for a game it is turned on for. ("default", from when there
        was a console-wide setting, is off.)"""
        return self.game_setting(game_id) == "on"

    def _needs_lossless(self, s: dict | None = None, backend: str | None = None) -> bool:
        cfg = s if s is not None else self.settings()
        be = backend or self.effective_backend(cfg)
        if be == "lsfg":
            return True
        needs_fg_dll = bool(cfg.get("frameGenEnabled", True)) and cfg["model"] == "lossless-scaling"
        needs_ls1 = bool(cfg.get("scaling")) and cfg["scalingMethod"] == "ls1"
        return needs_fg_dll or needs_ls1

    def ready(self) -> str:
        """Why post-processing cannot run, or "" when it can."""
        s = self.settings()
        be = self.effective_backend(s)
        if be == "mako":
            if not self.mako_installed():
                return "MAKO is not installed on this console."
            if self._needs_lossless(s, be) and not self.lossless_dll():
                return "Install Lossless Scaling from your Steam library to use this model."
            return ""
        if not self._lsfg_layer_available():
            return "lsfg-vk is not installed on this console."
        if not self.dll():
            return "Install Lossless Scaling from your Steam library first."
        return ""

    # ---- for the launcher --------------------------------------------------
    def env_for(self, game: dict) -> dict[str, str]:
        """Environment for a game about to start: selects MAKO or lsfg-vk
        when post-processing (or a ReShade preset) is on for it, strictly
        disabling the other."""
        self.active = None
        self._active_backend = None
        self._active_game_id = None
        self._active_shaders_loaded = False
        game_id = game["id"]
        preset_id = self.game_preset(game_id)
        if (not self.enabled_for(game_id) and not preset_id) or self.ready():
            return {}
        s = self.settings()
        be = self.effective_backend(s)
        self.active = s
        self._active_backend = be
        self._active_game_id = game_id
        if be == "mako":
            self._write_mako(s)
            shaders_on = self._shaders_active(s, game_id)
            log.info("%s: MAKO post-processing (fg=%s %dx, scaling=%s, shaders=%s)",
                     game_id, s["frameGenEnabled"], s["multiplier"], s["scaling"], shaders_on)
            env = {
                "ENABLE_MAKO": "1",
                "MAKO_CONFIG": str(self.mako_config_file),
                "MAKO_PROFILE": PROFILE,
                "DISABLE_LSFGVK": "1",
                "DISABLE_LSFG": "1",
            }
            if s["scaling"]:
                env["ENABLE_MAKO_SPATIAL_SCALING"] = "1"
            else:
                env["DISABLE_MAKO_SPATIAL_SCALING"] = "1"
            if s["antiLag"]:
                env["MAKO_ANTI_LAG"] = "1"
            vk_dir = reshade.mako_vkbasalt_dir(self.ctx.paths.home)
            self._active_shaders_loaded = bool(shaders_on)
            if vk_dir or shaders_on:
                self._write_vkbasalt(s, game_id)
                env["VKBASALT_CONFIG_FILE"] = str(self.vkbasalt_config_file)
                env["VKBASALT_CONFIG_RELOAD"] = "1"
            if vk_dir:
                env["VK_ADD_IMPLICIT_LAYER_PATH"] = str(vk_dir)
            if shaders_on:
                env["ENABLE_VKBASALT"] = "1"
                env["DISABLE_MANGOHUD"] = "1"
            return env
        self._write(s)
        log.info("%s: lsfg-vk frame generation %dx", game_id, s["multiplier"])
        # lsfg-vk is 64-bit only: 32-bit Windows games must run on Proton's
        # new WoW64 mode, where Vulkan lives in a 64-bit process.
        return {
            "LSFGVK_PROFILE": PROFILE,
            "PROTON_USE_WOW64": "1",
            "DISABLE_MAKO": "1",
            "DISABLE_MAKO_SPATIAL_SCALING": "1",
        }

    def game_ended(self) -> None:
        self.active = None
        self._active_backend = None
        self._active_game_id = None
        self._active_shaders_loaded = False

    def _write_vkbasalt(self, s: dict, game_id: str | None = None) -> tuple[list[str], list[str]]:
        preset_id = self.game_preset(game_id) if game_id else ""
        preset_dir = self._preset_dir_for(game_id, preset_id) if game_id and preset_id else None
        text, applied, skipped = reshade.compile_vkbasalt_conf(
            sharpening=str(s.get("shaderSharpening") or "none"),
            sharpness=float(s.get("shaderSharpness", 0.4)),
            antialiasing=str(s.get("shaderAntiAliasing") or "none"),
            builtin_effects=list(s.get("shaderEffects") or []),
            preset_dir=preset_dir,
            home=self.ctx.paths.home,
            paths=self.ctx.paths,
        )
        self._atomic_write(self.vkbasalt_config_file, text)
        return applied, skipped

    def _write_mako(self, s: dict) -> None:
        dll = self.lossless_dll() if self._needs_lossless(s, "mako") else None
        fg_enabled = bool(s.get("frameGenEnabled", True))
        adaptive = s.get("fgMode") == "adaptive"
        target_fps = int(s.get("targetFps") or 0)
        fg_mode = "performance" if s["performance"] else "balanced"
        lines = [
            "# Written by the console (mudosd): changes here are overwritten.",
            "version = 2", "",
            "[global]",
            "allow_fp16 = true",
        ]
        if dll:
            lines.append(f"dll = {_toml_str(str(dll))}")
        lines.extend([
            "",
            "[[profile]]",
            f"name = {_toml_str(PROFILE)}",
            "active_in = []",
            f"frame_generation_provisioned = {'true' if fg_enabled else 'false'}",
            f"frame_generation_enabled = {'true' if fg_enabled else 'false'}",
            f"frame_generation_model = {_toml_str(str(s['model']))}",
            f"lsfg_model = {_toml_str(str(s.get('lsfgModel', 'lsfg-3.1')))}",
            f"mako_fg_mode = {_toml_str(fg_mode)}",
            f"adaptive = {'true' if adaptive else 'false'}",
            f"target_fps = {target_fps if target_fps > 0 else 90}",
            f"adaptive_target_refresh_rate = {'true' if (adaptive and target_fps == 0) else 'false'}",
            f"adaptive_max_multiplier = {int(s['multiplier'])}",
            f"multiplier = {int(s['multiplier'])}",
            f"flow_scale = {float(s['flowScale']):.2f}",
            f"performance_mode = {'true' if s['performance'] else 'false'}",
            f"ultra_performance = {'true' if s.get('ultraPerformance') else 'false'}",
            f"anti_lag = {'true' if s.get('antiLag') else 'false'}",
            f"gpu_headroom_percent = {int(s.get('gpuHeadroom') or 0)}",
            f"hdr_quality = {_toml_str(str(s.get('hdrQuality', 'performance')))}",
            "pacing = 'none'",
            f"scaling_enabled = {'true' if s['scaling'] else 'false'}",
            f"scaling_method = {_toml_str(str(s['scalingMethod']))}",
            f"scaling_factor = {float(s['scalingFactor']):.2f}",
            f"scaling_sharpness = {float(s['scalingSharpness']):.2f}",
            f"scaling_anti_aliasing = {'true' if s.get('scalingAntiAliasing') else 'false'}",
            "",
        ])
        self._atomic_write(self.mako_config_file, "\n".join(lines))

    def _write(self, s: dict) -> None:
        dll = self.dll()
        text = "\n".join([
            "# Written by the console (mudosd): changes here are overwritten.",
            "version = 2", "",
            "[global]",
            f"dll = {_toml_str(str(dll))}" if dll else "# dll: Lossless Scaling is not installed",
            "allow_fp16 = true", "",
            "[[profile]]",
            f"name = {_toml_str(PROFILE)}",
            # Chosen by LSFGVK_PROFILE only, never by matching a process name.
            "active_in = []",
            f"multiplier = {int(s['multiplier'])}",
            f"flow_scale = {float(s['flowScale']):.2f}",
            f"performance_mode = {'true' if s['performance'] else 'false'}",
            "pacing = 'none'", ""])
        self._atomic_write(self.config_file, text)

    def _atomic_write(self, path: Path, text: str) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text)
            tmp.replace(path)
        except OSError as err:
            log.warning("could not write %s: %s", path, err)

    # ---- RPC ---------------------------------------------------------------
    async def lossless_owned(self) -> bool:
        """In the library database, or (while first setup holds the library
        back, so the database is empty) asked of Steam, kept for 10 minutes."""
        if self.ctx.db.game(LOSSLESS_ID):
            return True
        when, owned = self._owned
        if time.monotonic() - when > OWNED_TTL or owned is None:
            steam = self.ctx.library.providers.get("steam")
            owned = await steam.owns(LOSSLESS_APP) if steam is not None and hasattr(steam, "owns") else None
            self._owned = (time.monotonic(), owned)
        return bool(owned)

    async def rpc_status(self) -> dict:
        return self.status(await self.lossless_owned())

    def status(self, owned: bool | None = None) -> dict:
        running = self.ctx.launcher.current
        s = self.settings()
        be = self.effective_backend(s)
        lossless = owned if owned is not None else (bool(self.ctx.db.game(LOSSLESS_ID)) or bool(self._owned[1]))
        has_dll = bool(self.lossless_dll()) if be == "mako" else bool(self.dll())
        return {
            "layer": self.layer_installed(),
            "makoInstalled": self.mako_installed(),
            "lsfgInstalled": self.lsfg_installed(),
            "vkbasaltInstalled": self.vkbasalt_installed(),
            "backend": be,
            "backends": BACKENDS,
            "models": MODELS,
            "lsfgModels": LSFG_MODELS,
            "fgModes": FG_MODES,
            "targetFpsChoices": TARGET_FPS_CHOICES,
            "gpuHeadrooms": GPU_HEADROOMS,
            "hdrQualities": HDR_QUALITIES,
            "scalingMethods": SCALING_METHODS,
            "scalingFactors": SCALING_FACTORS,
            "shaderSharpenings": list(reshade.SHARPENINGS),
            "shaderAntiAliasings": list(reshade.ANTIALIASINGS),
            "shaderCatalog": [{"id": x["id"], "label": x["label"]} for x in reshade.MAKO_SHADERS],
            "dll": has_dll,
            "losslessInstalled": has_dll,
            "reason": self.ready(),
            # Lossless Scaling in the player's Steam library (owned), and whether it is on the console.
            "losslessOwned": bool(lossless),
            "losslessId": LOSSLESS_ID,
            "settings": s,
            "multipliers": MULTIPLIERS,
            "running": {"gameId": running["gameId"], "active": self.active is not None,
                        "shadersLoaded": self._active_shaders_loaded,
                        "settings": self.active} if running else None,
        }

    def rpc_set(
        self,
        enabled: bool | None = None,
        multiplier: int | None = None,
        flow_scale: float | None = None,
        performance: bool | None = None,
        backend: str | None = None,
        model: str | None = None,
        lsfg_model: str | None = None,
        frame_gen_enabled: bool | None = None,
        fg_mode: str | None = None,
        target_fps: int | None = None,
        ultra_performance: bool | None = None,
        anti_lag: bool | None = None,
        gpu_headroom: int | None = None,
        hdr_quality: str | None = None,
        scaling: bool | None = None,
        scaling_method: str | None = None,
        scaling_factor: float | None = None,
        scaling_sharpness: float | None = None,
        scaling_anti_aliasing: bool | None = None,
        shaders: bool | None = None,
        shader_sharpening: str | None = None,
        shader_sharpness: float | None = None,
        shader_anti_aliasing: str | None = None,
        shader_effects: list | None = None,
    ) -> dict:
        # enabled: the console-wide switch there no longer is; older clients
        # still send it, and it changes nothing.
        s = self.settings()
        if backend is not None:
            if backend not in BACKENDS:
                raise RpcError(f"backend must be one of {BACKENDS}")
            s["backend"] = backend
        if model is not None:
            if model not in MODELS:
                raise RpcError(f"model must be one of {MODELS}")
            s["model"] = model
        if lsfg_model is not None:
            if lsfg_model not in LSFG_MODELS:
                raise RpcError(f"lsfg model must be one of {LSFG_MODELS}")
            s["lsfgModel"] = lsfg_model
        if frame_gen_enabled is not None:
            s["frameGenEnabled"] = bool(frame_gen_enabled)
        if fg_mode is not None:
            if fg_mode not in FG_MODES:
                raise RpcError(f"fg mode must be one of {FG_MODES}")
            s["fgMode"] = fg_mode
        if target_fps is not None:
            fps = int(target_fps)
            if fps != 0 and not 30 <= fps <= 240:
                raise RpcError("target FPS must be 0 (display refresh) or between 30 and 240")
            s["targetFps"] = fps
        if multiplier is not None:
            if int(multiplier) not in MULTIPLIERS:
                raise RpcError(f"multiplier must be one of {MULTIPLIERS}")
            s["multiplier"] = int(multiplier)
        if flow_scale is not None:
            if not 0.25 <= float(flow_scale) <= 1.0:
                raise RpcError("flow scale must be between 0.25 and 1.0")
            s["flowScale"] = round(float(flow_scale), 2)
        if performance is not None:
            s["performance"] = bool(performance)
        if ultra_performance is not None:
            s["ultraPerformance"] = bool(ultra_performance)
        if anti_lag is not None:
            s["antiLag"] = bool(anti_lag)
        if gpu_headroom is not None:
            hr = int(gpu_headroom)
            if hr not in GPU_HEADROOMS:
                raise RpcError(f"gpu headroom must be one of {GPU_HEADROOMS}")
            s["gpuHeadroom"] = hr
        if hdr_quality is not None:
            if hdr_quality not in HDR_QUALITIES:
                raise RpcError(f"hdr quality must be one of {HDR_QUALITIES}")
            s["hdrQuality"] = hdr_quality
        if scaling is not None:
            s["scaling"] = bool(scaling)
        if scaling_method is not None:
            if scaling_method not in SCALING_METHODS:
                raise RpcError(f"scaling method must be one of {SCALING_METHODS}")
            s["scalingMethod"] = scaling_method
        if scaling_factor is not None:
            factor = round(float(scaling_factor), 2)
            if not 1.0 <= factor <= 2.0:
                raise RpcError("scaling factor must be between 1.0 and 2.0")
            s["scalingFactor"] = factor
        if scaling_sharpness is not None:
            if not 0.0 <= float(scaling_sharpness) <= 1.0:
                raise RpcError("scaling sharpness must be between 0.0 and 1.0")
            s["scalingSharpness"] = round(float(scaling_sharpness), 2)
        if scaling_anti_aliasing is not None:
            s["scalingAntiAliasing"] = bool(scaling_anti_aliasing)
        if shaders is not None:
            s["shaders"] = bool(shaders)
        if shader_sharpening is not None:
            if shader_sharpening not in reshade.SHARPENINGS:
                raise RpcError(f"shader sharpening must be one of {list(reshade.SHARPENINGS)}")
            s["shaderSharpening"] = shader_sharpening
        if shader_sharpness is not None:
            if not 0.0 <= float(shader_sharpness) <= 1.0:
                raise RpcError("shader sharpness must be between 0.0 and 1.0")
            s["shaderSharpness"] = round(float(shader_sharpness), 2)
        if shader_anti_aliasing is not None:
            if shader_anti_aliasing not in reshade.ANTIALIASINGS:
                raise RpcError(f"shader anti-aliasing must be one of {list(reshade.ANTIALIASINGS)}")
            s["shaderAntiAliasing"] = shader_anti_aliasing
        if shader_effects is not None:
            bad = [e for e in shader_effects if e not in reshade.MAKO_SHADERS_BY_ID]
            if bad:
                raise RpcError(f"unknown shader effect: {bad[0]}")
            s["shaderEffects"] = list(dict.fromkeys(shader_effects))
        if shaders is None and any(x is not None for x in (shader_effects, shader_sharpening, shader_anti_aliasing)):
            s["shaders"] = bool(
                s.get("shaderEffects")
                or s.get("shaderSharpening", "none") != "none"
                or s.get("shaderAntiAliasing", "none") != "none"
            )
        self.ctx.db.set_setting("framegen", s)
        # A game running with post-processing picks the change up live.
        if self.active is not None:
            self.active = dict(s)
            if (self._active_backend or self.effective_backend(s)) == "mako":
                self._write_mako(self.active)
                if self._active_shaders_loaded or self._shaders_active(self.active, self._active_game_id) or self.vkbasalt_config_file.is_file():
                    self._write_vkbasalt(self.active, self._active_game_id)
            else:
                self._write(self.active)
        return self.status()

    def rpc_set_game(self, game_id: str, mode: str) -> dict:
        if mode not in ("default", "on", "off"):
            raise RpcError("mode must be default, on or off")
        games = dict(self.ctx.db.setting("framegen_games", {}) or {})
        if mode == "default":
            games.pop(game_id, None)
        else:
            games[game_id] = mode
        self.ctx.db.set_setting("framegen_games", games)
        return self.rpc_game(game_id)

    async def rpc_turn_on_and_restart(self) -> dict:
        """The running game with post-processing, which is set up at launch
        (its layer profile, WoW64 for 32-bit Proton games) and cannot start
        mid-game: turn it on for this game, close the game, start it again."""
        launcher = self.ctx.launcher
        running = launcher.current
        if not running:
            raise RpcError("No game is running.", code=409)
        if why := self.ready():
            raise RpcError(why, code=412)
        game_id = running["gameId"]
        self.rpc_set_game(game_id, "on")
        return await self.ctx.library.rpc_restart(game_id)

    def rpc_game(self, game_id: str) -> dict:
        preset_id = self.game_preset(game_id)
        presets = reshade.list_presets(self.ctx.paths, game_id) if hasattr(self.ctx.paths, "data") else []
        active_preset = next((p for p in presets if p.get("id") == preset_id), None)
        return {
            "gameId": game_id,
            "mode": self.game_setting(game_id),
            "enabled": self.enabled_for(game_id),
            "emulated": self.emulated(game_id),   # the console setting leaves it off
            "reason": self.ready(),               # why it cannot run at all, or ""
            "preset": {"id": active_preset["id"], "name": active_preset.get("name", active_preset["id"])} if active_preset else None,
            "presetsCount": len(presets),
        }

    # ---- Shaders & ReShade presets -----------------------------------------
    def rpc_shaders(self) -> dict:
        pack = reshade.shader_pack_dir(self.ctx.paths) if hasattr(self.ctx.paths, "data") else None
        return {
            "shaders": list(reshade.MAKO_SHADERS),
            "vkbasaltInstalled": self.vkbasalt_installed(),
            "shaderPackInstalled": bool(pack and (pack / ".rev").is_file()),
            "sharpenings": list(reshade.SHARPENINGS),
            "antialiasings": list(reshade.ANTIALIASINGS),
        }

    async def rpc_search_presets(self, game_id: str, query: str = "") -> dict:
        game = self.ctx.db.game(game_id)
        if not game:
            raise RpcError("Game not found.", code=404)
        title = str(game.get("title") or "")
        platform = str(game.get("platform") or "")
        items = await asyncio.to_thread(reshade.search_presets, title, platform, query)
        return {"gameId": game_id, "presets": items}

    def rpc_game_presets(self, game_id: str) -> dict:
        presets = reshade.list_presets(self.ctx.paths, game_id) if hasattr(self.ctx.paths, "data") else []
        return {"gameId": game_id, "active": self.game_preset(game_id), "presets": presets}

    async def rpc_install_preset(
        self,
        game_id: str,
        preset_id: str,
        file_url: str,
        file_name: str,
        name: str = "",
        source: str = "gamebanana",
    ) -> dict:
        if not self.ctx.db.game(game_id):
            raise RpcError("Game not found.", code=404)
        try:
            meta = await asyncio.to_thread(
                reshade.install_preset,
                self.ctx.paths,
                game_id,
                preset_id,
                file_url,
                file_name,
                name=name,
                source=source,
                home=self.ctx.paths.home,
            )
        except ProviderError as err:
            raise RpcError(str(err), code=400) from err
        self.rpc_set_game_preset(game_id, preset_id)
        return meta

    def rpc_set_game_preset(self, game_id: str, preset_id: str = "") -> dict:
        saved = dict(self.ctx.db.setting("reshade_presets", {}) or {})
        if preset_id:
            if not self._preset_dir_for(game_id, preset_id):
                raise RpcError("That ReShade preset is not installed for this game.", code=404)
            saved[game_id] = preset_id
        else:
            saved.pop(game_id, None)
        self.ctx.db.set_setting("reshade_presets", saved)
        if self.active is not None and self._active_game_id == game_id and (self._active_backend or self.effective_backend()) == "mako":
            self._write_vkbasalt(self.active, game_id)
        return self.rpc_game_presets(game_id)

    def rpc_remove_preset(self, game_id: str, preset_id: str) -> dict:
        if self.game_preset(game_id) == preset_id:
            self.rpc_set_game_preset(game_id, "")
        reshade.remove_preset(self.ctx.paths, game_id, preset_id)
        return self.rpc_game_presets(game_id)

    async def rpc_install_lossless(self) -> dict:
        """Lossless Scaling's "lsfg-vk" branch from the player's Steam
        library, for lsfg-vk.dll. Valve's client downloads it out of sight
        (about 10 MB); the status shows it ready once the DLL is there."""
        if not await self.lossless_owned():
            raise RpcError("Lossless Scaling is not in your Steam library. Buy it on Steam, then try again.",
                           code=404)
        steam = self.ctx.library.provider("steam")
        try:
            folder = await steam.fetch_branch(LOSSLESS_APP, LOSSLESS_BRANCH, BRANCH_FOLDER)
        except ProviderError as err:
            raise RpcError(str(err), code=409) from err
        return {"started": True, "folder": str(folder)}


def _toml_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
