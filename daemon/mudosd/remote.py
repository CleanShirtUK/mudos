"""Remote access: SSH into the console from a computer at home, and log bundles.

Off until the player turns it on (System › Remote access). The console has no
passwords, so a key is the only way in: keys arrive from a paired companion
device (the companion page's Remote access tab), never typed on the console.
They go to the console user's own ~/.ssh/authorized_keys, so remote access
grants exactly what the console user already has; nothing runs as root. The
console user is in the systemd-journal group (install.sh), so system logs,
coredumps and the previous boot's journal can be read over SSH.

Turning it on or off starts or stops sshd through mudos-helper (remote-on /
remote-off), which also limits SSH to keys and the home network.

"Save logs" writes one archive to Games/logs (the companion's Logs area):
this boot's and the previous boot's journals, the console's own logs and the
crash list, for a bug report when SSH is not wanted.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import re
import tarfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import procutil
from .companion import _lan_address
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.remote")

KEY_TYPES = ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
             "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com")
# One public key line, no options (command=, from=...): type, base64 blob, optional comment.
KEY_LINE = re.compile(r"^(?P<type>[a-z0-9@.-]+) (?P<blob>[A-Za-z0-9+/]+={0,3})(?: (?P<comment>[^\x00-\x1f]{0,200}))?$")
MAX_KEYS = 32
KEEP_LOG_BUNDLES = 5


def parse_key(text: str) -> tuple[str, str, str]:
    """(type, blob, comment) of one OpenSSH public key, or RpcError."""
    line = " ".join(str(text or "").split())
    match = KEY_LINE.match(line)
    if not match or match["type"] not in KEY_TYPES:
        raise RpcError("That is not an SSH public key. Paste one line from a .pub file, "
                       "such as ~/.ssh/id_ed25519.pub (never the private key).")
    try:
        raw = base64.b64decode(match["blob"], validate=True)
    except ValueError:
        raise RpcError("That SSH key is damaged: copy the whole line again.") from None
    # The blob starts with its own type name, length-prefixed.
    n = int.from_bytes(raw[:4], "big") if len(raw) >= 4 else 0
    if raw[4:4 + n].decode(errors="replace") != match["type"]:
        raise RpcError("That SSH key is damaged: copy the whole line again.")
    return match["type"], match["blob"], (match["comment"] or "").strip()


def fingerprint(blob: str) -> str:
    digest = hashlib.sha256(base64.b64decode(blob)).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


class RemoteAccess:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self._exporting = False

    @property
    def _keys_file(self) -> Path:
        return self.ctx.paths.home / ".ssh" / "authorized_keys"

    @property
    def logs_dir(self) -> Path:
        return self.ctx.paths.games / "logs"

    # ---- keys -----------------------------------------------------------------
    def _lines(self) -> list[str]:
        try:
            return self._keys_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []

    def _write(self, lines: list[str]) -> None:
        ssh = self._keys_file.parent
        ssh.mkdir(mode=0o700, exist_ok=True)
        ssh.chmod(0o700)
        tmp = ssh / ".authorized_keys.mudos"
        tmp.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(self._keys_file)

    def keys(self) -> list[dict]:
        out = []
        for line in self._lines():
            parts = line.split()
            # Lines with options (dev images' own keys may have none; anything
            # else written by hand) are listed by their key field.
            idx = next((i for i, p in enumerate(parts) if p in KEY_TYPES), -1)
            if idx < 0 or idx + 1 >= len(parts):
                continue
            try:
                fp = fingerprint(parts[idx + 1])
            except ValueError:
                continue
            out.append({"id": fp, "type": parts[idx], "name": " ".join(parts[idx + 2:]) or "Unnamed key"})
        return out

    def add_key(self, text: str, device: str = "") -> dict:
        kind, blob, comment = parse_key(text)
        fp = fingerprint(blob)
        if any(k["id"] == fp for k in self.keys()):
            return self.status_now()
        if len(self.keys()) >= MAX_KEYS:
            raise RpcError("The console already has the most keys it keeps: remove one first.")
        name = comment or (f"Key from {device}" if device else "Unnamed key")
        self._write(self._lines() + [f"{kind} {blob} {name}"])
        log.info("remote access: SSH key %s added (%s)", fp, name)
        self.ctx.rpc.notify("remote.keyAdded", {"name": name})
        return self._push()

    def rpc_remove_key(self, key_id: str) -> dict:
        kept = []
        for line in self._lines():
            parts = line.split()
            idx = next((i for i, p in enumerate(parts) if p in KEY_TYPES), -1)
            try:
                if idx >= 0 and idx + 1 < len(parts) and fingerprint(parts[idx + 1]) == key_id:
                    continue
            except ValueError:
                pass
            kept.append(line)
        self._write(kept)
        log.info("remote access: SSH key %s removed", key_id)
        return self._push()

    # ---- on / off -------------------------------------------------------------
    async def _sshd_active(self) -> bool:
        proc = await asyncio.create_subprocess_exec("systemctl", "is-active", "--quiet", "sshd.service")
        return await proc.wait() == 0

    def status_now(self, enabled: bool | None = None) -> dict:
        address = _lan_address()
        user = self.ctx.paths.home.name or "mudos"
        return {"enabled": bool(enabled), "keys": self.keys(), "address": address, "user": user,
                "command": f"ssh {user}@{address}" if address else "",
                "logs": self._bundles()}

    async def rpc_status(self) -> dict:
        return self.status_now(await self._sshd_active())

    def _push(self) -> dict:
        async def push() -> None:
            self.ctx.rpc.notify("remote.changed", await self.rpc_status())
        asyncio.get_running_loop().create_task(push())
        return self.status_now()

    async def rpc_set_enabled(self, enabled: bool) -> dict:
        try:
            await procutil.run_helper("remote-on" if enabled else "remote-off", timeout=60)
        except procutil.CommandError as err:
            raise RpcError(f"Could not turn remote access {'on' if enabled else 'off'}: {err}") from err
        log.info("remote access %s", "on" if enabled else "off")
        status = await self.rpc_status()
        self.ctx.rpc.notify("remote.changed", status)
        return status

    # ---- logs -----------------------------------------------------------------
    def _bundles(self) -> list[dict]:
        try:
            files = sorted(self.logs_dir.glob("mudos-logs-*.tar.gz"), reverse=True)
        except OSError:
            return []
        return [{"name": p.name, "size": p.stat().st_size} for p in files]

    async def rpc_export_logs(self) -> dict:
        if self._exporting:
            raise RpcError("Already saving logs.")
        self._exporting = True
        try:
            name = time.strftime("mudos-logs-%Y%m%d-%H%M%S.tar.gz")
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            parts: list[tuple[str, list[str]]] = [
                ("journal-this-boot.txt", ["journalctl", "-b", "0", "--no-pager", "-o", "short-precise"]),
                ("journal-previous-boot.txt", ["journalctl", "-b", "-1", "--no-pager", "-o", "short-precise"]),
                ("kernel-this-boot.txt", ["journalctl", "-k", "-b", "0", "--no-pager", "-o", "short-precise"]),
                ("kernel-previous-boot.txt", ["journalctl", "-k", "-b", "-1", "--no-pager", "-o", "short-precise"]),
                ("boots.txt", ["journalctl", "--list-boots", "--no-pager"]),
                ("crashes.txt", ["coredumpctl", "list", "--no-pager"]),
                ("failed-units.txt", ["systemctl", "--failed", "--no-pager"]),
                ("sensors.txt", ["sensors"]),
                ("system.txt", ["uname", "-a"]),
            ]
            outputs = await asyncio.gather(*(_capture(argv) for _, argv in parts))
            path = self.logs_dir / name
            await asyncio.to_thread(_write_bundle, path, list(zip((n for n, _ in parts), outputs)))
            for old in sorted(self.logs_dir.glob("mudos-logs-*.tar.gz"), reverse=True)[KEEP_LOG_BUNDLES:]:
                old.unlink(missing_ok=True)
            log.info("logs saved to %s", path)
            status = await self.rpc_status()
            self.ctx.rpc.notify("remote.changed", status)
            return {**status, "saved": name}
        finally:
            self._exporting = False


async def _capture(argv: list[str]) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(proc.communicate(), 60)
        return out
    except FileNotFoundError:
        return f"{argv[0]}: not installed\n".encode()
    except asyncio.TimeoutError:
        return f"{' '.join(argv)}: timed out\n".encode()


def _write_bundle(path: Path, files: list[tuple[str, bytes]]) -> None:
    tmp = path.with_name("." + path.name)
    stamp = time.time()
    with tarfile.open(tmp, "w:gz") as tar:
        folder = path.name.removesuffix(".tar.gz")
        for name, data in files:
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size, info.mtime, info.mode = len(data), stamp, 0o644
            tar.addfile(info, io.BytesIO(data))
    tmp.replace(path)
