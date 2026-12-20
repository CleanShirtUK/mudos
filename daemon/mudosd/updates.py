"""System › Updates: one place for everything on the console that updates.

* Games: each store's own updater (Aurelia for Steam, legendary for Epic,
  gogdl for GOG, the port's project releases for ports). These install by
  themselves, as Downloads jobs, whenever no game is running.
* Apps: the player's Flatpaks (Flathub games, and emulators such as Stella,
  Eden and RPCS3) and their runtimes: one `flatpak update`, also by itself.
* Proton: a newer GE-Proton when the console already uses GE-Proton (older
  builds stay, for games set to them).
* Mudos: Mudos itself from its release channel (and with it the pinned store
  tools), run by root via mudos-update@mudos.service (System › Updates ›
  Update Mudos). Takes a snapshot first and asks for a session restart.
* System: every system package (kernel, drivers, emulators) and system
  Flatpaks, run by root via mudos-update@system.service (System › Updates ›
  Update system). Independent of Mudos updates; takes a snapshot first, runs
  the graphics/Vulkan SONAME check, and asks for a restart when needed.

Checks run a few minutes after start and every six hours, and on request.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import flatpak_layers, procutil
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.updates")

FIRST_CHECK = 180.0
EVERY = 6 * 3600.0
RETRY_WHILE_PLAYING = 600.0
STATUS = Path("/run/mudos/update.json")
UNIT = "mudos-update.service"
UNIT_MUDOS = "mudos-update@mudos.service"
UNIT_SYSTEM = "mudos-update@system.service"
UNITS = (UNIT_MUDOS, UNIT_SYSTEM, UNIT)
CHANNELS = ("main", "dev")


class Updates:
    def __init__(self, ctx: "Context", status_file: Path = STATUS) -> None:
        self.ctx = ctx
        self.status_file = status_file
        self._system: dict = {}
        self._games: dict[str, str] = {}      # game id -> title
        self._apps = 0
        self._proton = ""
        self._checked = 0.0
        self._checking: asyncio.Task | None = None
        self._loop: asyncio.Task | None = None
        self._follow: asyncio.Task | None = None
        self._games_pending = False           # found while a game ran: install after

    def start(self) -> None:
        self._loop = asyncio.get_running_loop().create_task(self._run())
        if self._run_state().get("state") == "running":
            self._follow = asyncio.get_running_loop().create_task(self._follow_system())

    async def close(self) -> None:
        for task in (self._loop, self._follow, self._checking):
            if task:
                task.cancel()

    async def _run(self) -> None:
        await asyncio.sleep(FIRST_CHECK)
        # Not during first setup: onboarding, then the library build.
        lib = getattr(self.ctx, "library", None)
        while lib is not None and (lib.held or lib.quiet):
            await asyncio.sleep(30)
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001
                log.exception("update check failed")
            # Found while a game ran: try again soon rather than in six hours.
            wait = EVERY
            while wait > 0:
                step = min(wait, RETRY_WHILE_PLAYING)
                await asyncio.sleep(step)
                wait -= step
                if self._games_pending and not self._playing():
                    self.install_games()

    def _playing(self) -> bool:
        return bool(getattr(self.ctx.launcher, "current", None))

    # ---- checking --------------------------------------------------------------
    async def check(self) -> dict:
        if self._checking and not self._checking.done():
            return await asyncio.shield(self._checking)
        self._checking = asyncio.get_running_loop().create_task(self._check())
        self._push()
        return await asyncio.shield(self._checking)

    async def _check(self) -> dict:
        system, games, apps, proton = await asyncio.gather(
            self._check_system(), self._check_games(), self._check_apps(), self._check_proton(),
            return_exceptions=True)
        if isinstance(system, dict):
            self._system = system
        else:
            log.warning("system update check failed: %s", system)
            self._system = {**self._system, "error": f"Could not check for system updates: {system}"}
        self._games = games if isinstance(games, dict) else self._games
        self._apps = apps if isinstance(apps, int) else 0
        self._proton = proton if isinstance(proton, str) else ""
        self._checked = time.time()
        log.info("updates: mudos=%s packages=%d games=%d apps=%d proton=%s",
                 (self._system.get("release") or {}).get("tag", "-"), len(self._system.get("packages") or []),
                 len(self._games), self._apps, self._proton or "-")
        self._checking = None
        self.install_games()
        status = self.rpc_status()
        self.ctx.rpc.notify("updates.changed", status)
        return status

    async def _check_system(self) -> dict:
        tool = self.ctx.paths.libexec / "mudos-update"
        if not tool.is_file():
            return {"error": "", "unavailable": True}
        out = await procutil.run(["python3", str(tool), "check"], timeout=600)
        return json.loads(out)

    async def _check_games(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for provider in self.ctx.library.providers.values():
            if not any(g["installed"] for g in self.ctx.db.games(provider.id)):
                continue
            try:
                keys = await provider.updates()
            except Exception as err:  # noqa: BLE001 - one store down: the others still update
                log.info("%s: update check failed: %s", provider.id, err)
                continue
            for key in keys:
                game = self.ctx.db.game(f"{provider.id}:{key}")
                if game and game["installed"]:
                    found[game["id"]] = game["title"]
        return found

    async def _check_apps(self) -> int:
        try:
            out = await procutil.run(["flatpak", "remote-ls", "--updates", "--user", "--columns=application"],
                                     timeout=300)
        except (procutil.CommandError, FileNotFoundError, OSError):
            return 0
        return len([line for line in out.splitlines() if line.strip()])

    async def _check_proton(self) -> str:
        runners = getattr(self.ctx, "runners", None)
        if not runners:
            return ""
        have = {r["id"] for r in runners.discover() if r.get("source") == "ge-proton" and r.get("removable")}
        if not have:
            return ""                         # the console does not use GE-Proton: nothing to keep fresh
        releases = await runners._fetch_family("ge-proton")
        if not releases:
            return ""
        from .runners import _release_installed
        newest = releases[0]
        return newest["tag"] if newest.get("tag") and not _release_installed(newest, have) else ""

    # ---- games, apps, Proton: by themselves --------------------------------------
    def install_games(self) -> None:
        if self._playing():
            self._games_pending = bool(self._games or self._apps or self._proton)
            return
        self._games_pending = False
        jobs = self.ctx.jobs
        for game_id in list(self._games):
            try:
                self.ctx.library.rpc_update(game_id)
            except RpcError as err:
                log.info("update %s not queued: %s", game_id, err)
            self._games.pop(game_id, None)
        if self._apps:
            async def apps(job) -> None:
                job.update(stage="Updating apps", progress=-1, force=True)

                def on_line(line: str) -> None:
                    if (value := procutil.percent(line)) is not None:
                        job.update(progress=value)
                await procutil.stream(["flatpak", "update", "--user", "-y", "--noninteractive"], on_line)
                await flatpak_layers.ensure_mangohud_all()   # a runtime may have moved base
                self.ctx.library.refresh("flatpak")
            jobs.submit("flatpak:updates", "Apps and their runtimes", "update", apps)
            self._apps = 0
        if self._proton and getattr(self.ctx, "runners", None):
            tag, self._proton = self._proton, ""

            async def proton() -> None:
                try:
                    await self.ctx.runners.rpc_install(tag, "ge-proton")
                except RpcError as err:
                    log.info("GE-Proton %s not queued: %s", tag, err)
            asyncio.get_running_loop().create_task(proton())

    # ---- the system: when the player asks ----------------------------------------
    def _run_state(self) -> dict:
        try:
            return json.loads(self.status_file.read_text())
        except (OSError, ValueError):
            return {}

    async def _start_update(self, unit: str) -> dict:
        if self._run_state().get("state") == "running":
            return self.rpc_status()
        if self._playing():
            raise RpcError("Quit the game first: updates run while nothing is playing.", code=409)
        try:
            await procutil.run(["systemctl", "start", "--no-block", unit], timeout=30)
        except procutil.CommandError as err:
            raise RpcError(f"Could not start the update: {err}") from err
        if not self._follow or self._follow.done():
            self._follow = asyncio.get_running_loop().create_task(self._follow_system())
        return self.rpc_status()

    async def rpc_install_mudos(self) -> dict:
        return await self._start_update(UNIT_MUDOS)

    async def rpc_install_system(self) -> dict:
        return await self._start_update(UNIT_SYSTEM)

    async def _follow_system(self) -> None:
        """Pass the root updater's progress on until it is done. (The daemon
        itself restarts when Mudos updates; the new one picks this up again.)"""
        await asyncio.sleep(1)
        last = None
        while True:
            state = self._run_state()
            if state != last:
                last = state
                self.ctx.rpc.notify("updates.changed", self.rpc_status())
            if state.get("state") in ("done", "failed"):
                break
            if not state and not await self._unit_active():
                break                          # never started (refused, or gone)
            await asyncio.sleep(1)
        if state.get("state") == "done":
            await self.check()

    async def _unit_active(self) -> bool:
        for unit in UNITS:
            proc = await asyncio.create_subprocess_exec("systemctl", "is-active", "--quiet", unit)
            if await proc.wait() == 0:
                return True
        return False

    async def rpc_set_channel(self, channel: str) -> dict:
        if channel not in CHANNELS:
            raise RpcError("Unknown channel")
        try:
            await procutil.run_helper(f"update-channel:{channel}", timeout=30)
        except procutil.CommandError as err:
            raise RpcError(f"Could not change the channel: {err}") from err
        return await self.check()

    async def rpc_restart(self, kind: str = "reboot") -> None:
        # Asked for: the prompt goes once this restart is done (a session
        # restart keeps /run, where the finished update says what it needs).
        self.ctx.db.set_setting("updatesRestarted", time.time())
        if kind == "session":
            await procutil.run(["systemctl", "restart", "--no-block", "mudos-session.service"], timeout=30)
        else:
            await self.ctx.system.rpc_restart()

    async def rpc_check(self) -> dict:
        return await self.check()

    # ---- what the page shows -----------------------------------------------------
    def rpc_status(self) -> dict[str, Any]:
        system = self._system
        run = self._run_state()
        release = system.get("release")
        packages = system.get("packages") or []
        # What the last finished update needs: a restart, until the console restarts.
        restart = run.get("restart", "") if run.get("state") == "done" else ""
        if restart and float(self.ctx.db.setting("updatesRestarted", 0) or 0) > float(run.get("finished") or 0):
            restart = ""
        return {
            "channel": system.get("channel") or "main",
            "installed": system.get("installed") or {},
            "release": release,
            "packages": len(packages),
            "packageNames": [p["name"] for p in packages[:50]],
            "systemRestart": system.get("restart", ""),
            "mudosAvailable": bool(release),
            "packagesAvailable": bool(packages),
            "systemAvailable": bool(release or packages),
            "unavailable": bool(system.get("unavailable")),
            "error": system.get("error", ""),
            "run": {k: run.get(k) for k in ("state", "scope", "stage", "progress", "error", "log", "finished")} if run else {},
            "restart": restart,
            "checking": bool(self._checking and not self._checking.done()),
            "checked": self._checked,
            "playing": self._playing(),
            "gamesWaiting": self._games_pending,
        }

    def _push(self) -> None:
        self.ctx.rpc.notify("updates.changed", self.rpc_status())
