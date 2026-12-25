"""Newline-delimited JSON-RPC 2.0 over a Unix socket, with push notifications."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

from .redact import redact

log = logging.getLogger("mudosd.rpc")

Handler = Callable[..., Awaitable[Any] | Any]


class RpcError(Exception):
    """An error reported to the caller. ``code`` follows JSON-RPC conventions."""

    def __init__(self, message: str, code: int = -32000, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class RpcServer:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._methods: dict[str, Handler] = {}
        self._clients: set[asyncio.StreamWriter] = set()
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
                continue
            writer.write(line)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._clients.add(writer)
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
            writer.close()
            log.info("client disconnected (%d)", len(self._clients))

    async def _dispatch(self, message: dict, writer: asyncio.StreamWriter) -> None:
        request_id = message.get("id")
        method = message.get("method")
        handler = self._methods.get(method) if isinstance(method, str) else None
        if handler is None:
            reply = _error(request_id, -32601, f"unknown method: {method}")
        else:
            params = message.get("params") or {}
            if isinstance(params, dict):
                params = {_snake(k): v for k, v in params.items()}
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
