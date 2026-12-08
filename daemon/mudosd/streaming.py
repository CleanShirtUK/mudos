"""Streaming: play the console on another screen with Moonlight.

Sunshine does the streaming; the console owns it so nobody ever sees its web
page or its password. The daemon writes Sunshine's config, makes it a random
web login on first use (kept in the config folder, never shown), starts and
stops its user unit, and does pairing through Sunshine's local API: Moonlight
on the other device shows a four-digit PIN, the console notices the waiting
request and asks for that PIN on screen, entered with the controller.

The web interface listens on localhost only; Moonlight's own ports are open to
the home network while streaming is on. What Moonlight sees is one app,
"Console": whatever the console is showing, home screen or game.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import secrets
import socket
import ssl
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from . import procutil
from .rpc import RpcError
from .system import _address

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.streaming")

UNIT = "mudos-sunshine.service"
SUNSHINE = Path("/usr/bin/sunshine")
WEB_PORT = 47990          # Sunshine's default: its base port (47989) + 1
POLL = 2.0


class Streaming:
    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self.dir = ctx.paths.config / "sunshine"
        self._poll_task: asyncio.Task | None = None
        self._pending: dict[str, dict] = {}
        self._running = False

    # ---- lifecycle ---------------------------------------------------------
    @property
    def installed(self) -> bool:
        return SUNSHINE.exists()

    @property
    def enabled(self) -> bool:
        return bool(self.ctx.db.setting("streaming.enabled", False))

    async def start(self, restart: bool = False) -> None:
        """When the console's screen comes up: bring Sunshine up (again, after the
        session restarted, so it finds the new screen) if streaming is on."""
        if not (self.installed and self.enabled):
            return
        # Only a new screen needs a restart: a daemon update keeps a stream going.
        session = _screen_session()
        if restart and session and session == self.ctx.db.setting("streaming.session", "") \
                and await _is_active(UNIT):
            restart = False
        try:
            await _screen_lit()
            await self._up(restart)
            self.ctx.db.set_setting("streaming.session", session)
        except Exception:   # streaming is optional: never in the console's way
            log.exception("streaming did not start")

    async def close(self) -> None:
        if self._poll_task:
            self._poll_task.cancel()

    async def _up(self, restart: bool = False) -> None:
        await asyncio.to_thread(self._write_config)
        try:
            await procutil.run(["systemctl", "--user", "restart" if restart else "start", UNIT], timeout=30)
        except procutil.CommandError as err:
            raise RpcError(f"Streaming could not start: {err}") from err
        self._running = True
        if not self._poll_task or self._poll_task.done():
            self._poll_task = asyncio.get_running_loop().create_task(self._poll())

    async def _down(self) -> None:
        if self._poll_task:
            self._poll_task.cancel()
            self._poll_task = None
        await procutil.run(["systemctl", "--user", "stop", UNIT], timeout=30)
        self._running = False
        self._pending.clear()

    def _write_config(self) -> None:
        """Sunshine's settings, rewritten every start; pairings and login persist."""
        self.dir.mkdir(parents=True, exist_ok=True)
        apps = {"env": {}, "apps": [{"name": "Console", "image-path": "desktop.png"}]}
        (self.dir / "apps.json").write_text(json.dumps(apps, indent=2))
        conf = {
            "sunshine_name": socket.gethostname(),
            "origin_web_ui_allowed": "pc",          # web page and API: this machine only
            "capture": "kms",                        # whatever the screen shows, game or home
            "file_apps": self.dir / "apps.json",
            "file_state": self.dir / "state.json",   # paired devices
            "credentials_file": self.dir / "credentials.json",
            "log_path": self.dir / "sunshine.log",
            "min_log_level": "info",
            "notify_pre_releases": "disabled",
        }
        (self.dir / "sunshine.conf").write_text("".join(f"{k} = {v}\n" for k, v in conf.items()))
        login = self.dir / "login.json"
        if not login.exists():
            user, password = "mudos", secrets.token_urlsafe(24)
            subprocess.run([str(SUNSHINE), str(self.dir / "sunshine.conf"), "--creds", user, password],
                           check=True, capture_output=True, timeout=30)
            login.touch(mode=0o600)
            login.write_text(json.dumps({"user": user, "password": password}))

    # ---- Sunshine's local API ---------------------------------------------
    def _api_sync(self, method: str, path: str, body: dict | None = None) -> dict:
        login = json.loads((self.dir / "login.json").read_text())
        token = base64.b64encode(f"{login['user']}:{login['password']}".encode()).decode()
        request = urllib.request.Request(
            f"https://127.0.0.1:{WEB_PORT}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": "Basic " + token, "Content-Type": "application/json"})
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE        # Sunshine's own self-signed certificate, on localhost
        with urllib.request.urlopen(request, timeout=10, context=context) as response:
            return json.loads(response.read() or b"{}")

    async def _api(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            return await asyncio.to_thread(self._api_sync, method, path, body)
        except (OSError, urllib.error.URLError, ValueError) as err:
            raise RpcError("Streaming is not answering. Try again in a moment.") from err

    async def _poll(self) -> None:
        """Watch for devices asking to pair, so the console can ask for their PIN."""
        while True:
            await asyncio.sleep(POLL)
            try:
                pairings = (await self._api("GET", "/api/pin")).get("pairings") or []
            except RpcError:
                continue
            current = {p["id"]: {"id": p["id"], "name": _device_name(p),
                                 "address": p.get("address") or ""} for p in pairings if p.get("id")}
            for pid, request in current.items():
                if pid not in self._pending:
                    log.info("pairing requested from %s", request["address"] or "a device")
                    self.ctx.rpc.notify("streaming.pairingRequested", request)
            if current.keys() != self._pending.keys():
                self._pending = current
                self._push()

    def _push(self) -> None:
        self.ctx.rpc.notify("streaming.changed", {"pending": list(self._pending.values())})

    # ---- RPC -----------------------------------------------------------------
    async def rpc_status(self) -> dict:
        devices: list[dict] = []
        running = False
        if self.installed and self.enabled:
            running = await _is_active(UNIT)
            if running:
                try:
                    certs = (await self._api("GET", "/api/clients/list")).get("named_certs") or []
                    devices = [{"id": c.get("uuid", ""), "name": c.get("name") or ""} for c in certs]
                    # Paired before names came from addresses: Moonlight's placeholder
                    # ("roth") on all of them. Numbered, so they can be told apart.
                    generic = 0
                    for device in devices:
                        if not _device_name({"name": device["name"]}):
                            generic += 1
                            device["name"] = f"Moonlight device {generic}"
                except RpcError:
                    pass
        return {"installed": self.installed, "enabled": self.enabled, "running": running,
                "name": socket.gethostname(), "address": _address(),
                "devices": devices, "pending": list(self._pending.values())}

    async def rpc_set_enabled(self, enabled: bool) -> dict:
        if not self.installed:
            raise RpcError("Streaming is not installed on this console.")
        self.ctx.db.set_setting("streaming.enabled", bool(enabled))
        await (self._up() if enabled else self._down())
        status = await self.rpc_status()
        self.ctx.rpc.notify("streaming.changed", status)
        return status

    async def rpc_pair(self, pin: str, pairing_id: str = "", name: str = "") -> dict:
        """Answer a waiting device with the PIN its Moonlight shows."""
        if not (len(pin) == 4 and pin.isdigit()):
            raise RpcError("The PIN is four digits.")
        if not pairing_id:
            if len(self._pending) != 1:
                raise RpcError("No device is waiting to pair. Add this console in Moonlight first."
                               if not self._pending else "More than one device is waiting.")
            pairing_id = next(iter(self._pending))
        request = self._pending.get(pairing_id, {})
        name = name or _device_name(request) or f"Device {len((await self.rpc_status())['devices']) + 1}"
        result = await self._api("POST", "/api/pin", {"pairing_id": pairing_id, "pin": pin, "name": name})
        if result.get("status") is not True:
            raise RpcError("That PIN did not match. Check the one Moonlight shows and try again.")
        self._pending.pop(pairing_id, None)
        status = await self.rpc_status()
        self.ctx.rpc.notify("streaming.changed", status)
        return status

    async def rpc_cancel_pairing(self, pairing_id: str) -> None:
        await self._api("DELETE", "/api/pin", {"pairing_id": pairing_id})
        self._pending.pop(pairing_id, None)
        self._push()

    async def rpc_remove_device(self, device_id: str) -> dict:
        await self._api("POST", "/api/clients/unpair", {"uuid": device_id})
        status = await self.rpc_status()
        self.ctx.rpc.notify("streaming.changed", status)
        return status


def _screen_session() -> str:
    """Which gamescope is running (pid and start time): a new one is a new screen."""
    for proc in Path("/proc").iterdir():
        try:
            if proc.name.isdigit() and (proc / "comm").read_text().strip() == "gamescope-wl" \
                    and proc.stat().st_uid == os.getuid():
                return f"{proc.name}:{(proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]}"
        except OSError:
            continue
    return ""


def _device_name(request: dict) -> str:
    """What to call a device asking to pair. Moonlight sends the same placeholder
    name ("roth") from every device, so that one is replaced by its address."""
    name = (request.get("name") or "").strip()
    if name and name.lower() != "roth":
        return name
    return f"Device at {request['address']}" if request.get("address") else ""


async def _screen_lit(timeout: float = 30) -> None:
    """Wait until a connector shows something: Sunshine checks for a screen to
    capture as it starts, and the shell connects a moment before gamescope sets
    the mode."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if any(p.read_text().strip() == "enabled" for p in Path("/sys/class/drm").glob("card*-*/enabled")):
            await asyncio.sleep(1)   # and its first frame
            return
        await asyncio.sleep(0.5)
    log.warning("no screen lit after %.0f s; starting streaming anyway", timeout)


async def _is_active(unit: str) -> bool:
    proc = await asyncio.create_subprocess_exec("systemctl", "--user", "is-active", "--quiet", unit)
    return await proc.wait() == 0
