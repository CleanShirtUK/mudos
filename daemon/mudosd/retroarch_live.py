"""The private settings channel of Mudos's RetroArch build."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

EXE = Path("/usr/lib/mudos/bin/retroarch-mudos")
log = logging.getLogger("mudosd.retroarch")


class SettingsPipe:
    def __init__(self, process: asyncio.subprocess.Process):
        self.process = process
        self.reply: tuple[str, asyncio.Future[bool]] | None = None
        self.reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        stream = self.process.stdout
        assert stream is not None
        try:
            while True:
                try:
                    line = await stream.readline()
                except ValueError:
                    # A core can print a log line larger than the stream limit.
                    continue
                if not line:
                    break
                text = line.decode(errors="replace").rstrip()
                if text.startswith("MUDOS_SET "):
                    key, _, status = text.removeprefix("MUDOS_SET ").partition(" ")
                    if self.reply and self.reply[0] == key and not self.reply[1].done():
                        self.reply[1].set_result(status == "ok")
                elif text:
                    log.info("%s", text)
        except OSError as err:
            log.info("RetroArch settings pipe closed: %s", err)
        finally:
            if self.reply and not self.reply[1].done():
                self.reply[1].set_result(False)

    async def apply(self, key: str, value: str) -> bool:
        writer = self.process.stdin
        if not writer or writer.is_closing() or self.reader.done():
            return False
        reply = asyncio.get_running_loop().create_future()
        self.reply = key, reply
        try:
            writer.write(f"MUDOS_SET {key} {value}\n".encode())
            await asyncio.wait_for(writer.drain(), 2)
            return await asyncio.wait_for(reply, 2)
        except asyncio.TimeoutError as err:
            raise OSError("RetroArch did not acknowledge the setting") from err
        finally:
            self.reply = None
