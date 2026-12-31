"""Download/install queue. One install per store runs at a time; the rest wait
in order. The player can pause a download (what arrived is kept), resume it,
move it to the front or back, or prioritise it (it goes next, and the one
running in its place pauses until it is done)."""

from __future__ import annotations

import asyncio
import errno
import contextlib
import itertools
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Awaitable, Callable

from .redact import redact
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.jobs")

_ids = itertools.count(1)

_file_locks: dict[str, threading.Lock] = {}
_file_locks_guard = threading.Lock()


# A small download starts beside a big one in its store's lane instead of
# waiting behind it, where the store can fetch two at once (plain HTTP).
SMALL_DOWNLOAD = 512 << 20
SIDE_BY_SIDE = {"romm", "ports"}
SIDE_SLOT = "+small"

CANT_SAVE = "Mudos can't save changes right now. Free some space, restart, then try again."

# Why something else cannot be done to a game yet, by what is being done to it.
BUSY = {"install": "{} is still in Downloads. Cancel it there first.",
        "update": "{} is being updated. Wait for it to finish, or cancel the update first.",
        "uninstall": "{} is being uninstalled. Wait for it to finish.",
        "move": "{} is being moved. Wait for it to finish."}


def file_lock(path) -> threading.Lock:
    """One download thread per file at a time: a resumed download waits until
    the run it replaced (stopped at its next piece) has let go of the file."""
    with _file_locks_guard:
        return _file_locks.setdefault(str(path), threading.Lock())


@dataclass
class Job:
    game_id: str
    title: str
    kind: str  # "install" | "uninstall" | "update"
    id: int = field(default_factory=lambda: next(_ids))
    state: str = "queued"  # queued | running | paused | done | failed | cancelled
    stage: str = ""
    progress: float = 0.0  # 0..1, or -1 when unknown
    downloaded: int = 0
    total: int = 0
    rate: float = 0.0  # bytes/s
    error: str = ""
    # False when a stopped download starts over (the source gives nothing to
    # carry on from): Pause says so, and Download now waits for it instead.
    resumable: bool = True
    storage_id: str | None = None       # an install's drive, "" for the usual one
    created: float = field(default_factory=time.time)
    _notify: Callable[["Job"], None] | None = field(default=None, repr=False)
    _last_push: float = field(default=0.0, repr=False)
    _task: asyncio.Task | None = field(default=None, repr=False)
    # Set to stop a running job without losing what arrived: "pause" (it waits
    # paused) or "requeue" (it goes back in the queue: a prioritised one runs).
    _stop: str = field(default="", repr=False)
    # Each run of the job is numbered; a stopped run stays stopped for any
    # thread of it still going (it may outlive its task, see check_stop).
    _run: int = field(default=0, repr=False)
    _halted: set = field(default_factory=set, repr=False)
    _slot: str = field(default="", repr=False)   # the lane, or its side slot, it runs in

    def public(self) -> dict:
        return {"id": self.id, "gameId": self.game_id, "title": self.title, "kind": self.kind,
                "state": self.state, "stage": self.stage, "progress": self.progress,
                "downloaded": self.downloaded, "total": self.total, "rate": self.rate,
                "error": self.error, "resumable": self.resumable}

    @property
    def cancelling(self) -> bool:
        """Cancelled by the player, its work not stopped yet."""
        return self.state == "running" and getattr(self, "cancelled_by_player", False)

    def run_token(self) -> int:
        """Which run of the job this is: a download thread takes it when it
        starts and hands it to check_stop."""
        return self._run

    def check_stop(self, token: int | None = None) -> None:
        """For download loops in threads: called before writing each piece.
        If that run was paused (or moved aside for another download) it stops
        there as a cancellation does, so the provider keeps what arrived, and
        it never writes after a later run took the file over. Cancelling the
        job's task does not stop a thread; this does."""
        if (self._run if token is None else token) in self._halted:
            raise asyncio.CancelledError("stopped")

    def update(self, *, force: bool = False, **fields) -> None:
        for key, value in fields.items():
            setattr(self, key, value)
        now = time.monotonic()
        # Progress lines can arrive hundreds of times a second; the UI needs ~4/s.
        if force or now - self._last_push >= 0.25:
            self._last_push = now
            if self._notify:
                self._notify(self)


