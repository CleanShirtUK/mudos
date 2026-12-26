"""Newline-delimited JSON-RPC 2.0 over a Unix socket, with push notifications."""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import json
import logging
import os
import re
import socket
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from .redact import redact

log = logging.getLogger("mudosd.rpc")

Handler = Callable[..., Awaitable[Any] | Any]

CONSOLE_SHELL_EXES = frozenset({
    "/usr/bin/mudos-shell",
    "/usr/bin/mudos-shell (deleted)",
    "/usr/lib/mudos/mudos-recovery",
    "/usr/lib/mudos/mudos-recovery (deleted)",
})
CONSOLE_UNITS = ("mudos-session.service", "mudos-recovery.service")
_ISOLATED_CGROUP_RE = re.compile(
    r"/(?:mudos-game-[^/]+\.scope|app-flatpak-[^/]+\.scope|mudos-aurelia\.service|app-steam[^/]*\.scope|(?:mudos-)?sunshine[^/]*\.service)(?:/|$)"
)


@dataclass(frozen=True)
class PeerInfo:
    pid: int
    uid: int
    gid: int
    cgroup: str
    exe: str


current_peer: contextvars.ContextVar[PeerInfo | None] = contextvars.ContextVar("mudosd_rpc_peer", default=None)


def is_isolated_cgroup(cgroup: str) -> bool:
    """Return True for game, launcher, Flatpak, Steam, or streaming cgroups."""
    for line in cgroup.splitlines():
        path = line[3:] if line.startswith("0::") else line.split(":", 2)[-1]
        if _ISOLATED_CGROUP_RE.search(path):
            return True
    return False


def _run_props(argv: list[str]) -> dict[str, str]:
    result = subprocess.run(argv, capture_output=True, text=True, check=True, timeout=2)
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def _is_console_session_scope(scope: str) -> bool:
    try:
        session = _run_props(["/usr/bin/loginctl", "show-session", scope[8:-6],
                              "-p", "Service", "-p", "Leader", "-p", "Scope"])
        if session.get("Service") != "mudos-session" or session.get("Scope") != scope:
            return False
        leader = session.get("Leader", "")
        if not leader.isdecimal() or int(leader) <= 1:
            return False
        return any(
            _run_props(["/usr/bin/systemctl", "show", unit, "-p", "MainPID"]).get("MainPID") == leader
            for unit in CONSOLE_UNITS
        )
    except (OSError, subprocess.SubprocessError):
        return False


def is_console_session_cgroup(cgroup: str, uid: int) -> bool:
    """Match the exact unified cgroup rules used by mudos-polkit-caller."""
    paths = [line[3:] for line in cgroup.splitlines() if line.startswith("0::")]
    if len(paths) != 1:
        return False
    path = paths[0]
    if path in {f"/system.slice/{unit}" for unit in CONSOLE_UNITS}:
        return True
    user = f"/user.slice/user-{uid}.slice/"
    if path.startswith(user):
        scope = path[len(user):]
        if re.fullmatch(r"session-[A-Za-z0-9]+\.scope", scope):
            return _is_console_session_scope(scope)
    return False


def is_console_shell_peer(peer: PeerInfo | None) -> bool:
    """True only for the console shell or recovery UI in a verified console session."""
    if peer is None or peer.pid <= 0:
        return False
    if peer.exe not in CONSOLE_SHELL_EXES:
        return False
    return is_console_session_cgroup(peer.cgroup, peer.uid)


