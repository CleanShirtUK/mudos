"""Remote access: SSH into the console from a computer at home, and log bundles.

Off until the player turns it on (System › Remote access). The console has no
passwords, so a key is the only way in: keys arrive from a paired companion
device (the companion page's Remote access tab) and require approval on the console.
They go to the console user's own ~/.ssh/authorized_keys, so remote access
grants exactly what the console user already has; nothing runs as root. The
console user is in the systemd-journal group (install.sh), so system logs,
coredumps and the previous boot's journal can be read over SSH.

Turning it on or off starts or stops sshd through mudos-helper (remote-on /
remote-off), which also limits SSH to keys and the home network.

"Save logs" writes one archive to Games/logs (the companion's Logs area):
this boot's and the previous boot's journals, the console's own logs and the
crash list, for a bug report when SSH is not wanted. Codes, tokens, e-mail
addresses and account names are taken out (redact.py).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import re
import secrets
import tarfile
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING

from . import procutil
from .companion import _lan_address
from .redact import redact
from .rpc import RpcError
from .updates import RELEASE

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.remote")

KEY_TYPES = ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521",
             "sk-ssh-ed25519@openssh.com", "sk-ecdsa-sha2-nistp256@openssh.com")
# One public key line, no options (command=, from=...): type, base64 blob, optional comment.
KEY_LINE = re.compile(r"^(?P<type>[a-z0-9@.-]+) (?P<blob>[A-Za-z0-9+/]+={0,3})(?: (?P<comment>[^\x00-\x1f]{0,200}))?$")
MAX_KEYS = 32
MAX_PENDING_KEYS = 8
KEY_REQUEST_TTL = 120
MAX_RECENT_REQUESTS = 32
KEEP_LOG_BUNDLES = 5


def parse_key(text: str) -> tuple[str, str, str]:
    """(type, blob, comment) of one OpenSSH public key, or RpcError."""
    if len(text or "") > 16384:
        raise RpcError("That SSH public key is too long.")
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


class RemoteAccessDisabled(RpcError):
    """SSH is unavailable, so no key may be requested or approved."""


class KeysUnreadable(RpcError):
    """The keys file is there but cannot be read: never the same as no keys."""


class RemoteAccess:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self._exporting = False
        self._lock = asyncio.Lock()
        self._pending: dict[str, dict] = {}
        self._recent: deque[dict] = deque(maxlen=MAX_RECENT_REQUESTS)
        self._enabled = False

    @property
    def _keys_file(self) -> Path:
        return self.ctx.paths.home / ".ssh" / "authorized_keys"

    @property
    def logs_dir(self) -> Path:
        return self.ctx.paths.games / "logs"

    # ---- keys -----------------------------------------------------------------
    def _lines(self) -> list[str]:
        try:
            # surrogateescape: what is not UTF-8 is written back as it was.
            return self._keys_file.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
        except FileNotFoundError:
            return []
        except OSError as err:
            raise KeysUnreadable(f"The console's SSH keys could not be read: {err.strerror or err}.") from err

    def _write(self, lines: list[str]) -> None:
        ssh = self._keys_file.parent
        ssh.mkdir(mode=0o700, exist_ok=True)
        ssh.chmod(0o700)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", errors="surrogateescape", dir=ssh,
                                         delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write("".join(line + "\n" for line in lines))
                stream.close()
                tmp.replace(self._keys_file)
            finally:
                tmp.unlink(missing_ok=True)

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
            out.append({"id": fp, "type": parts[idx], 
                        "name": " ".join(parts[idx + 2:]).encode("utf-8", "replace").decode() or "Unnamed key"})
        return out

    # Which paired device sent each key, so that removing the device can offer
    # to remove them too. Keys approved before 24 Dec 2026 have no device.
    def _key_devices(self) -> dict[str, str]:
        return dict(self.ctx.db.setting("remote.keyDevices", {}) or {})

    def _remember_keys(self, devices: dict[str, str]) -> None:
        """For the keys the console still has: one removed by hand is forgotten."""
        have = {k["id"] for k in self.keys()}
        self.ctx.db.set_setting("remote.keyDevices", {k: d for k, d in devices.items() if k in have})

    def device_keys(self, device_id: str) -> list[dict]:
        """The SSH keys a paired device sent that still open this console."""
        devices = self._key_devices()
        return [k for k in self.keys() if devices.get(k["id"]) == device_id]

    @staticmethod
    def _public(request: dict) -> dict:
        return {k: request[k] for k in ("id", "name", "deviceName", "type", "fingerprint", "expiresAt")}

    def _finish(self, request_id: str, state: str) -> None:
        request = self._pending.pop(request_id, None)
        if request is None:
            return
        request["timer"].cancel()
        self._recent.append({**self._public(request), "deviceId": request["deviceId"], "state": state})

    def _expire(self, request_id: str) -> None:
        if request_id in self._pending:
            self._finish(request_id, "expired")
            self.ctx.rpc.notify("remote.changed", self.status_now(self._enabled))

    def _expire_pending(self) -> None:
        for request_id, request in list(self._pending.items()):
            if request["deadline"] <= time.monotonic():
                self._finish(request_id, "expired")

    async def _require_enabled(self) -> None:
        if not await self._check_enabled():
            raise RemoteAccessDisabled("Turn on Remote access on the console before requesting an SSH key.")

    async def request_key(self, text: str, device_id: str, device_name: str) -> dict:
        async with self._lock:
            await self._require_enabled()
            self._expire_pending()
            kind, blob, comment = parse_key(text)
            fp = fingerprint(blob)
            keys = self.keys()
            if any(k["id"] == fp for k in keys):
                return {"requestState": "approved", "fingerprint": fp}
            if len(keys) >= MAX_KEYS:
                raise RpcError("The console already has the most keys it keeps: remove one first.")
            for request in self._pending.values():
                if request["fingerprint"] == fp:
                    if request["deviceId"] == device_id:
                        return {"requestId": request["id"], "requestState": "pending"}
                    raise RpcError("This key is already waiting for approval on the console.")
            if len(self._pending) >= MAX_PENDING_KEYS:
                raise RpcError("Too many SSH key requests. Wait for the console to review them.")

            request_id = secrets.token_urlsafe(18)
            name = comment or (f"Key from {device_name}" if device_name else "Unnamed key")
            timer = asyncio.get_running_loop().call_later(KEY_REQUEST_TTL, self._expire, request_id)
            request = {
                "id": request_id, "name": name, "deviceId": device_id, "deviceName": device_name,
                "type": kind, "blob": blob, "fingerprint": fp, "timer": timer,
                "deadline": time.monotonic() + KEY_REQUEST_TTL,
                "expiresAt": time.time() + KEY_REQUEST_TTL,
            }
            self._pending[request_id] = request
            self.ctx.rpc.notify("remote.keyRequest", self._public(request))
            self.ctx.rpc.notify("remote.changed", self.status_now(True))
            return {"requestId": request_id, "requestState": "pending"}

    def _pending_request(self, request_id: str) -> dict:
        self._expire_pending()
        request = self._pending.get(request_id)
        if request is None:
            raise RpcError("That SSH key request has expired or was already reviewed.")
        return request

    async def rpc_approve_key(self, request_id: str) -> dict:
        async with self._lock:
            await self._require_enabled()
            request = self._pending_request(request_id)
            keys = self.keys()
            if not any(k["id"] == request["fingerprint"] for k in keys):
                if len(keys) >= MAX_KEYS:
                    raise RpcError("The console already has the most keys it keeps: remove one first.")
                self._write(self._lines() + [f"{request['type']} {request['blob']} {request['name']}"])
                self._remember_keys({**self._key_devices(), request["fingerprint"]: request["deviceId"]})
                log.info("remote access: SSH key %s approved", request["fingerprint"])
                self.ctx.rpc.notify("remote.keyAdded", {"name": request["name"]})
            self._finish(request_id, "approved")
            return self._publish(True)

    async def rpc_reject_key(self, request_id: str) -> dict:
        async with self._lock:
            self._pending_request(request_id)
            self._finish(request_id, "rejected")
            return self._publish(await self._check_enabled())

    def device_requests(self, device_id: str) -> list[dict]:
        self._expire_pending()
        pending = [{**self._public(r), "state": "pending"} for r in self._pending.values()
                   if r["deviceId"] == device_id]
        recent = [{k: v for k, v in r.items() if k != "deviceId"} for r in self._recent
                  if r["deviceId"] == device_id]
        return recent + pending

    def revoke_device(self, device_id: str) -> None:
        for request_id, request in list(self._pending.items()):
            if request["deviceId"] == device_id:
                self._finish(request_id, "rejected")
        self.ctx.rpc.notify("remote.changed", self.status_now(self._enabled))

    def remove_keys(self, key_ids: set[str]) -> None:
        kept = []
        for line in self._lines():
            parts = line.split()
            idx = next((i for i, p in enumerate(parts) if p in KEY_TYPES), -1)
            try:
                if idx >= 0 and idx + 1 < len(parts) and fingerprint(parts[idx + 1]) in key_ids:
                    continue
            except ValueError:
                pass
            kept.append(line)
        self._write(kept)
        self._remember_keys(self._key_devices())
        for key_id in key_ids:
            log.info("remote access: SSH key %s removed", key_id)

    async def rpc_remove_key(self, key_id: str) -> dict:
        self.remove_keys({key_id})
        return self._publish(await self._check_enabled())

    # ---- on / off -------------------------------------------------------------
    async def _sshd_active(self) -> bool:
        proc = await asyncio.create_subprocess_exec("systemctl", "is-active", "--quiet", "sshd.service")
        return await proc.wait() == 0

    async def _check_enabled(self) -> bool:
        self._enabled = await self._sshd_active()
        if not self._enabled:
            for request_id in list(self._pending):
                self._finish(request_id, "rejected")
        return self._enabled

    def status_now(self, enabled: bool) -> dict:
        self._expire_pending()
        address = _lan_address()
        user = self.ctx.paths.home.name or "mudos"
        try:
            keys, trouble = self.keys(), ""
        except KeysUnreadable as err:       # the page still opens, and says so
            keys, trouble = [], str(err)
        return {"enabled": enabled, "keys": keys, "keysError": trouble, "address": address, "user": user,
                "command": f"ssh {user}@{address}" if address else "",
                "logs": self._bundles(), "pending": [self._public(r) for r in self._pending.values()]}

    async def rpc_status(self) -> dict:
        async with self._lock:
            return self.status_now(await self._check_enabled())

    def _publish(self, enabled: bool) -> dict:
        status = self.status_now(enabled)
        self.ctx.rpc.notify("remote.changed", status)
        return status

    def rpc_prepare_enable(self) -> dict:
        """Issue a single-use 60s confirmation token bound to the caller before enabling SSH."""
        from .rpc import current_peer
        now = time.monotonic()
        tokens = getattr(self, "_enable_tokens", None)
        if tokens is None:
            tokens = self._enable_tokens = {}
        for k, (exp, _pid) in list(tokens.items()):
            if exp <= now:
                tokens.pop(k, None)
        peer = current_peer.get()
        token = secrets.token_urlsafe(24)
        tokens[token] = (now + 60.0, peer.pid if peer else 0)
        return {"confirmToken": token, "expiresIn": 60}

    async def rpc_set_enabled(self, enabled: bool, confirm_token: str = "") -> dict:
        async with self._lock:
            if enabled and getattr(self.ctx.rpc, "require_confirm_tokens", False):
                from .rpc import current_peer
                tokens = getattr(self, "_enable_tokens", None) or {}
                entry = tokens.pop(confirm_token, None) if confirm_token else None
                peer = current_peer.get()
                peer_pid = peer.pid if peer else 0
                if not entry or entry[0] <= time.monotonic() or entry[1] != peer_pid:
                    raise RpcError("Confirmation required from the console before turning remote access on. If Mudos just updated, restart the console session and try again.", code=403)
            try:
                await procutil.run_helper("remote-on" if enabled else "remote-off", timeout=60)
            except procutil.CommandError as err:
                raise RpcError(f"Could not turn remote access {'on' if enabled else 'off'}: {err}") from err
            log.info("remote access %s", "on" if enabled else "off")
            return self._publish(await self._check_enabled())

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
                ("mudos-version.txt", ["cat", str(RELEASE)]),
            ]
            outputs = await asyncio.gather(*(_capture(argv) for _, argv in parts))
            path = self.logs_dir / name
            names = await self._account_names()
            await asyncio.to_thread(_write_bundle, path, list(zip((n for n, _ in parts), outputs)), names)
            for old in sorted(self.logs_dir.glob("mudos-logs-*.tar.gz"), reverse=True)[KEEP_LOG_BUNDLES:]:
                old.unlink(missing_ok=True)
            log.info("logs saved to %s", path)
            status = await self.rpc_status()
            self.ctx.rpc.notify("remote.changed", status)
            return {**status, "saved": name}
        finally:
            self._exporting = False


    async def _account_names(self) -> set[str]:
        """The player's names in the stores, for the bundle to leave out."""
        library = getattr(self.ctx, "library", None)
        providers = [p for p in getattr(library, "providers", {}).values() if p.needs_account]

        async def name(provider) -> str:
            account = await asyncio.wait_for(provider.account(), 5)
            return str((account or {}).get("name") or "")
        found = await asyncio.gather(*(name(p) for p in providers), return_exceptions=True)
        # A store with no name for the account answers with its own.
        own = {p.name.casefold() for p in providers} | {self.ctx.paths.home.name.casefold()}
        return {n for n in found if isinstance(n, str) and len(n) > 2
                and n.casefold() not in own and not n.endswith(" Account")}


