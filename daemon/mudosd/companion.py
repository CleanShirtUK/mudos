"""The companion page: add files to the console from a phone or computer.

No keyboard on the console means files arrive from elsewhere. Any browser on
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
import json
import logging
import re
import secrets
import shutil
import socket
import time
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING

from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context

log = logging.getLogger("mudosd.companion")

PORT = 8090
PAIR_TTL = 300.0
COOKIE = "mudos_device"
MAX_HEADER = 16 * 1024
# Folder hints a player may pick for files the console cannot identify itself.
SAFE_NAME = re.compile(r"[^\w .,()\[\]+&!'#@-]", re.UNICODE)


class Companion:
    def __init__(self, ctx: "Context", port: int = PORT) -> None:
        self.ctx = ctx
        self.port = port
        self._server: asyncio.base_events.Server | None = None
        self._pair_code = ""
        self._pair_until = 0.0
        self._refresh_handle: asyncio.TimerHandle | None = None

    # ---- lifecycle -------------------------------------------------------------
    async def start(self) -> None:
        try:
            self._server = await asyncio.start_server(self._handle, host="0.0.0.0", port=self.port,
                                                      reuse_address=True)
            log.info("companion page on port %d", self.port)
        except OSError as err:
            log.warning("companion page unavailable: %s", err)

    async def close(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    # ---- devices -----------------------------------------------------------------
    def _devices(self) -> dict[str, dict]:
        return dict(self.ctx.db.setting("companion.devices", {}) or {})

    def _save_devices(self, devices: dict[str, dict]) -> None:
        self.ctx.db.set_setting("companion.devices", devices)

    def _device_for(self, token: str) -> str | None:
        if not token:
            return None
        for device_id, device in self._devices().items():
            if secrets.compare_digest(device.get("token", ""), token):
                return device_id
        return None

    # ---- RPC -----------------------------------------------------------------------
    def rpc_status(self) -> dict:
        pairing = self._pair_code and time.monotonic() < self._pair_until
        base = f"http://{_lan_address()}:{self.port}"
        return {
            "running": self._server is not None,
            "url": base + "/",
            "pairUrl": f"{base}/pair?code={self._pair_code}" if pairing else "",
            "pairExpires": max(0, int(self._pair_until - time.monotonic())) if pairing else 0,
            "devices": [{"id": k, "name": v.get("name", "Device"), "added": v.get("added", 0),
                         "lastSeen": v.get("lastSeen", 0)} for k, v in self._devices().items()],
        }

    def rpc_start_pairing(self) -> dict:
        if not self._server:
            raise RpcError("the companion page is not running")
        self._pair_code = secrets.token_urlsafe(9)
        self._pair_until = time.monotonic() + PAIR_TTL
        return self.rpc_status()

    def rpc_stop_pairing(self) -> None:
        self._pair_code, self._pair_until = "", 0.0

    def rpc_remove_device(self, device_id: str) -> None:
        devices = self._devices()
        if devices.pop(device_id, None) is not None:
            self._save_devices(devices)
            self._push()

    def _push(self) -> None:
        self.ctx.rpc.notify("companion.changed", self.rpc_status())

    # ---- HTTP ------------------------------------------------------------------------
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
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
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError,
                ConnectionError):
            pass
        except ValueError as err:
            await _respond(writer, 400, "text/plain", str(err).encode())
        except Exception:  # noqa: BLE001 - never let one request take the daemon down
            log.exception("companion request failed")
            await _respond(writer, 500, "text/plain", b"Something went wrong.")
        finally:
            writer.close()

    async def _route(self, method, path, query, headers, reader, writer) -> None:
        if method == "GET" and path == "/pair":
            await self._pair(query, headers, writer)
            return
        device = self._device_for(_cookie(headers.get("cookie", ""), COOKIE))
        if not device:
            await _respond(writer, 403, "text/html; charset=utf-8", PAGE_UNPAIRED.encode())
            return
        self._touch(device)
        if method == "GET" and path == "/":
            await _respond(writer, 200, "text/html; charset=utf-8", PAGE.encode())
        elif method == "GET" and path == "/api/inbox":
            await _respond(writer, 200, "application/json", json.dumps(self._inbox()).encode())
        elif method == "PUT" and path.startswith("/api/upload/"):
            await self._upload(path[len("/api/upload/"):], query, headers, reader, writer)
        else:
            await _respond(writer, 404, "text/plain", b"Not found")

    async def _pair(self, query, headers, writer) -> None:
        code = (query.get("code") or [""])[0]
        valid = (self._pair_code and time.monotonic() < self._pair_until
                 and secrets.compare_digest(code, self._pair_code))
        if not valid:
            await _respond(writer, 403, "text/html; charset=utf-8", PAGE_EXPIRED.encode())
            return
        self._pair_code, self._pair_until = "", 0.0  # one device per code
        token = secrets.token_urlsafe(32)
        devices = self._devices()
        device_id = secrets.token_hex(4)
        devices[device_id] = {"token": token, "name": _device_name(headers.get("user-agent", "")),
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

    async def _upload(self, raw_name, query, headers, reader, writer) -> None:
        name = safe_filename(urllib.parse.unquote(raw_name))
        folder = safe_folder((query.get("folder") or [""])[0])
        if not name:
            raise ValueError("bad file name")
        try:
            length = int(headers.get("content-length", ""))
        except ValueError:
            await _respond(writer, 411, "text/plain", b"Content-Length required")
            return
        if length > shutil.disk_usage(self.ctx.paths.games).free - (1 << 30):
            await _respond(writer, 507, "text/plain", b"Not enough space on the console")
            return
        dest_dir = self.ctx.paths.inbox / folder if folder else self.ctx.paths.inbox
        dest_dir.mkdir(parents=True, exist_ok=True)
        partial = dest_dir / f".{name}.{secrets.token_hex(3)}.partial"
        if headers.get("expect", "").lower() == "100-continue":
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
            await writer.drain()
        received = 0
        try:
            with open(partial, "wb") as out:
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
        log.info("companion: received %s (%d bytes)", target.relative_to(self.ctx.paths.inbox), length)
        self.ctx.rpc.notify("companion.received", {"name": target.name, "size": length})
        self._schedule_refresh()
        await _respond(writer, 201, "application/json", json.dumps({"name": target.name}).encode())

    def _schedule_refresh(self) -> None:
        """Sort the Inbox once a batch of uploads has settled."""
        if self._refresh_handle:
            self._refresh_handle.cancel()
        loop = asyncio.get_running_loop()
        self._refresh_handle = loop.call_later(3.0, self.ctx.library.refresh)


# ---- helpers -------------------------------------------------------------------
def safe_filename(name: str) -> str:
    """A plain file name: no directories, no hidden files, no odd characters."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = SAFE_NAME.sub("_", name).lstrip(".").strip()
    return name[:200]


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


