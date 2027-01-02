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
import re
import shutil
import signal
import time
import urllib.parse
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from .providers.base import PORT_ERROR_PATTERN, first_port_error
from .rpc import RpcError
from .seed_accounts import write_private

if TYPE_CHECKING:
    from .context import Context
    from .providers.base import LaunchSpec

from . import emulator_settings, procutil, retroarch_live, web_links
from .gamepad_profiles import SETUP_POINTER
from .gamescope import app_id_for

log = logging.getLogger("mudosd.launcher")

# Windows some games and emulators open before play, made for a mouse, and
# how the console answers them for the player: (title pattern, keys, then end
# the process matching this). Keys go to the window, once per window; a
# "click:X,Y" step clicks there, as fractions of the window's size (or
# "center:DX,DY", pixels from the window's centre),
# "type:TEXT" types the text and "wait:S" waits (dialogs drawn inside the
# game's own window, one after another).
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


# What the input engine says each player's pad really is (mudos-inputd).
INPUT_PADS = Path("/run/mudos-input/pads.json")


def pad_type_env(path: Path = INPUT_PADS) -> dict[str, str]:
    """Games see the input engine's virtual Xbox 360 pads; tell SDL what the
    first player really holds, so a game shows its buttons (a DualSense's
    shapes, a Switch pad's letters), as Steam does for its virtual pads."""
    try:
        pads = json.loads(path.read_text()).get("pads") or []
    except (OSError, ValueError, AttributeError):
        return {}
    first = next((p for p in pads if isinstance(p, dict) and p.get("player") == 0), None)
    kind = (first or {}).get("sdlType")
    if kind not in ("PS4", "PS5", "SwitchPro"):
        return {}
    return {"SDL_GAMECONTROLLERTYPE": f"0x045E/0x028E={kind}"}


FAILED_START_SECONDS = 15
RETRY_SECONDS = 20         # a game flagged retry_quick_exit that ends sooner is started again


def _program(argv: list[str]) -> str:
    """What a launch runs, for the journal, which the player can export. Never
    the arguments: a password or a store's one-time sign-in can be in them."""
    if not argv:
        return ""
    return f"{Path(argv[0]).name}, {len(argv) - 1} argument{'' if len(argv) == 2 else 's'}"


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


class _LaunchHandle:
    """Control handle handed to ``LaunchSpec.background_task`` while a game runs."""

    def __init__(self, launcher: Launcher, game_id: str, session_env: dict[str, str]) -> None:
        self._launcher = launcher
        self.game_id = game_id
        self.session_env = dict(session_env)

    def is_running(self) -> bool:
        cur = self._launcher.current
        return bool(cur and cur.get("gameId") == self.game_id and cur.get("state") == "running")

    def set_stage(self, stage: str, detail: str = "") -> None:
        if self.is_running():
            self._launcher.set_stage(stage, detail)

    def reveal_launcher(self, patterns: tuple[str, ...] = ()) -> None:
        """Stop hiding launcher windows (e.g. if an expired session needs interactive sign-in)."""
        cur = self._launcher.current
        if not cur or cur.get("gameId") != self.game_id:
            return
        drop = set(patterns)
        quiet = [p for p in cur.get("quiet", []) if not drop or p not in drop]
        changed = quiet != cur.get("quiet", []) or not cur.get("pointer")
        if not cur.get("pointer"):
            cur["_savedGamepadProfile"] = cur.get("gamepadProfile")
        cur["quiet"] = quiet
        cur["pointer"] = True
        cur["gamepadProfile"] = SETUP_POINTER
        if changed:
            self._launcher._push()

    def restore_gamepad(self) -> None:
        """Return from temporary launcher pointer mode to the game's gamepad profile."""
        cur = self._launcher.current
        if not cur or cur.get("gameId") != self.game_id:
            return
        if "_savedGamepadProfile" in cur:
            gp_profile = cur.pop("_savedGamepadProfile")
        else:
            gp_profile = (
                self._launcher.ctx.gamepad.resolve_for_game(self.game_id)
                if hasattr(self._launcher.ctx, "gamepad")
                else None
            )
        changed = bool(cur.get("pointer")) or cur.get("gamepadProfile") != gp_profile
        cur["pointer"] = False
        cur["gamepadProfile"] = gp_profile
        if changed:
            self._launcher._push()

    async def stop(self) -> None:
        if self.is_running():
            await self._launcher.quit()


# Emulators with a menu of their own, and the buttons that open it: KytyPS5's
# is on Share+Options once the Guide is kept from it (sdl_pads.py).
EMULATOR_MENUS = {"ps5": ["select", "start"]}


class LaunchCancelled(RpcError):
    """The player quit a game while it was still getting ready (P0-2)."""

    def __init__(self, game_id: str) -> None:
        super().__init__("The start was cancelled.", code=499)
        self.game_id = game_id


