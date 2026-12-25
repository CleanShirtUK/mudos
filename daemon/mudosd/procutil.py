"""Subprocess helpers: run CLIs, stream their progress, never block the loop."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from .redact import redact

log = logging.getLogger("mudosd.proc")

PERCENT = re.compile(rb"(\d{1,3}(?:\.\d+)?)\s?%")


class CommandError(Exception):
    def __init__(self, argv: Sequence[str], code: int, output: str, *, message_lines: int = 4) -> None:
        # A tool can answer with what it was given, or with a whole request:
        # this ends in the journal and on the screen.
        output = redact(output)
        tail = "\n".join(output.strip().splitlines()[-message_lines:])
        super().__init__(f"{os.path.basename(argv[0])} failed ({code}): {tail}")
        self.code = code
        self.output = output


async def run(argv: Sequence[str], *, env: dict | None = None, cwd: str | None = None,
              input: bytes | None = None, timeout: float | None = None, said: list[str] | None = None) -> str:
    """Run a command to completion; return stdout; raise CommandError with stderr.
    ``said`` is given what it logged (stderr) as well."""
    proc = await asyncio.create_subprocess_exec(
        *argv, env=_env(env), cwd=cwd,
        stdin=asyncio.subprocess.PIPE if input is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(input), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise CommandError(argv, -1, "timed out") from None
    except asyncio.CancelledError:
        proc.terminate()
        await proc.wait()
        raise
    if proc.returncode != 0:
        raise CommandError(argv, proc.returncode, (err or out).decode(errors="replace"))
    if said is not None:
        said.append(err.decode(errors="replace"))
    return out.decode(errors="replace")


async def run_json(argv: Sequence[str], **kwargs) -> object:
    return json.loads(await run(argv, **kwargs))


async def stream(argv: Sequence[str], on_line: Callable[[str], None], *,
                 env: dict | None = None, cwd: str | None = None) -> None:
    """Run a command, calling ``on_line`` for every line or carriage-return update
    on stdout+stderr. Cancelling the task terminates the command."""
    proc = await asyncio.create_subprocess_exec(
        *argv, env=_env(env), cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    assert proc.stdout is not None
    tail: list[str] = []
    buffer = b""
    try:
        while chunk := await proc.stdout.read(4096):
            buffer += chunk
            *lines, buffer = re.split(rb"[\r\n]", buffer)
            for raw in lines:
                if line := raw.decode(errors="replace").strip():
                    tail = (tail + [line])[-20:]
                    on_line(line)
        code = await proc.wait()
    except asyncio.CancelledError:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 10)
        except TimeoutError:
            proc.kill()
        raise
    if code != 0:
        raise CommandError(argv, code, "\n".join(tail))


def percent(line: str) -> float | None:
    match = PERCENT.search(line.encode())
    if not match:
        return None
    value = float(match.group(1))
    return value / 100 if 0 <= value <= 100 else None


async def run_helper(action: str, timeout: float = 60.0) -> str:
    """Start the allow-listed root helper unit with systemd-escaped instance name.

    ``mudos-helper@.service`` passes ``%I`` (unescaped) to ``/usr/lib/mudos/mudos-helper``,
    so raw dashes (``-``) would become ``/`` and commas (``,``) would be rejected as
    invalid unit names unless escaped first with ``systemd-escape``.
    """
    unit = (await run(["systemd-escape", "--template=mudos-helper@.service", "--", action], timeout=5)).strip()
    argv = ["systemctl", "start", "--wait", unit]
    since = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f UTC")
    try:
        return await run(argv, timeout=timeout)
    except CommandError as err:
        # systemctl start --wait exits 1 for any failed job; fetch the unit's
        # actual ExecMainStatus so callers can distinguish helper exit codes (e.g. 5).
        unit_status = err.code
        try:
            status_out = await run(["systemctl", "show", "-p", "ExecMainStatus", "--value", unit], timeout=5)
            parsed = int(status_out.strip())
            if parsed > 0:
                unit_status = parsed
        except (CommandError, OSError, ValueError):
            pass
        # systemctl only reports that the job failed. The helper's diagnosis
        # is in its system unit journal; scope it to this invocation.
        try:
            journal = await run(["journalctl", "-u", unit, "-o", "cat", "--since", since,
                                 "-n", "20", "--no-pager"], timeout=5)
        except (CommandError, OSError):
            journal = ""
        if journal.strip() and journal.strip() != "-- No entries --":
            output = f"{err.output.strip()}\n{journal.strip()}"
            raise CommandError(argv, unit_status, output, message_lines=24) from err
        if unit_status != err.code:
            raise CommandError(argv, unit_status, err.output) from err
        raise


def _env(extra: dict | None) -> dict | None:
    if not extra:
        return None
    return {**os.environ, **extra}