def _lan_address() -> str:
    """This console's address on the home network (no packets are sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return socket.gethostname()


async def _respond(writer, status: int, content_type: str, body: bytes,
                   extra: dict[str, str] | None = None) -> None:
    reasons = {200: "OK", 201: "Created", 303: "See Other", 400: "Bad Request", 403: "Forbidden",
               404: "Not Found", 411: "Length Required", 500: "Internal Server Error",
               507: "Insufficient Storage"}
    head = [f"HTTP/1.1 {status} {reasons.get(status, 'OK')}", f"Content-Type: {content_type}",
            f"Content-Length: {len(body)}", "Connection: close", "Cache-Control: no-store",
            "X-Content-Type-Options: nosniff", "Referrer-Policy: no-referrer"]
    head += [f"{k}: {v}" for k, v in (extra or {}).items()]
    try:
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body)
        await writer.drain()
    except ConnectionError:
        pass


_STYLE = """
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
 body{font-family:system-ui,sans-serif;background:#12141a;color:#eef0f5;margin:0;padding:24px;max-width:640px}
 h1{font-size:22px;margin:0 0 4px} p{color:#9aa1b2;line-height:1.5}
 .drop{border:2px dashed #3a4152;border-radius:14px;padding:32px;text-align:center;margin:20px 0;cursor:pointer}
 .drop.over{border-color:#5aa0ff;background:#1b2130}
 select,button{font:inherit;padding:8px 12px;border-radius:8px;border:1px solid #3a4152;background:#1b1f29;color:inherit}
 ul{list-style:none;padding:0} li{padding:8px 0;border-bottom:1px solid #232836;display:flex;justify-content:space-between;gap:12px}
 .bar{height:4px;background:#232836;border-radius:2px;margin-top:6px}.bar i{display:block;height:100%;background:#5aa0ff;border-radius:2px}
 .err{color:#ff7a7a}.ok{color:#6fd08c}
</style>"""

PAGE_UNPAIRED = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>Pair this device first</h1>
<p>On the console, open <b>System &rsaquo; Add files from your phone</b> and scan the code shown there.</p>"""

PAGE_EXPIRED = f"""<!doctype html><title>Mudos</title>{_STYLE}
<h1>That pairing code has expired</h1>
<p>Open <b>System &rsaquo; Add files from your phone</b> on the console again for a fresh code.</p>"""

PAGE = f"""<!doctype html><title>Mudos &middot; Add files</title>{_STYLE}
<h1>Add files to your console</h1>
<p>Games, ROMs and BIOS files go to the console's Inbox, and the console sorts them
for you. If it can't tell which system a disc image belongs to, pick one first.</p>
<label>System <select id="folder">
 <option value="">Let the console decide</option>
 <option value="bios">BIOS / firmware</option>
 <option value="psx">PlayStation</option><option value="ps2">PlayStation 2</option>
 <option value="psp">PSP</option><option value="saturn">Saturn</option>
 <option value="segacd">Mega-CD / Sega CD</option><option value="dreamcast">Dreamcast</option>
 <option value="gamecube">GameCube</option><option value="wii">Wii</option>
 <option value="arcade">Arcade</option>
</select></label>
<div class="drop" id="drop">Tap to choose files, or drop them here
 <input type="file" id="pick" multiple hidden></div>
<ul id="queue"></ul>
<h1 style="font-size:17px;margin-top:28px">Waiting in the Inbox</h1>
<p id="free"></p><ul id="inbox"></ul>
<script>
const $ = id => document.getElementById(id);
const size = n => n > 1e9 ? (n/1e9).toFixed(1)+' GB' : n > 1e6 ? (n/1e6).toFixed(1)+' MB' : Math.ceil(n/1e3)+' KB';
let queue = Promise.resolve();
function add(files) {{
  for (const f of files) {{
    const li = document.createElement('li');
    li.innerHTML = `<span>${{f.name.replace(/[<>&]/g,'_')}}</span><span class="st">waiting</span>`;
    const bar = document.createElement('div'); bar.className = 'bar'; bar.innerHTML = '<i style="width:0"></i>';
    li.firstChild.appendChild(bar); $('queue').appendChild(li);
    queue = queue.then(() => send(f, li));
  }}
}}
function send(f, li) {{
  return new Promise(done => {{
    const x = new XMLHttpRequest();
    const folder = $('folder').value;
    x.open('PUT', '/api/upload/' + encodeURIComponent(f.name) + (folder ? '?folder=' + folder : ''));
    x.upload.onprogress = e => {{ li.querySelector('i').style.width = (100*e.loaded/e.total)+'%';
      li.querySelector('.st').textContent = Math.floor(100*e.loaded/e.total)+'%'; }};
    x.onload = () => {{ const ok = x.status === 201; li.querySelector('.st').textContent = ok ? 'sent' : x.responseText;
      li.querySelector('.st').className = 'st ' + (ok ? 'ok' : 'err'); refresh(); done(); }};
    x.onerror = () => {{ li.querySelector('.st').textContent = 'failed'; li.querySelector('.st').className='st err'; done(); }};
    x.send(f);
  }});
}}
async function refresh() {{
  const r = await fetch('/api/inbox'); if (!r.ok) return;
  const d = await r.json();
  $('free').textContent = size(d.free) + ' free on the console';
  $('inbox').innerHTML = d.files.length ? '' : '<li>Empty: everything has been sorted.</li>';
  for (const f of d.files) {{ const li = document.createElement('li');
    li.textContent = f.name; const s = document.createElement('span'); s.textContent = size(f.size);
    li.appendChild(s); $('inbox').appendChild(li); }}
}}
$('drop').onclick = () => $('pick').click();
$('pick').onchange = e => add(e.target.files);
$('drop').ondragover = e => {{ e.preventDefault(); $('drop').classList.add('over'); }};
$('drop').ondragleave = () => $('drop').classList.remove('over');
$('drop').ondrop = e => {{ e.preventDefault(); $('drop').classList.remove('over'); add(e.dataTransfer.files); }};
refresh(); setInterval(refresh, 5000);
</script>"""