# Who signed in, in a tool's own words. Works with no store in reach too.
_SIGNED_IN_AS = re.compile(
    r"(?i)(\b(?:logged|logging|signed|signing|log|sign)[ -]?(?:in|on) (?:as|for)(?: user| account)?:?\s+|\bsign-in approved for\s+)"
    r"(\"[^\"]*\"|'[^']*'|[^,;()\r\n]+?)(?=\s+(?:with|on|at|from|via|to|in|using)\b|[,;()\r\n]|\.?\s*$)")
_NAME_FIELD = re.compile(
    r"(?i)(\b(?:account[ _-]?name|user[ _-]?name|persona[ _-]?name|display[ _-]?name|name_?on_?platform|gamer[ _-]?tag)"
    r"[\"']?\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;}\"']+)")
# Where a known name is looked for: a name can be a common word ("kernel").
_SIGN_IN_TALK = re.compile(r"(?i)\b(?:log(?:ged|ging)?[ -]?(?:in|on)|sign(?:ed|ing)?[ -]?(?:in|on)|accounts?|users?|personas?|profiles?|friends?)\b")
_MAY_NAME = ("log", "sign", "account", "user", "persona", "profile", "friend", "name", "gamer")
_JOURNAL_HEAD = re.compile(r"\w{3} \d\d [\d:.]+ \S+ [^\s:]+: ")      # date, host and program: not the message


