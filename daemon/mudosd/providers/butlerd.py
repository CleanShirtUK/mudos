"""One private butler daemon, one authenticated TCP connection per conversation."""

import asyncio
import ipaddress
import json
import os
from pathlib import Path

from .base import ProviderError


class RpcError(ProviderError):
    def __init__(self, code):
        self.code = code
        # The error body can contain credentials, including download keys.
        super().__init__("Butler could not finish. Try again.")


async def _drain(stream):
    while await stream.read(65536):
        pass


class Butler:
    def __init__(self, exe: Path, database: Path, low_power=False):
        self.exe = exe
        self.database = database
        self.low_power = low_power
        self._lock = asyncio.Lock()
        self._process = None
        self._stdout = None
        self._writers = set()

    async def _start(self):
        self.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._process = await asyncio.create_subprocess_exec(
            str(self.exe), "daemon", "--json", "--transport", "tcp", "--keep-alive",
            "--dbpath", str(self.database), "--destiny-pid", str(os.getpid()),
            "--address", "https://itch.io", "--user-agent", "Mudos/1",
            *(["--low-power"] if self.low_power else []),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        stream = self._process.stdout
        while line := await stream.readline():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "butlerd/listen-notification":
                host, port = event["tcp"]["address"].rsplit(":", 1)
                address = ipaddress.ip_address(host.strip("[]"))
                if not address.is_loopback or not event["secret"]:
                    break
                self._endpoint = (str(address), int(port), event["secret"])
                self._stdout = asyncio.create_task(_drain(stream))
                return
        raise ProviderError("Butler could not start.")

    async def _stop(self):
        for writer in self._writers:
            writer.close()
        process = self._process
        if process and process.returncode is None:
            try:
                process.terminate()
                await asyncio.wait_for(process.wait(), 3)
            except TimeoutError:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass
        if self._stdout:
            await self._stdout
        self._process = self._stdout = None

    async def close(self):
        async with self._lock:
            await self._stop()

    async def _connect(self):
        async with self._lock:
            if not self._process or self._process.returncode is not None:
                try:
                    await asyncio.wait_for(self._start(), 10)
                except BaseException:
                    await self._stop()
                    raise
            host, port, secret = self._endpoint
            reader, writer = await asyncio.open_connection(host, port, limit=32 * 1024 * 1024)
            self._writers.add(writer)
            return reader, writer, secret

    async def call(self, method, params=None, *, notify=None, request=None, timeout=60):
        writer = None
        try:
            reader, writer, secret = await asyncio.wait_for(self._connect(), 15)
            auth = await asyncio.wait_for(
                _exchange(reader, writer, 1, "Meta.Authenticate", {"secret": secret}), 5)
            if auth.get("ok") is not True:
                raise ProviderError("Butler refused the connection.")
            return await asyncio.wait_for(
                _exchange(reader, writer, 2, method, params or {}, notify, request), timeout)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError):
            raise ProviderError("Lost contact with Butler. Try again.") from None
        finally:
            if writer:
                self._writers.discard(writer)
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass


async def _exchange(reader, writer, ident, method, params, notify=None, request=None):
    async def send(**fields):
        writer.write((json.dumps({"jsonrpc": "2.0", **fields}) + "\n").encode())
        await writer.drain()

    await send(id=ident, method=method, params=params)
    while line := await reader.readline():
        message = json.loads(line)
        if "method" not in message:
            if message["id"] != ident:
                continue
            if "error" in message:
                raise RpcError(message["error"].get("code"))
            return message["result"] or {}
        name, data = message["method"], message.get("params") or {}
        if "id" not in message:
            if notify:
                notify(name, data)
            continue
        result = await request(name, data) if request else None
        if result is None:
            await send(id=message["id"], error={"code": -32601, "message": "Unsupported request"})
        else:
            await send(id=message["id"], result=result)
    raise EOFError
