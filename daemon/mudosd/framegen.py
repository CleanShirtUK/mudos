"""Frame generation with lsfg-vk: Lossless Scaling's frame generation as a
Vulkan layer, for any game the console starts (native, Proton or emulator,
as long as it ends up rendering through Vulkan).

lsfg-vk needs Lossless.dll from the player's own copy of Lossless Scaling
(Steam app 993090), which the console installs like any Steam game. The
daemon owns lsfg-vk's configuration file: one profile, "mudos", holding the
running game's settings. The launcher selects it with LSFGVK_PROFILE for
games that have frame generation on; lsfg-vk re-reads the file while a game
runs, so the multiplier, flow scale and performance mode change live.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .providers.base import ProviderError
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.framegen")

LAYER_FILES = [Path("/usr/share/vulkan/implicit_layer.d/VkLayer_LSFGVK_frame_generation.json"),
               Path("/etc/vulkan/implicit_layer.d/VkLayer_LSFGVK_frame_generation.json")]
LOSSLESS_APP = "993090"
LOSSLESS_ID = f"steam:{LOSSLESS_APP}"
LOSSLESS_BRANCH = "lsfg-vk"   # the only build that ships lsfg-vk.dll
OWNED_TTL = 600.0             # how long Steam's answer on owning it is kept
BRANCH_FOLDER = "Lossless Scaling lsfg-vk"
PROFILE = "mudos"
MULTIPLIERS = [2, 3, 4]
# How frame generation runs, for each game it is turned on for. There is no
# console-wide on (UAT 2026-12-22): a game already at the screen's refresh
# rate only loses real frames, and an emulator slows down with it.
DEFAULTS = {"multiplier": 2, "flowScale": 0.8, "performance": True}


# Games an emulator runs (RomM's and the emulation library's), unless their
# platform is a PC's: their page warns that frame generation slows them.
EMULATED_PROVIDERS = frozenset({"romm", "emulation"})
PC_PLATFORMS = frozenset({"windows", "linux", "pc", "win"})

class FrameGen:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self.active: dict | None = None   # settings the running game started with, or None
        self._owned: tuple[float, bool | None] = (0.0, None)   # (when asked, answer) from Steam

    # ---- state -------------------------------------------------------------
    @property
    def config_file(self) -> Path:
        return self.ctx.paths.home / ".config/lsfg-vk/conf.toml"

    def layer_installed(self) -> bool:
        return any(p.is_file() for p in LAYER_FILES)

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

    def settings(self) -> dict:
        saved = self.ctx.db.setting("framegen", {}) or {}
        return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}

    def game_setting(self, game_id: str) -> str:
        """"default" (follow the console setting), "on" or "off"."""
        return (self.ctx.db.setting("framegen_games", {}) or {}).get(game_id, "default")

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

    def ready(self) -> str:
        """Why frame generation cannot run, or "" when it can."""
        if not self.layer_installed():
            return "lsfg-vk is not installed on this console."
        if not self.dll():
            return "Install Lossless Scaling from your Steam library first."
        return ""

    # ---- for the launcher --------------------------------------------------
    def env_for(self, game: dict) -> dict[str, str]:
        """Environment for a game about to start: selects the console's
        profile when frame generation is on for it, and nothing otherwise."""
        self.active = None
        if not self.enabled_for(game["id"]) or self.ready():
            return {}
        self.active = self.settings()
        self._write(self.active)
        log.info("%s: frame generation %dx", game["id"], self.active["multiplier"])
        # lsfg-vk is 64-bit only: 32-bit Windows games must run on Proton's
        # new WoW64 mode, where Vulkan lives in a 64-bit process.
        return {"LSFGVK_PROFILE": PROFILE, "PROTON_USE_WOW64": "1"}

    def game_ended(self) -> None:
        self.active = None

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
        path = self.config_file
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
        lossless = owned if owned is not None else (bool(self.ctx.db.game(LOSSLESS_ID)) or bool(self._owned[1]))
        return {
            "layer": self.layer_installed(),
            "dll": bool(self.dll()),
            "losslessInstalled": bool(self.dll()),
            "reason": self.ready(),
            # Lossless Scaling in the player's Steam library (owned), and whether it is on the console.
            "losslessOwned": bool(lossless),
            "losslessId": LOSSLESS_ID,
            "settings": self.settings(),
            "multipliers": MULTIPLIERS,
            "running": {"gameId": running["gameId"], "active": self.active is not None,
                        "settings": self.active} if running else None,
        }

    def rpc_set(self, enabled: bool | None = None, multiplier: int | None = None,
                flow_scale: float | None = None, performance: bool | None = None) -> dict:
        # enabled: the console-wide switch there no longer is; older clients
        # still send it, and it changes nothing.
        s = self.settings()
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
        self.ctx.db.set_setting("framegen", s)
        # A game running with frame generation picks the change up live.
        if self.active is not None:
            self.active = dict(s)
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
        """The running game with frame generation, which is set up at launch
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
        return {"gameId": game_id, "mode": self.game_setting(game_id), "enabled": self.enabled_for(game_id),
                "emulated": self.emulated(game_id),   # the console setting leaves it off
                "reason": self.ready()}   # why it cannot run at all, or ""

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
