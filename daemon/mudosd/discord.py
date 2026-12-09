"""Discord through its Social SDK, in a helper process (mudos-discord).

Discord's SDK is a C++ library: the helper links it and speaks JSON lines on
stdin/stdout. Requests carry an "id" and get {"id", "ok", "result"|"error"};
unprompted lines are events ({"event": ...}).

Signing in is Discord's device flow: the helper reports a code and a link,
which the console shows as a QR code to approve on a phone. The tokens it gets
back are kept by the helper in ~/.config/mudos/discord/token.json (0600),
never passed through here.

Setup, once: a Discord application (the player's own, from the Developer
Portal, as a public client) whose id goes in ~/.config/mudos/discord.json as
{"clientId": "..."}, and the SDK's library next to the helper.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any

from .rpc import RpcError

log = logging.getLogger(__name__)

HELPER = "mudos-discord"


class DiscordBridge:
    def __init__(self, ctx, network) -> None:
        self.ctx = ctx
        self.network = network
        self.exe = shutil.which(HELPER) or ""
        self._proc: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next = 1
        self._signed_in = False
        self._started = False
        self._lock = asyncio.Lock()

    # ---- setup -----------------------------------------------------------------
    @property
    def config_path(self) -> Path:
        return self.ctx.paths.home / ".config/mudos/discord.json"

    def client_id(self) -> str:
        try:
            return str(json.loads(self.config_path.read_text()).get("clientId") or "")
        except (OSError, ValueError):
            return ""

    def configured(self) -> bool:
        return bool(self.exe and self.client_id())

    def token_saved(self) -> bool:
        return (self.ctx.paths.home / ".config/mudos/discord/token.json").is_file()

    def status(self) -> dict:
        if not self.configured():
            return {"state": "setup", "message": "Discord needs a one-time setup on the console's computer."}
        if not self._signed_in and not self.token_saved():
            return {"state": "signedOut", "message": ""}
        return {}

    def signed_in(self) -> bool:
        if not self.configured():
            self.network.state = "setup"
            return False
        if self.token_saved() and not self._started:
            asyncio.get_running_loop().create_task(self._ensure())
        return self._signed_in

    # ---- the helper ----------------------------------------------------------------
    async def _ensure(self) -> None:
        async with self._lock:
            if self._proc and self._proc.returncode is None:
                return
            self._started = True
            self._proc = await asyncio.create_subprocess_exec(
                self.exe, "--client-id", self.client_id(),
                "--state", str(self.ctx.paths.home / ".config/mudos/discord"),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env={**os.environ})
            asyncio.get_running_loop().create_task(self._read(self._proc))
            asyncio.get_running_loop().create_task(self._log(self._proc))

    async def _log(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stderr is not None
        while line := await proc.stderr.readline():
            log.info("discord: %s", line.decode(errors="replace").rstrip()[:300])

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        while line := await proc.stdout.readline():
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "id" in msg and msg["id"] in self._pending:
                fut = self._pending.pop(msg["id"])
                if not fut.done():
                    if msg.get("ok"):
                        fut.set_result(msg.get("result"))
                    else:
                        fut.set_exception(RpcError(str(msg.get("error") or "Discord did not answer")))
            elif "event" in msg:
                self._event(msg)
        code = await proc.wait()
        log.info("discord helper exited (%s)", code)
        self._signed_in = False
        self._started = False
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(RpcError("Discord's helper stopped"))
        self._pending.clear()

    async def _call(self, op: str, timeout: float = 30, **params: Any) -> Any:
        await self._ensure()
        assert self._proc and self._proc.stdin
        rid, self._next = self._next, self._next + 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self._proc.stdin.write((json.dumps({"id": rid, "op": op, **params}) + "\n").encode())
        await self._proc.stdin.drain()
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as err:
            self._pending.pop(rid, None)
            raise RpcError("Discord did not answer in time") from err

    def _event(self, msg: dict) -> None:
        kind = msg["event"]
        social = self.network.social
        if kind == "ready":
            self._signed_in = True
            social.changed()
        elif kind == "signedOut":
            self._signed_in = False
            social.changed()
        elif kind == "signInCode":
            self.ctx.rpc.notify("signin.update", {"provider": "discord", "url": msg.get("url", "")})
        elif kind == "signInFailed":
            self.ctx.rpc.notify("signin.failed", {"provider": "discord", "message": msg.get("message", "")})
        elif kind == "friendsChanged":
            social.changed()
        elif kind == "message":
            social.incoming("discord", str(msg.get("friend", "")), {
                "mine": bool(msg.get("mine")), "text": str(msg.get("text", "")), "time": float(msg.get("time") or 0)})
        elif kind == "invite":
            social.invited("discord", str(msg.get("friend", "")), str(msg.get("game", "")))

    # ---- what Social asks for -----------------------------------------------------
    async def sign_in(self) -> dict:
        if not self.configured():
            raise RpcError("Discord needs its one-time setup first.")
        result = await self._call("signIn", timeout=60)
        return {"method": "qr", "url": result.get("url", ""), "code": result.get("code", ""),
                "message": "Scan with your phone, or go to discord.com/activate and enter the code."}

    async def sign_out(self) -> None:
        if self._proc and self._proc.returncode is None:
            await self._call("signOut")
        self._signed_in = False

    async def friends(self) -> list[dict]:
        from .social import friend
        rows = await self._call("friends") or []
        return [friend("discord", str(r["id"]), r.get("name", ""), state=r.get("state", "offline"),
                       game=r.get("game", ""), avatar=r.get("avatar", ""), can_chat=True)
                for r in rows if r.get("id")]

    async def history(self, fid: str) -> list[dict]:
        return await self._call("history", friend=fid) or []

    async def send(self, fid: str, text: str) -> None:
        await self._call("send", friend=fid, text=text)

    async def set_playing(self, title: str) -> None:
        """Show the player's game on Discord (rich presence); "" clears it."""
        if self._signed_in:
            try:
                await self._call("presence", game=title)
            except RpcError as err:
                log.info("discord presence not set: %s", err)