def _redact_file(data: bytes, names: set[str]) -> bytes:
    """A journal as it may leave the console: no sign-ins, no account names.
    Line by line, so a long one never holds the console up."""
    known = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")(?!\w)") \
        if names else None
    out = []
    for line in data.decode("utf-8", errors="replace").splitlines(keepends=True):
        line = redact(line)
        low = line.lower()
        if not any(word in low for word in _MAY_NAME):
            out.append(line)
            continue
        head = _JOURNAL_HEAD.match(line)
        start = head.end() if head else 0
        text = _NAME_FIELD.sub(r"\1<account>", _SIGNED_IN_AS.sub(r"\1<account>", line[start:]))
        if known and _SIGN_IN_TALK.search(text):
            text = known.sub("<account>", text)
        out.append(line[:start] + text)
    return "".join(out).encode()


async def _capture(argv: list[str]) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(proc.communicate(), 60)
        return out
    except FileNotFoundError:
        return f"{argv[0]}: not installed\n".encode()
    except TimeoutError:
        return f"{' '.join(argv)}: timed out\n".encode()


def _write_bundle(path: Path, files: list[tuple[str, bytes]], names: set[str] = frozenset()) -> None:
    tmp = path.with_name("." + path.name)
    stamp = time.time()
    with tarfile.open(tmp, "w:gz") as tar:
        folder = path.name.removesuffix(".tar.gz")
        for name, data in files:
            data = _redact_file(data, names)
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size, info.mtime, info.mode = len(data), stamp, 0o644
            tar.addfile(info, io.BytesIO(data))
    tmp.replace(path)
