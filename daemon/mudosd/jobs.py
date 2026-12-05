"""Download/install queue. One install runs at a time; the rest wait in order."""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Awaitable, Callable

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.jobs")

_ids = itertools.count(1)


@dataclass
class Job:
    game_id: str
    title: str
    kind: str  # "install" | "uninstall" | "update"
    id: int = field(default_factory=lambda: next(_ids))
    state: str = "queued"  # queued | running | done | failed | cancelled
    stage: str = ""
    progress: float = 0.0  # 0..1, or -1 when unknown
    downloaded: int = 0
    total: int = 0
    rate: float = 0.0  # bytes/s
    error: str = ""
    created: float = field(default_factory=time.time)
    _notify: Callable[["Job"], None] | None = field(default=None, repr=False)
    _last_push: float = field(default=0.0, repr=False)
    _task: asyncio.Task | None = field(default=None, repr=False)

    def public(self) -> dict:
        return {"id": self.id, "gameId": self.game_id, "title": self.title, "kind": self.kind,
                "state": self.state, "stage": self.stage, "progress": self.progress,
                "downloaded": self.downloaded, "total": self.total, "rate": self.rate,
                "error": self.error}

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

    def start(self) -> None:
        self._runner = asyncio.create_task(self._run())

    def _push(self, job: Job) -> None:
        self.ctx.rpc.notify("job.changed", job.public())

    def submit(self, game_id: str, title: str, kind: str,
               work: Callable[[Job], Awaitable[None]]) -> Job:
        for job in self.jobs:
            if job.game_id == game_id and job.state in ("queued", "running"):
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
            if job.state == "queued":
                job.update(state="cancelled", force=True)
                return True
            if job.state == "running" and job._task:
                job._task.cancel()
                return True
        return False

    def clear_finished(self) -> None:
        self.jobs = [j for j in self.jobs if j.state in ("queued", "running")]
        self.ctx.rpc.notify("job.cleared", None)

    def active(self) -> list[dict]:
        return [job.public() for job in self.jobs]

    async def _run(self) -> None:
        while True:
            job = next((j for j in self.jobs if j.state == "queued"), None)
            if job is None:
                self._wakeup.clear()
                await self._wakeup.wait()
                continue
            job.update(state="running", stage="Preparing", progress=-1, force=True)
            job._task = asyncio.create_task(job.work(job))  # type: ignore[attr-defined]
            try:
                await job._task
                job.update(state="done", stage="Done", progress=1.0, rate=0.0, force=True)
            except asyncio.CancelledError:
                job.update(state="cancelled", stage="Cancelled", rate=0.0, force=True)
            except Exception as error:  # noqa: BLE001 - a failed job must not stop the queue
                log.exception("job %s (%s %s) failed", job.id, job.kind, job.game_id)
                job.update(state="failed", stage="Failed", error=str(error) or type(error).__name__,
                           rate=0.0, force=True)
            finally:
                job._task = None
