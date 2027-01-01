"""Fluxer's hosted service, using its documented desktop device handoff.

The session and polling secrets stay in the daemon; the console displays
only the short approval code. The Gateway supplies friends and presence;
HTTP handles individual direct-message history and sends.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from .rpc import RpcError
from .social import History, Network, NetworkMissing, _time, friend

log = logging.getLogger(__name__)
API = "https://fluxer.com/api/v1"
HANDOFF_URL = "https://fluxer.com/login?handoff=1"
GATEWAY = "wss://gateway.fluxer.com?v=1&encoding=json"
MEDIA = "https://fluxerusercontent.com"
POLL_SECONDS = 3
HANDOFF_SECONDS = 300
STATES = {"online": "online", "idle": "away", "dnd": "away", "offline": "offline", "invisible": "offline"}


def _handoff_url(code: str) -> str:
    return f"{HANDOFF_URL}&code={urllib.parse.quote(code, safe='')}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Busy(RpcError):
    """A failure worth trying again: rate limited, a server error, or the
    network. The sign-in poll backs off and carries on (P2-34)."""


def _request(method: str, path: str, token: str = "", body: dict | None = None):
    headers = {"User-Agent": "Mudos", "Accept": "application/json"}
    if token:
        headers["Authorization"] = token
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=20) as response:
            payload = response.read((8 << 20) + 1)
            if len(payload) > 8 << 20:
                raise RpcError("The Fluxer response was too large.")
            return json.loads(payload) if payload else None
    except urllib.error.HTTPError as err:
        # Do not propagate URLs, response bodies or credentials into logs.
        if err.code == 401:
            raise RpcError("Your Fluxer session has expired.", code=401) from None
        if err.code == 429:
            raise _Busy("Fluxer is rate limiting requests. Try again shortly.", code=429) from None
        if err.code >= 500:
            raise _Busy(f"Fluxer returned HTTP {err.code}.") from None
        raise RpcError(f"Fluxer returned HTTP {err.code}.") from None
    except OSError as err:
        raise _Busy("Could not reach Fluxer. Check the connection and try again.") from err
    except ValueError as err:
        raise RpcError("Could not reach Fluxer. Check the connection and try again.") from err


class FluxerNetwork(Network):
    id, name, chat = "fluxer", "Fluxer", True

    def __init__(self, social, connect=None) -> None:
        super().__init__(social)
        if connect is None:
            try:
                from websockets.asyncio.client import connect
            except ImportError as err:
                raise NetworkMissing("python-websockets is unavailable") from err
        self._connect = connect
        self._session_path = self.ctx.paths.provider_config("fluxer") / "session.json"
        self._session = {}
        self.reload_session()
        self._pending: dict | None = None
        self._handoff_task: asyncio.Task | None = None
        self._gateway_task: asyncio.Task | None = None
        self._signin_lock = asyncio.Lock()
        self._ready = False
        self._session_id = ""
        self._seq: int | None = None
        self._relationships: dict[str, dict] = {}
        self._presence: dict[str, str] = {}
        self._channels: dict[str, str] = {}  # channel id -> friend id; DMs only

    def reload_session(self) -> None:
        """Read the saved session (at start, and once a seed has written one)."""
        try:
            saved = json.loads(self._session_path.read_text())
            if isinstance(saved.get("token"), str) and saved["token"].startswith("flx_"):
                self._session = saved
        except (OSError, ValueError, AttributeError):
            pass

    def provider(self):
        return None

    def signed_in(self) -> bool:
        return bool(self._session.get("token"))

    def connecting(self) -> bool:
        return self._pending is not None

    def status(self) -> dict:
        return {**super().status(), "account": self._session.get("name", ""), "signedIn": self.signed_in()}

    def _save_session(self, session: dict) -> None:
        self._session_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(mode="w", dir=self._session_path.parent, delete=False) as pending:
            try:
                json.dump(session, pending)
                pending.flush()
                os.replace(pending.name, self._session_path)
            finally:
                if os.path.exists(pending.name):
                    os.unlink(pending.name)
        self._session = session

    async def _call(self, method: str, path: str, body: dict | None = None):
        token = self._session.get("token", "")
        if not token:
            raise RpcError("Sign in to Fluxer first.")
        try:
            return await asyncio.to_thread(_request, method, path, token, body)
        except RpcError as err:
            if err.code == 401 and self._session.get("token") == token:
                await self._forget_session()
            raise

    async def sign_in(self) -> dict:
        async with self._signin_lock:
            if self.signed_in():
                return {"signedIn": True}
            if self._pending:
                code = self._pending["code"]
                return {"code": code, "url": _handoff_url(code), "manualUrl": HANDOFF_URL,
                        "expiresAt": self._pending["expiresAt"]}
            result = await asyncio.to_thread(_request, "POST", "/auth/handoff/initiate", "", {})
            if not isinstance(result, dict):
                raise RpcError("Fluxer did not return a sign-in code.")
            code = result.get("code", "")
            secret = result.get("poll_secret", "")
            if not re.fullmatch(r"[A-Za-z0-9-]{12,13}", code) or not secret:
                raise RpcError("Fluxer did not return a valid sign-in code.")
            pending = {"code": code, "secret": secret,
                       "expiresAt": _time(result.get("expires_at")) or time.time() + HANDOFF_SECONDS}
            self._pending = pending
            self._handoff_task = asyncio.create_task(self._poll_handoff(pending))
            self.social.changed()
            return {"code": code, "url": _handoff_url(code), "manualUrl": HANDOFF_URL,
                    "expiresAt": pending["expiresAt"]}

    async def _poll_handoff(self, pending: dict) -> None:
        path = "/auth/handoff/" + urllib.parse.quote(pending["code"], safe="")
        delay, busy = POLL_SECONDS, None
        try:
            while self._pending is pending and time.time() < pending["expiresAt"]:
                await asyncio.sleep(min(delay, max(0.0, pending["expiresAt"] - time.time())))
                if self._pending is not pending:
                    return
                try:
                    result = await asyncio.to_thread(_request, "POST", path + "/status", "",
                                                     {"poll_secret": pending["secret"]})
                except _Busy as err:
                    # One dropped poll or a 429 is not a failed sign-in: wait
                    # longer each time, until the code expires (P2-34).
                    busy, delay = err, min(30, max(POLL_SECONDS, delay * 2))
                    log.info("Fluxer sign-in poll: %s; trying again in %s s", err, delay)
                    continue
                busy, delay = None, POLL_SECONDS
                if not isinstance(result, dict):
                    continue
                status = result.get("status")
                if status == "completed":
                    token = result.get("token")
                    user = result.get("user") or {}
                    uid = str(result.get("user_id") or user.get("id") or "")
                    if not isinstance(token, str) or not token.startswith("flx_") or not uid.isdecimal():
                        raise RpcError("Fluxer did not return a valid device session.")
                    if self._pending is not pending:
                        # A response arrived after Back was pressed. Revoke the
                        # newly created session rather than leave an orphan.
                        await asyncio.to_thread(_request, "POST", "/auth/logout", token)
                        return
                    try:
                        self._save_session({"token": token, "id": uid, "name": user.get("global_name") or user.get("username") or ""})
                    except OSError:
                        await asyncio.to_thread(_request, "POST", "/auth/logout", token)
                        raise
                    self._start_gateway()
                    return
                if status in {"expired", "denied"}:
                    raise RpcError("Fluxer sign-in was declined or expired. Try again.")
            if self._pending is pending:
                raise busy or RpcError("The Fluxer sign-in code expired. Try again.")
        except (RpcError, OSError, ValueError, TypeError, AttributeError) as err:
            if self._pending is pending:
                self.ctx.rpc.notify("signin.failed", {"provider": self.id, "message": str(err) if isinstance(err, RpcError) else "Fluxer sign-in could not finish."})
        finally:
            if self._pending is pending:
                self._pending = None
                self.social.changed()

    async def cancel_sign_in(self) -> None:
        async with self._signin_lock:
            pending, self._pending = self._pending, None
            if pending:
                path = "/auth/handoff/" + urllib.parse.quote(pending["code"], safe="")
                try:
                    await asyncio.to_thread(_request, "DELETE", path, "", {"poll_secret": pending["secret"]})
                except RpcError:
                    log.info("Fluxer handoff could not be cancelled remotely; it will expire")
                self.social.changed()

    async def sign_out(self) -> None:
        await self.cancel_sign_in()
        async with self._signin_lock:
            if self.signed_in():
                try:
                    await self._call("POST", "/auth/logout")
                except RpcError as err:
                    if err.code != 401:
                        raise
                await self._forget_session()

    async def _forget_session(self) -> None:
        self._session_path.unlink(missing_ok=True)
        self._session = {}
        self._ready = False
        self._session_id, self._seq = "", None
        self._relationships.clear()
        self._presence.clear()
        self._channels.clear()
        self.state = "signedOut"
        await self.social.forget_network(self.id)
        task, self._gateway_task = self._gateway_task, None
        if task and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.social.changed()

    def _start_gateway(self) -> None:
        if not self._gateway_task or self._gateway_task.done():
            self._gateway_task = asyncio.create_task(self._gateway_loop())

    async def friends(self) -> list[dict]:
        self._start_gateway()
        if not self._ready:
            raise RpcError("Connecting to Fluxer…")
        rows = []
        for uid, user in self._relationships.items():
            avatar = user.get("avatar") or ""
            url = f"{MEDIA}/avatars/{uid}/{avatar}.png" if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", avatar) else ""
            rows.append(friend(self.id, uid, user.get("global_name") or user.get("username") or "",
                               state=self._presence.get(uid, "offline"), avatar=url, can_chat=True))
        return rows

    async def _gateway_loop(self) -> None:
        delay = 2
        while self.signed_in():
            try:
                async with self._connect(GATEWAY, max_size=16 << 20, max_queue=4, ping_interval=None,
                                         open_timeout=15, user_agent_header="Mudos") as ws:
                    await self._gateway_session(ws)
                    delay = 2
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - the transport reconnects after any connection failure
                code = getattr(getattr(err, "rcvd", None), "code", None)
                if code == 4004:
                    if self._session_id:
                        self._session_id, self._seq = "", None  # Resume can also fail with this code
                    else:
                        await self._forget_session()
                        return
                if code in (4007, 4009):
                    self._session_id, self._seq = "", None
                log.info("Fluxer Gateway disconnected (%s)", code or type(err).__name__)
            finally:
                self._ready = False
                self.social.changed()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _gateway_session(self, ws) -> None:
        hello = json.loads(await asyncio.wait_for(ws.recv(), 15))
        interval = float(hello["d"]["heartbeat_interval"]) / 1000
        if hello.get("op") != 10 or not 1 <= interval <= 45:
            raise ValueError("Invalid Fluxer Gateway hello")
        token = self._session["token"]
        if self._session_id and self._seq is not None:
            await ws.send(json.dumps({"op": 6, "d": {"token": token, "session_id": self._session_id, "seq": self._seq}}))
        else:
            await ws.send(json.dumps({"op": 2, "d": {"token": token,
                "properties": {"os": "Linux", "browser": "Mudos", "device": "console"}}}))
        # A quiet connection still sends ACKs. Wait for the heartbeat deadline
        # while reading messages, so a missed ACK forces a clean reconnect.
        next_heartbeat = time.monotonic()
        awaiting_ack = False
        while True:
            now = time.monotonic()
            if now >= next_heartbeat:
                if awaiting_ack:
                    raise TimeoutError("Fluxer heartbeat was not acknowledged")
                await ws.send(json.dumps({"op": 1, "d": self._seq}))
                awaiting_ack = True
                next_heartbeat = now + interval
            try:
                payload = json.loads(await asyncio.wait_for(ws.recv(), max(0.01, next_heartbeat - time.monotonic())))
            except TimeoutError:
                continue
            op = payload.get("op")
            if op == 11:
                awaiting_ack = False
            elif op == 7:
                return
            elif op == 9:
                self._session_id, self._seq = "", None
                return
            elif op == 0:
                self._seq = payload["s"]
                self._dispatch(payload.get("t", ""), payload.get("d") or {})

    def _relationship(self, data: dict, users: dict | None = None) -> None:
        uid = str(data.get("id") or "")
        if not uid.isdecimal():
            return
        if data.get("type") == 1:
            user = data.get("user") or (users or {}).get(uid) or self._relationships.get(uid) or {}
            self._relationships[uid] = {**user, "global_name": data.get("nickname") or user.get("global_name")}
        else:
            self._relationships.pop(uid, None)
            self._presence.pop(uid, None)

    def _channel(self, data: dict) -> None:
        cid = str(data.get("id") or "")
        recipients = data.get("recipients") or []
        if data.get("type") == 1 and cid.isdecimal() and len(recipients) == 1:
            fid = str(recipients[0].get("id") or "")
            if fid.isdecimal():
                self._channels[cid] = fid

    def _dispatch(self, event: str, data: dict) -> None:
        if event == "READY":
            self._session_id = data["session_id"]
            self._relationships.clear()
            self._presence.clear()
            self._channels.clear()
            users = {str(u["id"]): u for u in data.get("users") or []}
            for row in data.get("relationships") or []:
                self._relationship(row, users)
            for row in data.get("presences") or []:
                uid = str(row["user"]["id"])
                if uid in self._relationships:
                    self._presence[uid] = STATES.get(row.get("status"), "offline")
            for row in data.get("private_channels") or []:
                self._channel(row)
            user = data.get("user") or {}
            name = user.get("global_name") or user.get("username") or ""
            if name and name != self._session.get("name"):
                try:
                    self._save_session({**self._session, "name": name})
                except OSError:
                    log.warning("Fluxer account name could not be saved")
            self._ready = True
        elif event == "RESUMED":
            self._ready = True
        elif event in ("RELATIONSHIP_ADD", "RELATIONSHIP_UPDATE"):
            self._relationship(data)
        elif event == "RELATIONSHIP_REMOVE":
            self._relationships.pop(str(data.get("id")), None)
            self._presence.pop(str(data.get("id")), None)
        elif event == "PRESENCE_UPDATE":
            uid = str(data.get("user", {}).get("id") or "")
            if uid in self._relationships:
                self._presence[uid] = STATES.get(data.get("status"), "offline")
        elif event in ("CHANNEL_CREATE", "CHANNEL_UPDATE"):
            self._channel(data)
            return
        elif event == "CHANNEL_DELETE":
            self._channels.pop(str(data.get("id")), None)
            return
        elif event in ("MESSAGE_CREATE", "TYPING_START"):
            fid = self._channels.get(str(data.get("channel_id")), "")
            if fid in self._relationships:
                if event == "MESSAGE_CREATE":
                    message = self._message(data)
                    if message:
                        self.social.incoming(self.id, fid, message, live=True)
                elif str(data.get("user_id")) == fid:
                    self.ctx.rpc.notify("social.typing", {"key": f"{self.id}:{fid}"})
            return
        else:
            return
        self.social.changed()

    def _message(self, data: dict) -> dict | None:
        text = data.get("content") or ("Attachment" if data.get("attachments") else "")
        if not text:
            return None
        return {"id": str(data.get("id") or ""), "text": text, "time": _time(data.get("timestamp")),
                "mine": str(data.get("author", {}).get("id")) == self._session.get("id")}

    def _dm(self, fid: str) -> str:
        if fid not in self._relationships:
            raise RpcError("This Fluxer friend is no longer available.")
        return next((cid for cid, user in self._channels.items() if user == fid), "")

    async def history(self, fid: str, limit: int = 50) -> History:
        channel = self._dm(fid)
        rows: list[dict] = []
        while channel and len(rows) < limit:       # a hundred at a time, newest first
            step = min(100, limit - len(rows))
            before = f"&before={rows[-1]['id']}" if rows else ""
            page = await self._call("GET", f"/channels/{channel}/messages?limit={step}{before}") or []
            rows += page
            if len(page) < step:
                return History((msg for row in rows if (msg := self._message(row))))
        return History((msg for row in rows if (msg := self._message(row))), more=bool(rows))

    async def send(self, fid: str, text: str) -> None:
        channel = self._dm(fid)
        if not channel:
            data = await self._call("POST", "/users/@me/channels", {"recipient_id": fid})
            channel = str(data.get("id") or "")
            if not channel.isdecimal():
                raise RpcError("Fluxer did not return a direct message channel.")
            self._channels[channel] = fid
        await self._call("POST", f"/channels/{channel}/messages", {"content": text})
