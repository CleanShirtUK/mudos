"""Performance overlay powered by MangoHud with 5 detail levels.

Levels:
  0  Off        (no_display)
  1  FPS        (minimal FPS counter)
  2  Compact    (horizontal bar: FPS, frametime, CPU/GPU usage & temp)
  3  Detailed   (FPS + frametime graph, CPU/GPU clocks/temps/power, RAM/VRAM)
  4  Full       (all telemetry incl. per-core CPU, fan/sensors, driver/Vulkan)

The global default and per-game overrides are stored in SQLite settings.
Every launched game gets MANGOHUD=1 and MANGOHUD_CONFIGFILE pointing at
mudosd's managed config file; changing the level from the Guide menu
rewrites the file atomically and triggers MangoHud's live reload hotkey
(Shift_L+F4) once the game is thawed.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from . import procutil
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.perfoverlay")

LEVELS: list[dict] = [
    {"id": 0, "key": "off", "name": "Off", "summary": "Nothing is shown while you play."},
    {"id": 1, "key": "fps", "name": "FPS", "summary": "A small number in the corner: how many pictures (frames) the game draws each second."},
    {"id": 2, "key": "compact", "name": "Compact", "summary": "A thin bar along the top: frames a second, how hard the console works, and its temperatures."},
    {"id": 3, "key": "detailed", "name": "Detailed", "summary": "Frames a second with a graph, plus speeds, power, temperatures and memory."},
    {"id": 4, "key": "full", "name": "Full", "summary": "Everything there is, including each processor core, the fan and the graphics driver."},
]
LEVEL_IDS = {entry["id"] for entry in LEVELS}
RELOAD_KEY = "Shift_L+F4"


def _config_text(level: int) -> str:
    common = [
        "# Written by Mudos (mudosd): changes here are overwritten.",
        f"reload_cfg={RELOAD_KEY}",
        "toggle_hud=Shift_R+F12",
        "round_corners=8",
        "background_alpha=0.55",
        "font_size=22",
    ]
    if level <= 0:
        return "\n".join([*common, "no_display", ""])
    if level == 1:
        return "\n".join([
            *common,
            "fps_only",
            "position=top-left",
            "fps",
            "",
        ])
    if level == 2:
        return "\n".join([
            *common,
            "horizontal",
            "horizontal_stretch=0",
            "hud_compact",
            "position=top-left",
            "fps",
            "frametime",
            "cpu_stats",
            "cpu_temp",
            "gpu_stats",
            "gpu_temp",
            "",
        ])
    if level == 3:
        return "\n".join([
            *common,
            "position=top-left",
            "fps",
            "frametime",
            "frame_timing=1",
            "cpu_stats",
            "cpu_temp",
            "cpu_mhz",
            "cpu_power",
            "gpu_stats",
            "gpu_temp",
            "gpu_core_clock",
            "gpu_power",
            "ram",
            "vram",
            "",
        ])
    return "\n".join([
        *common,
        "position=top-left",
        "fps",
        "frametime",
        "frame_timing=1",
        "core_load",
        "cpu_stats",
        "cpu_temp",
        "cpu_mhz",
        "cpu_power",
        "gpu_stats",
        "gpu_temp",
        "gpu_core_clock",
        "gpu_mem_clock",
        "gpu_power",
        "gpu_fan",
        "ram",
        "vram",
        "swap",
        "gpu_name",
        "vulkan_driver",
        "gamemode",
        "engine_version",
        "",
    ])


class PerfOverlay:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self.active_level: int | None = None
        self._reload_pending: bool = False

    @property
    def config_file(self) -> Path:
        return self.ctx.paths.config / "mangohud.conf"

    def installed(self) -> bool:
        return bool(shutil.which("mangohud") or Path("/usr/lib/mangohud/libMangoHud.so").exists()
                    or Path("/usr/share/vulkan/implicit_layer.d/MangoHud.x86_64.json").exists())

    def default_level(self) -> int:
        raw = self.ctx.db.setting("perf_overlay", 0)
        try:
            lvl = int(raw)
        except (TypeError, ValueError):
            lvl = 0
        return lvl if lvl in LEVEL_IDS else 0

    def game_level(self, game_id: str) -> int | None:
        """Per-game override (0..4), or None to follow the global default."""
        games = self.ctx.db.setting("perf_overlay_games", {}) or {}
        val = games.get(game_id)
        if val is None or val == "default":
            return None
        try:
            lvl = int(val)
            return lvl if lvl in LEVEL_IDS else None
        except (TypeError, ValueError):
            return None

    def effective_level(self, game_id: str) -> int:
        override = self.game_level(game_id)
        return self.default_level() if override is None else override

    def _write(self, level: int) -> None:
        path = self.config_file
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            text = _config_text(level)
            # For benchmarking: extra MangoHud lines from the daemon's environment
            # (e.g. MUDOS_MANGOHUD_EXTRA="output_folder=/home/mudos/bench,autostart_log=20,log_duration=60").
            if extra := os.environ.get("MUDOS_MANGOHUD_EXTRA", "").strip():
                text = text.rstrip("\n") + "\n" + "\n".join(x.strip() for x in extra.split(",") if x.strip()) + "\n"
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)
        except OSError as err:
            log.warning("could not write %s: %s", path, err)

    def env_for(self, game: dict) -> dict[str, str]:
        """Always enable MangoHud layer (with no_display when Off) so the
        player can toggle or switch detail levels live from the Guide menu."""
        if not self.installed():
            self.active_level = None
            return {}
        level = self.effective_level(game["id"])
        self.active_level = level
        self._reload_pending = False
        self._write(level)
        return {
            "MANGOHUD": "1",
            "MANGOHUD_DLSYM": "1",
            "MANGOHUD_CONFIGFILE": str(self.config_file),
        }

    def game_ended(self) -> None:
        self.active_level = None
        self._reload_pending = False

    async def on_game_thawed(self) -> None:
        """Send MangoHud's reload hotkey right after the game resumes from Guide."""
        if not self._reload_pending:
            return
        self._reload_pending = False
        await self._send_reload()

    async def _send_reload(self) -> None:
        if not shutil.which("xdotool"):
            return
        display = self.ctx.launcher.session_env.get("DISPLAY", "")
        if not display:
            return
        env = {**os.environ, "DISPLAY": display}
        await asyncio.sleep(0.15)
        try:
            await procutil.run(["xdotool", "key", "--clearmodifiers", RELOAD_KEY], env=env, timeout=5)
        except procutil.CommandError as err:
            log.debug("mangohud reload key failed: %s", err)

    def _notify(self) -> None:
        self.ctx.rpc.notify("perfoverlay.changed", self.rpc_status())

    # ---- RPC ---------------------------------------------------------------
    def rpc_status(self) -> dict:
        running = self.ctx.launcher.current
        default = self.default_level()
        live = self.active_level if (running and self.active_level is not None) else default
        return {
            "installed": self.installed(),
            "level": default,
            "liveLevel": live,
            "levels": LEVELS,
            "running": bool(running),
            # The running game's own choice: "default", or a level.
            "game": self.rpc_game(running["gameId"]) if running and running.get("gameId") else None,
        }

    async def rpc_set(self, level: int, live_only: bool = False) -> dict:
        try:
            lvl = int(level)
        except (TypeError, ValueError) as err:
            raise RpcError("level must be an integer 0..4") from err
        if lvl not in LEVEL_IDS:
            raise RpcError("level must be between 0 and 4")
        if not live_only:
            self.ctx.db.set_setting("perf_overlay", lvl)
        running = self.ctx.launcher.current
        if running:         # (a game with a level of its own keeps it)
            await self._show(running, lvl if live_only else self.effective_level(str(running.get("gameId") or "")))
        self._notify()
        return self.rpc_status()

    async def _show(self, running: dict, level: int) -> None:
        """Over the running game: now, or as it goes on again after the Guide."""
        if not self.installed():
            return
        self.active_level = level
        self._write(level)
        if running.get("frozen"):
            self._reload_pending = True
        else:
            await self._send_reload()

    async def rpc_cycle(self) -> dict:
        """The next level: of the running game (and kept for it), or of the console."""
        running = self.ctx.launcher.current
        cur = self.active_level if (running and self.active_level is not None) else self.default_level()
        nxt = (cur + 1) % len(LEVELS)
        if not running:
            return await self.rpc_set(nxt)
        await self.rpc_set_game(str(running.get("gameId") or ""), nxt)
        return self.rpc_status()

    def rpc_game(self, game_id: str) -> dict:
        override = self.game_level(game_id)
        return {
            "gameId": game_id,
            "level": "default" if override is None else override,
            "effective": self.effective_level(game_id),
            "levels": LEVELS,
        }

    async def rpc_set_game(self, game_id: str, level: str | int) -> dict:
        games = dict(self.ctx.db.setting("perf_overlay_games", {}) or {})
        if level == "default" or level is None or level == "":
            games.pop(game_id, None)
        else:
            try:
                lvl = int(level)
            except (TypeError, ValueError) as err:
                raise RpcError("level must be 'default' or 0..4") from err
            if lvl not in LEVEL_IDS:
                raise RpcError("level must be between 0 and 4")
            games[game_id] = lvl
        self.ctx.db.set_setting("perf_overlay_games", games)
        running = self.ctx.launcher.current
        if running and running.get("gameId") == game_id:
            await self._show(running, self.effective_level(game_id))
        self._notify()
        return self.rpc_game(game_id)
