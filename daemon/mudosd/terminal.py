"""Isolated WebSocket PTY terminal for the Companion web page.

Implements RFC 6455 WebSocket framing over the Companion's existing asyncio
TCP server (no external dependencies) and attaches each session to a real PTY
(``pty.openpty`` + ``TIOCSCTTY`` so ``su - admin`` and ``sudo`` work).

Security invariants:
- The caller must already have passed Companion pairing, LAN-peer, same-origin
  ``Origin`` header, and Remote Access enabled checks before calling
  ``TerminalManager.handle_ws()``.
- When running inside ``mudosd.service``, each shell is ALWAYS spawned inside
  its own transient user scope (``mudos-terminal-<id>.scope``) via
  ``systemd-run --user --scope`` so ``mudos-polkit-caller`` does NOT trust it.
  If isolation is unavailable inside ``mudosd.service``, spawning fails closed.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import fcntl
import hashlib
import json
import logging
import os
import pty
import secrets
import shutil
import signal
import struct
import termios
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.terminal")

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_WS_PAYLOAD = 65536
MAX_SESSIONS = 4
PING_INTERVAL = 30.0
DEFAULT_COLS = 80
DEFAULT_ROWS = 24
OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


def _clamp_dim(value: object, low: int, high: int, default: int) -> int:
    try:
        n = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


def _set_winsize(fd: int, cols: int, rows: int) -> None:
    cols = _clamp_dim(cols, 20, 300, DEFAULT_COLS)
    rows = _clamp_dim(rows, 5, 120, DEFAULT_ROWS)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _in_mudosd_service() -> bool:
    """True when the daemon itself is running inside mudosd.service's cgroup."""
    try:
        for line in Path("/proc/self/cgroup").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("0::") and line.rstrip("/").endswith("/mudosd.service"):
                return True
    except OSError:
        return False
    return False


def _user_bus_available() -> bool:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime, "bus").exists()


def _build_shell_argv(scope_unit: str, account: str = "mudos") -> tuple[list[str], bool]:
    """Return ``(argv, scoped)``. Fails closed if inside mudosd.service without systemd-run."""
    if account == "admin":
        shell_argv = [shutil.which("su") or "/usr/bin/su", "-", "admin"]
    else:
        shell = "/bin/bash" if Path("/bin/bash").is_file() else (os.environ.get("SHELL") or "/bin/sh")
        shell_argv = [shell, "-l"] if shell.endswith("bash") else [shell]
    in_service = _in_mudosd_service()
    systemd_run = shutil.which("systemd-run")
    if systemd_run and _user_bus_available():
        return [
            systemd_run, "--user", "--scope", "--collect", "--quiet",
            f"--unit={scope_unit}", "--", *shell_argv,
        ], True
    if in_service:
        raise RuntimeError("Terminal cgroup isolation is unavailable (systemd-run/user bus missing).")
    return shell_argv, False


def _shell_env(ctx: Context) -> dict[str, str]:
    home = str(ctx.paths.home)
    user = ctx.paths.home.name or os.environ.get("USER") or "mudos"
    env = {
        "HOME": home,
        "USER": user,
        "LOGNAME": user,
        "SHELL": "/bin/bash" if Path("/bin/bash").is_file() else "/bin/sh",
        "TERM": "xterm-256color",
        "COLORTERM": "truecolor",
        "LANG": os.environ.get("LANG") or "en_US.UTF-8",
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/bin:/bin",
    }
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        env["XDG_RUNTIME_DIR"] = runtime
    return env


def accept_handshake(headers: dict[str, str], writer: asyncio.StreamWriter) -> bool:
    upgrade = headers.get("upgrade", "").lower()
    connection = headers.get("connection", "").lower()
    key = headers.get("sec-websocket-key", "").strip()
    if upgrade != "websocket" or "upgrade" not in connection or not key:
        return False
    accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
    response = (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept}\r\n"
        "X-Content-Type-Options: nosniff\r\n"
        "\r\n"
    )
    writer.write(response.encode("latin-1"))
    return True


