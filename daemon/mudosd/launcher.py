"""Runs one game at a time inside a transient systemd scope.

The scope gives us three things for free: "Quit game" kills the whole process
tree (launchers, Wine servers, helpers), the Guide can freeze the game through
the cgroup freezer, and the shell can attribute windows to the game by cgroup.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context
    from .providers.base import LaunchSpec

from . import procutil

log = logging.getLogger("mudosd.launcher")

# Windows some games and emulators open before play, made for a mouse, and
# how the console answers them for the player: (title pattern, keys, then end
# the process matching this). Keys go to the window, once per window; a
# "click:X,Y" step clicks there, as fractions of the window's size (or
# "center:DX,DY", pixels from the window's centre),
# "type:TEXT" types the text and "wait:S" waits (dialogs drawn inside the
# game's own window, one after another). A game can bring its own (LaunchSpec.answers).
SETUP_WINDOWS: list[tuple[str, list[str], str]] = [
    # Older Unity games: the largest resolution (last in the focused list), Play.
    (r" Configuration$", ["End", "Return"], ""),
    # RPCS3 installing the PS3 system software before the first game: Yes,
    # then OK on its success box, then close the installer (it stays open).
    (r"^RPCS3 Firmware Installer$", ["alt+y"], ""),
    (r"^Unofficial Build Warning$", ["Return"], ""),
    (r"^Success!$", ["Return"], "rpcs3 --installfw"),
    # Braid's launcher takes no keys: its Launch button.
    (r"^Braid Launcher$", ["click:0.51,0.64"], ""),
]

# Windows a game's start shows that need nothing from the player (progress
# boxes), on top of SETUP_WINDOWS: the shell keeps its start screen over
# them, so the player only ever sees the game or a question meant for them.
QUIET_WINDOWS = [
    r"^ProtonFixes",          # umu applying a game's Proton fixes (a progress bar)
]

# Environment the shell hands us so games land on the console's compositor.
SESSION_ENV_KEYS = ("DISPLAY", "WAYLAND_DISPLAY", "GAMESCOPE_WAYLAND_DISPLAY", "XAUTHORITY",
                    "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS",
                    "PULSE_SERVER", "PIPEWIRE_REMOTE")


# Defaults for every game. The console has exactly one game at a time, so
# controller input must reach it whatever SDL thinks about window focus.
GAME_ENV = {
    "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1",
    "SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD": "1",
}


FAILED_START_SECONDS = 15
RETRY_SECONDS = 20         # a game flagged retry_quick_exit that ends sooner is started again


def unit_name(game_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", game_id)
    return f"mudos-game-{safe}"


async def _answer(window: str, steps: list[str], env: dict) -> None:
    await procutil.run(["xdotool", "windowfocus", "--sync", window], env=env, timeout=10)
    for step in steps:
        if step.startswith(("click:", "center:")):
            geometry = await procutil.run(["xdotool", "getwindowgeometry", "--shell", window],
                                          env=env, timeout=10)
            size = dict(line.split("=", 1) for line in geometry.split() if "=" in line)
            w, h = int(size["WIDTH"]), int(size["HEIGHT"])
            a, b = (float(v) for v in step.split(":", 1)[1].split(","))
            # click: fractions of the window; center: pixels from its centre
            # (fixed-size dialogs a game centres in its own window).
            x, y = (w * a, h * b) if step.startswith("click:") else (w / 2 + a, h / 2 + b)
            await procutil.run(["xdotool", "mousemove", "--window", window, str(int(x)), str(int(y)),
                                "click", "1"], env=env, timeout=10)
        elif step.startswith("wait:"):
            await asyncio.sleep(float(step[5:]))
        elif step.startswith("type:"):
            await procutil.run(["xdotool", "type", "--delay", "15", step[5:]], env=env, timeout=30)
        else:
            await procutil.run(["xdotool", "key", step], env=env, timeout=10)
        await asyncio.sleep(0.4)


class Launcher:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self.session_env: dict[str, str] = {}
        self.current: dict | None = None  # {"gameId", "unit", "started", "state", "frozen"}
        self._proc: asyncio.subprocess.Process | None = None
        self._relaunch: tuple | None = None   # (game, spec) to start again after a quick exit

    def set_session_env(self, env: dict[str, str]) -> None:
        new = {k: v for k, v in env.items() if k in SESSION_ENV_KEYS and v}
        changed = new != self.session_env
        self.session_env = new
        log.info("session environment: %s", self.session_env)
        # Services activated on demand (portals, PipeWire helpers) need the
        # display too, so hand it to the user manager; services already
        # running (Aurelia's daemon, which starts the hidden Steam client)
        # are restarted by their provider to pick it up.
        if self.session_env and changed:
            asyncio.create_task(self._publish_session_env())

    async def _publish_session_env(self) -> None:
        await _set_manager_env(self.session_env)
        for provider in self.ctx.library.providers.values():
            try:
                await provider.session_changed()
            except Exception:  # noqa: BLE001 - one provider must not stop the others
                log.exception("%s: session change", provider.id)

    def state(self) -> dict | None:
        if not self.current:
            return None
        return {k: self.current.get(k)
                for k in ("gameId", "unit", "state", "frozen", "started", "pointer", "quiet")}

    def _push(self) -> None:
        self.ctx.rpc.notify("game.state", self.state())

    async def launch(self, game: dict, spec: "LaunchSpec") -> dict:
        if self.current:
            raise RpcError(f"{self.current['gameId']} is already running", code=409)
        if not self.session_env.get("DISPLAY"):
            raise RpcError("the console display is not ready")
        unit = unit_name(game["id"])
        # A scope by this name still running (an untracked earlier start) would
        # make systemd-run fail: end it first.
        await _systemctl("stop", unit + ".scope", check=False)
        env = {**GAME_ENV, **self.session_env, **spec.env, "MUDOS_GAME_ID": game["id"]}
        argv = ["systemd-run", "--user", "--scope", "--collect", f"--unit={unit}",
                "--property=TimeoutStopSec=6s", "--property=KillMode=control-group",
                # Lets mudos-game-wrapper move daemon-started games into this scope.
                "--property=Delegate=yes",
                "--description", f"Mudos: {game['title']}"]
        # Clear the daemon's own scope/unit identity; set what the game needs.
        env_full = {**os.environ, **env}
        for key in ("INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET", "LISTEN_FDS", "LISTEN_PID"):
            env_full.pop(key, None)
        argv += ["--", *spec.argv]
        log.info("launch %s: %s (cwd=%s)", game["id"], spec.argv, spec.cwd)
        self._write_game_file(unit + ".scope", env)
        # stdout/stderr go to the journal through the daemon's own streams,
        # tagged by the scope, so a game's log is `journalctl --user -u <unit>.scope`.
        self._proc = await asyncio.create_subprocess_exec(*argv, env=env_full, cwd=spec.cwd or None)
        self._relaunch = (game, spec) if spec.retry_quick_exit else None
        self.current = {"gameId": game["id"], "unit": unit, "started": time.time(),
                        "state": "running", "frozen": False, "title": game["title"],
                        "pointer": spec.pointer,
                        # Window titles the console answers or that only report
                        # progress (see QUIET_WINDOWS): kept out of sight.
                        "quiet": [p for p, _, _ in (*SETUP_WINDOWS, *map(tuple, spec.answers))] + QUIET_WINDOWS}
        self._push()
        asyncio.create_task(self._wait(game["id"]))
        asyncio.create_task(self._discover_units())
        asyncio.create_task(self._watch_links(game["id"]))
        asyncio.create_task(self._pass_setup_dialogs(game["id"], [tuple(a) for a in spec.answers]))
        if spec.fatal_log:
            asyncio.create_task(self._watch_fatal(game["id"], *spec.fatal_log))
        if spec.pointer and spec.pointer_until:
            asyncio.create_task(self._pointer_until(game["id"], Path(spec.pointer_until)))
        return self.state()  # type: ignore[return-value]

    async def _pointer_until(self, game_id: str, marker: Path) -> None:
        """Hand the controller back to the game once its setup is done."""
        while self.current and self.current["gameId"] == game_id and self.current.get("pointer"):
            if marker.exists():
                self.current["pointer"] = False
                log.info("%s: setup done, controller back to normal", game_id)
                self._push()
                return
            await asyncio.sleep(2)

    async def _pass_setup_dialogs(self, game_id: str, own: list | None = None) -> None:
        """Answer SETUP_WINDOWS (and the game's own) for the player, in a
        game's first minutes."""
        if not shutil.which("xdotool"):
            return
        env = {**os.environ, "DISPLAY": self.session_env.get("DISPLAY", "")}
        seen: set[tuple[str, str]] = set()
        deadline = time.monotonic() + 300
        while self.current and self.current["gameId"] == game_id and time.monotonic() < deadline:
            await asyncio.sleep(2)
            for pattern, keys, end in [*(own or []), *SETUP_WINDOWS]:
                try:
                    found = await procutil.run(["xdotool", "search", "--onlyvisible", "--name", pattern],
                                               env=env, timeout=10)
                except procutil.CommandError:
                    continue          # xdotool fails when nothing matches
                for window in found.split():
                    # By pattern too: X reuses a closed window's id for the
                    # next dialog (zenity, one process per question).
                    if (pattern, window) in seen:
                        continue
                    seen.add((pattern, window))
                    await asyncio.sleep(1)          # let it finish drawing
                    try:
                        await _answer(window, keys, env)
                        log.info("%s: answered %r", game_id, pattern)
                    except procutil.CommandError as err:
                        log.info("%s: %r: %s", game_id, pattern, err)
                    if end:
                        await asyncio.sleep(2)
                        await asyncio.create_subprocess_exec("pkill", "-u", str(os.getuid()), "-f", end)

    async def _watch_fatal(self, game_id: str, comm: str, pattern: str) -> None:
        """End a game whose emulator logged that it could not start, and say
        why: its error dialog needs a mouse."""
        regex = re.compile(pattern)
        try:
            proc = await asyncio.create_subprocess_exec(
                "journalctl", "--user", "--follow", "--lines=0", "--output=cat", f"_COMM={comm}",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        except OSError as err:
            log.warning("cannot follow the journal: %s", err)
            return
        try:
            while self.current and self.current["gameId"] == game_id:
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=2)
                except asyncio.TimeoutError:
                    continue
                if not line:
                    return
                match = regex.search(line.decode(errors="replace").strip())
                if not match or not self.current or self.current["gameId"] != game_id:
                    continue
                reason = match.group(1).strip().rstrip(".")
                log.info("%s failed to start: %s", game_id, reason)
                self.current["failed"] = True
                self.ctx.rpc.notify("game.failed", {
                    "gameId": game_id, "title": self.current.get("title", ""),
                    "error": f"{self.current.get('title') or 'The game'} could not start: {reason}."})
                await self.quit()
                return
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()

    async def _watch_links(self, game_id: str) -> None:
        """Pages the game opens (see providers.windows.prepare_prefix) go to the
        shell, signed in where a store owns them."""
        from .providers import windows
        spool = windows.url_spool(self.ctx.paths.home)
        for old in spool.glob("*.url") if spool.is_dir() else []:
            old.unlink(missing_ok=True)          # left over from an earlier game
        while self.current and self.current["gameId"] == game_id:
            await asyncio.sleep(1)
            for item in sorted(spool.glob("*.url")) if spool.is_dir() else []:
                try:
                    url = item.read_text().strip()
                finally:
                    item.unlink(missing_ok=True)
                if not re.match(r"https?://", url):
                    continue
                log.info("%s opened a page on %s", game_id, url.split("/")[2] if url.count("/") > 2 else url)
                shown = url
                for provider in self.ctx.library.providers.values():
                    try:
                        if signed := await provider.web_url(url):
                            shown = signed
                            break
                    except Exception as err:  # noqa: BLE001 - show the plain page
                        log.warning("%s: %s", provider.id, err)
                self.ctx.rpc.notify("game.openUrl", {"gameId": game_id, "url": shown,
                                                     "title": self.current.get("title", "") if self.current else ""})

    def _write_game_file(self, unit: str | None, env: dict[str, str]) -> None:
        path = self.ctx.paths.game_file
        try:
            if unit is None:
                path.unlink(missing_ok=True)
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"unit": unit, "env": env}))
            tmp.chmod(0o600)
            tmp.replace(path)
        except OSError as err:
            log.warning("could not write %s: %s", path, err)

    async def _discover_units(self) -> None:
        # Launchers move themselves within the first seconds; note where to.
        for _ in range(10):
            await asyncio.sleep(1)
            if not self.current:
                return
            self._units()

    async def _wait(self, game_id: str) -> None:
        assert self._proc is not None
        code = await self._proc.wait()
        log.info("%s main process exited with %s", game_id, code)
        # Store launchers (legendary, gogdl) start the game and exit: the game
        # is over when nothing is left in its units, not when the launcher goes.
        while (self.current and self.current["gameId"] == game_id
               and self.current["state"] != "stopping" and await self._any_active()):
            await asyncio.sleep(1)
        current = self.current
        if current and current["gameId"] == game_id:
            # The main process is gone; make sure stragglers (wineserver,
            # launcher helpers) go with it before the player is back home.
            for unit in {current["unit"] + ".scope", *current.get("extraUnits", [])}:
                await _systemctl("stop", unit, check=False)
            ended = time.time()
            self._write_game_file(None, {})
            retry, self._relaunch = self._relaunch, None
            if retry and ended - current["started"] < RETRY_SECONDS and current["state"] != "stopping":
                game, spec = retry
                log.info("%s ended after %.0f s while what it needs was starting: starting it again",
                         game_id, ended - current["started"])
                self.current, self._proc = None, None
                await self.launch(game, replace(spec, retry_quick_exit=False))
                return
            if current.get("failed"):
                pass   # already told (_watch_fatal), and not play
            elif code and ended - current["started"] < FAILED_START_SECONDS:
                # Died straight away: tell the player rather than silently
                # dropping back home, and do not count it as play.
                self.ctx.rpc.notify("game.failed", {
                    "gameId": game_id, "title": current.get("title", ""),
                    "error": f"{current.get('title') or 'The game'} could not start "
                             f"(exit code {code})."})
            else:
                if not game_id.startswith("system:"):
                    self.ctx.db.record_play(game_id, current["started"], ended)
            self.current = None
            self.ctx.framegen.game_ended()
            self._proc = None
            self._push()
            if not game_id.startswith("system:"):
                self.ctx.library.touch(game_id)

    async def _any_active(self) -> bool:
        for unit in self._units():
            proc = await asyncio.create_subprocess_exec(
                "systemctl", "--user", "is-active", "--quiet", unit,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            if await proc.wait() == 0:
                return True
        return False

    def _units(self) -> list[str]:
        """Every unit holding the game. Launchers such as `flatpak run` move the
        game out of our scope into their own, so ask the kernel where the main
        process lives now rather than assuming."""
        if not self.current:
            return []
        extra = self.current.setdefault("extraUnits", [])
        if self._proc and self._proc.returncode is None:
            unit = _unit_of(self._proc.pid)
            if unit and unit != self.current["unit"] + ".scope" and unit not in extra:
                extra.append(unit)
        return [self.current["unit"] + ".scope", *extra]

    async def stop_orphans(self) -> None:
        """Games left running by an earlier daemon (restarted for an update):
        nothing tracks them any more, and a new launch could not take their
        unit name. Stop them; the console starts with no game running."""
        try:
            out = await procutil.run(["systemctl", "--user", "list-units", "--plain", "--no-legend",
                                      "--state=active", "mudos-game-*"], timeout=10)
        except procutil.CommandError as err:
            log.warning("could not list leftover games: %s", err)
            return
        for line in out.splitlines():
            unit = line.split()[0] if line.split() else ""
            if unit.startswith("mudos-game-"):
                log.info("stopping %s, left from before this daemon started", unit)
                await _systemctl("thaw", unit, check=False)
                await _systemctl("stop", unit, check=False)

    async def quit(self) -> None:
        if not self.current:
            return
        self.current["state"] = "stopping"
        self._push()
        units = self._units()
        if self.current["frozen"]:
            for unit in units:
                await _systemctl("thaw", unit, check=False)
        for unit in units:
            await _systemctl("stop", unit, check=False)

    async def set_frozen(self, frozen: bool) -> None:
        if not self.current or self.current["frozen"] == frozen:
            return
        results = [await _systemctl("freeze" if frozen else "thaw", unit, check=False)
                   for unit in self._units()]
        if any(results):
            self.current["frozen"] = frozen
            self._push()


async def _set_manager_env(env: dict[str, str]) -> None:
    proc = await asyncio.create_subprocess_exec(
        "systemctl", "--user", "set-environment", *(f"{k}={v}" for k, v in env.items()),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode:
        log.warning("could not export the session environment: %s", err.decode().strip())


def _unit_of(pid: int) -> str:
    """The systemd unit (scope/service) a process belongs to, from its cgroup."""
    try:
        with open(f"/proc/{pid}/cgroup") as fh:
            path = fh.read().strip().rpartition("::")[2]
    except OSError:
        return ""
    for part in reversed(path.split("/")):
        if part.endswith((".scope", ".service")):
            return part
    return ""


async def _systemctl(verb: str, unit: str, *, check: bool = True) -> bool:
    proc = await asyncio.create_subprocess_exec(
        "systemctl", "--user", verb, unit,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        message = err.decode(errors="replace").strip()
        if "not found" in message or "not loaded" in message:
            # Normal: our scope empties once a launcher such as flatpak moves the game.
            log.debug("systemctl %s %s: %s", verb, unit, message)
            return False
        log.warning("systemctl %s %s: %s", verb, unit, message)
        if check:
            raise RpcError(message or f"systemctl {verb} failed")
        return False
    return True