def _read_cgroup(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _read_peer(writer: asyncio.StreamWriter) -> PeerInfo | None:
    sock = writer.get_extra_info("socket")
    if sock is None:
        return None
    try:
        raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, gid = struct.unpack("3i", raw)
    except OSError:
        return None
    if pid <= 0:
        return PeerInfo(pid=pid, uid=uid, gid=gid, cgroup="", exe="")
    cgroup = _read_cgroup(pid)
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        exe = ""
    return PeerInfo(pid=pid, uid=uid, gid=gid, cgroup=cgroup, exe=exe)


class RpcError(Exception):
    """An error reported to the caller. ``code`` follows JSON-RPC conventions."""

    def __init__(self, message: str, code: int = -32000, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class RpcServer:
    def __init__(self, path: Path, *, console_shell_only: bool = False,
                 shell_only_methods: frozenset[str] = frozenset(),
                 shell_only_predicates: dict[str, Callable[[dict[str, Any]], bool]] | None = None) -> None:
        self.path = path
        self.console_shell_only = console_shell_only
        self.require_confirm_tokens = console_shell_only
        self._shell_only_methods = shell_only_methods
        self._shell_only_predicates = shell_only_predicates or {}
        self._methods: dict[str, Handler] = {}
        self._clients: set[asyncio.StreamWriter] = set()
        self._peers: dict[asyncio.StreamWriter, PeerInfo | None] = {}
        self._server: asyncio.base_events.Server | None = None

    def register(self, name: str, handler: Handler) -> None:
        if name in self._methods:
            raise ValueError(f"method registered twice: {name}")
        self._methods[name] = handler

    def register_object(self, prefix: str, obj: object) -> None:
        """Register every public ``rpc_<name>`` method of ``obj`` as ``prefix.<name>``."""
        for attr in dir(obj):
            if attr.startswith("rpc_"):
                camel = _camel(attr[4:])
                self.register(f"{prefix}.{camel}", getattr(obj, attr))

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        self._server = await asyncio.start_unix_server(self._serve, path=str(self.path),
                                                       limit=8 * 1024 * 1024)
        os.chmod(self.path, 0o600)
        log.info("listening on %s (%d methods)", self.path, len(self._methods))

    async def close(self) -> None:
        """Stop listening and hang up on clients: wait_closed() waits for every
        connection to end, and the shell never hangs up by itself."""
        if self._server:
            self._server.close()
            for writer in list(self._clients):
                writer.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2)
            except asyncio.TimeoutError:
                log.warning("clients still connected at shutdown")

    def has_clients(self) -> bool:
        return bool(self._clients)

    def _refresh_peer(self, writer: asyncio.StreamWriter) -> tuple[bool, PeerInfo | None]:
        """Re-check a connected peer's cgroup, closing the writer on failure."""
        peer = self._peers.get(writer)
        if peer is not None and peer.pid > 0:
            fresh_cgroup = _read_cgroup(peer.pid)
            if (self.console_shell_only and not fresh_cgroup) or is_isolated_cgroup(fresh_cgroup):
                log.warning("closing rpc connection after cgroup change or read failure (pid=%s)", peer.pid)
                self._clients.discard(writer)
                self._peers.pop(writer, None)
                writer.close()
                return False, None
            peer = PeerInfo(peer.pid, peer.uid, peer.gid, fresh_cgroup, peer.exe)
            self._peers[writer] = peer
            return True, peer
        if self.console_shell_only:
            self._clients.discard(writer)
            self._peers.pop(writer, None)
            writer.close()
            return False, None
        return True, peer

    def notify(self, method: str, params: Any = None) -> None:
        """Push a notification to every connected client. Never blocks.
        Safe from worker threads (a download reporting progress): the write
        happens on the event loop."""
        loop = getattr(self, "_loop", None)
        if loop is not None and not loop.is_closed():
            try:
                running = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is not loop:
                loop.call_soon_threadsafe(self.notify, method, params)
                return
        if not self._clients:
            return
        line = _encode({"jsonrpc": "2.0", "method": method, "params": params})
        for writer in list(self._clients):
            if writer.is_closing():
                self._clients.discard(writer)
                self._peers.pop(writer, None)
                continue
            ok, _peer = self._refresh_peer(writer)
            if not ok:
                continue
            writer.write(line)

    def _requires_console_shell(self, method: str, params: Any) -> bool:
        if not self.console_shell_only:
            return False
        if method in self._shell_only_methods:
            return True
        pred = self._shell_only_predicates.get(method)
        if pred is not None:
            return bool(pred(params if isinstance(params, dict) else {}))
        return False

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = _read_peer(writer)
        if self.console_shell_only and (peer is None or peer.pid <= 0 or not peer.cgroup):
            log.warning("rejected rpc connection with missing peer credentials or cgroup")
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            return
        if peer is not None and is_isolated_cgroup(peer.cgroup):
            log.warning("rejected rpc connection from isolated cgroup (pid=%s)", peer.pid)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
            return
        self._clients.add(writer)
        self._peers[writer] = peer
        log.info("client connected (%d)", len(self._clients))
        try:
            while line := await reader.readline():
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    writer.write(_encode(_error(None, -32700, "parse error")))
                    continue
                if not isinstance(message, dict):
                    writer.write(_encode(_error(None, -32600, "invalid request")))
                    continue
                # Handle each request concurrently: a slow call (an install
                # listing, a sign-in) must not hold up the UI's other calls.
                asyncio.create_task(self._dispatch(message, writer))
        except (ConnectionResetError, BrokenPipeError):
            pass
        finally:
            self._clients.discard(writer)
            self._peers.pop(writer, None)
            writer.close()
            log.info("client disconnected (%d)", len(self._clients))

    async def _dispatch(self, message: dict, writer: asyncio.StreamWriter) -> None:
        request_id = message.get("id")
        method = message.get("method")
        handler = self._methods.get(method) if isinstance(method, str) else None
        ok, peer = self._refresh_peer(writer)
        if not ok:
            return
        if handler is None:
            reply = _error(request_id, -32601, f"unknown method: {method}")
        else:
            params = message.get("params") or {}
            if isinstance(params, dict):
                params = {_snake(k): v for k, v in params.items()}
            if self._requires_console_shell(method, params) and not is_console_shell_peer(peer):
                log.warning("denied %s to non-shell peer (pid=%s exe=%s)",
                            method, peer.pid if peer else None, peer.exe if peer else "")
                reply = _error(request_id, 403, "This action is only allowed from the console interface.")
            else:
                tok = current_peer.set(peer)
                try:
                    result = handler(**params) if isinstance(params, dict) else handler(*params)
                    if inspect.isawaitable(result):
                        result = await result
                    reply = {"jsonrpc": "2.0", "id": request_id, "result": result}
                except RpcError as error:
                    reply = _error(request_id, error.code, str(error), error.data)
                except TypeError as error:
                    log.warning("bad params for %s: %s", method, error)
                    reply = _error(request_id, -32602, f"invalid params: {error}")
                except Exception as error:  # noqa: BLE001 - report, never crash the daemon
                    log.exception("%s failed", method)
                    reply = _error(request_id, -32000, str(error) or type(error).__name__)
                finally:
                    current_peer.reset(tok)
        if request_id is not None and not writer.is_closing():
            writer.write(_encode(reply))


def _error(request_id: Any, code: int, message: str, data: Any = None) -> dict:
    error = {"code": code, "message": redact(message)}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _encode(message: dict) -> bytes:
    return (json.dumps(message, separators=(",", ":"), default=str) + "\n").encode()


def _snake(camel: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", camel).lower()


def _camel(snake: str) -> str:
    head, *rest = snake.split("_")
    return head + "".join(part.title() for part in rest)
