"""mudosd: the console's single backend process."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path

from . import redact
from .companion import Companion
from .compat import CompatibilityService
from .context import Context
from .db import Database
from .framegen import FrameGen
from .gamepad_profiles import GamepadProfiles
from .jobs import JobQueue
from .launcher import Launcher
from .library import Library
from .metadata import Metadata
from .mods import Mods
from .network import NetworkService
from .paths import Paths
from .perfoverlay import PerfOverlay
from .providers.amazon import AmazonProvider
from .providers.android import AndroidProvider
from .providers.battlenet import BattleNetProvider
from .providers.ea import EaProvider
from .providers.emulation import EmulationProvider
from .providers.epic import EpicProvider
from .providers.flatpak import FlatpakProvider
from .providers.gog import GogProvider
from .providers.itchio import ItchioProvider
from .providers.kyty_ps5 import KytyPs5Provider
from .providers.local import LocalGameProvider
from .providers.managed_launchers import (
    BATTLE_NET,
    CLIENTS,
    EA,
    UBISOFT,
    ManagedLauncher,
)
from .providers.ports import PortsProvider
from .providers.romm import RommProvider
from .providers.steam import SteamProvider
from .providers.steam_desktop import DesktopSteamProvider
from .providers.ubisoft import UbisoftProvider
from .providers.xodus import XodusProvider
from .rpc import RpcServer
from .runners import RunnerManager
from .seed import SeedService
from .social import Social
from .storage import StorageManager
from .store import Store
from .streaming import Streaming
from .system import System
from .tuning_db import TuningDatabase

log = logging.getLogger("mudosd")


def build_providers(ctx: Context) -> list:
    # PC stores first (the order the Library lists them), then the ROM sources.
    steam = DesktopSteamProvider(ctx) if ctx.mode == "desktop" else SteamProvider(ctx)
    provs = [steam, EpicProvider(ctx), GogProvider(ctx), ItchioProvider(ctx), AmazonProvider(ctx), XodusProvider(ctx),
             BattleNetProvider(ctx), UbisoftProvider(ctx), EaProvider(ctx),
             *(ManagedLauncher(ctx, client) for client in CLIENTS if client not in (BATTLE_NET, UBISOFT, EA)),
             FlatpakProvider(ctx), LocalGameProvider(ctx),
             PortsProvider(ctx), RommProvider(ctx), EmulationProvider(ctx)]
    if ctx.profile == "bc250":
        provs.append(KytyPs5Provider(ctx))
    provs.append(AndroidProvider(ctx))
    if ctx.db.setting("android_enabled", False) is not True and ctx.db.games(AndroidProvider.id):
        ctx.db.sync_provider(AndroidProvider.id, [])
    if ctx.db.setting("openbnet.enabled", False) is True:
        from .providers.openbnet import OpenBNetProvider
        provs.append(OpenBNetProvider(ctx))
    return provs


class Session:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx

    def rpc_info(self) -> dict:
        return {"mode": self.ctx.mode, "profile": self.ctx.profile}

    async def rpc_hello(self, env: dict[str, str] | None = None, version: str = "", readonly: bool = False,
                        fresh: bool = False) -> dict:
        """Called by the shell on connect: hands over the compositor environment.
        A read-only shell (a preview beside the console's own) only looks: its
        display is not where games go, and streaming is left alone.

        fresh: the shell's first hello since it started. A shell (or
        gamescope) that crashed with the Guide open left the game frozen, and
        the new shell sat on its cover: the game is thawed (P2-26). Still
        there, it carries on; gone with gamescope, it exits and is noticed."""
        if readonly:
            return {"running": self.ctx.launcher.state(), "jobs": self.ctx.jobs.active(),
                    "mode": self.ctx.mode, "profile": self.ctx.profile}
        if env:
            self.ctx.launcher.set_session_env(env)
        if fresh and hasattr(self.ctx, "system"):
            self.ctx.system.forget_auto_pair()      # the screens that asked went with the old shell
        if getattr(getattr(self.ctx, "db", None), "unsaved", False) is True:
            self.ctx.rpc.notify("notice", {"title": "Mudos can't save changes",
                                           "text": "The console's storage is full, or can't be written to. "
                                                   "Delete a game or some files, then restart the console."})
        current = self.ctx.launcher.current
        if fresh and current and current.get("frozen"):
            log.info("shell restarted with %s frozen: thawing it", current.get("gameId"))
            await self.ctx.launcher.set_frozen(False)
        # The screen is up now (the shell runs inside it): what Sunshine captures (console mode only).
        if self.ctx.mode == "console" and hasattr(self.ctx, "streaming"):
            asyncio.get_running_loop().create_task(self.ctx.streaming.start(restart=True))
        if self.ctx.mode == "console" and fresh and hasattr(self.ctx, "library"):
            steam = self.ctx.library.providers.get("steam")
            if steam is not None and hasattr(steam, "restore_client"):
                asyncio.get_running_loop().create_task(steam.restore_client())
        return {"running": self.ctx.launcher.state(), "jobs": self.ctx.jobs.active(),
                "mode": self.ctx.mode, "profile": self.ctx.profile}


def _watch_parent(stop: asyncio.Event) -> asyncio.Task | None:
    """MUDOS_PARENT_PID: stop when that process is gone. The USB creator's
    staging daemon holds sign-ins and must not outlive the app, even one
    that crashed or was killed (v1 review P1-18)."""
    import os
    try:
        parent = int(os.environ.get("MUDOS_PARENT_PID") or 0)
    except ValueError:
        parent = 0
    if parent <= 1:
        return None

    async def watch() -> None:
        while not stop.is_set():
            if os.getppid() != parent:
                log.info("parent %s is gone: stopping", parent)
                stop.set()
                return
            await asyncio.sleep(1.0)
    return asyncio.get_running_loop().create_task(watch())


async def main_async(args: argparse.Namespace) -> None:
    import os
    paths = Paths.from_env()
    paths.ensure()
    libexec_bin = str(paths.libexec / "bin")
    path_parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    if libexec_bin not in path_parts:
        os.environ["PATH"] = os.pathsep.join([libexec_bin, *path_parts])
    mode = getattr(args, "mode", "console") or "console"
    profile = getattr(args, "profile", "") or ("desktop" if mode == "desktop" else "pc")
    default_sock = paths.runtime / ("mudos-desktop.sock" if mode == "desktop" else "mudos.sock")
    sock_path = Path(args.socket) if args.socket else default_sock
    shell_only_methods = frozenset({
        "storage.prepareFormat",
        "storage.format",
        "remote.prepareEnable",
        "remote.approveKey",
        "remote.approveAdminPassword",
        "remote.lockAdmin",
        "updates.restoreSnapshot",
    })
    shell_only_predicates = {
        "remote.setEnabled": lambda params: bool(params.get("enabled")),
    }
    ctx = Context(paths=paths, db=Database(paths.database),
                  rpc=RpcServer(sock_path, console_shell_only=(mode == "console"),
                                shell_only_methods=shell_only_methods,
                                shell_only_predicates=shell_only_predicates),
                  mode=mode, profile=profile)
    ctx.jobs = JobQueue(ctx)
    ctx.launcher = Launcher(ctx)
    ctx.library = Library(ctx, build_providers(ctx))
    ctx.mods = Mods(ctx)
    from .community_clients import CommunityClients
    from .library import use_community_clients
    ctx.clients = CommunityClients(ctx)
    use_community_clients(ctx.clients)
    ctx.metadata = Metadata(ctx)
    ctx.framegen = FrameGen(ctx)
    from .prefetch import Prefetch
    ctx.prefetch = Prefetch(ctx)
    ctx.perfoverlay = PerfOverlay(ctx)
    ctx.gamepad = GamepadProfiles(ctx)
    ctx.system = System(ctx)
    ctx.storage = StorageManager(ctx)
    ctx.runners = RunnerManager(ctx)
    ctx.compat = CompatibilityService(ctx)
    ctx.tuning = TuningDatabase(ctx)
    ctx.network = NetworkService(ctx)
    ctx.seed = SeedService(ctx)

    ctx.rpc.register_object("session", Session(ctx))
    ctx.rpc.register_object("library", ctx.library)
    ctx.rpc.register_object("mods", ctx.mods)
    ctx.rpc.register_object("clients", ctx.clients)
    ctx.rpc.register_object("metadata", ctx.metadata)
    ctx.rpc.register_object("framegen", ctx.framegen)
    ctx.rpc.register_object("perfoverlay", ctx.perfoverlay)
    ctx.rpc.register_object("gamepad", ctx.gamepad)
    store = ctx.store = Store(ctx)
    ctx.rpc.register_object("store", store)
    ctx.rpc.register_object("ports", ctx.library.providers["ports"])
    ctx.rpc.register_object("local", ctx.library.providers["local"])
    ctx.rpc.register_object("android", ctx.library.providers.get("android") or AndroidProvider(ctx))
    ctx.rpc.register_object("seed", ctx.seed)
    ctx.rpc.register_object("storage", ctx.storage)
    ctx.rpc.register_object("runners", ctx.runners)
    ctx.rpc.register_object("compat", ctx.compat)
    ctx.rpc.register_object("tuning", ctx.tuning)
    ctx.rpc.register_object("network", ctx.network)
    if mode == "desktop":
        ctx.rpc.register_object("steamDesktop", ctx.library.providers["steam"])
        ctx.rpc.register("system.info", ctx.system.rpc_info)
        ctx.rpc.register("system.timezone", ctx.system.rpc_timezone)
        ctx.rpc.register("system.setTimezone", ctx.system.rpc_set_timezone)
        ctx.rpc.register("system.storage", ctx.system.rpc_storage)
    else:
        ctx.rpc.register_object("system", ctx.system)
        from .hardware.bc250 import Bc250Hardware
        from .hardware.handheld import HandheldHardware
        ctx.bc250 = Bc250Hardware(ctx)
        ctx.handheld = HandheldHardware(ctx)
        ctx.rpc.register_object("bc250", ctx.bc250)
        ctx.rpc.register_object("handheld", ctx.handheld)
        if "kyty_ps5" in ctx.library.providers:
            ctx.rpc.register_object("kyty", ctx.library.providers["kyty_ps5"])
    ctx.social = Social(ctx)
    ctx.rpc.register_object("social", ctx.social)
    from .achievements import Achievements
    ctx.achievements = Achievements(ctx)
    ctx.rpc.register_object("achievements", ctx.achievements)
    from .saves import CloudSaves
    ctx.saves = CloudSaves(ctx)
    ctx.rpc.register_object("saves", ctx.saves)
    ctx.saves.put_back()
    companion = None
    streaming = None
    if mode == "console":
        companion = ctx.companion = Companion(ctx)
        ctx.rpc.register_object("companion", companion)
        from .remote import RemoteAccess
        ctx.remote = RemoteAccess(ctx)
        ctx.rpc.register_object("remote", ctx.remote)
        from .web import Web
        ctx.web = Web(ctx)
        ctx.rpc.register_object("web", ctx.web)
        from .updates import Updates
        ctx.updates = Updates(ctx)
        ctx.rpc.register_object("updates", ctx.updates)
        streaming = ctx.streaming = Streaming(ctx)
        ctx.rpc.register_object("streaming", streaming)
    ctx.rpc.register("jobs.list", ctx.jobs.active)
    ctx.rpc.register("jobs.cancel", ctx.jobs.cancel)
    ctx.rpc.register("jobs.clearFinished", ctx.jobs.clear_finished)
    ctx.rpc.register("jobs.pause", ctx.jobs.pause)
    ctx.rpc.register("jobs.resume", ctx.jobs.resume)
    ctx.rpc.register("jobs.move", ctx.jobs.move)
    ctx.rpc.register("jobs.prioritise", ctx.jobs.prioritise)

    await ctx.launcher.stop_orphans()
    if mode == "console":
        await ctx.launcher.start_web_links()
    else:
        # The Battle.net app sign-in page (its prefix's browser is Mudos's)
        # opens in Mudos Desktop's own window; the user's browser stays theirs.
        await ctx.launcher.start_web_links(register_default=False)
    await ctx.rpc.start()
    if companion:
        await companion.start()
    ctx.achievements.start()
    ctx.storage.start()
    ctx.jobs.start()
    if mode == "console":
        ctx.handheld_restore = asyncio.create_task(ctx.handheld.restore())
        from .system import library_built
        if not library_built(ctx.db):
            # First setup: nothing costly until onboarding is over; a build cut
            # short by a restart starts again straight away.
            ctx.library.hold()
            if ctx.db.setting("onboarding_done", False):
                ctx.library.start_build()
        else:
            ctx.prefetch.schedule()     # what games share, anything still missing (F17)
    ctx.library.refresh()
    if mode == "console":
        ctx.seed.apply_pending_runtimes()   # seeded launcher sign-ins whose prefix exists
        ctx.social.start()
        ctx.updates.start()
        ctx.network.start()
        steam = ctx.library.providers.get("steam")
        if steam is not None and hasattr(steam, "warm_client"):
            asyncio.get_running_loop().create_task(steam.warm_client())
        # The Store's first visit: its front and the ports matching, before
        # anyone asks (behind the shell's boot screen).
        asyncio.get_running_loop().create_task(store.warm())
        store.start()
    for game_id, paused in ctx.jobs.saved_installs():
        try:
            job = ctx.library.queue_install(game_id, ctx.jobs.saved_storage.get(game_id, ""))
            if paused and isinstance(job, dict) and job.get("id"):
                ctx.jobs.pause(job["id"])        # paused by the player: stays paused
                log.info("kept the install of %s paused", game_id)
                continue
            log.info("resumed the install of %s", game_id)
        except Exception as err:  # noqa: BLE001 - a game that went away is not fatal
            log.info("could not resume the install of %s: %s", game_id, err)
    ctx.metadata.schedule()
    ctx.compat.schedule()
    _notify_ready()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    watchdog = _watch_parent(stop)
    await stop.wait()
    if watchdog:
        watchdog.cancel()
    log.info("stopping")
    if mode != "console":
        # B25: nothing ends a desktop daemon's helpers for it (the console's
        # mudosd.service does, KillMode=mixed, and its stops stay quick).
        await asyncio.gather(ctx.library.cancel_sign_ins(), ctx.social.close())
    await ctx.storage.close()
    ctx.compat.close()
    if companion:
        await companion.close()
    if streaming:
        await streaming.close()
    await ctx.launcher.stop_web_links()
    if mode == "console":
        await ctx.store.close()
        await ctx.updates.close()
    await ctx.rpc.close()
    if itch := ctx.library.providers.get("itchio"):
        await itch.butler.close()


def _notify_ready() -> None:
    import os
    import socket
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto(b"READY=1", address)


def main() -> None:
    parser = argparse.ArgumentParser(prog="mudosd")
    parser.add_argument("--socket", help="override the RPC socket path")
    parser.add_argument("--mode", choices=("console", "desktop"), default="console",
                        help="runtime mode: console appliance or GTK desktop app")
    parser.add_argument("--profile", choices=("pc", "bc250", "handheld", "desktop"), default="",
                        help="hardware profile (defaults to pc for console, desktop for desktop)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    for handler in logging.getLogger().handlers:
        handler.setFormatter(redact.Formatter("%(levelname)s %(name)s: %(message)s"))
    run_then_exit(main_async(args))


STOP_GRACE = 5.0     # seconds the daemon's unfinished work gets once it is stopping


async def _finish(grace: float) -> None:
    """Cancel what is still running and give it `grace` seconds to end."""
    me = asyncio.current_task()
    rest = [t for t in asyncio.all_tasks() if t is not me]
    for task in rest:
        task.cancel()
    if rest:
        await asyncio.wait(rest, timeout=grace)


def run_bounded(main_coro, grace: float = STOP_GRACE) -> None:
    """asyncio.run, except that stopping never waits on worker threads.
    asyncio.run joins the default executor (up to 300 s in Python 3.14), and a
    RomM download blocked in a thread on a slow server never returns: the
    daemon ignored SIGTERM until systemd killed it 90 s later. Interrupted
    downloads keep their part files and resume at the next start."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(main_coro)
        loop.run_until_complete(_finish(grace))
    finally:
        asyncio.set_event_loop(None)
        loop.close()                 # the executor is shut down without waiting


def run_then_exit(main_coro, grace: float = STOP_GRACE) -> None:
    """run_bounded, then leave at once: worker threads still blocked on the
    network would otherwise hold the interpreter's exit."""
    import os
    code = 0
    try:
        run_bounded(main_coro, grace)
    except BaseException:
        logging.getLogger("mudosd").exception("stopped with an error")
        code = 1
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