class Launcher:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.session_env: dict[str, str] = {}
        self.current: dict | None = None  # {"gameId", "unit", "started", "state", "frozen"}
        self._proc: asyncio.subprocess.Process | None = None
        self._session = None
        self._relaunch: tuple | None = None   # (game, spec) to start again after a quick exit
        self._freeze_lock = asyncio.Lock()
        self._link_task: asyncio.Task | None = None
        self._auth_watch_task: asyncio.Task | None = None
        self._auth_watch_game_id: str = ""
        self._launch_helper_task: asyncio.Task | None = None
        self._browser_handler: Path | None = None
        # The game whose start a Quit cancelled while it was still getting
        # ready; its launch() then stops before systemd-run (P0-2).
        self._cancelled_start: str = ""

    def set_session_env(self, env: dict[str, str]) -> None:
        new = {k: v for k, v in env.items() if k in SESSION_ENV_KEYS and v}
        if self._browser_handler and new:
            new["BROWSER"] = str(self._browser_handler)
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
            except Exception:
                log.exception("%s: session change", provider.id)

    def state(self) -> dict | None:
        if not self.current:
            return None
        state = {k: self.current.get(k)
                 for k in ("gameId", "unit", "state", "frozen", "started", "pointer", "quiet", "stage", "detail", "gamepadProfile")}
        # The emulator's own menu, by the buttons that open it (the Guide can).
        state["emulatorMenu"] = EMULATOR_MENUS.get(self.current.get("optionSystem") or "", [])
        return state

    def _push(self) -> None:
        self.ctx.rpc.notify("game.state", self.state())

    def begin_starting(self, game: dict, stage: str = "Starting…", detail: str = "",
                       *, pointer: bool = False) -> None:
        """Announce that a game is preparing to start so the shell immediately
        shows verbose progress (saves, prefixes, shaders) before exec."""
        if self.current and self.current.get("gameId") != game["id"]:
            raise RpcError(f"{self.current['gameId']} is already running", code=409)
        if updates := getattr(self.ctx, "updates", None):
            updates.check_not_running()
        self._cancelled_start = ""
        self.current = {
            "gameId": game["id"], "unit": unit_name(game["id"]), "started": time.time(),
            "state": "starting", "frozen": False, "title": game.get("title", ""),
            "prelaunch": True,
            "pointer": pointer, "stage": stage, "detail": detail,
            "gamepadProfile": SETUP_POINTER if pointer else None,
            "quiet": [p for p, _, _ in SETUP_WINDOWS] + QUIET_WINDOWS,
        }
        self._push()

    def set_stage(self, stage: str, detail: str = "") -> None:
        if not self.current:
            return
        if self.current.get("stage") == stage and self.current.get("detail") == detail:
            return
        self.current["stage"] = stage
        self.current["detail"] = detail
        self._push()

    def abort_starting(self, game_id: str) -> None:
        cur = self.current
        # A record that never reached systemd-run ("prelaunch") is cleared
        # whatever its state, so no path can leave it wedged (P0-2).
        if cur and cur.get("gameId") == game_id and (cur.get("state") == "starting" or cur.get("prelaunch")):
            self._stop_auth_watch()
            self._stop_launch_helper()
            self.current = None
            self._push()

    def _check_cancelled(self, game_id: str) -> None:
        if getattr(self, "_cancelled_start", "") == game_id and game_id:
            self._cancelled_start = ""
            log.info("%s: start cancelled by a quit while it was getting ready", game_id)
            raise LaunchCancelled(game_id)

    async def launch(self, game: dict, spec: LaunchSpec) -> dict:
        self._check_cancelled(game["id"])
        if self.current and not (self.current.get("gameId") == game["id"] and self.current.get("state") == "starting"):
            raise RpcError(f"{self.current['gameId']} is already running", code=409)
        if updates := getattr(self.ctx, "updates", None):
            updates.check_not_running()
        desktop = getattr(self.ctx, "mode", "console") == "desktop"
        if not desktop and not self.session_env.get("DISPLAY"):
            raise RpcError("the console display is not ready")
        if desktop and not self.session_env:
            self.session_env = {k: os.environ[k] for k in SESSION_ENV_KEYS if os.environ.get(k)}

        # Detached games use a host client outside our systemd scopes.
        if spec.detached or spec.handoff:
            if spec.handoff:
                await spec.handoff()
            else:
                env_full = {**os.environ, **self.session_env, **spec.env, "MUDOS_GAME_ID": game["id"]}
                log.info("launch detached %s: %s", game["id"], _program(spec.argv))
                argv = spec.argv
                if desktop and game["id"].startswith("steam:") and argv and argv[-1].startswith("steam://rungameid/"):
                    # Keep both native and Flatpak command prefixes intact.
                    argv = [*argv[:-1], "-silent", argv[-1]]
                await asyncio.create_subprocess_exec(
                    *argv, env=env_full, cwd=spec.cwd or None, start_new_session=desktop,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )
            now = time.time()
            self.ctx.library.touch(game["id"])
            self._stop_auth_watch()
            appid = str((game.get("extra") or {}).get("appId") or game["id"].partition(":")[2])
            if desktop and game["id"].startswith("steam:") and appid.isdigit():
                self._check_cancelled(game["id"])
                self.current = {"gameId": game["id"], "state": "running", "started": now, "frozen": False,
                                "detached": True, "stage": f"Launching {game['title']}…"}
                asyncio.create_task(self._watch_desktop_steam(self.current, appid))
            else:
                self.ctx.db.record_play(game["id"], now, now)
                self.current = None
            self._push()
            return {"gameId": game["id"], "state": "detached", "started": now}

        unit = unit_name(game["id"])
        # One game at a time: anything left of an earlier game (a frozen scope
        # a quit could not stop, a Flatpak instance it started) ends now. A
        # scope by this game's name would also make systemd-run fail.
        await self._end_leftovers(unit + ".scope")
        # A quit during that await must win over the start that follows.
        self._check_cancelled(game["id"])
        env = {**GAME_ENV, **pad_type_env(), **self.session_env, **spec.env, "MUDOS_GAME_ID": game["id"]}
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
        log.info("launch %s: %s (cwd=%s)", game["id"], _program(spec.argv), spec.cwd)
        self._write_game_file(unit + ".scope", env, spec.command_rewrite)
        # stdout/stderr go to the journal through the daemon's own streams,
        # tagged by the scope, so a game's log is `journalctl --user -u <unit>.scope`.
        pipes = {}
        if spec.option_driver == "retroarch":
            pipes = {"stdin": asyncio.subprocess.PIPE, "stdout": asyncio.subprocess.PIPE}
        if spec.session:
            env_full.update(spec.session.private_env)
            # The game can print its scoped credentials. Keep its output out of the journal.
            pipes.update(stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        self._proc = await asyncio.create_subprocess_exec(*argv, env=env_full, cwd=spec.cwd or None, **pipes)
        self._session = spec.session
        if spec.session:
            spec.session.started.set_result(True)
        self._relaunch = (game, spec) if spec.retry_quick_exit else None
        self._failure_reasons = spec.failure_reasons
        self._explain_failure = spec.explain_failure
        self._after_exit = spec.after_exit
        self._failure_log = (spec.failure_log, _file_size(spec.failure_log)) if spec.failure_log else None
        gp_profile = SETUP_POINTER if spec.pointer else (
            self.ctx.gamepad.resolve_for_game(game["id"]) if hasattr(self.ctx, "gamepad") else None
        )
        resume_options = set()
        option_pipe = retroarch_live.SettingsPipe(self._proc) if "stdin" in pipes else None
        if option_pipe or (spec.option_values and not desktop and shutil.which("xprop") and shutil.which("xdotool")):
            resume_options = emulator_settings.resume_options(spec.option_system, spec.option_values, spec.option_driver)
        self.current = {"gameId": game["id"], "unit": unit, "started": time.time(),
                        "state": "running", "frozen": False, "title": game["title"],
                        "pointer": spec.pointer,
                        "portIdentity": spec.port_identity,
                        "endAtOnce": spec.end_at_once,
                        "quitKeeps": list(spec.quit_keeps),
                        "closeRequest": spec.close_request,
                        "gamepadProfile": gp_profile,
                        "optionSystem": spec.option_system,
                        "optionDriver": spec.option_driver,
                        "optionPipe": option_pipe,
                        "activeOptions": dict(spec.option_values),
                        "resumeOptions": resume_options,
                        "stage": f"Launching {game['title']}…",
                        "detail": "Waiting for game window",
                        # Window titles the console answers or that only report
                        # progress (see QUIET_WINDOWS): kept out of sight.
                        "quiet": [p for p, _, _ in SETUP_WINDOWS] + QUIET_WINDOWS + list(spec.quiet_windows)}
        self._push()
        asyncio.create_task(self._wait(game["id"]))
        asyncio.create_task(self._discover_units())
        if not desktop:
            asyncio.create_task(self._pass_setup_dialogs(game["id"]))
            if spec.pointer_windows:
                asyncio.create_task(self._watch_pointer_windows(game["id"], spec.pointer_windows))
        asyncio.create_task(self._watch_launch_progress(game["id"]))
        if spec.fatal_log:
            asyncio.create_task(self._watch_fatal(game["id"], *spec.fatal_log))
        self._stop_launch_helper()
        if spec.background_task:
            handle = _LaunchHandle(self, game["id"], self.session_env)
            self._launch_helper_task = asyncio.create_task(self._run_launch_helper(spec.background_task, handle))
        return self.state()  # type: ignore[return-value]

    async def _watch_launch_progress(self, game_id: str) -> None:
        """Inspect active child/helper processes during the first 10 minutes
        of a launch and surface human-readable status (shader compilation,
        Proton setup, redistributables, runtime downloads) on the start
        screen. Portal's first launch spent ~6 minutes fetching runtimes."""
        if sign_in := _client_sign_in_stage(game_id, (self.current or {}).get("title", "")):
            # A store's own client opened for its sign-in: its runtime's
            # processes live as long as it does, so guessing from them read
            # "Starting Steam Linux Runtime…" for the whole sign-in.
            self.set_stage(*sign_in)
            return
        deadline = time.monotonic() + 600
        uid = str(os.getuid())
        home = self.ctx.paths.home
        while (self.current and self.current.get("gameId") == game_id
               and self.current.get("state") == "running" and time.monotonic() < deadline):
            await asyncio.sleep(1.5)
            if not self.current or self.current.get("gameId") != game_id or self.current.get("state") != "running":
                return
            stage, detail = await asyncio.to_thread(
                _detect_launch_activity, uid, self.current.get("title", ""), home,
                self.current.get("unit", ""), game_id.startswith("steam:"))
            if not stage and game_id.startswith("steam:"):
                # Aurelia fetches a Steam Linux Runtime (or the like) inside
                # its own process on a first launch: only its output says so.
                stage, detail = _installing_stage(await _unit_log(self.current.get("unit", "")))
            if stage:
                self.set_stage(stage, detail)

    async def _watch_desktop_steam(self, current: dict, appid: str) -> None:
        """Steam owns the game. Track its lifetime independently of the client."""
        game_id = current["gameId"]
        uid = str(os.getuid())
        needle = f"appid={appid}"
        try:
            for _ in range(45):
                await asyncio.sleep(2.0)
                if self.current is not current:
                    return
                if await asyncio.to_thread(_proc_has_needle, uid, needle):
                    break
            else:
                return
            while await asyncio.to_thread(_proc_has_needle, uid, needle):
                await asyncio.sleep(2.0)
        finally:
            if self.current is current:
                self.current = None
                self._push()
        self.ctx.db.record_play(game_id, current["started"], time.time())
        self.ctx.library.touch(game_id)
        if hasattr(self.ctx, "saves"):
            await self._sync_saves_after(game_id)

    async def _pass_setup_dialogs(self, game_id: str) -> None:
        """Answer SETUP_WINDOWS for the player, in a
        game's first minutes."""
        if not shutil.which("xdotool"):
            return
        env = {**os.environ, "DISPLAY": self.session_env.get("DISPLAY", "")}
        seen: set[tuple[str, str]] = set()
        deadline = time.monotonic() + 300
        while self.current and self.current["gameId"] == game_id and time.monotonic() < deadline:
            await asyncio.sleep(2)
            for pattern, keys, end in SETUP_WINDOWS:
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

    async def _watch_pointer_windows(self, game_id: str, patterns: tuple[str, ...]) -> None:
        """While any modal matching ``patterns`` is visible during a launch,
        switch to SETUP_POINTER (without hiding or auto-answering it), then
        restore the game's gamepad profile once dismissed."""
        if not patterns or not shutil.which("xdotool"):
            return
        env = {**os.environ, "DISPLAY": self.session_env.get("DISPLAY", "")}
        handle = _LaunchHandle(self, game_id, self.session_env)
        active = False
        while self.current and self.current.get("gameId") == game_id:
            visible = False
            for pattern in patterns:
                try:
                    found = await procutil.run(
                        ["xdotool", "search", "--onlyvisible", "--name", pattern],
                        env=env, timeout=10,
                    )
                    if found.strip():
                        visible = True
                        break
                except procutil.CommandError:
                    continue  # xdotool fails when nothing matches
            cur = self.current
            if not cur or cur.get("gameId") != game_id:
                return
            if visible and not active:
                if not cur.get("pointer"):
                    handle.reveal_launcher(patterns)
                    active = True
                    log.info("%s: switched to SETUP_POINTER for modal window", game_id)
            elif not visible and active:
                handle.restore_gamepad()
                active = False
                log.info("%s: restored gamepad profile after modal window closed", game_id)
            await asyncio.sleep(1.5)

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
                except TimeoutError:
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

    async def start_web_links(self, *, register_default: bool = True) -> None:
        """Install the browser command and watch requests for the console session.

        Mudos Desktop (``register_default=False``) never takes over the
        user's own browser: only the prefixes that route their links here
        (Battle.net's, see ``ManagedLauncher.routes_links``) reach the app."""
        spool = web_links.url_spool(self.ctx.paths.home)
        try:
            for old in [*spool.glob("*.url"), *spool.glob(".pending.*")]:
                try:
                    old.unlink(missing_ok=True)   # no stale sign-in links after a daemon restart
                except OSError:
                    log.warning("could not remove a stale browser request")
            handler = web_links.url_handler(self.ctx.paths.home)
            if register_default:
                command = self.ctx.paths.libexec / "mudos-open-url"
                self._browser_handler = command if command.is_file() else handler
                await web_links.register_default(self.ctx.paths.home, self._browser_handler)
        except OSError as err:
            log.warning("could not configure the console browser: %s", err)
        self._link_task = asyncio.create_task(self._watch_links())

    async def stop_web_links(self) -> None:
        self._stop_auth_watch()
        if self._link_task:
            self._link_task.cancel()
            await asyncio.gather(self._link_task, return_exceptions=True)
            self._link_task = None

    def _stop_auth_watch(self) -> None:
        task, self._auth_watch_task = self._auth_watch_task, None
        self._auth_watch_game_id = ""
        if task and not task.done():
            task.cancel()

    def _stop_launch_helper(self) -> None:
        task, self._launch_helper_task = self._launch_helper_task, None
        if task and not task.done():
            task.cancel()

    async def _run_launch_helper(self, helper, handle: _LaunchHandle) -> None:
        try:
            await helper(handle)
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("%s: launch background helper failed", handle.game_id)

    def _start_auth_watch(self, game_id: str) -> None:
        if not _is_battlenet_session(game_id):
            return
        if (self._auth_watch_task and not self._auth_watch_task.done()
                and self._auth_watch_game_id == game_id):
            return
        self._stop_auth_watch()
        library = getattr(self.ctx, "library", None)
        client = library.providers.get("battlenet") if library else None
        if not client or not hasattr(client, "snapshot_auth_logs"):
            return
        offsets = client.snapshot_auth_logs()
        self._auth_watch_game_id = game_id
        self._auth_watch_task = asyncio.create_task(self._watch_auth_confirmed(game_id, client, offsets))

    async def _watch_auth_confirmed(self, game_id: str, client, offsets: dict) -> None:
        deadline = time.monotonic() + 600
        try:
            while time.monotonic() < deadline:
                await asyncio.sleep(0.35)
                if not self.current or self.current.get("gameId") != game_id:
                    return
                if await asyncio.to_thread(client.check_auth_confirmed, offsets):
                    if self.current and self.current.get("gameId") == game_id:
                        log.info("%s: launcher confirmed sign-in token received", client.id)
                        self.ctx.rpc.notify("game.authConfirmed", {"gameId": game_id, "provider": client.id})
                    return
        except asyncio.CancelledError:
            return
        finally:
            if self._auth_watch_game_id == game_id:
                self._auth_watch_game_id = ""

    async def _watch_links(self) -> None:
        while True:
            await asyncio.sleep(0.25)
            if self.session_env:
                await self._dispatch_links()

    async def _dispatch_links(self) -> None:
        spool = web_links.url_spool(self.ctx.paths.home)
        for item in sorted(spool.glob("*.url")):
            # The writer publishes complete files atomically. Remove each link
            # before processing it, and keep its OAuth query out of our logs.
            try:
                with item.open(encoding="utf-8") as source:
                    payload = source.read(65537).strip()
            except (OSError, UnicodeError):
                payload = ""
            try:
                item.unlink()
            except OSError:
                continue
            if len(payload) > 65536:
                continue
            origin, url = "", payload
            if payload.startswith("game="):
                origin, _, url = payload[5:].partition("\n")
                if not url:
                    continue
            current = self.current
            game_id = current["gameId"] if current else ""
            if origin and origin != game_id:
                continue   # the game that requested this sign-in has closed
            try:
                parsed = urllib.parse.urlsplit(url)
                if parsed.scheme not in ("http", "https") or not parsed.hostname or any(c.isspace() for c in url):
                    continue
            except ValueError:
                continue
            log.info("%s opened a page on %s", game_id or "console", parsed.hostname)
            shown = url
            for provider in self.ctx.library.providers.values():
                try:
                    if signed := await provider.web_url(url):
                        shown = signed
                        break
                except Exception:  # noqa: BLE001 - show the plain page without logging credentials
                    log.warning("%s: browser session unavailable", provider.id)
            if self.current is current:
                extra: dict[str, str] = {}
                if current:
                    if _is_battlenet_session(game_id):
                        bnet = self.ctx.library.providers.get("battlenet")
                        if (game_id == BATTLENET_SIGN_IN and bnet and _names_battlenet_callback(url)
                                and not await _battlenet_callback_ready(bnet)):
                            # B40: the page would sign in and never get back.
                            log.warning("battlenet: a sign-in page opened, but the client has no callback certificate")
                            # Saved since this start: a new start finds it. Not even
                            # made by the hidden one: starting again changes nothing.
                            saved = await asyncio.to_thread(bnet.callback_cert_saved)
                            self.ctx.rpc.notify("notice", {
                                "title": "Battle.net isn't ready for this sign-in",
                                "text": "Close Battle.net, then start the sign-in again." if saved else
                                        "Sign in with your Battle.net email and password instead."})
                            continue
                        if getattr(self.ctx, "mode", "console") == "desktop":
                            # Mudos Desktop trusts the callback's certificate in
                            # its own sign-in window: the user's NSS is not ours.
                            if bnet and hasattr(bnet, "local_callback_cert_pem"):
                                extra = await _battlenet_callback_cert(bnet)
                        elif bnet and hasattr(bnet, "sync_local_callback_cert"):
                            await asyncio.to_thread(bnet.sync_local_callback_cert)
                    self._start_auth_watch(game_id)
                self.ctx.rpc.notify("game.openUrl", {"gameId": game_id, "url": shown,
                                                     "title": current.get("title", "") if current else "",
                                                     **extra})

    def _write_game_file(self, unit: str | None, env: dict[str, str], rewrite: dict | None = None) -> None:
        path = self.ctx.paths.game_file
        try:
            if unit is None:
                path.unlink(missing_ok=True)
                return
            data: dict = {"unit": unit, "env": env}
            if rewrite:
                data["rewrite"] = rewrite     # a community client's (mudos-game-wrapper)
            write_private(path, json.dumps(data).encode())
        except OSError as err:
            log.warning("could not write %s: %s", path, err)

    async def _discover_units(self) -> None:
        # Launchers move themselves within the first seconds; note where to.
        # Keep looking (more slowly) for as long as the game runs: a wrapper
        # script may start its Flatpak only after a firmware install (RPCS3).
        current = self.current
        tick = 0
        while self.current is current and current is not None and current.get("state") != "stopping":
            await asyncio.sleep(1 if tick < 10 else 3)
            tick += 1
            if self.current is current:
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
            if current.get("state") != "stopping":
                current["state"] = "stopping"
                current["stage"] = "Closing…"
                current["detail"] = "Returning to Mudos"
                self._push()
            # The main process is gone; make sure stragglers (wineserver,
            # launcher helpers) go with it before the player is back home.
            for unit in {current["unit"] + ".scope", *current.get("extraUnits", [])}:
                await _end_unit(unit)
            ended = time.time()
            self._write_game_file(None, {})
            exit_tasks = current.setdefault("exitTasks", [])
            retry, self._relaunch = self._relaunch, None
            if retry and ended - current["started"] < RETRY_SECONDS and not current.get("userQuit"):
                game, spec = retry
                log.info("%s ended after %.0f s while what it needs was starting: starting it again",
                         game_id, ended - current["started"])
                self.current, self._proc = None, None
                await self._start_again(game, spec)
                return
            explained = ""
            if (explain := getattr(self, "_explain_failure", None)) and not (
                    current.get("failed") or current.get("userQuit")):
                try:
                    explained = await explain(await _unit_log(current.get("unit", ""), 80))
                except Exception:
                    log.exception("could not tell why %s ended", game_id)
            if current.get("failed"):
                pass   # already told (_watch_fatal), and not play
            elif not code and game_id.startswith("system:") and game_id.endswith("-client"):
                # A client's sign-in window that ended cleanly: already signed
                # in, or closed; the library says which (_watch_client). Never
                # "reinstalling it may help" (a stale Ubisoft Connect login).
                pass
            elif not current.get("userQuit") and (
                explained
                or ended - current["started"] < FAILED_START_SECONDS
                or (code and current.get("portIdentity"))
                or (code and game_id.startswith("system:") and game_id.endswith("-launcher"))
            ):
                # Gone straight away (an error, or a launcher that "finished"
                # without starting anything): tell the player rather than
                # silently dropping back home, and do not count it as play.
                name = current.get("title") or "The game"
                lines = await _unit_log(current.get("unit", ""), 80)
                if flog := getattr(self, "_failure_log", None):
                    lines += _new_lines(*flog)
                # A wrapper script (Kyty's) can exit 0 after the emulator failed.
                why = explained or _failure_reason(getattr(self, "_failure_reasons", ()), lines)
                error = (f"{name} could not start: {why}" if why else
                         f"{name} could not start (exit code {code})." if code else
                         f"{name} closed as soon as it started. Its files may be incomplete: reinstalling it may help.")
                stage = "launch"
                if identity := current.get("portIdentity"):
                    stage = "play" if ended - current["started"] >= FAILED_START_SECONDS else "launch"
                    first = await _unit_log(current["unit"], 1, since=current["started"], pattern=PORT_ERROR_PATTERN)
                    reason = first_port_error(first) or why or f"process exited (code {code})"
                    error = f"{identity} — {stage}: {reason}"
                    log.warning("port %s: %s", game_id, error)
                self.ctx.rpc.notify("game.failed", {
                    "gameId": game_id, "title": current.get("title", ""), "stage": stage, "error": error})
            else:
                if not game_id.startswith("system:"):
                    self.ctx.db.record_play(game_id, current["started"], ended)
                    exit_tasks.append(asyncio.create_task(self._sync_saves_after(game_id)))
            self._stop_auth_watch()
            self._stop_launch_helper()
            self.current = None
            self.ctx.framegen.game_ended()
            if hasattr(self.ctx, "perfoverlay"):
                self.ctx.perfoverlay.game_ended()
            if session := getattr(self, "_session", None):
                self._session = None
                if not session.crashed.done():
                    session.crashed.set_result(bool(code and not current.get("userQuit")))
                exit_tasks.append(asyncio.create_task(session.finish()))
            if after := getattr(self, "_after_exit", None):
                self._after_exit = None
                exit_tasks.append(asyncio.create_task(after()))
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
        if not self.current or self.current.get("detached"):
            return []
        extra = self.current.setdefault("extraUnits", [])
        own = self.current["unit"] + ".scope"
        daemon_unit = _unit_of(os.getpid())
        candidates = []
        if self._proc and self._proc.returncode is None:
            candidates.append(_unit_of(self._proc.pid))
        # A wrapper (`sh -c "flatpak run …"`) stays in our scope while the
        # Flatpak it starts moves to its own app-flatpak-*.scope: follow the
        # children of what is in our scope (UAT SD-21: RPCS3 left running).
        candidates += [_unit_of(child) for child in _scope_children(own)]
        for unit in candidates:
            # Until systemd-run has moved into the game's scope it is still in
            # the daemon's own unit: never take that for the game's.
            if unit and unit != own and unit not in extra \
                    and unit != daemon_unit and unit.startswith(("mudos-game-", "app-", "flatpak-")):
                extra.append(unit)
        self._last_units = {own, *extra}
        return [own, *extra]

    async def _end_leftovers(self, own: str) -> None:
        """Before a launch: end every game unit still active (no game is
        tracked now, so any is left over) and the last game's other units."""
        try:
            out = await procutil.run(["systemctl", "--user", "list-units", "--plain", "--no-legend",
                                      "--state=active", "mudos-game-*"], timeout=10)
            active = {line.split()[0] for line in out.splitlines() if line.split()}
        except Exception as err:  # noqa: BLE001 - never let the sweep block a launch
            log.warning("could not list leftover games: %s", err)
            active = set()
        leftovers = {u for u in active | set(getattr(self, "_last_units", ())) if u}
        self._last_units = set()
        for unit in sorted(leftovers):
            if unit != own:
                if not await _systemctl("is-active", unit, check=False, quiet=True):
                    continue
                log.warning("ending %s, left running by an earlier game", unit)
            await _end_unit(unit, kill=unit != own)

    async def stop_orphans(self) -> None:
        """Games left running by an earlier daemon (restarted for an update):
        nothing tracks them any more, and a new launch could not take their
        unit name. Stop them; the console starts with no game running."""
        if getattr(self.ctx, "mode", "console") == "desktop":
            return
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
                await _end_unit(unit)

    async def _start_again(self, game: dict, spec: LaunchSpec) -> None:
        """The one second start after a quick exit: first wait for what the
        game needed (spec.prepare_retry), then start it with no further retry."""
        if spec.prepare_retry:
            try:
                await spec.prepare_retry()
            except Exception as err:  # noqa: BLE001 - start it anyway
                log.info("%s: getting ready to start again: %s", game["id"], err)
        try:
            await self.launch(game, replace(spec, retry_quick_exit=False, prepare_retry=None))
        except LaunchCancelled:
            self._push()   # quit while it got ready: Home, not "Closing…"
        except Exception as err:  # noqa: BLE001 - _wait's task: tell the player, never go quiet
            # Nobody awaits this start: a failure left the shell on "Closing…"
            # with no game (P2-28).
            log.warning("%s: second start failed: %s", game["id"], err)
            self.abort_starting(game["id"])
            self._push()
            title = game.get("title") or "The game"
            self.ctx.rpc.notify("game.failed", {
                "gameId": game["id"], "title": game.get("title", ""), "stage": "launch",
                "error": f"{title} could not start again: {err}"})

    async def quit(self) -> None:
        # The game may end (and _wait clear self.current) at any await below:
        # work from this game's own record (UAT SD-21: a quit crashed on None
        # and left a frozen Soulstorm running under the next game).
        current = self.current
        if not current:
            return
        if current.get("detached"):
            self.current = None
            self._push()
            return
        if current.get("state") == "starting" or current.get("prelaunch"):
            # Nothing has been started yet (saves, prefix or sign-in still
            # running): drop the record now, and have launch() stop before it
            # starts anything (P0-2: "Closing…" and every later Play wedged).
            current["cancelled"] = True
            self._cancelled_start = current.get("gameId") or ""
            self._stop_auth_watch()
            self._stop_launch_helper()
            self.current = None
            self._push()
            return
        current["userQuit"] = True
        current["state"] = "stopping"
        current["stage"] = "Closing…"
        current["detail"] = "Stopping game"
        self._push()
        units = self._units()
        if current.get("endAtOnce"):
            for unit in units:
                await _end_unit(unit, kill=True)
            return
        # Thaw whether or not we think it is frozen: a freeze may be landing now.
        for unit in units:
            await _systemctl("thaw", unit, check=False, quiet=True)
        keeps = set(current.get("quitKeeps") or ())
        if request := current.get("closeRequest"):
            await self._ask_to_close(request, units, keeps)
        if keeps:
            await self._quit_sparing(units, keeps)
            return
        # Ask everything to close, then wait for the game itself, not its
        # helpers: once only Wine services and runtime keepers are left they
        # end at once. A game that ignores the request (Amnesia's port only
        # quits from its menu) is ended when the grace runs out, as before.
        for unit in units:
            await _systemctl("kill", unit, check=False, args=("--signal=SIGTERM",))
        deadline = time.monotonic() + QUIT_GRACE
        while time.monotonic() < deadline:
            await asyncio.sleep(0.2)
            left = [n for unit in units for n in await _unit_processes(unit)]
            if helpers_only(left):
                break
        else:
            log.info("%s did not close when asked; ending it", current.get("gameId"))
        for unit in units:
            await _end_unit(unit, kill=True)

    async def _ask_to_close(self, request: dict, units: list[str], keeps: set[str]) -> bool:
        """The game's own way of closing, then up to CLOSE_GRACE for it.
        Whether it closed (anything left is ended by the usual path)."""
        try:
            proc = await asyncio.create_subprocess_exec(
                *request["argv"], env={**os.environ, **(request.get("env") or {})},
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(proc.wait(), 10)
        except (TimeoutError, OSError) as err:
            log.info("close request for %s: %r", self.current.get("gameId") if self.current else "", err)
            return False
        deadline = time.monotonic() + CLOSE_GRACE
        while time.monotonic() < deadline:
            left = [n for unit in units for _, n in await _unit_pids(unit) if n not in keeps]
            if helpers_only(left):
                return True
            await asyncio.sleep(0.2)
        return False

    async def _quit_sparing(self, units: list[str], keeps: set[str]) -> None:
        """Quit with some processes left to finish their own work: the rest
        asked to close (then ended after the grace), the spared ones given
        QUIT_KEEP_WAIT to exit by themselves, then everything stops."""
        game_id = self.current.get("gameId") if self.current else ""

        async def others() -> list[tuple[int, str]]:
            return [(p, n) for unit in units for p, n in await _unit_pids(unit) if n not in keeps]

        for pid, _ in await others():
            _signal(pid, signal.SIGTERM)
        deadline = time.monotonic() + QUIT_GRACE
        while time.monotonic() < deadline and not helpers_only([n for _, n in await others()]):
            await asyncio.sleep(0.2)
        for pid, _ in await others():
            _signal(pid, signal.SIGKILL)
        if self.current:
            self.current["detail"] = "Saving to the cloud"
            self._push()
        deadline = time.monotonic() + QUIT_KEEP_WAIT
        while time.monotonic() < deadline:
            if not [n for unit in units for _, n in await _unit_pids(unit) if n in keeps]:
                log.info("%s: closed, its saves handed over", game_id)
                break
            await asyncio.sleep(0.5)
        else:
            log.warning("%s: %s still running after %.0f s; ending it", game_id, ", ".join(sorted(keeps)),
                        QUIT_KEEP_WAIT)
        for unit in units:
            await _end_unit(unit, kill=True)

    async def _sync_saves_after(self, game_id: str) -> None:
        try:
            await self.ctx.saves.after(game_id)
            self.ctx.rpc.notify("saves.synced", {"gameId": game_id, "ok": True})
        except Exception as err:  # noqa: BLE001
            log.warning("save sync after %s failed: %s", game_id, err)
            self.ctx.rpc.notify("saves.synced", {"gameId": game_id, "ok": False, "error": str(err)})

    async def set_frozen(self, frozen: bool) -> None:
        async with self._freeze_lock:
            current = self.current
            if not current or current.get("detached") or current["frozen"] == frozen:
                return
            # A closing game is never frozen: its window going away brings Home
            # back, and a freeze then left it unstoppable (UAT SD-21).
            if frozen and current.get("state") != "running":
                return
            units = self._units()
            results = [await _systemctl("freeze" if frozen else "thaw", unit, check=False)
                       for unit in units]
            if frozen and (self.current is not current or current.get("state") != "running"):
                for unit in units:   # it began closing while we froze it
                    await _systemctl("thaw", unit, check=False, quiet=True)
                return
            if self.current is not current or not any(results):
                return
            current["frozen"] = frozen
            self._push()
            if not frozen:
                await self._resume_game_options(current)
                if self.current is current and hasattr(self.ctx, "perfoverlay"):
                    asyncio.create_task(self.ctx.perfoverlay.on_game_thawed())

    async def _resume_game_options(self, current: dict) -> None:
        available = current.get("resumeOptions", set())
        if not available:
            return
        active = current["activeOptions"]
        game_id = current["gameId"]
        rows = emulator_settings.settings(self.ctx.paths, current["optionSystem"], game_id)
        pending = [row for row in rows if row["key"] in available and row["value"] != active[row["key"]]]
        if not pending:
            return
        deferred = False
        for row in pending:
            if self.current is not current or current["state"] != "running":
                return
            key = row["key"]
            try:
                if not await self._apply_game_option(current, key, row["value"]):
                    available.discard(key)
                    deferred = True
                    continue
            except (OSError, procutil.CommandError) as err:
                # A partial sequence leaves the emulator's new value unknown.
                log.info("could not apply %s in %s: %s", key, game_id, err)
                available.discard(key)
                active.pop(key, None)
                current.setdefault("uncertainOptions", set()).add(key)
                deferred = True
            else:
                active[key] = row["value"]
        if deferred and self.current is current:
            self.ctx.rpc.notify("gameSettings.deferred", {"gameId": game_id})

    async def _apply_game_option(self, current: dict, key: str, selected: str) -> bool:
        if pipe := current.get("optionPipe"):
            _, _, native_key, choices = emulator_settings.OPTIONS[current["optionSystem"]][key]
            return await pipe.apply(native_key, choices[selected])
        env = self.session_env.copy()
        app_id = app_id_for(current["gameId"])
        # The shell may still be releasing the Guide's keyboard focus.
        for attempt in range(5):
            if self.current is not current or current["state"] != "running":
                return False
            if await _game_has_keyboard(app_id, env):
                break
            await asyncio.sleep(0.08)
        else:
            return False
        if self.current is not current or current["state"] != "running":
            return False
        if current.get("optionDriver") == "stella":
            keys = ["ctrl+alt+" + emulator_settings.STELLA_FILTER_KEYS[selected]]
        else:
            keys = emulator_settings.pcsx2_live_keys(key, current["activeOptions"][key], selected)
        await procutil.run(["xdotool", "key", "--clearmodifiers", "--delay", "65", *keys],
                           env=env, timeout=2)
        return True


async def _game_has_keyboard(app_id: int, env: dict) -> bool:
    try:
        focus = (await procutil.run(["xdotool", "getwindowfocus"], env=env, timeout=0.5)).strip()
        if not focus.isdecimal():
            return False
        props = await procutil.run(["xprop", "-id", focus, "STEAM_GAME"], env=env, timeout=0.5)
    except (OSError, procutil.CommandError):
        return False
    return props.partition("=")[2].strip() == str(app_id)


def _proc_has_needle(uid: str, needle: str) -> bool:
    token = re.compile(rb"(?<![a-z0-9_])" + re.escape(needle.encode()) + rb"(?![0-9])", re.I)
    try:
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            try:
                if str(os.stat(entry.path).st_uid) != uid:
                    continue
                raw = Path(entry.path, "cmdline").read_bytes()
                if token.search(raw):
                    return True
            except OSError:
                continue
    except OSError:
        return False
    return False


def _read_steam_update_progress(home: Path) -> tuple[str, str]:
    """Tail Steam's console-linux.txt for active first-run update download/extract lines."""
    log_path = home / ".local/share/Steam/logs/console-linux.txt"
    try:
        if not log_path.is_file() or (time.time() - log_path.stat().st_mtime) > 15:
            return "", ""
        with open(log_path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 4096))
            tail = fh.read().decode(errors="replace").splitlines()
    except OSError:
        return "", ""
    for line in reversed(tail):
        m = re.search(r"Downloading update\s*\(([^)]+)\)", line, re.IGNORECASE)
        if m:
            pct = re.search(r"\[\s*(\d+%)\s*\]", line)
            p_str = f" ({pct.group(1)})" if pct else ""
            return f"Downloading Steam Client update{p_str}…", m.group(1)
        if "Extracting package" in line or "Installing update" in line:
            return "Installing Steam Client update…", "Extracting runtime files"
        if "Verifying installation" in line:
            return "Verifying Steam Client…", "Checking local runtime files"
    return "", ""


# Wine's own processes and Proton/Steam helpers: anything else ending in .exe
# inside the game's scope is the game itself.
_WINE_HELPERS = ("wineboot", "services.exe", "winedevice", "plugplay", "explorer.exe", "svchost",
                 "rpcss", "tabtip", "xalia", "steam.exe", "conhost", "start.exe", "winedbg", "lsass",
                 "rundll32", "d3ddriverquery", "msiexec", "vc_redist", "vcredist", "dxsetup", "iscriptevaluator")
_DOWNLOADERS = ("curl", "wget", "tar", "xz", "zstd", "aria2c")


def _detect_launch_activity(uid: str, title: str, home: Path | None = None,
                            unit: str = "", steam_client: bool = False) -> tuple[str, str]:
    """What the game is doing before its window appears, for the launch splash.

    Only the game's own processes count (those in its scope, `unit`), each
    matched on its own command line. Scanning every process of the user
    matched Valve's background client (always in pressure-vessel) for
    Flatpak and RetroArch games, and matching one string joined across
    processes made a GE-Proton path in one argv plus umu-run in another read
    as "Downloading GE-Proton runtime…" for the whole session. A client
    update or a shader compile runs in Valve's client, outside the scope,
    so those are only looked for when the game goes through it
    (`steam_client`)."""
    game: list[str] = []
    client: list[str] = []
    scope = unit + ".scope" if unit and not unit.endswith((".scope", ".service")) else unit
    try:
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            try:
                if str(os.stat(entry.path).st_uid) != uid:
                    continue
                raw = Path(entry.path, "cmdline").read_bytes()
            except OSError:
                continue
            if not raw:
                continue
            cmd = raw.replace(b"\x00", b" ").decode(errors="replace").lower()
            if scope and _unit_of(int(entry.name)) == scope:
                game.append(cmd)
            elif steam_client:
                client.append(cmd)
    except OSError:
        return "", ""
    return _stage_for(game, client, title, home, steam_client)


def _stage_for(game: list[str], client: list[str], title: str, home: Path | None,
               steam_client: bool) -> tuple[str, str]:
    """The splash text for these command lines (lower-cased), see
    _detect_launch_activity."""
    if steam_client:
        if any("-child-update-ui" in c for c in client) and home is not None:
            st, det = _read_steam_update_progress(home)
            if st:
                return st, det
            return "Updating Steam Client…", "Downloading initial Steam runtime — please wait"
        if any("fossilize_replay" in c for c in client + game):
            return "Compiling Vulkan shaders…", "Steam is processing shaders — first launch may take a minute"
    if not game:
        return "", ""

    def argv0(c: str) -> str:
        """The program: past an interpreter (umu-run and proton run under python3)."""
        words = c.split(" ", 2)
        name = words[0].rsplit("/", 1)[-1]
        if re.match(r"^(python[\d.]*|bash|sh)$", name) and len(words) > 1:
            name = words[1].rsplit("/", 1)[-1]
        return name

    # The game's own executable is running: back to the plain launch text.
    # (Wine shows a Windows program's own path, "x:\\...\\name.exe", as its command.)
    for c in game:
        exe = re.match(r"^[a-z]:\\[^\n]*?([^\\]+\.exe)(?: |$)", c) or re.match(r"^([^\\/ ]+\.exe)(?: |$)", c)
        if exe and not any(h in exe.group(1) for h in _WINE_HELPERS):
            return f"Launching {title}…" if title else "Launching…", ""
    if any(argv0(c) in _DOWNLOADERS and ("ge-proton" in c or "/umu" in c) for c in game):
        return "Downloading GE-Proton runtime…", "First-time compatibility layer download — may take a couple of minutes"
    if any("rpcs3" in argv0(c) and "--installfw" in c for c in game):
        return "Installing PS3 system software…", "First-run firmware installation"
    # ProtonFixes running winetricks for a redistributable: name it, and
    # while it downloads (at 41 KB/s once, for minutes) how much is in.
    for c in game:
        if argv0(c) in _DOWNLOADERS and (m := re.search(r"/\.cache/winetricks/([\w.+-]+)/", c)):
            got = _folder_bytes(home / ".cache" / "winetricks" / m.group(1)) if home is not None else 0
            return (f"Downloading {_redist_name(m.group(1))}…",
                    (f"{got / 1e6:.0f} MB so far. " if got >= 1e6 else "")
                    + "A one-time download for this game's first start")
    for c in game:
        if argv0(c) == "winetricks" and (verbs := [w for w in c.split()[1:] if w in _REDISTS or w.isidentifier()
                                                   and not w.startswith("-")]):
            return f"Installing {_redist_name(verbs[-1])}…", "A one-time step for this game's first start"
    if any("protonfixes" in c for c in game):
        return "Applying compatibility fixes…", "Preparing Proton configuration for " + (title or "this game")
    if any(k in c for c in game for k in ("msiexec", "vc_redist", "vcredist", "dxsetup")):
        return "Installing game prerequisites…", "First-run DirectX / runtime components"
    if any("wineboot" in c for c in game):
        return "Preparing Windows compatibility layer…", "Setting up Wine / Proton prefix"
    if any(argv0(c) in ("pressure-vessel-wrap", "pv-adverb", "srt-bwrap") or "pressure-vessel" in argv0(c)
           for c in game):
        return "Starting Steam Linux Runtime…", "Initializing container and graphics layers"
    if any(argv0(c) == "umu-run" for c in game):
        return "Preparing Proton runtime…", "Initializing UMU compatibility environment for " + (title or "this game")
    return "", ""


# winetricks verbs ProtonFixes asks for, by the names players know.
_REDISTS = {"vcrun2022": "Visual C++ 2015–2022", "vcrun2019": "Visual C++ 2015–2019", "vcrun2017": "Visual C++ 2017",
            "vcrun2015": "Visual C++ 2015", "vcrun2013": "Visual C++ 2013", "vcrun2012": "Visual C++ 2012",
            "vcrun2010": "Visual C++ 2010", "vcrun2008": "Visual C++ 2008", "vcrun2005": "Visual C++ 2005",
            "directx9": "DirectX (June 2010)", "d3dx9": "DirectX 9 (June 2010)", "d3dx10": "DirectX 10 (June 2010)",
            "d3dx11_43": "DirectX 11 (June 2010)", "d3dcompiler_43": "DirectX (June 2010)",
            "d3dcompiler_47": "DirectX shader compiler", "xact": "DirectX audio (XACT)", "xact_x64": "DirectX audio (XACT)",
            "xinput": "DirectX controller support (XInput)", "dotnet48": ".NET Framework 4.8",
            "dotnet40": ".NET Framework 4.0", "dotnet35": ".NET Framework 3.5", "dotnet20": ".NET Framework 2.0",
            "physx": "NVIDIA PhysX", "openal": "OpenAL", "mfc42": "MFC 4.2", "quartz": "DirectShow"}


def _redist_name(verb: str) -> str:
    return _REDISTS.get(verb, verb)


def _folder_bytes(folder: Path) -> int:
    try:
        return sum(f.stat().st_size for f in folder.iterdir() if f.is_file())
    except OSError:
        return 0


BATTLENET_SIGN_IN = "system:battlenet-client"
BATTLENET_SESSIONS = ("system:battlenet-launcher", BATTLENET_SIGN_IN, "system:battlenet-install")


def _is_battlenet_session(game_id: str) -> bool:
    return game_id in BATTLENET_SESSIONS or game_id.startswith("battlenet:")


def _names_battlenet_callback(url: str) -> bool:
    """A sign-in page that hands back to the client (not "Forgot password")."""
    return "localbattle.net" in urllib.parse.unquote(urllib.parse.unquote(url)).lower()


async def _battlenet_callback_ready(bnet, attempts: int = 8, wait: float = 0.5) -> bool:
    """Whether the client's sign-in callback answers with its certificate (True
    when nobody can tell). It opens its browser as it starts listening."""
    if not hasattr(bnet, "find_local_callback_cert") or not bnet.can_check_callback_cert():
        return True
    for attempt in range(attempts):
        if await asyncio.to_thread(bnet.find_local_callback_cert):
            return True
        if attempt + 1 < attempts:
            await asyncio.sleep(wait)
    return False


async def _battlenet_callback_cert(bnet, attempts: int = 8, wait: float = 0.5) -> dict[str, str]:
    """The loopback certificate for Mudos Desktop's Battle.net sign-in window.
    The client opens its browser as it starts listening: give it a moment."""
    for attempt in range(attempts):
        try:
            pem = await asyncio.to_thread(bnet.local_callback_cert_pem)
        except Exception:  # noqa: BLE001 - the page still opens; the callback may fail
            log.warning("battlenet: could not read the local callback certificate")
            return {}
        if pem:
            return {"localCert": pem, "localCertHost": "localbattle.net"}
        if attempt + 1 < attempts:
            await asyncio.sleep(wait)
    log.info("battlenet: no local callback certificate yet")
    return {}


def _client_sign_in_stage(game_id: str, title: str) -> tuple[str, str] | None:
    """The splash for a store client's sign-in ("system:steam-client"), or
    None for a game."""
    if not (game_id.startswith("system:") and game_id.endswith("-client")):
        return None
    store = title.removesuffix(" sign-in") or "the store"
    return (f"Opening {store}…", f"Sign in on {store}'s window: the controller moves the pointer, A clicks")


_INSTALLING = re.compile(r"^Installing (.+?)\s*(?:\.\.\.|…)\s*$")
_INSTALLED = re.compile(r"^Installed (.+?)\s*$")


def _installing_stage(lines: list[str]) -> tuple[str, str]:
    """The launch splash while Aurelia installs something it announced
    ("Installing Steam Linux Runtime 1.0 (scout) ...") and has not yet
    reported done ("Installed …"): a first launch of a native game fetched
    two runtimes for ~6 minutes behind a plain "Launching" splash."""
    pending = ""
    for line in lines:
        line = line.strip()
        if m := _INSTALLING.match(line):
            pending = m.group(1)
        elif (m := _INSTALLED.match(line)) and m.group(1) == pending:
            pending = ""
    if not pending:
        return "", ""
    return f"Installing {pending}…", "A one-time download your games share; later launches skip it"


def _file_size(path: str | None) -> int:
    try:
        return os.path.getsize(path) if path else 0
    except OSError:
        return 0


def _new_lines(path: str, start: int, limit: int = 256 << 10) -> list[str]:
    """What a log file gained since it was ``start`` bytes long (all of it if it shrank)."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, 2)
            f.seek(start if start <= size else 0)
            f.seek(max(f.tell(), size - limit))
            return f.read().decode(errors="replace").splitlines()
    except OSError:
        return []


def _failure_reason(reasons: tuple[tuple[str, str], ...], lines: list[str]) -> str:
    """The first known failure line in a game's log, as the player is told it."""
    for pattern, message in reasons:
        for line in lines:
            if m := re.search(pattern, line):
                return message.format(m.group(1) if m.groups() else "")
    return ""


async def _unit_log(unit: str, lines: int = 30, *, since: float | None = None, pattern: str = "") -> list[str]:
    """The last lines a game's scope wrote to the journal."""
    if not unit:
        return []
    scope = unit if unit.endswith((".scope", ".service")) else unit + ".scope"
    try:
        filters = []
        if since is not None:
            filters += ["--since", f"@{since:.6f}"]
        if pattern:
            filters += ["--grep", pattern, "--case-sensitive=no"]
        proc = await asyncio.create_subprocess_exec(
            "journalctl", "--user", "-u", scope, "-n", f"+{lines}" if pattern else str(lines), "-o", "cat", "--no-pager", *filters,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
    except (TimeoutError, OSError):
        return []
    return out.decode(errors="replace").splitlines()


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


# What a quit may end at once when nothing else of the game is left: Wine's
# own services and the runtime's process keepers. They linger after the game
# (winedevice.exe and pv-adverb held a Yooka-Laylee quit for 2 s).
QUIT_GRACE = 6.0
# A close request is answered at once or not at all (Balatro ignores
# WM_CLOSE): a short wait, then the usual path.
CLOSE_GRACE = 2.0
QUIT_KEEP_WAIT = 90.0    # a spared process (a save upload) finishing by itself
QUIT_HELPERS = frozenset({
    "wineserver", "services.exe", "winedevice.exe", "plugplay.exe", "svchost.exe",
    "explorer.exe", "rpcss.exe", "tabtip.exe", "xalia.exe", "lsass.exe", "conhost.exe",
    "start.exe", "pv-adverb", "srt-bwrap", "reaper",
})


def helpers_only(names: list[str]) -> bool:
    """True when what is left of a quitting game is only helpers (or nothing)."""
    return all(n in QUIT_HELPERS for n in names)


def _signal(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


async def _unit_processes(unit: str) -> list[str]:
    return [name for _, name in await _unit_pids(unit)]


async def _unit_pids(unit: str) -> list[tuple[int, str]]:
    """(pid, name) of the processes in a unit's cgroup, sub-groups included."""
    proc = await asyncio.create_subprocess_exec(
        "systemctl", "--user", "show", "-p", "ControlGroup", "--value", unit,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    group = out.decode().strip()
    if not group:
        return []

    def read() -> list[tuple[int, str]]:
        found = []
        for root, _, _ in os.walk("/sys/fs/cgroup" + group):
            try:
                pids = Path(root, "cgroup.procs").read_text().split()
            except OSError:
                continue
            for pid in pids:
                try:
                    found.append((int(pid), Path("/proc", pid, "comm").read_text().strip()))
                except (OSError, ValueError):
                    pass
        return found
    return await asyncio.to_thread(read)


async def _end_unit(unit: str, *, kill: bool = False) -> None:
    """Stop a game unit for good. A frozen unit cannot be stopped ("Cannot
    perform operation on frozen unit") and its processes survive, frozen:
    thaw it first, and if it is still there after the stop, kill and stop again.
    With kill, SIGKILL goes first: it reaches frozen processes, so an
    end-at-once game (RPCS3) never runs again between thaw and stop."""
    if kill:
        await _systemctl("kill", unit, check=False, quiet=True, args=("--signal=SIGKILL",))
    await _systemctl("thaw", unit, check=False, quiet=True)
    if await _systemctl("stop", unit, check=False):
        return
    if await _systemctl("is-active", unit, check=False, quiet=True):
        log.warning("%s is still running after stop: ending it", unit)
        await _systemctl("thaw", unit, check=False, quiet=True)
        await _systemctl("kill", unit, check=False, quiet=True, args=("--signal=SIGKILL",))
        await _systemctl("stop", unit, check=False)


def _scope_children(unit: str) -> list[int]:
    """Direct children of the processes in one of our scopes (cgroup v2)."""
    children: list[int] = []
    base = Path(f"/sys/fs/cgroup/user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service/app.slice", unit)
    try:
        pids = (base / "cgroup.procs").read_text().split()
    except OSError:
        return children
    for pid in pids:
        try:
            for task in Path("/proc", pid, "task").iterdir():
                children += [int(c) for c in (task / "children").read_text().split()]
        except (OSError, ValueError):
            continue
    return children


async def _systemctl(verb: str, unit: str, *, check: bool = True, args: tuple = (), quiet: bool = False) -> bool:
    proc = await asyncio.create_subprocess_exec(
        "systemctl", "--user", verb, *args, unit,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        message = err.decode(errors="replace").strip()
        if "not found" in message or "not loaded" in message:
            # Normal: our scope empties once a launcher such as flatpak moves the game.
            log.debug("systemctl %s %s: %s", verb, unit, message)
            return False
        (log.debug if quiet else log.warning)("systemctl %s %s: %s", verb, unit, message)
        if check:
            raise RpcError(message or f"systemctl {verb} failed")
        return False
    return True
