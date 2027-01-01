"""Discord through its Social SDK, in a helper process (mudos-discord).

Discord's SDK is a C++ library: the helper links it and speaks JSON lines on
stdin/stdout. Requests carry an "id" and get {"id", "ok", "result"|"error"};
unprompted lines are events ({"event": ...}).

Signing in is Discord's device flow, run here: Discord gives a code and a
link, which the console shows as a QR code to approve on a phone. The tokens
are kept in ~/.config/mudos/discord/token.json (0600), refreshed here before
they expire; the helper reads the file. They are never logged or sent to the
shell. The application is a public client: no secret, only its id.

Nothing to set up: Mudos's own Discord application (a public client) is the
default, and release builds ship the helper with the SDK's library beside it
(<prefix>/lib/mudos). ~/.config/mudos/discord.json {"clientId": "..."} can
still point at another application. A build without the SDK has no helper,
and then Discord is not offered at all (see social.DiscordNetwork).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .rpc import RpcError

log = logging.getLogger(__name__)

HELPER = "mudos-discord"
# Mudos's Discord application (public client: an id, no secret).
DEFAULT_CLIENT_ID = "1580086076989644931"


def find_helper() -> str:
    """mudos-discord on PATH, else in the bin folder of the prefix this daemon
    is installed under (<prefix>/lib/mudos/daemon/mudosd -> <prefix>/bin)."""
    found = shutil.which(HELPER)
    if found:
        return found
    parents = Path(__file__).resolve().parents
    for prefix in ([parents[4]] if len(parents) > 4 else []) + [Path.home() / ".local"]:
        exe = prefix / "bin" / HELPER
        if exe.is_file() and os.access(exe, os.X_OK):
            return str(exe)
    return ""
API = "https://discord.com/api/v10"
SCOPES = "openid sdk.social_layer"     # friends, presence, rich presence, DMs
REFRESH_BEFORE = 24 * 3600             # access tokens last a week


def _post(path: str, form: dict) -> tuple[int, dict]:
    req = urllib.request.Request(API + path, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "mudos"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as err:
        try:
            return err.code, json.loads(err.read() or b"{}")
        except ValueError:
            return err.code, {}


class DiscordBridge:
    def __init__(self, ctx, network) -> None:
        self.ctx = ctx
        self.network = network
        self.exe = find_helper()
        self._proc: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next = 1
        self._signed_in = False
        self._started = False
        self._lock = asyncio.Lock()
        self._signin: asyncio.Task | None = None
        self._attempt = 0       # the newest sign-in: an older one's answer is not used
        self._checked = time.monotonic()      # token expiry last looked at
        self._playing: str | None = None      # what Discord was last told

    # ---- setup -----------------------------------------------------------------
    @property
    def config_path(self) -> Path:
        return self.ctx.paths.home / ".config/mudos/discord.json"

    def client_id(self) -> str:
        """discord.json's clientId if one is set, else Mudos's own application."""
        try:
            return str(json.loads(self.config_path.read_text()).get("clientId") or DEFAULT_CLIENT_ID)
        except (OSError, ValueError, AttributeError):
            return DEFAULT_CLIENT_ID

    def configured(self) -> bool:
        return bool(self.exe and self.client_id())

    @property
    def state_dir(self) -> Path:
        return self.ctx.paths.home / ".config/mudos/discord"

    @property
    def token_path(self) -> Path:
        return self.state_dir / "token.json"

    def token_saved(self) -> bool:
        return self.token_path.is_file()

    def _save_token(self, data: dict) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        token = {"access_token": data["access_token"], "refresh_token": data.get("refresh_token", ""),
                 "expires_at": time.time() + float(data.get("expires_in") or 604800),
                 "scope": data.get("scope", "")}
        tmp = self.token_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(token, f)
        tmp.replace(self.token_path)

    async def _refresh_if_needed(self) -> bool:
        """A token good for another day; False when Discord will not renew it."""
        try:
            token = json.loads(self.token_path.read_text())
        except (OSError, ValueError):
            return False
        if token.get("expires_at", 0) - time.time() > REFRESH_BEFORE:
            return True
        status, data = await asyncio.to_thread(_post, "/oauth2/token", {
            "grant_type": "refresh_token", "refresh_token": token.get("refresh_token", ""),
            "client_id": self.client_id()})
        if status == 200 and data.get("access_token"):
            self._save_token(data)
            log.info("discord: token renewed")
            return True
        log.warning("discord: token not renewed (HTTP %s %s)", status, data.get("error", ""))
        if status in (400, 401):      # refused for good: sign in again
            self.token_path.unlink(missing_ok=True)
            return False
        return True                   # a network blip: keep the token, try later

    def status(self) -> dict:
        if not self.configured():
            return {"state": "setup", "message": "Discord needs a one-time setup on the console's computer."}
        if not self._signed_in and not self.token_saved():
            return {"state": "signedOut", "message": ""}
        return {}

    def connecting(self) -> bool:
        """Signed in here but not connected yet (or retrying): no reason to offer a sign-in."""
        return self.configured() and self.token_saved() and not self._signed_in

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
            if self.token_saved() and not await self._refresh_if_needed():
                self._started = False
                self.network.social.changed()
                return
            self._proc = await asyncio.create_subprocess_exec(
                self.exe, "--client-id", self.client_id(), "--state", str(self.state_dir),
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
        if not self._proc or not self._proc.stdin or self._proc.returncode is not None:
            raise RpcError("Discord is not signed in")
        rid, self._next = self._next, self._next + 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self._proc.stdin.write((json.dumps({"id": rid, "op": op, **params}) + "\n").encode())
        await self._proc.stdin.drain()
        try:
            return await asyncio.wait_for(fut, timeout)
        except TimeoutError as err:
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
        elif kind == "friendsChanged":
            social.changed()
        elif kind == "message":
            social.incoming("discord", str(msg.get("friend", "")), {
                "mine": bool(msg.get("mine")), "text": str(msg.get("text", "")), "time": float(msg.get("time") or 0)})
        elif kind == "invite":
            social.invited("discord", str(msg.get("friend", "")), str(msg.get("game", "")))

    # ---- what Social asks for -----------------------------------------------------
    async def sign_in(self) -> dict:
        """Start Discord's device sign-in: a code and link for the phone. The
        rest happens in the background (_wait_for_approval)."""
        if not self.configured():
            raise RpcError("Discord needs its one-time setup first.")
        self._attempt += 1
        mine = self._attempt
        if self._signin:        # its code is not on the screen any more
            self._signin.cancel()
            self._signin = None
        status, data = await asyncio.to_thread(_post, "/oauth2/device/authorize",
                                               {"client_id": self.client_id(), "scope": SCOPES})
        if status != 200 or not data.get("device_code"):
            raise RpcError(f"Discord did not offer a sign-in code (HTTP {status}). Try again.")
        if mine != self._attempt:
            raise RpcError("A newer Discord sign-in was started.")
        self._signin = asyncio.get_running_loop().create_task(self._wait_for_approval(
            data["device_code"], float(data.get("interval") or 5), float(data.get("expires_in") or 300)))
        return {"url": data.get("verification_uri_complete") or data.get("verification_uri", ""),
                "code": data.get("user_code", "")}

    async def _wait_for_approval(self, device_code: str, interval: float, expires_in: float) -> None:
        deadline = time.monotonic() + expires_in
        while time.monotonic() < deadline:
            await asyncio.sleep(interval)
            status, data = await asyncio.to_thread(_post, "/oauth2/token", {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": device_code, "client_id": self.client_id()})
            if status == 200 and data.get("access_token"):
                self._save_token(data)
                log.info("discord: signed in")
                await self._reload()
                return
            error = data.get("error", "")
            if error == "slow_down":
                interval += 5
            elif error in ("access_denied", "expired_token"):
                self.ctx.rpc.notify("signin.failed", {"provider": "discord", "message":
                                    "The sign-in was declined." if error == "access_denied" else "The code expired."})
                return
            # authorization_pending (or a passing error): keep waiting
        self.ctx.rpc.notify("signin.failed", {"provider": "discord", "message": "The code expired. Try again."})

    async def _reload(self) -> None:
        if self._proc and self._proc.returncode is None:
            await self._call("reload")
        else:
            await self._ensure()

    async def close(self) -> None:
        """End the mudos-discord helper (the daemon is stopping)."""
        proc, self._proc = self._proc, None
        if not proc or proc.returncode is not None:
            return
        if proc.stdin:
            proc.stdin.close()      # the helper exits when its input ends
        try:
            await asyncio.wait_for(proc.wait(), 1.5)
        except TimeoutError:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 2)
            except TimeoutError:
                proc.kill()
                await proc.wait()

    async def sign_out(self) -> None:
        """Forget the Discord sign-in here and ask Discord to revoke it."""
        token = {}
        try:
            token = json.loads(self.token_path.read_text())
        except (OSError, ValueError):
            pass
        if self._proc and self._proc.returncode is None:
            try:
                await self._call("signOut")
            except RpcError:
                pass
            self._proc.stdin.close()
        self.token_path.unlink(missing_ok=True)
        self._signed_in = False
        for kind in ("refresh_token", "access_token"):
            if token.get(kind):
                await asyncio.to_thread(_post, "/oauth2/token/revoke", {
                    "token": token[kind], "token_type_hint": kind, "client_id": self.client_id()})

    async def friends(self) -> list[dict]:
        from .social import friend
        if time.monotonic() - self._checked > 3600:   # the helper outlives a token
            self._checked = time.monotonic()
            before = self.token_path.stat().st_mtime if self.token_saved() else 0
            if not await self._refresh_if_needed():
                await self.sign_out()
                return []
            if self.token_saved() and self.token_path.stat().st_mtime != before:
                await self._reload()
        rows = await self._call("friends") or []
        return [friend("discord", str(r["id"]), r.get("name", ""), state=r.get("state", "offline"),
                       game=r.get("game", ""), avatar=r.get("avatar", ""), can_chat=True)
                for r in rows if r.get("id")]

    async def history(self, fid: str, limit: int = 50) -> list[dict]:
        return await self._call("history", friend=fid, limit=limit) or []

    async def send(self, fid: str, text: str) -> None:
        await self._call("send", friend=fid, text=text)

    async def set_playing(self, title: str) -> None:
        """Show the player's game on Discord (rich presence); "" clears it."""
        if self._signed_in and title != self._playing:
            self._playing = title
            try:
                await self._call("presence", game=title)
            except RpcError as err:
                log.info("discord presence not set: %s", err)
