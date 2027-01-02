"""The companion page: the console's files and keys from a phone or computer.

No keyboard on the console means files (and long keys) arrive from elsewhere.
The page (web/companion.html) sends files to the Inbox, browses, downloads,
renames and deletes the player's own files (ROMs, BIOS, saves, screenshots:
never store installs or Wine prefixes, which the console manages), and takes
the IGDB / SteamGridDB keys. Any browser on
the home network can open http://<console>:8090/, but only paired devices may
use it: the console shows a QR code with a one-time pairing link (valid for a
few minutes while the pairing screen is open); opening it gives the browser a
long-lived device token in a cookie. Devices are listed on the console and can
be removed there.

Uploads stream straight to the Inbox (never held in memory) and the library is
refreshed afterwards, which sorts ROMs and BIOS files to where they belong.
Plain HTTP on the local network only; the token is the only credential.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import html
import json
import logging
import os
import re
import secrets
import shutil
import socket
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .companion_fs import CompanionFileManager
from .providers.base import ProviderError
from .redact import redact
from .rpc import RpcError
from .terminal import TerminalManager

WEB = Path(__file__).with_name("web")

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.companion")

PORT = 8090
PAIR_TTL = 300.0
SIGN_IN_TTL = 600.0
BT_LINK_TTL = 900.0
PAIR_PIN_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIR_PIN_MAX_ATTEMPTS = 5
SEND_CODE_LENGTH = 6
# A send link has no end, so its short code is kept from being guessed: this
# many wrong ones from an address, and it is not answered for a while.
SEND_GUESSES = 10
SEND_LOCKOUT = 600.0
COOKIE = "mudos_device"
TOKEN_HASH_PREFIX = "sha256:"
_HEX_CHARS = frozenset("0123456789abcdef")
MAX_HEADER = 16 * 1024
# Folder hints a player may pick for files the console cannot identify itself.
SAFE_NAME = re.compile(r"[^\w .,()\[\]+&!'#@-]", re.UNICODE)
MAX_NAME = 200        # bytes; the disk takes 255, and a copy in progress has a longer name


def _new_pair_pin() -> str:
    chars = "".join(secrets.choice(PAIR_PIN_ALPHABET) for _ in range(6))
    return f"{chars[:3]}-{chars[3:]}"


def _normalise_pin(raw: str) -> str:
    return re.sub(r"[\s-]+", "", str(raw or "")).upper()


def _hash_token(token: str) -> str:
    """Return the persisted SHA-256 digest form of a companion device token."""
    return f"{TOKEN_HASH_PREFIX}{hashlib.sha256(token.encode('utf-8')).hexdigest()}"


def _is_hashed_token(stored: str) -> bool:
    if not isinstance(stored, str) or not stored.startswith(TOKEN_HASH_PREFIX):
        return False
    digest = stored[len(TOKEN_HASH_PREFIX):]
    return len(digest) == 64 and all(ch in _HEX_CHARS for ch in digest)


@dataclass
class _SignIn:
    provider: str
    url: str
    session: str
    created_at: float
    expiry: asyncio.TimerHandle
    busy: bool = False


class Companion:
    def __init__(self, ctx: Context, port: int = PORT) -> None:
        self.ctx = ctx
        self.port = port
        self._server: asyncio.base_events.Server | None = None
        self._pair_code = ""
        self._pair_pin = ""
        self._pair_until = 0.0
        self._pair_attempts = 0
        self._sign_ins: dict[str, _SignIn] = {}
        self._refresh_handle: asyncio.TimerHandle | None = None
        # Links asking for one file: {code: {key, title, ask, note, facts, extensions, accept, folder}}
        self._requests: dict[str, dict] = {}
        # Wrong codes, by the address they came from: {address: (how many, when the last)}
        self._wrong_codes: dict[str, tuple[int, float]] = {}
        # One-time controller pairing link token: (token, expires_monotonic)
        self._bt_token: str = ""
        self._bt_until: float = 0.0
        self._bt_connecting = False
        self._terminals = TerminalManager(ctx)
        self._fs = CompanionFileManager(ctx, on_changed=self._path_changed)

    # ---- lifecycle -------------------------------------------------------------
    async def start(self) -> None:
        try:
            self._server = await asyncio.start_server(self._handle, host="0.0.0.0", port=self.port,
                                                      reuse_address=True)
            log.info("companion page on port %d", self.port)
        except OSError as err:
            log.warning("companion page unavailable: %s", err)

    async def close_terminals(self, reason: str = "Remote access was turned off.") -> None:
        await self._terminals.close_all(reason)

    async def close(self) -> None:
        for token in list(self._sign_ins):
            self.rpc_cancel_sign_in(token)
        await self._terminals.close_all("Console shutting down.")
        if self._server:
            self._server.close()
            self._server.close_clients()     # a browser may hold a connection open
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2)
            except TimeoutError:
                pass

    # ---- devices -----------------------------------------------------------------
    def _devices(self) -> dict[str, dict]:
        raw = self.ctx.db.setting("companion.devices", {}) or {}
        devices: dict[str, dict] = {}
        migrated = False
        for device_id, entry in raw.items():
            if not isinstance(entry, dict):
                continue
            item = dict(entry)
            stored = item.get("token", "")
            if isinstance(stored, str) and stored and not stored.startswith(TOKEN_HASH_PREFIX):
                item["token"] = _hash_token(stored)
                migrated = True
            devices[device_id] = item
        if migrated:
            self._save_devices(devices)
        return devices

    def _save_devices(self, devices: dict[str, dict]) -> None:
        self.ctx.db.set_setting("companion.devices", devices)

    def _device_for(self, token: str) -> str | None:
        if not token:
            return None
        candidate_hash = _hash_token(token)
        for device_id, device in self._devices().items():
            stored = device.get("token", "")
            if not isinstance(stored, str) or not stored:
                continue
            if _is_hashed_token(stored):
                if _same(stored, candidate_hash):
                    return device_id
            elif not stored.startswith(TOKEN_HASH_PREFIX) and _same(stored, token):
                return device_id
        return None

    # ---- RPC -----------------------------------------------------------------------
    def rpc_status(self) -> dict:
        pairing = bool((self._pair_code or self._pair_pin) and time.monotonic() < self._pair_until)
        base = f"http://{_lan_address()}:{self.port}"
        remote = getattr(self.ctx, "remote", None)

        def ssh_keys(device_id: str) -> dict:
            """What it can still open the console with once removed here."""
            try:
                keys = remote.device_keys(device_id) if remote else []
            except RpcError as err:
                return {"sshKeys": [], "sshKeysError": str(err)}
            return {"sshKeys": [{"id": k["id"], "name": k["name"]} for k in keys]}
        return {
            "running": self._server is not None,
            "url": base + "/",
            "pairUrl": f"{base}/pair?code={self._pair_code}" if pairing and self._pair_code else "",
            "pairPin": self._pair_pin if pairing else "",
            "pairExpires": max(0, int(self._pair_until - time.monotonic())) if pairing else 0,
            "devices": [{"id": k, "name": v.get("name", "Device"), "added": v.get("added", 0),
                         "lastSeen": v.get("lastSeen", 0), **ssh_keys(k)} for k, v in self._devices().items()],
        }

    def rpc_start_pairing(self) -> dict:
        if not self._server:
            raise RpcError("the companion page is not running")
        # Only the PIN was used up (see _pair): a new one beside the same QR
        # code, which a phone may be scanning right now.
        if not (self._pair_code and not self._pair_pin and time.monotonic() < self._pair_until):
            self._pair_code = secrets.token_urlsafe(9)
            self._pair_until = time.monotonic() + PAIR_TTL
        self._pair_pin = _new_pair_pin()
        self._pair_attempts = 0
        return self.rpc_status()

    def rpc_start_sign_in(self, provider: str, url: str, session: str = "") -> dict:
        if not self._server or not self._server.is_serving():
            raise RpcError("the companion page is not running")
        try:
            login = urllib.parse.urlsplit(url)
        except ValueError:
            raise RpcError("Invalid sign-in address.") from None
        if login.scheme not in ("https", "http") or not login.hostname:
            raise RpcError("Invalid sign-in address.")
        # A new attempt replaces the old link for this provider.
        for previous, entry in list(self._sign_ins.items()):
            if entry.provider == provider:
                self.rpc_cancel_sign_in(previous)
        token = secrets.token_urlsafe(12)
        port = self._server.sockets[0].getsockname()[1]
        link = f"http://{_lan_address()}:{port}/signin/{token}"
        expiry = self._server.get_loop().call_later(SIGN_IN_TTL, self.rpc_cancel_sign_in, token)
        self._sign_ins[token] = _SignIn(provider, url, session, time.monotonic(), expiry)
        return {"token": token, "url": link}

    def rpc_cancel_sign_in(self, token: str) -> None:
        if entry := self._sign_ins.pop(token, None):
            entry.expiry.cancel()

    def _sign_in(self, token: str) -> _SignIn | None:
        entry = self._sign_ins.get(token)
        if entry and time.monotonic() - entry.created_at >= SIGN_IN_TTL:
            self.rpc_cancel_sign_in(token)
            return None
        return entry

    async def _sign_in_route(self, method: str, token: str, headers: dict[str, str],
                             reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        mime = "text/html; charset=utf-8"
        entry = self._sign_in(token)
        if not entry:
            await _respond(writer, 404, mime, PAGE_SIGN_IN_GONE.encode())
            return
        provider = entry.provider
        store = getattr(self.ctx.library, "providers", {}).get(provider)
        name = store.name if store else provider
        if method == "GET":
            await _respond(writer, 200, mime, _sign_in_page(name, entry.url))
            return
        try:
            if "application/json" in headers.get("content-type", "").lower():
                captured = (await _read_json(reader, headers)).get("captured")
            else:
                length = _length(headers)
                if not 0 < length <= 16384:
                    raise ValueError("bad request body")
                body = await asyncio.wait_for(reader.readexactly(length), 30)
                form = urllib.parse.parse_qs(body.decode(), max_num_fields=8)
                captured = form.get("captured", [""])[0]
        except (ValueError, RecursionError):
            captured = ""
        # The body read yields: check again before reserving the exchange.
        if self._sign_in(token) is not entry:
            await _respond(writer, 404, mime, PAGE_SIGN_IN_GONE.encode())
            return
        if not isinstance(captured, str) or not captured.strip():
            await _respond(writer, 400, mime, _sign_in_page(name, entry.url, "Paste the redirect URL or code."))
            return
        if entry.busy:
            await _respond(writer, 409, mime, _sign_in_page(name, entry.url, "Already signing in. Please wait."))
            return
        entry.busy = True
        captured = captured.strip()
        try:
            await self.ctx.library.rpc_complete_sign_in(provider, captured, entry.session)
        except (RpcError, ProviderError) as err:
            message = _sign_in_error(str(err), captured, entry, token)
        except Exception:  # noqa: BLE001 - provider tracebacks can contain credentials, even in the HTTP logger.
            message = "Sign-in failed. Please try again."
        else:
            message = None
        finally:
            entry.busy = False
        if self._sign_in(token) is not entry:
            await _respond(writer, 404, mime, PAGE_SIGN_IN_GONE.encode())
            return
        if message is not None:
            await _respond(writer, 400, mime, _sign_in_page(name, entry.url, message))
            return
        self.rpc_cancel_sign_in(token)
        self.ctx.rpc.notify("companion.signInCompleted", {"provider": provider, "ok": True})
        await _respond(writer, 200, mime, PAGE_SIGNED_IN.encode())

    def rpc_controller_pair_link(self) -> dict:
        """One-time phone URL for manual Bluetooth controller pairing when no controller is connected.
        Asking again gives the same link with the time it has left, or a new
        one in its last minute: showing it does not make it last longer."""
        if not self._server:
            return {"url": "", "expires": 0}
        now = time.monotonic()
        if not self._bt_token or now >= self._bt_until - 60:
            self._bt_token = secrets.token_urlsafe(10)
            self._bt_until = now + BT_LINK_TTL
        return {
            "url": f"http://{_lan_address()}:{self.port}/controller/{self._bt_token}",
            "expires": int(self._bt_until - now),
        }

    def _bt_valid(self, token: str) -> bool:
        return bool(self._bt_token and time.monotonic() < self._bt_until
                    and _same(token, self._bt_token))

    async def _controller_route(self, method: str, rest: str, query, writer) -> None:
        parts = rest.split("/", 1)
        token = parts[0]
        sub = parts[1] if len(parts) > 1 else ""
        if not self._bt_valid(token):
            await _respond(writer, 404, "text/html; charset=utf-8", PAGE_REQUEST_GONE.encode())
            return
        if method == "GET" and sub == "":
            await _respond(writer, 200, "text/html; charset=utf-8", PAGE_CONTROLLER.encode())
            return
        if method == "GET" and sub == "devices":
            status = await self.ctx.system.rpc_bluetooth_status()
            await _json(writer, status)
            return
        if method == "POST" and sub == "scan":
            status = await self.ctx.system.rpc_bluetooth_scan(seconds=6)
            await _json(writer, status)
            return
        if method == "POST" and sub == "connect":
            address = (query.get("address") or [""])[0]
            if self._bt_connecting:
                await _respond(writer, 409, "application/json", json.dumps(
                    {"ok": False, "message": "A controller is being connected. Try again in a moment."}).encode())
                return
            self._bt_connecting = True
            try:
                status = await self.ctx.system.rpc_bluetooth_connect(address)
                # A controller is connected, which is all the link is for.
                # Something else (headphones picked by mistake) leaves it good.
                used = any(d.get("address", "").lower() == address.lower() and d.get("connected")
                           and d.get("isController") for d in status.get("devices") or [])
                if used:
                    self._bt_token, self._bt_until = "", 0.0
                await _json(writer, {"ok": True, "used": used, "status": status})
            except RpcError as err:
                await _respond(writer, 400, "application/json", json.dumps({"ok": False, "message": str(err)}).encode())
            finally:
                self._bt_connecting = False
            return
        await _respond(writer, 404, "text/plain", b"Not found")

    def request_file(self, *, key: str, title: str, ask: str, note: str, extensions: list[str],
                     accept: Callable[[Path], str], folder: bool = False,
                     facts: list[dict] | None = None) -> dict:
        """A link that asks for one file, for a QR code or typed on a
        computer: no pairing, and good for nothing else. ``accept(path)`` (run in a thread) takes the
        file and returns what it was taken as, or raises ValueError saying why
        not, which the page shows so the player can send another. The link
        works until a file is taken (or end_request); asking again for the
        same key gives the same link. {url}. ``facts``: what the file has to
        be, [{label, value}], listed on the page.

        ``folder``: a game folder (an extracted disc or dump) may be sent
        instead, chosen whole in the browser: its files arrive one by one
        with their paths, and ``accept`` gets the folder once all are in."""
        token = next((t for t, r in self._requests.items() if r["key"] == key), "")
        while not token or (token in self._requests and self._requests[token]["key"] != key):
            token = "".join(secrets.choice(PAIR_PIN_ALPHABET) for _ in range(SEND_CODE_LENGTH))
        self._requests[token] = {"key": key, "title": title, "ask": ask, "note": note, "facts": facts or [],
                                 "extensions": [e.lower().lstrip(".") for e in extensions],
                                 "accept": accept, "folder": folder}
        return {"url": f"http://{_lan_address()}:{self.port}/send/{token}"}

    def end_request(self, key: str) -> None:
        """The file came another way: its link is done."""
        self._requests = {t: r for t, r in self._requests.items() if r["key"] != key}

    def _request(self, token: str, peer: str) -> dict | None:
        """The request with this code; None for a wrong one, and for any at
        all from an address that has tried too many."""
        now = time.monotonic()
        self._wrong_codes = {a: w for a, w in self._wrong_codes.items() if now - w[1] < SEND_LOCKOUT}
        wrong = self._wrong_codes.get(peer, (0, 0.0))[0]
        if wrong >= SEND_GUESSES:
            return None
        if req := self._requests.get(token):
            return req
        self._wrong_codes[peer] = (wrong + 1, now)
        return None

    async def _send_page(self, token: str, writer) -> None:
        req = self._request(token, _peer(writer))
        if not req:
            await _respond(writer, 404, "text/html; charset=utf-8", PAGE_REQUEST_GONE.encode())
            return
        data = json.dumps({"title": req["title"], "ask": req["ask"], "note": req["note"], "folder": req["folder"],
                           "facts": req["facts"],
                           "accept": ",".join("." + e for e in req["extensions"])}).replace("<", "\\u003c")
        await _respond(writer, 200, "text/html; charset=utf-8", PAGE_SEND.replace("__DATA__", data).encode())

    async def _send_file(self, token: str, query, headers, reader, writer) -> None:
        req = self._request(token, _peer(writer))
        if not req:
            await _respond(writer, 404, "application/json", json.dumps({"message": "This link is no longer good. The console shows a new one."}).encode())
            return
        arg = lambda name: urllib.parse.unquote((query.get(name) or [""])[0])
        incoming = self.ctx.paths.games / ".incoming" / token
        if req["folder"] and (arg("path") or arg("done")):
            # A folder, file by file: each kept under its path until "done".
            if not arg("done"):
                if arg("first"):
                    shutil.rmtree(incoming, ignore_errors=True)
                rel = _safe_relpath(arg("path"))
                if not rel:
                    await _respond(writer, 400, "application/json", json.dumps({"message": "A file had a name that cannot be used."}).encode())
                    return
                (incoming / "folder" / rel).parent.mkdir(parents=True, exist_ok=True)
                if await self._receive((incoming / "folder" / rel).parent, (incoming / "folder" / rel).name,
                                       headers, reader, writer) is not None:
                    await _json(writer, {"ok": True})
                return
            path = incoming / "folder"
            if not path.is_dir():
                await _respond(writer, 409, "application/json", json.dumps({"message": "Nothing arrived. Choose the folder again."}).encode())
                return
            # The folder under its own name, as chosen.
            top = [p for p in path.iterdir()]
            path = top[0] if len(top) == 1 and top[0].is_dir() else path
        else:
            name = safe_filename(arg("name")) or "file"
            shutil.rmtree(incoming, ignore_errors=True)
            incoming.mkdir(parents=True)
            path = None
        try:
            if path is None:
                path = await self._receive(incoming, name, headers, reader, writer)
                if path is None:
                    return
            try:
                taken = await asyncio.to_thread(req["accept"], path)
            except ValueError as err:
                await _respond(writer, 409, "application/json", json.dumps({"message": str(err)}).encode())
                return
        finally:
            shutil.rmtree(incoming, ignore_errors=True)
        self._requests.pop(token, None)
        log.info("companion: %s received for %s", taken, req["key"])
        self.ctx.rpc.notify("companion.fulfilled", {"key": req["key"], "name": taken})
        await _json(writer, {"message": f"Done: {taken} is on the console."})

    async def _receive(self, folder: Path, name: str, headers, reader, writer) -> Path | None:
        """Stream a request body into ``folder/name``; None after answering an error."""
        try:
            length = _length(headers)
        except ValueError:
            await _respond(writer, 411, "text/plain", b"Content-Length required")
            return None
        if length > shutil.disk_usage(self.ctx.paths.games).free - (1 << 30):
            await _respond(writer, 507, "application/json", json.dumps({"message": "Not enough space on the console."}).encode())
            return None
        if headers.get("expect", "").lower() == "100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            await writer.drain()
        target = folder / name
        received = 0
        with open(target, "wb") as out:  # noqa: ASYNC230
            while received < length:
                chunk = await asyncio.wait_for(reader.read(min(1 << 20, length - received)), 60)
                if not chunk:
                    raise ConnectionError("upload interrupted")
                out.write(chunk)
                received += len(chunk)
        return target

    def rpc_stop_pairing(self) -> None:
        self._pair_code, self._pair_pin, self._pair_until, self._pair_attempts = "", "", 0.0, 0

    def rpc_remove_device(self, device_id: str, remove_keys: bool = False) -> None:
        """``remove_keys``: also the SSH keys it sent. Without it they stay
        (``sshKeys`` in the status says which), and still open the console
        while Remote access is on."""
        devices = self._devices()
        removed = devices.pop(device_id, None)
        if removed is not None:
            remote = getattr(self.ctx, "remote", None)
            try:
                keys = remote.device_keys(device_id) if remote is not None else []
            except RpcError as err:     # which keys would stay is not known: nothing is removed
                raise RpcError(f"{err} The device is still paired.") from err
            if remove_keys and keys:
                mudos_ids = {k["id"] for k in keys if k.get("account", "mudos") != "admin"}
                admin_ids = {k["id"] for k in keys if k.get("account") == "admin"}
                try:
                    if mudos_ids:
                        remote.remove_keys(mudos_ids)
                except OSError as err:      # nothing removed: the player can try again
                    raise RpcError(f"The SSH keys could not be removed: {err.strerror}. The device is still paired.") from err
                if admin_ids and hasattr(remote, "schedule_remove_admin_keys"):
                    remote.schedule_remove_admin_keys(admin_ids)
            stored_token = removed.get("token", "") if isinstance(removed, dict) else ""
            token_hash = (stored_token if isinstance(stored_token, str) and stored_token.startswith(TOKEN_HASH_PREFIX)
                          else (_hash_token(stored_token) if isinstance(stored_token, str) and stored_token else ""))
            try:
                self.ctx.db.record_revoked_device(device_id, token_hash)
            except OSError as err:
                raise RpcError(f"Could not save device revocation: {err.strerror or err}. The device is still paired.") from err
            self._save_devices(devices)
            self.ctx.db.refresh_backup()
            if remote is not None:
                remote.revoke_device(device_id)
            self._terminals.close_for_device(device_id, "Device was removed.")
            self._push()

    def _push(self) -> None:
        self.ctx.rpc.notify("companion.changed", self.rpc_status())

    # ---- HTTP ------------------------------------------------------------------------
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        if not lan_peer(peer[0] if isinstance(peer, (tuple, list)) and peer else ""):
            # P1-1: home network only, even with the firewall off (café
            # Wi-Fi gives private addresses too, but never a public one).
            log.warning("companion: refused a connection from %s", peer)
            writer.close()
            return
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
            if len(head) > MAX_HEADER:
                raise ValueError("header too large")
            request_line, *lines = head.decode("latin-1").split("\r\n")
            method, target, _ = request_line.split(" ", 2)
            headers = {}
            for line in lines:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            url = urllib.parse.urlsplit(target)
            await self._route(method, url.path, urllib.parse.parse_qs(url.query), headers,
                              reader, writer)
        except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
            pass
        except FileNotFoundError:
            await _respond(writer, 404, "text/plain", b"That file is no longer there.")
        except PermissionError:
            await _respond(writer, 403, "text/plain", b"Not allowed.")
        except FileExistsError:
            await _respond(writer, 409, "text/plain", b"Something with that name is already there.")
        except OverflowError as err:
            await _respond(writer, 413, "text/plain; charset=utf-8", str(err).encode())
        except TypeError as err:
            await _respond(writer, 415, "text/plain; charset=utf-8", str(err).encode())
        except IsADirectoryError:
            await _respond(writer, 400, "text/plain", b"That is a folder, not a file.")
        except ValueError as err:
            await _respond(writer, 400, "text/plain", str(err).encode())
        except OSError as err:
            if err.errno == errno.ENOSPC:
                await _respond(writer, 507, "text/plain; charset=utf-8", (err.strerror or "Not enough space on that drive.").encode())
            else:
                log.exception("companion request failed")
                await _respond(writer, 500, "text/plain", b"Something went wrong.")
        except Exception:
            log.exception("companion request failed")
            await _respond(writer, 500, "text/plain", b"Something went wrong.")
        finally:
            writer.close()

    async def _route(self, method, path, query, headers, reader, writer) -> None:
        if method not in ("GET", "HEAD") and not _same_origin(headers):
            await _respond(writer, 403, "text/plain; charset=utf-8", b"Open the console's own page to do this.")
            return
        if method in ("GET", "HEAD") and path in _BRAND_ASSETS:
            filename, content_type = _BRAND_ASSETS[path]
            asset = (WEB / filename)
            if asset.is_file():
                body = b"" if method == "HEAD" else asset.read_bytes()
                await _respond(writer, 200, content_type, body, {"Cache-Control": "public, max-age=86400"})
                return
        if method in ("GET", "HEAD") and path in _VENDOR_ASSETS:
            filename, content_type = _VENDOR_ASSETS[path]
            asset = (WEB / "vendor" / filename)
            if asset.is_file():
                body = b"" if method == "HEAD" else asset.read_bytes()
                await _respond(writer, 200, content_type, body, {"Cache-Control": "public, max-age=86400"})
                return
        if path == "/pair" and method in ("GET", "POST"):
            await self._pair(method, query, headers, reader, writer)
            return
        if path.startswith("/signin/") and method in ("GET", "POST"):
            await self._sign_in_route(method, path[len("/signin/"):], headers, reader, writer)
            return
        if path.startswith("/send/"):           # a link for one file: its code is the only key
            token = path[len("/send/"):].strip("/").upper()     # (typed, as often as not)
            if method == "GET":
                await self._send_page(token, writer)
            elif method == "PUT" or (method == "POST" and (query.get("done") or [""])[0]):
                await self._send_file(token, query, headers, reader, writer)
            else:
                await _respond(writer, 404, "text/plain", b"Not found")
            return
        if path.startswith("/controller/"):
            await self._controller_route(method, path[len("/controller/"):], query, writer)
            return
        device = self._device_for(_cookie(headers.get("cookie", ""), COOKIE))
        if not device:
            await _respond(writer, 403, "text/html; charset=utf-8", PAGE_UNPAIRED.encode())
            return
        self._touch(device)
        arg = lambda name: (query.get(name) or [""])[0]
        if method == "GET" and path == "/":
            await _respond(writer, 200, "text/html; charset=utf-8", _page())
        elif method == "GET" and path == "/api/inbox":
            await _json(writer, self._inbox())
        elif method == "GET" and path == "/api/systems":
            await _json(writer, self._systems())
        elif method == "PUT" and path.startswith("/api/upload/"):
            await self._upload(path[len("/api/upload/"):], query, headers, reader, writer)
        elif method == "GET" and path == "/api/areas":
            await _json(writer, self._area_list())
        elif method == "GET" and path == "/api/files":
            await _json(writer, self._list(arg("area"), arg("path")))
        elif method == "GET" and path == "/api/download":
            await self._download(arg("area"), arg("path"), writer)
        elif method == "POST" and path == "/api/delete":
            await self._delete(arg("area"), arg("path"))
            await _json(writer, {"ok": True})
        elif method == "POST" and path == "/api/rename":
            await _json(writer, {"name": self._rename(arg("area"), arg("path"), arg("to"))})
        elif method == "POST" and path == "/api/mkdir":
            await _json(writer, {"name": self._mkdir(arg("area"), arg("path"), arg("name"))})
        elif path.startswith("/api/fs/"):
            await self._fs_route(method, path[len("/api/fs/"):], query, headers, reader, writer)
        elif method == "GET" and path == "/api/terminal/ws":
            if not headers.get("origin") or not _same_origin(headers):
                await _respond(writer, 403, "text/plain; charset=utf-8", b"Open the console's own page to use the terminal.")
                return
            remote = getattr(self.ctx, "remote", None)
            if remote is None or not await remote._check_enabled():
                await _respond(writer, 403, "text/plain; charset=utf-8", b"Turn Remote access on on the console first.")
                return
            await self._terminals.handle_ws(reader, writer, headers, query, device)
        elif method == "GET" and path == "/api/keys":
            status = self.ctx.metadata.rpc_status()
            await _json(writer, {"igdb": status["igdb"], "sgdb": status["sgdb"]})
        elif method == "POST" and path == "/api/keys":
            body = await _read_json(reader, headers)
            try:
                status = await self.ctx.metadata.rpc_set_keys(
                    **{k: str(body[v]) for k, v in (("igdb_client_id", "igdbClientId"),
                                                   ("igdb_client_secret", "igdbClientSecret"),
                                                   ("sgdb_key", "sgdbKey")) if str(body.get(v) or "").strip()})
            except RpcError as err:
                await _respond(writer, 400, "text/plain; charset=utf-8", str(err).encode())
                return
            await _json(writer, {"igdb": status["igdb"], "sgdb": status["sgdb"]})
        elif method == "GET" and path == "/api/remote":
            await _json(writer, await self._remote_status(device))
        elif method == "POST" and path == "/api/remote/key":
            from .remote import RemoteAccessDisabled
            body = await _read_json(reader, headers)
            try:
                result = await self.ctx.remote.request_key(
                    str(body.get("key") or ""), device, self._devices()[device].get("name", ""),
                    account=str(body.get("account") or "mudos"))
            except RemoteAccessDisabled as err:
                await _respond(writer, 403, "text/plain; charset=utf-8", str(err).encode())
                return
            except RpcError as err:
                await _respond(writer, 400, "text/plain; charset=utf-8", str(err).encode())
                return
            if device not in self._devices():
                self.ctx.remote.revoke_device(device)
                await _respond(writer, 403, "text/plain; charset=utf-8", b"Device is no longer paired.")
                return
            await _json(writer, {**await self._remote_status(device), **result})
        elif method == "POST" and path == "/api/remote/admin-password":
            from .remote import RemoteAccessDisabled
            body = await _read_json(reader, headers)
            try:
                result = await self.ctx.remote.request_admin_password(
                    str(body.get("password") or ""), device, self._devices()[device].get("name", ""))
            except RemoteAccessDisabled as err:
                await _respond(writer, 403, "text/plain; charset=utf-8", str(err).encode())
                return
            except RpcError as err:
                await _respond(writer, 400, "text/plain; charset=utf-8", str(err).encode())
                return
            if device not in self._devices():
                self.ctx.remote.revoke_device(device)
                await _respond(writer, 403, "text/plain; charset=utf-8", b"Device is no longer paired.")
                return
            await _json(writer, {**await self._remote_status(device), **result})
        elif path.startswith("/api/local/"):
            await self._local(method, path[len("/api/local/"):], query, headers, reader, writer)
        elif method == "GET" and path == "/api/retro":
            await _json(writer, self.ctx.achievements.rpc_retro_status())
        elif method == "POST" and path == "/api/retro":
            body = await _read_json(reader, headers)
            try:
                status = await self.ctx.achievements.rpc_retro_sign_in(
                    str(body.get("username") or ""), str(body.get("password") or ""), str(body.get("apiKey") or ""))
            except RpcError as err:
                await _respond(writer, 400, "text/plain; charset=utf-8", str(err).encode())
                return
            await _json(writer, status)
        else:
            await _respond(writer, 404, "text/plain", b"Not found")

    async def _pair(self, method, query, headers, reader, writer) -> None:
        code = ""
        pin = ""
        if method == "POST":
            try:
                length = int(headers.get("content-length", "0") or "0")
            except ValueError:
                await _respond(writer, 400, "text/plain", b"Bad Content-Length")
                return
            if length < 0 or length > 1024:
                await _respond(writer, 400, "text/plain", b"Request body too large")
                return
            raw = await asyncio.wait_for(reader.readexactly(length), 10) if length else b""
            ctype = headers.get("content-type", "").lower()
            if "application/json" in ctype:
                try:
                    data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
                except ValueError:
                    data = {}
                if isinstance(data, dict):
                    code = str(data.get("code") or "")
                    pin = str(data.get("pin") or "")
            else:
                form = urllib.parse.parse_qs(raw.decode("utf-8", errors="replace"))
                code = (form.get("code") or [""])[0]
                pin = (form.get("pin") or [""])[0]
        else:       # the QR code. A PIN is typed into the page's form, never part of a link
            code = (query.get("code") or [""])[0]

        active = bool((self._pair_code or self._pair_pin) and time.monotonic() < self._pair_until)
        code_ok = bool(active and code and self._pair_code and _same(code, self._pair_code))
        norm_in = _normalise_pin(pin)
        norm_want = _normalise_pin(self._pair_pin)
        pin_ok = bool(active and norm_in and norm_want and _same(norm_in, norm_want))
        if not (code_ok or pin_ok):
            if pin and active:
                self._pair_attempts += 1
                if self._pair_attempts >= PAIR_PIN_MAX_ATTEMPTS:
                    # Only the PIN can be guessed: the QR code stays good, or
                    # anyone on the network could keep a phone from pairing.
                    self._pair_pin, self._pair_attempts = "", 0
                    self._push()
            page = PAGE_UNPAIRED_ERROR if method == "POST" else PAGE_EXPIRED
            await _respond(writer, 403, "text/html; charset=utf-8", page.encode())
            return

        self._pair_code, self._pair_pin, self._pair_until, self._pair_attempts = "", "", 0.0, 0  # one device per code
        token = secrets.token_urlsafe(32)
        devices = self._devices()
        device_id = secrets.token_hex(4)
        devices[device_id] = {"token": _hash_token(token), "name": _device_name(headers.get("user-agent", "")),
                              "added": time.time(), "lastSeen": time.time()}
        self._save_devices(devices)
        self._push()
        self.ctx.rpc.notify("companion.paired", {"name": devices[device_id]["name"]})
        cookie = f"{COOKIE}={token}; Path=/; Max-Age=315360000; HttpOnly; SameSite=Strict"
        await _respond(writer, 303, "text/plain", b"", {"Location": "/", "Set-Cookie": cookie})

    def _touch(self, device_id: str) -> None:
        devices = self._devices()
        if device_id in devices and time.time() - devices[device_id].get("lastSeen", 0) > 60:
            devices[device_id]["lastSeen"] = time.time()
            self._save_devices(devices)

    def _inbox(self) -> dict:
        inbox = self.ctx.paths.inbox
        files = [{"name": p.relative_to(inbox).as_posix(), "size": p.stat().st_size}
                 for p in sorted(inbox.rglob("*")) if p.is_file() and not p.name.startswith(".")]
        usage = shutil.disk_usage(self.ctx.paths.games)
        return {"files": files, "free": usage.free}

    def _known_systems(self) -> dict:
        emu = (getattr(self.ctx.library, "providers", None) or {}).get("emulation")
        if emu is not None and getattr(emu, "systems", None):
            return emu.systems
        from .providers.emulation import load_systems
        return load_systems()

    def _systems(self) -> dict:
        systems = self._known_systems()
        items = [
            {
                "id": s.id,
                "title": s.title,
                "hasBios": bool(s.bios or s.firmware_dir or s.firmware_zip or s.emulator.get("key_files")),
                "firmwareZip": bool(s.firmware_zip),
            }
            for s in sorted(systems.values(), key=lambda x: x.title.lower())
        ]
        return {"systems": items}

    async def _upload(self, raw_name, query, headers, reader, writer) -> None:
        name = safe_filename(urllib.parse.unquote(raw_name))
        folder = safe_folder((query.get("folder") or [""])[0])
        kind = (query.get("kind") or [""])[0].strip().lower()
        system = safe_folder((query.get("system") or [""])[0])
        if not name:
            raise ValueError("bad file name")
        try:
            length = _length(headers)
        except ValueError:
            await _respond(writer, 411, "text/plain", b"Content-Length required")
            return
        if length > shutil.disk_usage(self.ctx.paths.games).free - (1 << 30):
            await _respond(writer, 507, "text/plain", b"Not enough space on the console")
            return
        area = (query.get("area") or [""])[0]
        if area:   # straight into a folder the player browsed to
            dest_dir = self._resolve(area, (query.get("path") or [""])[0])
            if not dest_dir.is_dir():
                raise FileNotFoundError(dest_dir)
        else:
            known = self._known_systems()
            if kind == "rom":
                if system not in known:
                    await _respond(writer, 400, "text/plain", b"Choose a system for this game.")
                    return
                dest_dir = self.ctx.paths.inbox / system
            elif kind == "bios":
                if system not in known:
                    await _respond(writer, 400, "text/plain", b"Choose a system for this BIOS or firmware file.")
                    return
                dest_dir = self.ctx.paths.inbox / "bios" / system
            elif kind == "mod":
                dest_dir = self.ctx.paths.inbox / "Mods"
            elif kind:
                await _respond(writer, 400, "text/plain", b"Choose a file type before uploading.")
                return
            elif folder in known:
                dest_dir = self.ctx.paths.inbox / folder
            else:
                await _respond(writer, 400, "text/plain", b"Choose a file type and system before uploading.")
                return
        dest_dir.mkdir(parents=True, exist_ok=True)
        partial = dest_dir / f".{name}.{secrets.token_hex(3)}.partial"
        if headers.get("expect", "").lower() == "100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            await writer.drain()
        received = 0
        try:
            with open(partial, "wb") as out:  # noqa: ASYNC230
                while received < length:
                    chunk = await asyncio.wait_for(reader.read(min(1 << 20, length - received)), 60)
                    if not chunk:
                        raise ConnectionError("upload interrupted")
                    out.write(chunk)
                    received += len(chunk)
            target = _unique(dest_dir / name)
            partial.rename(target)
        finally:
            partial.unlink(missing_ok=True)
        log.info("companion: received %s (%d bytes)", target.name, length)
        self.ctx.rpc.notify("companion.received", {"name": target.name, "size": length})
        self._schedule_refresh()
        await _respond(writer, 201, "application/json", json.dumps({"name": target.name}).encode())

    # ---- Add game (games the player brings: providers/local.py) -------------------
    async def _local(self, method, action, query, headers, reader, writer) -> None:
        local = self.ctx.library.providers.get("local")
        if local is None:
            await _respond(writer, 404, "text/plain", b"Not available on this console")
            return
        arg = lambda name: (query.get(name) or [""])[0]
        try:
            if method == "POST" and action == "session":
                await _json(writer, {"session": secrets.token_hex(8)})
            elif method == "PUT" and action.startswith("upload/"):
                await self._local_upload(local, action[len("upload/"):], query, headers, reader, writer)
            elif method == "POST" and action == "import":
                body = await _read_json(reader, headers)
                await _json(writer, await local.import_staged(str(body.get("session") or ""),
                                                              str(body.get("title") or "")))
            elif method == "GET" and action == "games":
                await _json(writer, {"games": local.rpc_list(), "jobs": [
                    j.public() for j in self.ctx.jobs.jobs if str(j.game_id).startswith("local:")]})
            elif method == "GET" and action == "candidates":
                await _json(writer, {"candidates": await local.rpc_candidates(arg("id"))})
            elif method == "POST" and action == "edit":
                body = await _read_json(reader, headers)
                changes = {k: body[k] for k in ("title", "exe", "args", "workingDir", "env", "dllOverrides",
                                                "protonOpts") if k in body}
                await _json(writer, await local.rpc_update(str(body.get("id") or ""), changes))
            elif method == "POST" and action == "play":
                body = await _read_json(reader, headers)
                await _json(writer, await self.ctx.library.rpc_launch(str(body.get("id") or "")))
            elif method == "POST" and action == "remove":
                body = await _read_json(reader, headers)
                game_id = str(body.get("id") or "")
                local._key(game_id)                      # only games the player added
                await _json(writer, self.ctx.library.rpc_uninstall(game_id))
            elif method == "GET" and action == "sources":
                await _json(writer, {"sources": local.rpc_sources()})
            elif method == "GET" and action == "browse":
                await _json(writer, local.rpc_browse(arg("source"), arg("path")))
            elif method == "POST" and action == "import-path":
                body = await _read_json(reader, headers)
                await _json(writer, local.rpc_import_path(str(body.get("source") or ""), str(body.get("path") or ""),
                                                          str(body.get("title") or "")))
            elif method == "POST" and action == "lutris":
                body = await _read_json_large(reader, headers, 256 << 10)
                await _json(writer, await local.rpc_lutris(str(body.get("script") or ""), str(body.get("title") or ""),
                                                           str(body.get("session") or "")))
            else:
                await _respond(writer, 404, "text/plain", b"Not found")
        except (RpcError, ProviderError) as err:
            await _respond(writer, getattr(err, "code", 400) if 400 <= getattr(err, "code", 400) < 500 else 400,
                           "text/plain; charset=utf-8", str(err).encode())

    async def _local_upload(self, local, raw_name, query, headers, reader, writer) -> None:
        """One file of an Add game upload, streamed into its session's folder
        (a folder upload sends each file with its path inside the folder)."""
        from . import local_import
        name = safe_filename(urllib.parse.unquote(raw_name))
        if not name:
            raise ValueError("bad file name")
        session_dir = local.upload_dir((query.get("session") or [""])[0])
        rel = (query.get("rel") or [""])[0] or name
        try:
            target = local_import._member_path(session_dir, rel)
        except local_import.ImportError_ as err:
            raise ValueError(str(err)) from err
        if target == session_dir or any(p.startswith(".") for p in Path(rel.replace("\\", "/")).parts):
            raise ValueError("bad file name")
        try:
            length = _length(headers)
        except ValueError:
            await _respond(writer, 411, "text/plain", b"Content-Length required")
            return
        local.root.mkdir(parents=True, exist_ok=True)
        if length > shutil.disk_usage(local.root).free - (2 << 30):
            await _respond(writer, 507, "text/plain", b"Not enough space on the console")
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        target = _unique(target)
        partial = target.with_name(f".{target.name}.{secrets.token_hex(3)}.partial")
        if headers.get("expect", "").lower() == "100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            await writer.drain()
        received = 0
        try:
            with open(partial, "wb") as out:  # noqa: ASYNC230
                while received < length:
                    chunk = await asyncio.wait_for(reader.read(min(1 << 20, length - received)), 60)
                    if not chunk:
                        raise ConnectionError("upload interrupted")
                    out.write(chunk)
                    received += len(chunk)
            for _ in range(1000):
                try:
                    os.link(partial, target)
                    break
                except FileExistsError:
                    target = _unique(target)
                except OSError as err:
                    if err.errno not in (errno.EPERM, errno.EXDEV, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EINVAL):
                        raise
                    # Filesystem without hard links: reserve destination exclusively
                    # (O_CREAT | O_EXCL) so a competing file is never overwritten.
                    target = _unique(target)
                    try:
                        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                    except FileExistsError:
                        target = _unique(target)
                        continue
                    try:
                        with os.fdopen(fd, "wb") as dst_f, open(partial, "rb") as src_f:  # noqa: ASYNC230
                            shutil.copyfileobj(src_f, dst_f, 1 << 20)
                    except BaseException:
                        with contextlib.suppress(OSError):
                            target.unlink(missing_ok=True)
                        raise
                    break
            else:
                raise ValueError("too many files with this name")
        finally:
            partial.unlink(missing_ok=True)
        actual_rel = target.relative_to(session_dir).as_posix()
        await _respond(writer, 201, "application/json", json.dumps({"name": actual_rel}).encode())

    # ---- the player's files ------------------------------------------------------
    def _areas(self) -> dict[str, tuple[str, Path]]:
        games = self.ctx.paths.games
        return {"roms": ("ROMs", self.ctx.paths.roms), "romm": ("Downloaded from RomM", games / "romm"),
                "bios": ("BIOS & firmware", self.ctx.paths.bios), "saves": ("Saves", games / "saves"),
                "states": ("Save states", games / "states"), "screenshots": ("Screenshots", games / "screenshots"),
                "inbox": ("Inbox", self.ctx.paths.inbox),
                "themes": ("Themes", self.ctx.paths.themes),
                "logs": ("Logs", games / "logs")}

    async def _remote_status(self, device_id: str) -> dict:
        status = await self.ctx.remote.rpc_status()
        requests = self.ctx.remote.device_requests(device_id)
        fields = ("enabled", "keys", "command", "adminConfigured", "adminCommand", "adminKeys")
        return {**{k: status.get(k) for k in fields},
                "pending": [r for r in requests if r["state"] == "pending"],
                "requests": requests}

    async def _fs_route(self, method, action, query, headers, reader, writer) -> None:
        arg = lambda name: (query.get(name) or [""])[0]
        if method == "GET" and action == "roots":
            await _json(writer, self._fs.roots_payload())
        elif method == "GET" and action == "list":
            hidden = arg("hidden") in ("1", "true", "yes")
            await _json(writer, self._fs.list_dir(arg("root"), arg("path"), show_hidden=hidden))
        elif method == "GET" and action == "download":
            inline = arg("inline") in ("1", "true", "yes")
            await self._fs.download(arg("root"), arg("path"), writer, inline=inline)
        elif method == "PUT" and action == "upload":
            try:
                length = _length(headers)
            except ValueError:
                await _respond(writer, 411, "text/plain", b"Content-Length required")
                return
            subpath = arg("rel") or arg("name")
            overwrite = arg("overwrite") in ("1", "true", "yes")
            res = await self._fs.upload(
                arg("root"), arg("path"), subpath, length, headers, reader, writer, overwrite=overwrite,
            )
            await _respond(writer, 201, "application/json", json.dumps(res).encode())
        elif method == "GET" and action == "read":
            await _json(writer, self._fs.read_text(arg("root"), arg("path")))
        elif method == "POST" and action == "write":
            body = await _read_json_large(reader, headers, 4 << 20)
            await _json(writer, self._fs.write_text(
                str(body.get("root") or ""), str(body.get("path") or ""), body.get("content"),
            ))
        elif method == "POST" and action == "mkdir":
            body = await _read_json(reader, headers)
            await _json(writer, {"name": self._fs.mkdir(
                str(body.get("root") or ""), str(body.get("path") or ""), str(body.get("name") or ""),
            )})
        elif method == "POST" and action == "rename":
            body = await _read_json(reader, headers)
            await _json(writer, {"name": self._fs.rename(
                str(body.get("root") or ""), str(body.get("path") or ""), str(body.get("to") or ""),
            )})
        elif method == "POST" and action == "delete":
            body = await _read_json_large(reader, headers, 256 << 10)
            await _json(writer, await self._fs.delete(body.get("items")))
        elif method == "POST" and action == "copy":
            body = await _read_json_large(reader, headers, 256 << 10)
            await _json(writer, await self._fs.copy(
                body.get("items"), str(body.get("destRoot") or ""), str(body.get("destPath") or ""),
            ))
        elif method == "POST" and action == "move":
            body = await _read_json_large(reader, headers, 256 << 10)
            await _json(writer, await self._fs.move(
                body.get("items"), str(body.get("destRoot") or ""), str(body.get("destPath") or ""),
            ))
        elif method == "POST" and action == "zip-prepare":
            body = await _read_json_large(reader, headers, 256 << 10)
            await _json(writer, self._fs.prepare_zip(body.get("items"), str(body.get("name") or "")))
        elif method == "GET" and action == "zip":
            items, zip_name = self._fs.consume_zip(arg("token"))
            await self._fs.zip_download(items, zip_name, writer)
        elif method == "POST" and action == "zip":
            body = await _read_json_large(reader, headers, 256 << 10)
            await self._fs.zip_download(body.get("items"), str(body.get("name") or ""), writer)
        elif method == "POST" and action == "extract":
            body = await _read_json(reader, headers)
            await _json(writer, await self._fs.extract(
                str(body.get("root") or ""), str(body.get("path") or ""), str(body.get("destPath") or ""),
            ))
        else:
            await _respond(writer, 404, "text/plain", b"Not found")

    def _path_changed(self, path: Path) -> None:
        watched = (
            self.ctx.paths.roms,
            self.ctx.paths.games / "romm",
            self.ctx.paths.bios,
            self.ctx.paths.inbox,
            self.ctx.paths.themes,
        )
        for root in watched:
            with contextlib.suppress(OSError):
                rr = root.resolve()
                if path == rr or rr in path.parents:
                    self._schedule_refresh()
                    return

    def _area_list(self) -> dict:
        usage = shutil.disk_usage(self.ctx.paths.games)
        return {"areas": [{"id": k, "name": name} for k, (name, _) in self._areas().items()],
                "free": usage.free, "total": usage.total}

    def _resolve(self, area: str, rel: str) -> Path:
        """A path inside one of the areas, or PermissionError (no way out by
        '..' or a link; links between areas, e.g. ROMs into RomM's, are fine)."""
        areas = self._areas()
        if area not in areas:
            raise FileNotFoundError(area)
        root = areas[area][1]
        root.mkdir(parents=True, exist_ok=True)
        parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            raise PermissionError(rel)
        target = (root.joinpath(*parts)).resolve()
        roots = [r.resolve() for _, r in areas.values() if r.exists()]
        if not any(target == r or r in target.parents for r in roots):
            raise PermissionError(rel)
        return target

    def _entry(self, area: str, rel: str) -> Path:
        """What to delete or rename: a link itself, never what it points to."""
        folder, _, name = rel.replace("\\", "/").rstrip("/").rpartition("/")
        path = self._resolve(area, rel)
        entry = self._resolve(area, folder) / name if name not in ("", ".") else path
        return entry if entry.is_symlink() else path

    def _list(self, area: str, rel: str) -> dict:
        folder = self._resolve(area, rel)
        if not folder.is_dir():
            raise FileNotFoundError(rel)
        entries = []
        for p in folder.iterdir():
            if p.name.startswith("."):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            entries.append({"name": p.name, "dir": p.is_dir(), "size": 0 if p.is_dir() else st.st_size,
                            "mtime": st.st_mtime})
        entries.sort(key=lambda e: (not e["dir"], e["name"].casefold()))
        return {"area": area, "path": rel.strip("/"), "entries": entries}

    async def _download(self, area: str, rel: str, writer) -> None:
        path = self._resolve(area, rel)
        if not path.is_file():
            raise FileNotFoundError(rel)
        size = path.stat().st_size
        quoted = urllib.parse.quote(path.name)
        head = ["HTTP/1.1 200 OK", "Content-Type: application/octet-stream", f"Content-Length: {size}",
                f"Content-Disposition: attachment; filename*=UTF-8''{quoted}", "Connection: close",
                "Cache-Control: no-store", "X-Content-Type-Options: nosniff"]
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode("latin-1"))
        with open(path, "rb") as f:  # noqa: ASYNC230
            while chunk := f.read(1 << 20):
                writer.write(chunk)
                await writer.drain()

    async def _delete(self, area: str, rel: str) -> None:
        path = self._entry(area, rel)
        if path in [r.resolve() for _, r in self._areas().values()]:
            raise PermissionError(rel)          # never a whole area
        if not path.exists() and not path.is_symlink():
            raise FileNotFoundError(rel)
        if path.is_dir() and not path.is_symlink():
            await asyncio.to_thread(shutil.rmtree, path)
        else:
            path.unlink()
        log.info("companion: deleted %s/%s", area, rel)
        self._changed(area)

    def _rename(self, area: str, rel: str, to: str) -> str:
        path = self._entry(area, rel)
        name = safe_filename(to)
        if not name or path in [r.resolve() for _, r in self._areas().values()]:
            raise ValueError("That name cannot be used.")
        target = path.with_name(name)
        if target.exists():
            raise FileExistsError(name)
        path.rename(target)
        self._changed(area)
        return name

    def _mkdir(self, area: str, rel: str, name: str) -> str:
        folder = self._resolve(area, rel)
        name = safe_filename(name)
        if not name:
            raise ValueError("That name cannot be used.")
        (folder / name).mkdir()
        return name

    def _changed(self, area: str) -> None:
        if area in ("roms", "romm", "bios", "inbox"):
            self._schedule_refresh()      # the library follows the files

    def _schedule_refresh(self) -> None:
        """Sort the Inbox once a batch of uploads has settled."""
        if self._refresh_handle:
            self._refresh_handle.cancel()
        loop = asyncio.get_running_loop()
        self._refresh_handle = loop.call_later(3.0, self.ctx.library.refresh)


