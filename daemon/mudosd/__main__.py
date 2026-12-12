"""mudosd: the console's single backend process."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal

from .context import Context
from .db import Database
from .framegen import FrameGen
from .gamepad_profiles import GamepadProfiles
from .jobs import JobQueue
from .launcher import Launcher
from .library import Library
from .metadata import Metadata
from .paths import Paths
from .perfoverlay import PerfOverlay
from .store import Store
from .social import Social
from .companion import Companion
from .providers.emulation import EmulationProvider
from .providers.epic import EpicProvider
from .providers.flatpak import FlatpakProvider
from .providers.gog import GogProvider
from .providers.ports import PortsProvider
from .providers.romm import RommProvider
from .providers.steam import SteamProvider
from .rpc import RpcServer
from .streaming import Streaming
from .system import System

log = logging.getLogger("mudosd")


def build_providers(ctx: Context) -> list:
    # PC stores first (the order the Library lists them), then the ROM sources.
    return [SteamProvider(ctx), EpicProvider(ctx), GogProvider(ctx), FlatpakProvider(ctx), PortsProvider(ctx),
            RommProvider(ctx), EmulationProvider(ctx)]


class Session:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx

    def rpc_hello(self, env: dict[str, str] | None = None, version: str = "", readonly: bool = False) -> dict:
        """Called by the shell on connect: hands over the compositor environment.
        A read-only shell (a preview beside the console's own) only looks: its
        display is not where games go, and streaming is left alone."""
        if readonly:
            return {"running": self.ctx.launcher.state(), "jobs": self.ctx.jobs.active()}
        if env:
            self.ctx.launcher.set_session_env(env)
        # The screen is up now (the shell runs inside it): what Sunshine captures.
        asyncio.get_running_loop().create_task(self.ctx.streaming.start(restart=True))
        return {"running": self.ctx.launcher.state(), "jobs": self.ctx.jobs.active()}


async def main_async(args: argparse.Namespace) -> None:
    paths = Paths.from_env()
    paths.ensure()
    ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(args.socket or paths.socket))
    ctx.jobs = JobQueue(ctx)
    ctx.launcher = Launcher(ctx)
    ctx.library = Library(ctx, build_providers(ctx))
    ctx.metadata = Metadata(ctx)
    ctx.framegen = FrameGen(ctx)
    ctx.perfoverlay = PerfOverlay(ctx)
    ctx.gamepad = GamepadProfiles(ctx)
    ctx.system = System(ctx)

    ctx.rpc.register_object("session", Session(ctx))
    ctx.rpc.register_object("library", ctx.library)
    ctx.rpc.register_object("system", ctx.system)
    ctx.rpc.register_object("metadata", ctx.metadata)
    ctx.rpc.register_object("framegen", ctx.framegen)
    ctx.rpc.register_object("perfoverlay", ctx.perfoverlay)
    ctx.rpc.register_object("gamepad", ctx.gamepad)
    ctx.rpc.register_object("store", Store(ctx))
    ctx.rpc.register_object("ports", ctx.library.providers["ports"])
    ctx.social = Social(ctx)
    ctx.rpc.register_object("social", ctx.social)
    from .achievements import Achievements
    ctx.achievements = Achievements(ctx)
    ctx.rpc.register_object("achievements", ctx.achievements)
    from .saves import CloudSaves
    ctx.saves = CloudSaves(ctx)
    ctx.rpc.register_object("saves", ctx.saves)
    companion = ctx.companion = Companion(ctx)
    ctx.rpc.register_object("companion", companion)
    streaming = ctx.streaming = Streaming(ctx)
    ctx.rpc.register_object("streaming", streaming)
    ctx.rpc.register("jobs.list", ctx.jobs.active)
    ctx.rpc.register("jobs.cancel", ctx.jobs.cancel)
    ctx.rpc.register("jobs.clearFinished", ctx.jobs.clear_finished)

    await ctx.launcher.stop_orphans()
    await ctx.rpc.start()
    await companion.start()
    ctx.achievements.start()
    ctx.jobs.start()
    ctx.library.refresh()
    ctx.social.start()
    steam = ctx.library.providers.get("steam")
    if steam is not None and hasattr(steam, "warm_client"):
        asyncio.get_running_loop().create_task(steam.warm_client())
    for game_id in ctx.jobs.saved_installs():
        try:
            ctx.library.rpc_install(game_id)
            log.info("resumed the install of %s", game_id)
        except Exception as err:  # noqa: BLE001 - a game that went away is not fatal
            log.info("could not resume the install of %s: %s", game_id, err)
    ctx.metadata.schedule()
    _notify_ready()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    log.info("stopping")
    await companion.close()
    await streaming.close()
    await ctx.rpc.close()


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
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
