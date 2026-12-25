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

Started from a Snapper snapshot (Limine's Snapshots entries), nothing updates:
the page says the console runs from Snapshot #N and offers to restore it
permanently (mudos-helper restore-snapshot:<N>, then a restart) or to return
to the main system (a plain restart: the default entry boots /@).
"""

from __future__ import annotations

import asyncio
import fcntl
import itertools
import json
import logging
import re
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
# How the last update ended, kept over a restart: by the updater, or by
# mudos-update-finish, which puts one right that was cut off.
RELEASE = Path("/opt/mudos/.mudos-release")
RESULT = Path("/var/lib/mudos/update-result.json")
RESULT_SHOWN = 3 * 86400.0
UNIT = "mudos-update.service"
UNIT_MUDOS = "mudos-update@mudos.service"
UNIT_SYSTEM = "mudos-update@system.service"
UNITS = (UNIT_MUDOS, UNIT_SYSTEM, UNIT)
CHANNELS = ("main", "dev")
MOUNTINFO = Path("/proc/self/mountinfo")
BOOT_REPAIR_MARKER = Path("/run/mudos-boot-repair-pending")
# The root of the filesystem mounted at / (mountinfo's 4th field), when it is
# a Snapper snapshot: /@/.snapshots/<N>/snapshot.
_SNAPSHOT_ROOT = re.compile(r"/\.?snapshots/([0-9]+)/snapshot$")


def booted_snapshot(mountinfo: Path = MOUNTINFO) -> int | None:
    """The Snapper snapshot / is mounted from, or None on the main system."""
    try:
        lines = mountinfo.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        fields = line.split()
        if len(fields) > 4 and fields[4] == "/":
            root = fields[3].replace("\\040", " ")
            if m := _SNAPSHOT_ROOT.search(root):
                return int(m.group(1))
            return None
    return None


def installed() -> dict:
    """The release this console runs, {tag, commit}: what every screen shows.
    install.sh replaces the file as its last step. Empty where there is none
    (a developer's PC)."""
    try:
        have = json.loads(RELEASE.read_text())
        return {k: str(have.get(k) or "") for k in ("tag", "commit")} if have else {}
    except (OSError, ValueError, AttributeError):
        return {}


def snapshot_refusal(number: int) -> str:
    return (f"This console is running from Snapshot #{number}. Restore it permanently or "
            "return to the main system before updating.")


class Updates:
    def __init__(self, ctx: "Context", status_file: Path = STATUS, mountinfo: Path = MOUNTINFO,
                 result_file: Path = RESULT, repair_marker: Path = BOOT_REPAIR_MARKER) -> None:
        self.ctx = ctx
        self.status_file = status_file
        self.result_file = result_file
        self.repair_marker = repair_marker
        # What / is for this whole boot: a snapshot only by starting from one.
        self.snapshot = booted_snapshot(mountinfo)
        self._restoring = False
        self._repair_latch = ""
        self._repair_latch_snapshot: int | None = None
        self._system: dict = {}
        self._games: dict[str, str] = {}      # game id -> title
        self._apps = 0
        self._proton = ""
        self._checked = 0.0
        self._checking: asyncio.Task | None = None
        self._loop: asyncio.Task | None = None
        self._follow: asyncio.Task | None = None
        self._telling: asyncio.Task | None = None
        self._games_pending = False           # found while a game ran: install after
        self._cut_off: Any = None             # "started" of a run whose updater is gone

    def start(self) -> None:
        self._loop = asyncio.get_running_loop().create_task(self._run())
        self._telling = asyncio.get_running_loop().create_task(self._tell())
        if self._run_state().get("state") == "running":
            self._follow = asyncio.get_running_loop().create_task(self._follow_system())

    async def close(self) -> None:
        for task in (self._loop, self._follow, self._checking, self._telling):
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
    def _last_result(self) -> dict:
        """How the last update ended, when the console has started again since."""
        if self.status_file.exists():
            return {}
        try:
            result = json.loads(self.result_file.read_text())
            if result.get("state") == "running":
                return {**result, "state": "failed", "finished": self.result_file.stat().st_mtime,
                        "error": "The last update was cut off. Start it again."}
            return result
        except (OSError, ValueError, AttributeError):
            return {}

    def _result_text(self) -> str:
        last = self._last_result()
        if time.time() - float(last.get("finished") or 0) > RESULT_SHOWN:
            return ""
        if last.get("state") == "failed":
            return str(last.get("error") or "")
        if last.get("state") == "done" and (last.get("release") or last.get("packages")):
            return "The last update was installed."
        return ""

    async def _tell(self) -> None:
        """An update that went wrong before this start: said once, on the
        screen, not only in System › Updates."""
        last, text = self._last_result(), self._result_text()
        if last.get("state") != "failed" or not text or self.ctx.db.setting("updatesTold", 0) == last["finished"]:
            return
        while not self.ctx.rpc.has_clients():
            await asyncio.sleep(1)
        await asyncio.sleep(10)               # the shell is still starting
        self.ctx.rpc.notify("notice", {"title": "Update", "text": text})
        self.ctx.db.set_setting("updatesTold", last["finished"])

    def _run_state(self) -> dict:
        try:
            state = json.loads(self.status_file.read_text())
        except (OSError, ValueError):
            return {}
        if state.get("state") == "running" and self._cut_off is not None and state.get("started") == self._cut_off:
            return {**state, "state": "failed", "error": "The update stopped before it finished. Start it again."}
        return state

    def running(self) -> bool:
        """An update is being installed: no game should start now."""
        return self._run_state().get("state") == "running" and self._locked()

    def check_not_running(self) -> None:
        """Before a game or an install starts: the update restarts the service
        under it."""
        if self.running():
            raise RpcError("The console is updating. Try again when that is done.", code=409)

    async def _still_running(self) -> bool:
        """Whether the update that says "running" is: one that was killed
        (out of memory) said so until the next restart, and none could start."""
        state = self._run_state()
        if state.get("state") != "running":
            return False
        if not await self._unit_active() and self._run_state() == state:
            self._cut_off = state.get("started")
            return False
        return True

    async def _start_update(self, unit: str) -> dict:
        if self.snapshot is not None:
            raise RpcError(snapshot_refusal(self.snapshot), code=409)
        if await self._still_running():
            return self.rpc_status()
        if self._playing():
            raise RpcError("Quit the game first: updates run while nothing is playing.", code=409)
        # The console service starts again at the end of an update.
        if any(j.state == "running" for j in getattr(self.ctx.jobs, "jobs", ())):
            raise RpcError("Something is still downloading or installing. Wait for it, or pause it in Downloads.", code=409)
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
        for turn in itertools.count(1):
            if turn % 15 == 0:
                await self._still_running()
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

    def _locked(self) -> bool:
        """Whether something of an update is still at work: what the updater
        started keeps its lock, also when the updater itself was killed."""
        for name in ("update.lock", "install.lock"):
            try:
                with open(self.status_file.parent / name) as lock:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            except OSError:
                continue
        return False

    async def _unit_active(self) -> bool:
        if self._locked():
            return True
        # A oneshot unit is "activating" for as long as it runs, which
        # is-active calls not active.
        try:
            out = await procutil.run(["systemctl", "show", "-p", "ActiveState", "--value", *UNITS], timeout=10)
        except (procutil.CommandError, OSError):
            return True             # not known: never call a running update dead
        return any(s in ("activating", "active", "deactivating", "reloading") for s in out.split())

    # ---- started from a snapshot ---------------------------------------------------
    def _repair_state(self) -> str:
        """Read root's per-boot post-restore marker ('restore-in-progress', 'repair-pending', 'reboot-pending', 'invalid', or '')."""
        try:
            text = self.repair_marker.read_text()
        except FileNotFoundError:
            return ""
        except OSError:
            return "invalid"
        for line in text.splitlines():
            if line.startswith("state="):
                val = line.split("=", 1)[1].strip()
                if val == "restore-in-progress":
                    return val
                if val in ("repair-pending", "reboot-pending"):
                    if self.snapshot is None or self._repair_snapshot() != self.snapshot:
                        return "invalid"
                    return val
                return "invalid"
        return "invalid"

    def _repair_snapshot(self) -> int | None:
        """Read the snapshot number recorded in the post-restore marker, if present."""
        try:
            text = self.repair_marker.read_text()
        except OSError:
            return None
        for line in text.splitlines():
            if line.startswith("snapshot="):
                val = line.split("=", 1)[1].strip()
                if val.isdigit() and val.isascii():
                    return int(val)
        return None

    def _active_repair_state(self) -> str:
        state = self._repair_state()
        if state:
            return state
        if not self._repair_latch:
            return ""
        if self._repair_latch in ("repair-pending", "reboot-pending"):
            if self.snapshot is None or self._repair_latch_snapshot != self.snapshot:
                return "invalid"
        return self._repair_latch

    @staticmethod
    def _repair_message(state: str) -> str:
        if state == "reboot-pending":
            return ("This version was restored and the boot menu was updated, "
                    "but the console could not restart. Restart to finish.")
        if state == "restore-in-progress":
            return ("A restore of this version was already started. Do not restore it again. "
                    "Retry updating the boot menu or restart.")
        if state == "invalid":
            return ("A restore of this version may have started, but its status could not be read. "
                    "Do not restore it again.")
        return ("This version was restored, so do not restore it again. "
                "Only the boot menu update failed. Retry updating the boot menu.")

    async def rpc_restore_snapshot(self, id: Any) -> dict:
        """Make the snapshot running now the main system, then restart (root's
        mudos-helper checks the number again against what / is)."""
        number = str(id).strip()
        if not number.isdigit() or not number.isascii():
            raise RpcError("Not a snapshot number")
        if self.snapshot is None:
            raise RpcError("The console is not running from a snapshot", code=409)
        if int(number) != self.snapshot:
            raise RpcError(f"The console is running from Snapshot #{self.snapshot}, not #{int(number)}", code=409)
        repair_state = self._active_repair_state()
        if repair_state:
            raise RpcError(self._repair_message(repair_state), code=409,
                           data={"bootRepairNeeded": True, "bootRepairState": repair_state})
        if self._playing():
            raise RpcError("Quit the game first.", code=409)
        if self._restoring:
            return self.rpc_status()
        self._restoring = True
        self._push()
        try:
            # The helper restarts the console once the restore succeeded.
            await procutil.run_helper(f"restore-snapshot:{self.snapshot}", timeout=1500)
        except procutil.CommandError as err:
            log.warning("snapshot %s was not restored: %s", self.snapshot, err)
            ambiguous = any(s in err.output for s in ("post-restore marker", "already restored", "may have finished"))
            if err.code == 5 or self._repair_state() or ambiguous:
                if self._repair_state():
                    state = self._repair_state()
                elif "could not reboot" in err.output:
                    state = "reboot-pending"
                elif "post-restore marker" in err.output or "may have finished" in err.output:
                    state = "restore-in-progress"
                else:
                    state = "repair-pending"
                self._repair_latch = state
                self._repair_latch_snapshot = self.snapshot
                raise RpcError(self._repair_message(state), code=409,
                               data={"bootRepairNeeded": True, "bootRepairState": state}) from err
            raise RpcError("This version could not be kept. The console still runs it for now. Try again.") from err
        finally:
            self._restoring = False
            self._push()
        return self.rpc_status()

    async def rpc_repair_boot_config(self) -> dict:
        """Retry only the post-restore Limine default-entry repair (without
        rerunning limine-snapper-restore)."""
        if self.snapshot is None:
            raise RpcError("The console is not running from a snapshot", code=409)
        repair_state = self._active_repair_state()
        if repair_state not in ("repair-pending", "reboot-pending"):
            raise RpcError("No completed snapshot restore is waiting for boot menu repair.", code=409)
        saved_snap = self._repair_snapshot()
        if saved_snap is None or saved_snap != self.snapshot:
            raise RpcError(
                f"Pending repair does not match Snapshot #{self.snapshot}.", code=409)
        if self._playing():
            raise RpcError("Quit the game first.", code=409)
        if self._restoring:
            return self.rpc_status()
        self._restoring = True
        self._push()
        try:
            await procutil.run_helper("repair-boot-config", timeout=120)
        except procutil.CommandError as err:
            log.warning("boot config repair failed: %s", err)
            if err.code == 5 or self._repair_state():
                state = self._repair_state() or (
                    "reboot-pending" if "could not reboot" in err.output else "repair-pending")
                self._repair_latch = state
                self._repair_latch_snapshot = self.snapshot
                raise RpcError(self._repair_message(state), code=409,
                               data={"bootRepairNeeded": True, "bootRepairState": state}) from err
            raise RpcError("The boot menu could not be updated. Do not restore the earlier version again. Try updating the boot menu again.") from err
        else:
            self._repair_latch = ""
            self._repair_latch_snapshot = None
        finally:
            self._restoring = False
            self._push()
        return self.rpc_status()

    async def rpc_return_to_main(self) -> None:
        """Back to the main system: the loader's default entry boots /@."""
        if self.snapshot is None:
            raise RpcError("The console is already running the main system", code=409)
        await self.ctx.system.rpc_restart()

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
            "installed": installed() or system.get("installed") or {},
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
            "lastResult": str(run.get("error") or "") if run.get("state") == "failed" else self._result_text(),
            "checking": bool(self._checking and not self._checking.done()),
            "checked": self._checked,
            "playing": self._playing(),
            "gamesWaiting": self._games_pending,
            # Started from Snapper snapshot N (else None): updates wait, and
            # the page offers restoring it or returning to the main system.
            "snapshot": self.snapshot,
            "restoringSnapshot": self._restoring,
            "bootRepairNeeded": bool(repair_state := self._active_repair_state()),
            "bootRepairState": repair_state,
        }

    def _push(self) -> None:
        self.ctx.rpc.notify("updates.changed", self.rpc_status())