def encode_frame(opcode: int, payload: bytes = b"") -> bytes:
    """Encode an unmasked server-to-client RFC 6455 frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


async def read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    """Read one complete RFC 6455 message (handling fragmentation)."""
    msg_opcode: int | None = None
    chunks: list[bytes] = []
    total = 0
    while True:
        try:
            head = await reader.readexactly(2)
        except (asyncio.IncompleteReadError, ConnectionError):
            return None
        b0, b1 = head[0], head[1]
        fin = bool(b0 & 0x80)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length = b1 & 0x7F
        if length == 126:
            length = struct.unpack("!H", await reader.readexactly(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", await reader.readexactly(8))[0]
        if length > MAX_WS_PAYLOAD or total + length > MAX_WS_PAYLOAD:
            raise ValueError("WebSocket frame too large")
        if not masked:
            raise ValueError("Client WebSocket frames must be masked")
        mask = await reader.readexactly(4)
        data = bytearray(await reader.readexactly(length)) if length else bytearray()
        for i in range(len(data)):
            data[i] ^= mask[i & 3]
        payload = bytes(data)

        # Control frames may appear between fragmented data frames.
        if opcode >= 0x8:
            return opcode, payload

        if opcode == OP_CONT:
            if msg_opcode is None:
                raise ValueError("Unexpected continuation frame")
        else:
            if msg_opcode is not None:
                raise ValueError("Interleaved data frame")
            msg_opcode = opcode
        chunks.append(payload)
        total += len(payload)
        if fin:
            return msg_opcode, b"".join(chunks)


def _close_payload(code: int, reason: str = "") -> bytes:
    raw = reason.encode("utf-8", errors="replace")[:120]
    return struct.pack("!H", code) + raw


@dataclass
class TerminalSession:
    session_id: str
    device_id: str
    scope_unit: str
    scoped: bool
    proc: asyncio.subprocess.Process
    master_fd: int
    writer: asyncio.StreamWriter
    closed: bool = False
    _closing: bool = field(default=False, repr=False)


class TerminalManager:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self._sessions: dict[str, TerminalSession] = {}

    @property
    def active_count(self) -> int:
        return len(self._sessions)

    async def handle_ws(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
        query: dict[str, list[str]],
        device_id: str,
    ) -> None:
        if len(self._sessions) >= MAX_SESSIONS:
            body = b"Too many terminal sessions open."
            writer.write(
                f"HTTP/1.1 429 Too Many Requests\r\nContent-Type: text/plain\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("latin-1") + body
            )
            await writer.drain()
            return

        account = (query.get("account") or ["mudos"])[0].strip().lower()
        if account not in ("mudos", "admin"):
            body = b"Choose either mudos or admin for the terminal account."
            writer.write(
                f"HTTP/1.1 400 Bad Request\r\nContent-Type: text/plain\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("latin-1") + body
            )
            await writer.drain()
            return

        if account == "admin":
            remote = getattr(self.ctx, "remote", None)
            if remote is not None and not remote.admin_state().get("passwordSet"):
                body = b"Set an admin password under Remote access first to log in as admin."
                writer.write(
                    f"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("latin-1") + body
                )
                await writer.drain()
                return

        if not accept_handshake(headers, writer):
            body = b"Expected a WebSocket upgrade request."
            writer.write(
                f"HTTP/1.1 400 Bad Request\r\nContent-Type: text/plain\r\n"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("latin-1") + body
            )
            await writer.drain()
            return
        await writer.drain()

        cols = _clamp_dim((query.get("cols") or [""])[0], 20, 300, DEFAULT_COLS)
        rows = _clamp_dim((query.get("rows") or [""])[0], 5, 120, DEFAULT_ROWS)
        sid = secrets.token_hex(6)
        scope_unit = f"mudos-terminal-{sid}.scope"

        try:
            argv, scoped = _build_shell_argv(scope_unit, account=account)
        except RuntimeError as err:
            log.error("terminal: refusing spawn: %s", err)
            writer.write(encode_frame(OP_CLOSE, _close_payload(4003, str(err))))
            await writer.drain()
            return

        master_fd, slave_fd = pty.openpty()
        try:
            _set_winsize(slave_fd, cols, rows)

            def _setup_ctty() -> None:
                os.setsid()
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)

            cwd = str(self.ctx.paths.home) if self.ctx.paths.home.is_dir() else "/"
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                cwd=cwd,
                env=_shell_env(self.ctx),
                preexec_fn=_setup_ctty,
                close_fds=True,
            )
        except Exception:
            os.close(master_fd)
            os.close(slave_fd)
            raise
        os.close(slave_fd)
        os.set_blocking(master_fd, False)

        session = TerminalSession(
            session_id=sid,
            device_id=device_id,
            scope_unit=scope_unit,
            scoped=scoped,
            proc=proc,
            master_fd=master_fd,
            writer=writer,
        )
        self._sessions[sid] = session
        loop = asyncio.get_running_loop()
        done_event = asyncio.Event()
        close_reason = "unknown"

        def _mark_done(why: str) -> None:
            nonlocal close_reason
            if close_reason == "unknown":
                close_reason = why
            done_event.set()

        def _on_pty_readable() -> None:
            if session.closed:
                return
            try:
                data = os.read(session.master_fd, 4096)
            except BlockingIOError:
                return
            except OSError:
                _mark_done("pty_error")
                return
            if not data:
                _mark_done("pty_eof")
                return
            if not session.writer.is_closing():
                try:
                    session.writer.write(encode_frame(OP_BINARY, data))
                except OSError:
                    _mark_done("ws_write_error")

        loop.add_reader(master_fd, _on_pty_readable)
        log.info("terminal: opened session %s (device=%s account=%s scoped=%s)", sid, device_id, account, scoped)

        async def _ws_reader() -> None:
            while not session.closed:
                try:
                    frame = await read_frame(reader)
                except (ValueError, asyncio.IncompleteReadError, ConnectionError) as err:
                    _mark_done(f"ws_error:{type(err).__name__}")
                    break
                if frame is None:
                    _mark_done("ws_eof")
                    break
                opcode, payload = frame
                if opcode == OP_CLOSE:
                    _mark_done("ws_close")
                    break
                if opcode == OP_PING:
                    if not writer.is_closing():
                        writer.write(encode_frame(OP_PONG, payload[:125]))
                        with contextlib.suppress(OSError):
                            await writer.drain()
                    continue
                if opcode == OP_PONG:
                    continue
                if opcode == OP_BINARY:
                    self._write_pty(session, payload)
                elif opcode == OP_TEXT:
                    self._handle_text(session, payload)
            _mark_done("ws_done")

        async def _pinger() -> None:
            while not session.closed:
                await asyncio.sleep(PING_INTERVAL)
                if session.closed or writer.is_closing():
                    break
                try:
                    writer.write(encode_frame(OP_PING, b""))
                    await writer.drain()
                except OSError:
                    _mark_done("ping_error")
                    break
            _mark_done("ping_done")

        async def _wait_proc() -> None:
            with contextlib.suppress(asyncio.CancelledError):
                rc = await proc.wait()
                _mark_done(f"proc_exit={rc}")

        tasks = [
            asyncio.create_task(_ws_reader()),
            asyncio.create_task(_pinger()),
            asyncio.create_task(_wait_proc()),
        ]
        try:
            await done_event.wait()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.close_session(sid, code=1000, reason="Session ended.", why=close_reason)

    def _write_pty(self, session: TerminalSession, data: bytes) -> None:
        if session.closed or not data:
            return
        try:
            os.write(session.master_fd, data)
        except OSError:
            pass

    def _handle_text(self, session: TerminalSession, payload: bytes) -> None:
        try:
            msg = json.loads(payload.decode("utf-8", errors="replace"))
        except ValueError:
            self._write_pty(session, payload)
            return
        if not isinstance(msg, dict):
            return
        mtype = msg.get("type")
        if mtype == "resize":
            try:
                _set_winsize(session.master_fd, msg.get("cols", DEFAULT_COLS), msg.get("rows", DEFAULT_ROWS))
            except OSError:
                pass
        elif mtype == "input":
            data = msg.get("data")
            if isinstance(data, str):
                self._write_pty(session, data.encode("utf-8", errors="replace"))

    async def close_session(self, sid: str, code: int = 1000, reason: str = "", why: str = "forced") -> None:
        session = self._sessions.pop(sid, None)
        if session is None or session._closing:
            return
        session._closing = True
        session.closed = True
        loop = asyncio.get_running_loop()
        with contextlib.suppress(Exception):
            loop.remove_reader(session.master_fd)
        with contextlib.suppress(OSError):
            os.close(session.master_fd)
        if not session.writer.is_closing():
            with contextlib.suppress(OSError):
                session.writer.write(encode_frame(OP_CLOSE, _close_payload(code, reason)))
                await asyncio.wait_for(session.writer.drain(), 1.0)
            with contextlib.suppress(OSError):
                session.writer.close()
        await self._terminate_proc(session)
        log.info("terminal: closed session %s (%s)", sid, why)

    async def _terminate_proc(self, session: TerminalSession) -> None:
        proc = session.proc
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGHUP)
            try:
                await asyncio.wait_for(proc.wait(), 1.0)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGKILL)
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), 1.0)
        if session.scoped:
            with contextlib.suppress(OSError, TimeoutError):
                stop = await asyncio.create_subprocess_exec(
                    "systemctl", "--user", "stop", session.scope_unit,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await asyncio.wait_for(stop.wait(), 3.0)

    async def close_all(self, reason: str = "Remote access was turned off.") -> None:
        sids = list(self._sessions)
        if sids:
            await asyncio.gather(*(self.close_session(sid, code=4001, reason=reason) for sid in sids))

    def close_for_device(self, device_id: str, reason: str = "Device was removed.") -> None:
        sids = [sid for sid, s in self._sessions.items() if s.device_id == device_id]
        if not sids:
            return
        try:
            loop = asyncio.get_running_loop()
            for sid in sids:
                loop.create_task(self.close_session(sid, code=4001, reason=reason))
        except RuntimeError:
            pass
