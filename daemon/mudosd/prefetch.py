"""What games share, fetched before any game needs it (F17).

A game's first start used to wait on things every game shares: Portal sat
for about six minutes while Steam installed two of its Linux runtimes, and a
Windows game's ProtonFixes downloaded the DirectX and Visual C++
redistributables at whatever speed Microsoft's servers gave. Once the library
is built (and again at start-up, for anything still missing), these are
queued in Downloads, one job each, in the background:

- Steam Linux Runtime 1.0, 2.0 and 3.0 (scout, soldier, sniper), when Steam
  is signed in;
- GE-Proton and umu's runtime, when any store with Windows games is;
- the common redistributables (DirectX June 2010, which d3dx9 and XACT come
  from; Visual C++ 2015-2022; d3dcompiler_47) into winetricks's cache, which
  every prefix's ProtonFixes reads, by installing them once into a scratch
  prefix that is then removed.

Each is skipped when already there, so this costs nothing once done; Updates
keeps them current afterwards (Steam updates its runtimes itself).
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from .providers import windows
from .providers.base import ProviderError

if TYPE_CHECKING:
    from .context import Context
    from .jobs import Job

log = logging.getLogger("mudosd.prefetch")

STEAM_RUNTIMES = (
    ("1070560", "Steam Linux Runtime 1.0"),
    ("1391110", "Steam Linux Runtime 2.0"),
    ("1628350", "Steam Linux Runtime 3.0"),
)
# winetricks verb -> the cache folder it leaves behind. d3dx9 fetches DirectX
# (June 2010) into "directx9"; the directx9 verb itself is deprecated in
# current winetricks and, with -q, exits 0 having fetched nothing (UAT
# 2026-12-21: "Not fetched: directx9" on every start).
REDISTS = {"d3dx9": "directx9", "vcrun2022": "vcrun2022", "d3dcompiler_47": "d3dcompiler_47"}
REDIST_NAMES = {"d3dx9": "DirectX 9", "vcrun2022": "Visual C++ 2015-2022", "d3dcompiler_47": "d3dcompiler_47"}
DOWNLOAD_HOST = "download.microsoft.com"
PROTON_HOST = "github.com"
ONLINE_WAIT = 180.0   # seconds a start-up prefetch waits for the network
WINDOWS_STORES = ("epic", "gog", "steam", "xodus", "battlenet", "ubisoft", "ea")


def winetricks_cache() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "winetricks"


def missing_redists(cache: Path | None = None) -> list[str]:
    cache = cache or winetricks_cache()
    return [verb for verb, folder in REDISTS.items()
            if not (cache / folder).is_dir() or not any((cache / folder).iterdir())]


async def wait_online(host: str = DOWNLOAD_HOST, timeout: float = ONLINE_WAIT) -> bool:
    """Whether the host resolves within timeout. At start-up the daemon runs
    before Wi-Fi is up, and the downloads failed at once (UAT 2026-12-21)."""
    loop = asyncio.get_running_loop()
    start = loop.time()
    deadline = start + timeout
    while True:
        try:
            await loop.getaddrinfo(host, 443)
            return True
        except OSError:
            if loop.time() >= deadline:
                return False
            # A console can stay offline for days: ask less often then.
            await asyncio.sleep(5 if loop.time() - start < ONLINE_WAIT else 30)


class Prefetch:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self._task: asyncio.Task | None = None

    def schedule(self) -> None:
        """Queue what is missing (once at a time; safe to call often)."""
        if self._task and not self._task.done():
            return
        self._task = asyncio.get_running_loop().create_task(self._queue())

    async def _signed_in(self, provider_id: str) -> bool:
        provider = self.ctx.library.providers.get(provider_id)
        if provider is None:
            return False
        try:
            ok, _ = await provider.available()
        except Exception:  # noqa: BLE001
            return False
        return bool(ok and provider.has_credentials())

    async def _queue(self) -> None:
        try:
            if not (todo := await self._missing()):
                return
            # Offline is no failure to tell the player about (a console set up
            # without internet): nothing is queued until there is a network.
            if not await wait_online(PROTON_HOST, timeout=0):
                log.info("prefetch: offline, waiting for the network")
                await wait_online(PROTON_HOST, timeout=math.inf)
                todo = await self._missing()        # a game may have fetched some
            for item in todo:
                self.ctx.jobs.submit(*item)
        except Exception:  # noqa: BLE001 - never in the way of anything else
            log.exception("prefetch: could not queue")

    async def _missing(self) -> list[tuple]:
        """The jobs still to do: (id, title, kind, work)."""
        todo: list[tuple] = []
        steam = self.ctx.library.providers.get("steam")
        if steam is not None and await self._signed_in("steam"):
            apps = Path(getattr(steam, "library", "")) / "steamapps"
            for app_id, title in STEAM_RUNTIMES:
                if not (apps / f"appmanifest_{app_id}.acf").exists():
                    todo.append((f"steam:{app_id}", title, "setup", self._steam_app(app_id)))
        windows_games = [p for p in WINDOWS_STORES if await self._signed_in(p)]
        if windows_games and windows.umu_run():
            home = self.ctx.paths.home
            if windows.proton_dir(home) is None:
                todo.append(("umu:proton", "Proton for Windows games", "setup", self._proton))
            if missing_redists():
                todo.append(("umu:redistributables", "Windows game redistributables", "setup", self._redists))
        return todo

    async def before_launch(self, game: dict) -> None:
        """A Windows game started while Proton is still missing: fetch it now,
        saying so, or say why the game cannot start."""
        if (game.get("platform") != "windows" or not windows.umu_run()
                or game.get("provider") == "steam" and self.ctx.mode == "desktop"    # Steam brings its own
                or windows.proton_dir(self.ctx.paths.home) or self.ctx.runners.default_runner()):
            return
        runners = self.ctx.runners
        if game.get("id") and hasattr(runners, "game_options") and hasattr(runners, "find_runner"):
            chosen = (runners.game_options(game["id"]) or {}).get("proton")
            if chosen and runners.find_runner(chosen):
                return
        if game.get("provider") == "xodus":
            if hasattr(runners, "discover") and any(r.get("source") == "proton-xo" for r in runners.discover()):
                return
            if shutil.which("wine") or shutil.which("wine64"):
                return
        if not await wait_online(PROTON_HOST, timeout=0):
            raise ProviderError("Windows games need Proton, which is not downloaded yet. "
                                "Connect to the internet, then try again.")
        self.ctx.launcher.set_stage("Downloading Proton…", "Windows games need it. This happens only once.")
        if await windows.ensure_proton(self.ctx.paths.home, self.ctx.paths.games) is None:
            raise ProviderError("Windows games need Proton, and it could not be downloaded. "
                                "Check the internet connection, then try again.")

    def _steam_app(self, app_id: str):
        async def work(job: "Job") -> None:
            steam = self.ctx.library.providers["steam"]
            await steam._ensure_ready()
            await steam._install(app_id, job, "--platform", "linux")
        return work

    async def _proton(self, job: "Job") -> None:
        job.update(stage="Downloading Proton", progress=-1, force=True)
        if await windows.ensure_proton(self.ctx.paths.home, self.ctx.paths.games) is None:
            raise RuntimeError("Proton could not be downloaded; it is fetched again when a game needs it.")

    async def _redists(self, job: "Job") -> None:
        """winetricks in a scratch prefix, through umu (the runtime games
        use), so its downloads land in the shared cache; the prefix goes."""
        if windows.proton_dir(self.ctx.paths.home) is None:
            await self._proton(job)
        verbs = missing_redists()
        if not verbs:
            return
        job.update(stage="Waiting for the network", progress=-1, force=True)
        if not await wait_online():
            raise RuntimeError("No internet connection yet; games fetch these when they need them.")
        prefix = windows.prefix_for(self.ctx.paths.games, "umu", "redistributables")
        env = {**os.environ, "WINEPREFIX": str(prefix), "GAMEID": "umu-default",
               "PROTONPATH": windows.proton_path(self.ctx.paths.home), "WINEDEBUG": "-all"}
        try:
            for i, verb in enumerate(verbs):
                job.update(stage=f"Fetching {verb}", progress=i / len(verbs), force=True)
                proc = await asyncio.create_subprocess_exec(
                    windows.umu_run(), "winetricks", "-q", verb, env=env,
                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
                try:
                    code = await asyncio.wait_for(proc.wait(), 1800)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    proc.kill()
                    await proc.wait()
                    raise
                if code != 0 and verb in missing_redists():
                    log.warning("prefetch: winetricks %s exited %s", verb, code)
            if left := missing_redists():
                names = ", ".join(REDIST_NAMES.get(v, v) for v in left)
                raise RuntimeError(f"Not fetched: {names}; games fetch them when they need them.")
        finally:
            await asyncio.to_thread(shutil.rmtree, prefix, True)