class JobQueue:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self.jobs: list[Job] = []
        self._wakeup = asyncio.Event()
        self._runner: asyncio.Task | None = None
        self._saved: list[str] | None = None
        self._busy: dict[str, asyncio.Task] = {}
        self._discarding: dict[str, asyncio.Task] = {}      # game -> its cancelled download being removed
        self._held: set[str] = set()       # lanes a running job borrowed (see lane())
        self._in_slot: dict[str, Job] = {}  # the job each busy lane or side slot holds

    def start(self) -> None:
        self._runner = asyncio.create_task(self._run())

    def _push(self, job: Job) -> None:
        self.ctx.rpc.notify("job.changed", job.public())
        self._save()

    # Installs still to do outlive a restart of the daemon (an update, a
    # crash, a power cut): they are written down and queued again on start.
    @property
    def _state_file(self):
        return self.ctx.paths.data / "pending-installs.json"

    def _save(self) -> None:
        # Running first: after a restart they carry on before what waited.
        todo = sorted((j for j in self.jobs if j.kind == "install" and j.state in ("queued", "running", "paused")),
                      key=lambda j: j.state != "running")
        pending = [{"gameId": j.game_id, **({"paused": True} if j.state == "paused" else {}),
                    **({"storageId": j.storage_id} if j.storage_id else {})}
                   if j.state == "paused" or j.storage_id else j.game_id for j in todo]
        if pending == self._saved or self._unsaved():
            return
        try:
            tmp = self._state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(pending))
            tmp.replace(self._state_file)
            self._saved = pending
        except OSError as err:
            log.warning("could not save the install queue: %s", err)

    def _unsaved(self) -> bool:
        """The disk cannot be written (Database.unsaved)."""
        return getattr(getattr(self.ctx, "db", None), "unsaved", False) is True

    def saved_installs(self) -> list[tuple[str, bool]]:
        """(game id, paused) for each install still to do, in queue order
        (the drive chosen for it, if one was: saved_storage)."""
        self.saved_storage: dict[str, str] = {}
        try:
            data = json.loads(self._state_file.read_text())
        except (OSError, ValueError):
            return []
        out = []
        for g in data if isinstance(data, list) else []:
            if isinstance(g, str):
                out.append((g, False))
            elif isinstance(g, dict) and isinstance(g.get("gameId"), str):
                out.append((g["gameId"], bool(g.get("paused"))))
                if isinstance(g.get("storageId"), str):
                    self.saved_storage[g["gameId"]] = g["storageId"]
        return out

    def submit(self, game_id: str, title: str, kind: str,
               work: Callable[[Job], Awaitable[None]]) -> Job:
        if kind in ("install", "update", "move") and self._unsaved():
            raise RpcError(CANT_SAVE, code=507)     # where the game is could not be written down
        for job in self.jobs:
            if job.game_id != game_id or job.state not in ("queued", "running", "paused") or job.cancelling:
                continue            # one still stopping after a cancel: this is a new one, after it
            if job.kind != kind:
                # Never the other job in its place (Uninstall on a paused
                # download used to start the download again).
                raise RpcError(BUSY.get(job.kind, "{} is busy. Wait for it to finish.").format(title), code=409)
            self.resume(job.id)     # paused (or about to be): installing it again carries on
            return job
        job = Job(game_id=game_id, title=title, kind=kind, _notify=self._push)
        job.work = work  # type: ignore[attr-defined]
        self.jobs.append(job)
        job.update(force=True)
        self._wakeup.set()
        return job

    def cancel(self, job_id: int) -> bool:
        for job in self.jobs:
            if job.id != job_id:
                continue
            if job.state in ("queued", "paused"):
                job.update(state="cancelled", stage="Cancelled", force=True)
                self._discard(job)
                return True
            if job.state == "running" and job._task:
                job.cancelled_by_player = True   # type: ignore[attr-defined]
                job._stop = ""       # a pause still on its way must not win over the cancel
                # Cancelling the task leaves a download thread running (and
                # holding its file lock) until the whole file arrived: halt
                # this run so it stops at its next piece (v1 review P1-11).
                job._halted.add(job._run)
                job._task.cancel()
                return True
        return False

    def _discard(self, job: Job) -> None:
        """What a download stopped earlier kept to resume with goes when it
        is cancelled (a running one's own work sees to that). The same game
        asked for again waits until it is gone (_slot_for)."""
        discard = getattr(job, "discard", None)
        if job.kind != "install" or discard is None or job.game_id in self._discarding:
            return

        async def work() -> None:
            try:
                await discard()
            except Exception as err:  # noqa: BLE001 - Storage's clean-up finds what stays
                log.warning("%s: its cancelled download could not be removed: %s", job.game_id, err)
            finally:
                self._discarding.pop(job.game_id, None)
                self._wakeup.set()
        self._discarding[job.game_id] = asyncio.create_task(work())

    def _job(self, job_id: int) -> Job | None:
        return next((j for j in self.jobs if j.id == job_id), None)

    def _interrupt(self, job: Job, why: str) -> None:
        """Stop a running job, keeping what arrived: its work sees a
        cancellation (threads at their next piece, see check_stop)."""
        job._stop = why
        job._halted.add(job._run)
        if job._task:
            job._task.cancel()

    def _order_changed(self) -> None:
        self.ctx.rpc.notify("jobs.order", [j.id for j in self.jobs])
        self._save()
        self._wakeup.set()

    def pause(self, job_id: int) -> bool:
        """Stop a download for now; what arrived stays for resume."""
        job = self._job(job_id)
        if not job or job.kind != "install":
            return False
        if job.state == "queued":
            job.update(state="paused", stage="Paused", rate=0.0, force=True)
            return True
        if job.state == "running" and not job.cancelling:
            self._interrupt(job, "pause")
            return True
        return False

    def resume(self, job_id: int) -> bool:
        job = self._job(job_id)
        if job and job.state == "running" and job._stop == "pause":
            job._stop = "requeue"        # still stopping: it goes back in the queue instead
            return True
        if not job or job.state != "paused":
            return False
        job.update(state="queued", stage="", force=True)
        self._wakeup.set()
        return True

    def move(self, job_id: int, to: str) -> bool:
        """Move a waiting (or paused) download to the front or back of the queue."""
        job = self._job(job_id)
        if not job or job.state not in ("queued", "paused") or to not in ("front", "back"):
            return False
        self.jobs.remove(job)
        if to == "front":
            self.jobs.insert(0, job)
        else:
            self.jobs.append(job)
        self._order_changed()
        return True

    def prioritise(self, job_id: int) -> bool:
        """This download next: to the front, resumed if paused, and the one
        running in its store's lane pauses (keeping what arrived) and goes
        back in the queue right after it."""
        job = self._job(job_id)
        if not job or job.state not in ("queued", "paused", "running"):
            return False
        if job.state == "running":
            return True
        lane = self._lane(job)
        # One that would start over is not interrupted: this goes after it.
        running = [j for j in self.jobs if j.state == "running" and self._lane(j) == lane and j.resumable
                   and not j.cancelling]
        self.jobs.remove(job)
        self.jobs.insert(0, job)
        for other in running:            # straight after the prioritised one
            self.jobs.remove(other)
            self.jobs.insert(1, other)
        if job.state == "paused":
            job.update(state="queued", stage="", force=True)
        for other in running:
            self._interrupt(other, "requeue")
        self._order_changed()
        return True

    def clear_finished(self) -> None:
        self.jobs = [j for j in self.jobs if j.state in ("queued", "running", "paused")]
        self.ctx.rpc.notify("job.cleared", None)

    def active(self) -> list[dict]:
        return [job.public() for job in self.jobs]

    @staticmethod
    def _lane(job: Job) -> str:
        """Jobs of one store go one at a time; different stores side by side
        (a big RomM download does not hold up a GOG one)."""
        return job.game_id.split(":", 1)[0]

    def pending(self, game_id: str) -> Job | None:
        """The game's install or uninstall still queued or running."""
        return next((j for j in self.jobs if j.game_id == game_id and j.state in ("queued", "running")), None)

    async def wait_for(self, game_id: str, poll: float = 0.5) -> Job | None:
        """Wait until the game has no job queued or running; the last one."""
        last = self.pending(game_id)
        while (job := self.pending(game_id)) is not None:
            last = job
            await asyncio.sleep(poll)
        return last

    def _slot_for(self, job: Job) -> str:
        """Where a queued job may start now: its store's lane when free, or
        beside the big download running there when it is small (a 30 MB GBA
        game is not stuck behind a 6 GB disc). "" when it must wait."""
        lane = self._lane(job)
        if job.game_id in self._discarding:
            return ""
        if lane in self._held or any(j.state == "running" and j.game_id == job.game_id for j in self.jobs):
            return ""
        if lane not in self._busy:
            return lane
        side = lane + SIDE_SLOT
        if (job.kind != "install" or lane not in SIDE_BY_SIDE or not 0 < job.total <= SMALL_DOWNLOAD
                or side in self._busy):
            return ""
        running = self._in_slot.get(lane)
        return side if running and not 0 < running.total <= SMALL_DOWNLOAD else ""

    @contextlib.asynccontextmanager
    async def lane(self, lane: str, poll: float = 0.5):
        """Borrow another store's lane from inside a running job (a port's
        install fetching the store game it plays): wait until nothing runs
        there, and keep that store's own queue waiting until done."""
        while lane in self._busy or lane + SIDE_SLOT in self._busy or lane in self._held:
            await asyncio.sleep(poll)
        self._held.add(lane)
        try:
            yield
        finally:
            self._held.discard(lane)
            self._wakeup.set()

    async def _run(self) -> None:
        busy = self._busy
        try:
            while True:
                for job in [j for j in self.jobs if j.state == "queued" and not j._stop]:
                    if slot := self._slot_for(job):
                        job._slot = slot
                        self._in_slot[slot] = job
                        busy[slot] = asyncio.create_task(self._execute(job, slot, busy))
                self._wakeup.clear()
                await self._wakeup.wait()
        finally:
            # The daemon stopping: running jobs stop too, and stay to resume.
            for task in busy.values():
                task.cancel()
            await asyncio.gather(*busy.values(), return_exceptions=True)

    async def _execute(self, job: Job, lane: str, busy: dict) -> None:
        try:
            if job.state != "queued" or job._stop:      # cancelled just before its turn
                return
            job._run += 1
            job.update(state="running", stage="Preparing", progress=-1, force=True)
            job._task = asyncio.create_task(job.work(job))  # type: ignore[attr-defined]
            await job._task
            job.update(state="done", stage="Ready to play" if job.kind == "install" else "Done", progress=1.0, rate=0.0, force=True)
        except asyncio.CancelledError:
            if job._stop:
                # Paused, or moved aside for a prioritised download: what
                # arrived is kept (the providers' cancellation path), and
                # the queue carries on.
                stopped, job._stop = job._stop, ""
                if stopped == "pause":
                    job.update(state="paused", stage="Paused", rate=0.0, force=True)
                else:
                    job.update(state="queued", stage="", rate=0.0, force=True)
                return
            if not getattr(job, "cancelled_by_player", False):
                # The daemon stopping (an update, a restart): the install
                # stays written down as still to do, and resumes on start.
                if not job._task.done():
                    job._task.cancel()
                raise
            job.update(state="cancelled", stage="Cancelled", rate=0.0, force=True)
        except Exception as error:  # noqa: BLE001 - a failed job must not stop the queue
            log.exception("job %s (%s %s) failed", job.id, job.kind, job.game_id)
            full = isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT)
            job.update(state="failed", stage="Failed",
                       error="The drive is full. Free some space, then try again." if full
                       else redact(str(error)) or type(error).__name__,
                       rate=0.0, force=True)
        finally:
            job._task = None
            if busy.get(lane) is asyncio.current_task():
                del busy[lane]
                self._in_slot.pop(lane, None)
            self._wakeup.set()
