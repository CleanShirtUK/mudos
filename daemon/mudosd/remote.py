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
import json
import logging
import os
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
HASH_LINE = re.compile(r"^\$6\$[A-Za-z0-9./]{8,16}\$[A-Za-z0-9./]{86}$")
ADMIN_STATE = Path("/var/lib/mudos/admin-state.json")
ADMIN_USER = "admin"
ACCOUNTS = ("mudos", "admin")
MIN_ADMIN_PASSWORD = 8
MAX_ADMIN_PASSWORD = 128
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
        self.admin_state_file = ADMIN_STATE
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        self.admin_stage_dir = runtime / "mudos-admin-stage"

    @property
    def _keys_file(self) -> Path:
        return self.ctx.paths.home / ".ssh" / "authorized_keys"

    @property
    def logs_dir(self) -> Path:
        return self.ctx.paths.games / "logs"

    # ---- admin state & staging ------------------------------------------------
    def admin_state(self) -> dict:
        try:
            raw = json.loads(self.admin_state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"exists": False, "passwordSet": False, "keys": []}
        if not isinstance(raw, dict):
            return {"exists": False, "passwordSet": False, "keys": []}
        keys = [s for s in raw.get("keys", []) if isinstance(s, str) and s.strip()]
        return {
            "exists": bool(raw.get("exists")),
            "passwordSet": bool(raw.get("passwordSet")),
            "keys": keys,
        }

    def _admin_lines(self) -> list[str]:
        return self.admin_state()["keys"]

    def _parse_key_lines(self, lines: list[str], account: str | None = None) -> list[dict]:
        out = []
        for line in lines:
            parts = line.split()
            idx = next((i for i, p in enumerate(parts) if p in KEY_TYPES), -1)
            if idx < 0 or idx + 1 >= len(parts):
                continue
            try:
                fp = fingerprint(parts[idx + 1])
            except ValueError:
                continue
            entry = {
                "id": fp,
                "type": parts[idx],
                "name": " ".join(parts[idx + 2:]).encode("utf-8", "replace").decode() or "Unnamed key",
            }
            if account is not None:
                entry["account"] = account
            out.append(entry)
        return out

    def admin_keys(self) -> list[dict]:
        return self._parse_key_lines(self._admin_lines(), ADMIN_USER)

    def _write_stage(self, name: str, content: str) -> Path:
        stage = self.admin_stage_dir
        stage.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(stage, 0o700)
        target = stage / name
        target.unlink(missing_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(target, flags, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return target

    async def _sync_admin_keys(self, lines: list[str]) -> None:
        staged = self._write_stage("authorized_keys", "".join(line + "\n" for line in lines if line.strip()))
        try:
            await procutil.run_helper("admin-sync-keys", timeout=60)
        except procutil.CommandError as err:
            raise RpcError(f"Could not update admin SSH keys: {err}") from err
        finally:
            staged.unlink(missing_ok=True)

    async def _hash_password(self, password: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "openssl", "passwd", "-6", "-stdin",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, _err = await asyncio.wait_for(proc.communicate((password + "\n").encode("utf-8")), 10)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise RpcError("Could not hash the password in time.") from None
        if proc.returncode != 0:
            raise RpcError("Could not hash the admin password.")
        pw_hash = out.decode("ascii", errors="replace").strip()
        if not HASH_LINE.match(pw_hash):
            raise RpcError("Password hashing returned an unexpected format.")
        return pw_hash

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
        return self._parse_key_lines(self._lines())

    # Which paired device sent each key, so that removing the device can offer
    # to remove them too. Keys approved before 24 Dec 2026 have no device.
    # Admin keys are stored under "admin:<fingerprint>".
    def _key_devices(self) -> dict[str, str]:
        return dict(self.ctx.db.setting("remote.keyDevices", {}) or {})

    def _remember_keys(self, devices: dict[str, str]) -> None:
        """For the keys the console still has: one removed by hand is forgotten."""
        have = {k["id"] for k in self.keys()} | {f"admin:{k['id']}" for k in self.admin_keys()}
        self.ctx.db.set_setting("remote.keyDevices", {k: d for k, d in devices.items() if k in have})

    def device_keys(self, device_id: str) -> list[dict]:
        """The SSH keys a paired device sent that still open this console."""
        devices = self._key_devices()
        mudos_keys = [k for k in self.keys() if devices.get(k["id"]) == device_id]
        admin_keys = [k for k in self.admin_keys() if devices.get(f"admin:{k['id']}") == device_id]
        return mudos_keys + admin_keys

    @staticmethod
    def _public(request: dict) -> dict:
        keys = ("id", "kind", "account", "name", "deviceName", "type", "fingerprint", "expiresAt")
        return {k: request[k] for k in keys if k in request}

    def _finish(self, request_id: str, state: str) -> None:
        request = self._pending.pop(request_id, None)
        if request is None:
            return
        request["timer"].cancel()
        request.pop("_hash", None)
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

    async def request_key(self, text: str, device_id: str, device_name: str, account: str = "mudos") -> dict:
        account = str(account or "mudos").strip().lower()
        if account not in ACCOUNTS:
            raise RpcError("Choose either mudos or admin for the SSH key account.")
        async with self._lock:
            await self._require_enabled()
            self._expire_pending()
            kind, blob, comment = parse_key(text)
            fp = fingerprint(blob)
            keys = self.admin_keys() if account == ADMIN_USER else self.keys()
            if any(k["id"] == fp for k in keys):
                return {"requestState": "approved", "fingerprint": fp, "account": account}
            if len(keys) >= MAX_KEYS:
                raise RpcError("The console already has the most keys it keeps: remove one first.")
            for request in self._pending.values():
                if request.get("kind") == "sshKey" and request.get("account") == account and request["fingerprint"] == fp:
                    if request["deviceId"] == device_id:
                        return {"requestId": request["id"], "requestState": "pending", "account": account}
                    raise RpcError("This key is already waiting for approval on the console.")
            if len(self._pending) >= MAX_PENDING_KEYS:
                raise RpcError("Too many SSH key requests. Wait for the console to review them.")

            request_id = secrets.token_urlsafe(18)
            name = comment or (f"Key from {device_name}" if device_name else "Unnamed key")
            timer = asyncio.get_running_loop().call_later(KEY_REQUEST_TTL, self._expire, request_id)
            request = {
                "id": request_id, "kind": "sshKey", "account": account,
                "name": name, "deviceId": device_id, "deviceName": device_name,
                "type": kind, "blob": blob, "fingerprint": fp, "timer": timer,
                "deadline": time.monotonic() + KEY_REQUEST_TTL,
                "expiresAt": time.time() + KEY_REQUEST_TTL,
            }
            self._pending[request_id] = request
            self.ctx.rpc.notify("remote.keyRequest", self._public(request))
            self.ctx.rpc.notify("remote.changed", self.status_now(True))
            return {"requestId": request_id, "requestState": "pending", "account": account}

    async def request_admin_password(self, password: str, device_id: str, device_name: str) -> dict:
        if not isinstance(password, str):
            raise RpcError("Enter a password for the admin account.")
        if any(ch in password for ch in ("\x00", "\r", "\n")):
            raise RpcError("The password cannot contain line breaks or null characters.")
        if len(password) < MIN_ADMIN_PASSWORD:
            raise RpcError(f"Use a password of at least {MIN_ADMIN_PASSWORD} characters.")
        if len(password) > MAX_ADMIN_PASSWORD:
            raise RpcError(f"Use a password of at most {MAX_ADMIN_PASSWORD} characters.")
        async with self._lock:
            await self._require_enabled()
            self._expire_pending()
            pw_hash = await self._hash_password(password)
            # Replace any prior pending password request from the same device.
            for old_id, old in list(self._pending.items()):
                if old.get("kind") == "adminPassword" and old["deviceId"] == device_id:
                    self._finish(old_id, "rejected")
            if len(self._pending) >= MAX_PENDING_KEYS:
                raise RpcError("Too many remote access requests. Wait for the console to review them.")
            request_id = secrets.token_urlsafe(18)
            timer = asyncio.get_running_loop().call_later(KEY_REQUEST_TTL, self._expire, request_id)
            request = {
                "id": request_id, "kind": "adminPassword", "account": ADMIN_USER,
                "name": "Admin password", "deviceId": device_id, "deviceName": device_name,
                "type": "password", "fingerprint": "", "_hash": pw_hash, "timer": timer,
                "deadline": time.monotonic() + KEY_REQUEST_TTL,
                "expiresAt": time.time() + KEY_REQUEST_TTL,
            }
            self._pending[request_id] = request
            self.ctx.rpc.notify("remote.keyRequest", self._public(request))
            self.ctx.rpc.notify("remote.changed", self.status_now(True))
            return {"requestId": request_id, "requestState": "pending", "kind": "adminPassword"}

    def _pending_request(self, request_id: str) -> dict:
        self._expire_pending()
        request = self._pending.get(request_id)
        if request is None:
            raise RpcError("That request has expired or was already reviewed.")
        return request

    async def rpc_approve_key(self, request_id: str) -> dict:
        async with self._lock:
            await self._require_enabled()
            request = self._pending_request(request_id)
            if request.get("kind", "sshKey") != "sshKey":
                raise RpcError("That request is not an SSH key request.")
            account = request.get("account", "mudos")
            if account == ADMIN_USER:
                keys = self.admin_keys()
                if not any(k["id"] == request["fingerprint"] for k in keys):
                    if len(keys) >= MAX_KEYS:
                        raise RpcError("The console already has the most keys it keeps: remove one first.")
                    lines = self._admin_lines() + [f"{request['type']} {request['blob']} {request['name']}"]
                    await self._sync_admin_keys(lines)
                    # Record device mapping after sync; even if state file is stale in mock tests, keep mapping
                    devices = {**self._key_devices(), f"admin:{request['fingerprint']}": request["deviceId"]}
                    self.ctx.db.set_setting("remote.keyDevices", devices)
                    self._remember_keys(devices)
                    log.info("remote access: admin SSH key %s approved", request["fingerprint"])
                    self.ctx.rpc.notify("remote.keyAdded", {"name": request["name"], "account": ADMIN_USER})
            else:
                keys = self.keys()
                if not any(k["id"] == request["fingerprint"] for k in keys):
                    if len(keys) >= MAX_KEYS:
                        raise RpcError("The console already has the most keys it keeps: remove one first.")
                    self._write(self._lines() + [f"{request['type']} {request['blob']} {request['name']}"])
                    self._remember_keys({**self._key_devices(), request["fingerprint"]: request["deviceId"]})
                    log.info("remote access: SSH key %s approved", request["fingerprint"])
                    self.ctx.rpc.notify("remote.keyAdded", {"name": request["name"], "account": account})
            self._finish(request_id, "approved")
            return self._publish(True)

    async def rpc_approve_admin_password(self, request_id: str) -> dict:
        async with self._lock:
            await self._require_enabled()
            request = self._pending_request(request_id)
            if request.get("kind") != "adminPassword":
                raise RpcError("That request is not an admin password request.")
            pw_hash = request.get("_hash") or ""
            if not HASH_LINE.match(pw_hash):
                self._finish(request_id, "rejected")
                raise RpcError("The staged admin password hash is missing or invalid.")
            staged = self._write_stage("pw.hash", pw_hash + "\n")
            try:
                await procutil.run_helper("admin-set-password", timeout=60)
            except procutil.CommandError as err:
                raise RpcError(f"Could not set the admin password: {err}") from err
            finally:
                staged.unlink(missing_ok=True)
            log.info("remote access: admin password updated")
            self._finish(request_id, "approved")
            self.ctx.rpc.notify("remote.adminPasswordSet", {"account": ADMIN_USER})
            return self._publish(True)

    async def rpc_lock_admin(self) -> dict:
        async with self._lock:
            try:
                await procutil.run_helper("admin-lock", timeout=60)
            except procutil.CommandError as err:
                raise RpcError(f"Could not lock the admin account: {err}") from err
            log.info("remote access: admin account locked")
            return self._publish(await self._check_enabled())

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

    def _filter_key_lines(self, lines: list[str], key_ids: set[str]) -> list[str]:
        kept = []
        for line in lines:
            parts = line.split()
            idx = next((i for i, p in enumerate(parts) if p in KEY_TYPES), -1)
            try:
                if idx >= 0 and idx + 1 < len(parts) and fingerprint(parts[idx + 1]) in key_ids:
                    continue
            except ValueError:
                pass
            kept.append(line)
        return kept

    def remove_keys(self, key_ids: set[str]) -> None:
        self._write(self._filter_key_lines(self._lines(), key_ids))
        self._remember_keys(self._key_devices())
        for key_id in key_ids:
            log.info("remote access: SSH key %s removed", key_id)

    async def remove_admin_keys(self, key_ids: set[str]) -> None:
        kept = self._filter_key_lines(self._admin_lines(), key_ids)
        await self._sync_admin_keys(kept)
        self._remember_keys(self._key_devices())
        for key_id in key_ids:
            log.info("remote access: admin SSH key %s removed", key_id)

    def schedule_remove_admin_keys(self, key_ids: set[str]) -> None:
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.remove_admin_keys(key_ids))
        except RuntimeError:
            log.warning("remote access: cannot schedule admin key removal outside event loop")

    async def rpc_remove_key(self, key_id: str, account: str = "") -> dict:
        target = str(account or "").strip().lower()
        if target == ADMIN_USER or (not target and any(k["id"] == key_id for k in self.admin_keys())):
            await self.remove_admin_keys({key_id})
        else:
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
        admin = self.admin_state()
        admin_keys = self._parse_key_lines(admin["keys"], ADMIN_USER)
        return {
            "enabled": enabled, "keys": keys, "keysError": trouble, "address": address, "user": user,
            "command": f"ssh {user}@{address}" if address else "",
            "adminConfigured": bool(admin["passwordSet"]),
            "adminCommand": f"ssh {ADMIN_USER}@{address}" if (enabled and address) else "",
            "adminKeys": admin_keys,
            "logs": self._bundles(), "pending": [self._public(r) for r in self._pending.values()],
        }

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
            if not enabled:
                companion = getattr(self.ctx, "companion", None)
                if companion is not None and hasattr(companion, "close_terminals"):
                    await companion.close_terminals("Remote access was turned off.")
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