# ---- helpers -------------------------------------------------------------------
def lan_peer(address: str) -> bool:
    """A home-network peer: RFC1918, IPv6 unique-local, link-local or loopback
    (IPv4-mapped IPv6 judged by its IPv4 address). Anything else, and anything
    that does not parse, is refused."""
    import ipaddress
    try:
        ip = ipaddress.ip_address(str(address or "").split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_link_local:
        return True
    if isinstance(ip, ipaddress.IPv4Address):
        return any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
    return ip in ipaddress.ip_network("fc00::/7")


def safe_filename(name: str) -> str:
    """A plain file name: no directories, no hidden files, no odd characters."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = SAFE_NAME.sub("_", name).lstrip(". ").strip()
    if len(name.encode("utf-8", "replace")) <= MAX_NAME:
        return name
    # Shortened by bytes, as the disk counts them, and with its extension.
    stem, dot, ext = name.rpartition(".")
    ext = dot + ext if stem and len(ext.encode("utf-8", "replace")) <= 16 else ""
    stem = name[:len(name) - len(ext)] if ext else name
    room = MAX_NAME - len(ext.encode("utf-8", "replace"))
    return stem.encode("utf-8", "replace")[:room].decode("utf-8", "ignore").rstrip() + ext


def _same(a: str, b: str) -> bool:
    """Secrets compared in constant time; anything can be typed or sent, and
    compare_digest refuses text that is not plain ASCII."""
    return secrets.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def _same_origin(headers: dict[str, str]) -> bool:
    """Whether a request that changes something comes from the console's own
    page. Browsers name the page's origin on each one; a program that is not
    a browser (curl) has none, and no one else's cookie either."""
    # Some browsers inside apps send no origin, or "null": the page's address
    # answers then. With neither there is nothing to compare.
    origin = headers.get("origin", "")
    if origin in ("", "null"):
        referer = headers.get("referer", "")
        if not referer:
            return not origin
        origin = referer

    def place(url: str) -> tuple[str, str | None, int]:
        parts = urllib.parse.urlsplit(url)
        return parts.scheme.lower(), parts.hostname, parts.port or {"http": 80, "https": 443}.get(parts.scheme.lower(), 0)
    try:
        return place(origin) == place("http://" + headers["host"])
    except (KeyError, ValueError):
        return False


def _length(headers: dict[str, str]) -> int:
    length = int(headers.get("content-length", ""))
    if length < 0:
        raise ValueError("bad Content-Length")
    return length


def safe_folder(folder: str) -> str:
    """A single lowercase folder hint such as "psx" or "bios"."""
    return folder if re.fullmatch(r"[a-z0-9_-]{1,32}", folder or "") else ""


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise ValueError("too many files with this name")


def _cookie(header: str, name: str) -> str:
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return ""


def _device_name(user_agent: str) -> str:
    for pattern, name in ((r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android phone"),
                          (r"Macintosh", "Mac"), (r"Windows", "Windows PC"), (r"Linux", "Linux PC")):
        if re.search(pattern, user_agent):
            return name
    return "Browser"


def _peer(writer) -> str:
    """The address a request came from."""
    return str((writer.get_extra_info("peername") or ("",))[0])


def _lan_address() -> str:
    """This console's address on the home network (no packets are sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return socket.gethostname()


def _safe_relpath(raw: str) -> str:
    """A file's path inside a folder being sent, each part a safe name; ""
    for one that is not (empty, "..", absolute)."""
    parts = [p for p in raw.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return ""
    safe = [safe_filename(p) for p in parts]
    return "/".join(safe) if all(safe) else ""


def _page() -> bytes:
    try:
        return (WEB / "companion.html").read_bytes()
    except OSError:
        return PAGE_MISSING.encode()


async def _json(writer, value) -> None:
    await _respond(writer, 200, "application/json", json.dumps(value).encode())


async def _read_json_large(reader, headers, limit: int) -> dict:
    try:
        length = int(headers.get("content-length", "0"))
    except ValueError:
        length = 0
    if not 0 < length <= limit:
        raise ValueError("bad request body")
    try:
        value = json.loads(await asyncio.wait_for(reader.readexactly(length), 30))
    except ValueError as err:
        raise ValueError("bad request body") from err
    if not isinstance(value, dict):
        raise ValueError("bad request body")  # noqa: TRY004 - HTTP handler maps ValueError to 400.
    return value


async def _read_json(reader, headers) -> dict:
    try:
        length = int(headers.get("content-length", "0"))
    except ValueError:
        length = 0
    if not 0 < length <= 16384:
        raise ValueError("bad request body")
    try:
        value = json.loads(await asyncio.wait_for(reader.readexactly(length), 30))
    except ValueError as err:
        raise ValueError("bad request body") from err
    if not isinstance(value, dict):
        raise ValueError("bad request body")  # noqa: TRY004 - HTTP handler maps ValueError to 400.
    return value


async def _respond(writer, status: int, content_type: str, body: bytes,
                   extra: dict[str, str] | None = None) -> None:
    reasons = {200: "OK", 201: "Created", 303: "See Other", 400: "Bad Request", 403: "Forbidden",
               404: "Not Found", 409: "Conflict", 411: "Length Required", 500: "Internal Server Error",
               507: "Insufficient Storage"}
    head = [f"HTTP/1.1 {status} {reasons.get(status, 'OK')}", f"Content-Type: {content_type}",
            f"Content-Length: {len(body)}", "Connection: close", "Cache-Control: no-store",
            "X-Content-Type-Options: nosniff",
            # Not "no-referrer": browsers then send the PIN form with
            # "Origin: null", which _same_origin has to refuse.
            "Referrer-Policy: same-origin",
            # Never inside another site's page, where a tap could be tricked.
            "Content-Security-Policy: frame-ancestors 'none'", "X-Frame-Options: DENY"]
    head += [f"{k}: {v}" for k, v in (extra or {}).items()]
    try:
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body)
        await writer.drain()
    except ConnectionError:
        pass


_BRAND_ASSETS: dict[str, tuple[str, str]] = {
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/favicon.ico": ("favicon.ico", "image/x-icon"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    "/header-mark.svg": ("header-mark.svg", "image/svg+xml"),
}

_VENDOR_ASSETS: dict[str, tuple[str, str]] = {
    "/vendor/xterm.min.js": ("xterm.min.js", "application/javascript; charset=utf-8"),
    "/vendor/xterm.css": ("xterm.css", "text/css; charset=utf-8"),
    "/vendor/addon-fit.min.js": ("addon-fit.min.js", "application/javascript; charset=utf-8"),
}

_STYLE = """
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<style>
 body{font-family:system-ui,sans-serif;background:#12141a;color:#eef0f5;margin:0;padding:24px;max-width:640px}
 h1{font-size:22px;margin:0 0 4px} p{color:#9aa1b2;line-height:1.5}
 .drop{border:2px dashed #3a4152;border-radius:14px;padding:32px;text-align:center;margin:20px 0;cursor:pointer}
 .drop.over{border-color:#5aa0ff;background:#1b2130}
 select,button{font:inherit;padding:8px 12px;border-radius:8px;border:1px solid #3a4152;background:#1b1f29;color:inherit}
 ul{list-style:none;padding:0} li{padding:8px 0;border-bottom:1px solid #232836;display:flex;justify-content:space-between;gap:12px}
 .bar{height:4px;background:#232836;border-radius:2px;margin-top:6px}.bar i{display:block;height:100%;background:#5aa0ff;border-radius:2px}
 .err{color:#ff7a7a}.ok{color:#6fd08c}
 .pair-form{display:flex;gap:10px;align-items:center;margin:18px 0}
 .pair-form input[name="pin"]{font:600 20px ui-monospace,monospace;letter-spacing:0.18em;text-transform:uppercase;padding:10px 14px;width:180px;text-align:center;border-radius:10px;border:1px solid #3a4152;background:#1b1f29;color:#eef0f5}
 .pair-form button{padding:11px 20px;font-weight:600;background:#5aa0ff;color:#0b1220;border:none;cursor:pointer}
</style>"""

PAGE_SIGN_IN_GONE = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>This sign-in link has expired</h1><p>Get a new QR code on your console.</p>"""

PAGE_SIGNED_IN = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1 class="ok">Signed in! You can return to your console.</h1>"""


def _sign_in_error(message: str, captured: str, entry: _SignIn, token: str) -> str:
    # A provider may quote just the code from a pasted redirect, or a bare
    # value from its query string. Remove those before the general redactor.
    for secret in (captured, entry.url, entry.session, token):
        if secret:
            message = message.replace(secret, "…")
    for value in re.findall(r"[?&#][^=&#]+=([^&#]+)", captured):
        message = message.replace(value, "…").replace(urllib.parse.unquote_plus(value), "…")
    return redact(message)


def _sign_in_page(name: str, url: str, error: str = "") -> bytes:
    return f"""<!doctype html><meta charset="utf-8"><title>Mudos</title>{_STYLE}
<style>
 a{{color:#5aa0ff;font-weight:600}}
 textarea{{box-sizing:border-box;width:100%;font:inherit;padding:12px;border-radius:8px;
           border:1px solid #3a4152;background:#1b1f29;color:inherit}}
 .pair-form{{display:block}}
</style>
<h1>Sign in to {html.escape(name)}</h1>
<p>1. Tap <a href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">Open sign-in page</a>
and sign in on your phone.</p>
<form method="post" class="pair-form" autocomplete="off">
 <p><label for="captured">2. Copy the final redirect URL from your browser’s address bar
 or the authorization code. Paste it below, then tap <b>Complete sign-in on console</b>.</label></p>
 <textarea id="captured" name="captured" rows="4" autocapitalize="none" spellcheck="false" required></textarea>
 <p class="err" role="alert">{html.escape(error)}</p>
 <button type="submit">Complete sign-in on console</button>
</form>""".encode()


_PAIR_FORM = """<form class="pair-form" method="post" action="/pair">
  <input name="pin" type="text" placeholder="ABC-DEF" autocomplete="one-time-code" autocapitalize="characters" spellcheck="false" autofocus required>
  <button type="submit">Pair</button>
</form>"""

PAGE_UNPAIRED = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>Pair this device</h1>
<p>On the console, open <b>Tools &rsaquo; Files from phone or computer</b>. Scan the QR code with a phone, or enter the 6-character code shown on screen:</p>
{_PAIR_FORM}"""

PAGE_UNPAIRED_ERROR = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>Pair this device</h1>
<p class="err">That code did not match or has expired. Check the code on the console and try again.</p>
<p>On the console, open <b>Tools &rsaquo; Files from phone or computer</b>. Scan the QR code with a phone, or enter the 6-character code shown on screen:</p>
{_PAIR_FORM}"""

PAGE_EXPIRED = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>That pairing code has expired</h1>
<p>Open <b>Tools &rsaquo; Files from phone or computer</b> on the console again for a fresh code.</p>"""

PAGE_MISSING = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>The companion page is missing</h1><p>Reinstall the console software.</p>"""


PAGE_REQUEST_GONE = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>This link is no longer good</h1>
<p>Check the address against the one on the console. Once a file has been taken, or the console has restarted, it shows a new one.</p>"""

PAGE_CONTROLLER = f"""<!doctype html><title>Pair Controller — Mudos</title>{_STYLE}
<h1>Pair a controller</h1>
<p>Put your controller into Bluetooth pairing mode, then tap it below to connect it to Mudos.</p>
<p><button id="scan">Scan for devices</button> <span id="msg" style="margin-left:8px;color:#9aa1b2"></span></p>
<ul id="list"></ul>
<script>
const list = document.getElementById("list"), msg = document.getElementById("msg"), scan = document.getElementById("scan");
const base = location.pathname.replace(/\\/+$/, "");
function esc(s) {{ return String(s || "").replace(/[&<>"]/g, c => ({{ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;" }}[c])); }}
function render(st) {{
  if (!st || !st.available) {{ msg.className = "err"; msg.textContent = "Bluetooth is not available on this console."; return; }}
  const devs = (st.devices || []).slice().sort((a, b) => (b.isController - a.isController) || (b.connected - a.connected) || a.name.localeCompare(b.name));
  list.innerHTML = "";
  if (!devs.length) {{ list.innerHTML = "<li><span>No Bluetooth devices seen yet. Tap Scan.</span></li>"; return; }}
  for (const d of devs) {{
    const li = document.createElement("li");
    const info = document.createElement("div");
    info.innerHTML = "<b>" + esc(d.name) + "</b><br><small style='color:#9aa1b2'>" + esc(d.address)
      + (d.isController ? ", controller" : "") + (d.connected ? ", connected" : d.paired ? ", paired" : "") + "</small>";
    const btn = document.createElement("button");
    btn.textContent = d.connected ? "Connected" : "Pair & Connect";
    btn.disabled = !!d.connected;
    btn.onclick = async () => {{
      btn.disabled = true; btn.textContent = "Connecting…"; msg.className = ""; msg.textContent = "Pairing " + d.name + "…";
      const r = await fetch(base + "/connect?address=" + encodeURIComponent(d.address), {{ method: "POST" }});
      const j = await r.json().catch(() => ({{}}));
      if (r.ok && j.ok) {{
        render(j.status); msg.className = "ok"; msg.textContent = d.name + " connected!";
        if (j.used) {{
          clearInterval(polling); msg.textContent += " You can close this page.";
          document.querySelectorAll("button").forEach(b => b.disabled = true);
        }}
      }}
      else {{ msg.className = "err"; msg.textContent = j.message || "Could not connect."; btn.disabled = false; btn.textContent = "Pair & Connect"; }}
    }};
    li.append(info, btn); list.append(li);
  }}
}}
async function load() {{
  const r = await fetch(base + "/devices");
  if (r.ok) render(await r.json());
}}
scan.onclick = async () => {{
  scan.disabled = true; msg.className = ""; msg.textContent = "Scanning for 6 seconds…";
  const r = await fetch(base + "/scan", {{ method: "POST" }});
  if (r.ok) {{ render(await r.json()); msg.textContent = "Scan finished."; }}
  else {{ msg.className = "err"; msg.textContent = "Scan failed."; }}
  scan.disabled = false;
}};
load();
const polling = setInterval(load, 4000);
</script>"""

PAGE_SEND = f"""<!doctype html><title>Send to Mudos</title>{_STYLE}
<h1 id="title"></h1><p id="ask" style="color:#eef0f5"></p><p id="facts" style="color:#eef0f5"></p><p id="note"></p>
<label class="drop" id="drop">Choose the file<input id="file" type="file" hidden></label>
<label class="drop" id="dropdir" hidden>Or choose the folder<input id="dir" type="file" webkitdirectory hidden></label>
<p id="name"></p><div class="bar" id="bar" hidden><i id="fill" style="width:0"></i></div>
<p id="result"></p>
<script>
const d = __DATA__;
for (const k of ["title", "ask", "note"]) document.getElementById(k).textContent = d[k];
for (const f of d.facts) {{ const b = document.createElement("b"); b.textContent = f.label + ": ";
                            document.getElementById("facts").append(b, f.value, document.createElement("br")) }}
const file = document.getElementById("file"), dir = document.getElementById("dir"), result = document.getElementById("result");
const bar = document.getElementById("bar"), fill = document.getElementById("fill"), name = document.getElementById("name");
if (d.accept && !d.folder) file.accept = d.accept + ",.zip";
if (d.folder) {{ document.getElementById("drop").firstChild.textContent = "Choose a file (an image, or a zip of the folder)";
                 document.getElementById("dropdir").hidden = !("webkitdirectory" in dir) }}
function put(url, body, onprogress) {{
  return new Promise(resolve => {{
    const x = new XMLHttpRequest();
    x.open(body === null ? "POST" : "PUT", url);
    if (onprogress) x.upload.onprogress = onprogress;
    x.onload = () => {{ let m = ""; try {{ m = JSON.parse(x.responseText).message || "" }} catch (e) {{ m = x.responseText }}
                       resolve({{ ok: x.status < 300, message: m }}) }};
    x.onerror = () => resolve({{ ok: false, message: "The upload stopped." }});
    x.send(body);
  }});
}}
function done(r) {{
  if (r.ok) {{ result.className = "ok"; result.textContent = r.message;
              document.getElementById("drop").hidden = document.getElementById("dropdir").hidden = true }}
  else {{ result.className = "err"; result.textContent = r.message + " Choose again to try again."; fill.style.width = "0" }}
}}
file.onchange = async () => {{
  const f = file.files[0]; if (!f) return;
  name.textContent = f.name; result.textContent = ""; result.className = ""; bar.hidden = false;
  done(await put(location.pathname + "?name=" + encodeURIComponent(f.name), f,
                 e => fill.style.width = (e.loaded / e.total * 100) + "%"));
}};
dir.onchange = async () => {{
  const files = [...dir.files]; if (!files.length) return;
  const total = files.reduce((n, f) => n + f.size, 0); let sent = 0;
  result.textContent = ""; result.className = ""; bar.hidden = false;
  for (const [i, f] of files.entries()) {{
    name.textContent = (i + 1) + " of " + files.length + ": " + f.webkitRelativePath;
    const r = await put(location.pathname + "?path=" + encodeURIComponent(f.webkitRelativePath) + (i ? "" : "&first=1"), f,
                        e => fill.style.width = ((sent + e.loaded) / total * 100) + "%");
    if (!r.ok) {{ done(r); return }}
    sent += f.size;
  }}
  name.textContent = "Checking it on the console…";
  done(await put(location.pathname + "?done=1", null));
}};
</script>"""
