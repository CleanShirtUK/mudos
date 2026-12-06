"""Console-level actions: power, and (later) network, Bluetooth, audio, storage, updates."""

from __future__ import annotations

import logging
import shutil
from typing import TYPE_CHECKING

from . import procutil
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.system")


class System:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx

    async def _power(self, verb: str) -> None:
        if self.ctx.launcher.current:
            await self.ctx.launcher.quit()
        try:
            await procutil.run(["systemctl", verb])
        except procutil.CommandError as err:
            raise RpcError(str(err)) from err

    async def rpc_power_off(self) -> None:
        await self._power("poweroff")

    async def rpc_restart(self) -> None:
        await self._power("reboot")

    async def rpc_sleep(self) -> None:
        await self._power("suspend")

    # ---- first-run setup ----------------------------------------------------
    def rpc_onboarding(self) -> dict:
        return {"done": bool(self.ctx.db.setting("onboarding_done", False))}

    def rpc_finish_onboarding(self) -> None:
        self.ctx.db.set_setting("onboarding_done", True)

    def rpc_storage(self) -> dict:
        usage = shutil.disk_usage(self.ctx.paths.games)
        return {"total": usage.total, "used": usage.used, "free": usage.free}
