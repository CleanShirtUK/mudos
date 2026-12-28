"""Pure-Python headless driver for Blizzard's local Battle.net Update Agent (Agent.exe).

Implements the local HTTP API exposed by ``Agent.exe --internalclienttools``
(matching ``barncastle/Battle.Net-Installer``) so Mudos can install, update,
and uninstall Battle.net games directly through its own Downloads queue with
live progress, without launching the Battle.net desktop GUI.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .base import ProviderError
from .managed_launchers import partner_title
from .windows import umu_run

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger("mudosd.battlenet.agent")

AGENT_USER_AGENT = "phoenix-agent/1.0"
DEFAULT_AGENT_PORT = 1120

# TACT product key -> (Display title, Battle.net launch code, Agent UID, default folder name)
BATTLE_PRODUCTS: dict[str, tuple[str, str, str, str]] = {
    "s1": ("StarCraft", "S1", "s1", "StarCraft"),
    "s2": ("StarCraft II", "S2", "s2", "StarCraft II"),
    "pro": ("Overwatch 2", "Pro", "prometheus", "Overwatch"),
    "hsb": ("Hearthstone", "WTCG", "hs_beta", "Hearthstone"),
    "hero": ("Heroes of the Storm", "Hero", "heroes", "Heroes of the Storm"),
    "wow": ("World of Warcraft", "WoW", "wow", "World of Warcraft"),
    "wow_classic": ("World of Warcraft Classic", "WoW_wow_classic", "wow_classic", "World of Warcraft"),
    "wow_classic_era": ("World of Warcraft Classic Era", "WoW_wow_classic_era", "wow_classic_era", "World of Warcraft"),
    "d1": ("Diablo", "D1", "d1", "Diablo"),
    "d3": ("Diablo III", "D3", "diablo3", "Diablo III"),
    "osi": ("Diablo II: Resurrected", "OSI", "osi", "Diablo II Resurrected"),
    "fenris": ("Diablo IV", "Fen", "fenris", "Diablo IV"),
    "w1r": ("Warcraft I: Remastered", "W1R", "w1r", "Warcraft I Remastered"),
    "w2r": ("Warcraft II: Remastered", "W2R", "w2r", "Warcraft II Remastered"),
    "w3": ("Warcraft III", "W3", "w3", "Warcraft III"),
    "rtro": ("Blizzard Arcade Collection", "RTRO", "rtro", "Blizzard Arcade Collection"),
    "wlby": ("Crash Bandicoot 4: It's About Time", "WLBY", "wlby", "Crash Bandicoot 4"),
    "codhq": ("Call of Duty HQ", "CODHQ", "codhq", "Call of Duty"),
}

BATTLE_TITLE_ALIASES: dict[str, str] = {
    "overwatch": "pro",
    "diabloiiireaperofsoulsultimateeviledition": "d3",
    "diabloiiireaperofsouls": "d3",
    "starcraftremastered": "s1",
    "warcraftiiireforged": "w3",
    "callofduty": "codhq",
    "callofdutyblackops6": "codhq",
    "callofdutymodernwarfareiii": "codhq",
    "callofdutymodernwarfareii": "codhq",
    "callofdutywarzone": "codhq",
}

_AGENT_DIR_RE = re.compile(r"^Agent\.(\d+)$", re.IGNORECASE)

_AGENT_ERRORS = {
    2221: "This Battle.net product is not available for download on this account.",
    2421: "Insufficient disk space or system requirements not met for this Battle.net game.",
    3001: "This Battle.net game requires an active entitlement or encryption key on your account.",
}


# Official Microsoft Store ProductId -> Battle.net product code mapping
# (verified against Battle.net desktop client's XboxIPCManager catalog).
MS_STORE_BATTLE_PRODUCTS: dict[str, str] = {
    "9PK7TLLPD7GV": "w1r",     # Warcraft I: Remastered
    "9N0H62KZ3BXV": "fenris",  # Diablo IV
    "9N16SLB6FB96": "d1",      # Diablo
    "9N9DKMNL85XZ": "d3",      # Diablo III
    "9N2GWLMCHJTN": "s1",      # StarCraft: Remastered
    "9PB7921QZ087": "s2",      # StarCraft II
    "9PBRN7JS4XPC": "hero",    # Heroes of the Storm
    "9NPSLX5HNN3H": "osi",     # Diablo II: Resurrected
    "9P36DQX6W9CS": "pro",     # Overwatch 2
    "C1C4DZJPBC2V": "pro",     # Overwatch (Xbox PC bundle ID)
    "9NJRRVNZ8MRJ": "rtro",    # Blizzard Arcade Collection
    "9NM7J25GMDHP": "w2r",     # Warcraft II: Remastered
    "9NWB9PL1L2PQ": "w3",      # Warcraft III: Reforged
    "9NMW7RJ8FP94": "wlby",    # Crash Bandicoot 4: It's About Time
}


def resolve_battle_product(game: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """Resolve a Mudos game dict to (tact_product, launch_code, agent_uid, folder_name)."""
    raw_key = str(game.get("key") or "").strip()
    if ms_code := MS_STORE_BATTLE_PRODUCTS.get(raw_key.upper()):
        _title, launch_code, uid, folder = BATTLE_PRODUCTS[ms_code]
        return ms_code, launch_code, uid, folder
    key = raw_key.lower()
    if key in BATTLE_PRODUCTS:
        _title, launch_code, uid, folder = BATTLE_PRODUCTS[key]
        return key, launch_code, uid, folder
    extra = game.get("extra") or {}
    explicit = str(extra.get("battleProduct") or "").strip().lower()
    if explicit in BATTLE_PRODUCTS:
        _, launch_code, uid, folder = BATTLE_PRODUCTS[explicit]
        return explicit, launch_code, uid, folder
    norm = partner_title(str(game.get("title") or ""))
    if not norm:
        return None
    if alias_key := BATTLE_TITLE_ALIASES.get(norm):
        _, launch_code, uid, folder = BATTLE_PRODUCTS[alias_key]
        return alias_key, launch_code, uid, folder
    for prod_key, (known_title, launch_code, uid, folder) in BATTLE_PRODUCTS.items():
        if partner_title(known_title) == norm:
            return prod_key, launch_code, uid, folder
    for prod_key, (known_title, launch_code, uid, folder) in sorted(
        BATTLE_PRODUCTS.items(), key=lambda item: len(partner_title(item[1][0])), reverse=True
    ):
        known_norm = partner_title(known_title)
        if len(known_norm) >= 6 and norm.startswith(known_norm):
            return prod_key, launch_code, uid, folder
    return None


def find_agent_exe(wine_root: Path) -> Path | None:
    """Locate the newest Battle.net Agent.exe inside the Wine prefix."""
    agent_dir = wine_root / "drive_c/ProgramData/Battle.net/Agent"
    if not agent_dir.is_dir():
        return None
    versioned: list[tuple[int, Path]] = []
    try:
        for entry in agent_dir.iterdir():
            if not entry.is_dir():
                continue
            m = _AGENT_DIR_RE.match(entry.name)
            exe = entry / "Agent.exe"
            if m and exe.is_file():
                versioned.append((int(m.group(1)), exe))
    except OSError:
        return None
    if versioned:
        versioned.sort(key=lambda item: item[0], reverse=True)
        return versioned[0][1]
    fallback = agent_dir / "Agent.exe"
    return fallback if fallback.is_file() else None


def to_windows_path(host_path: Path, wine_root: Path) -> str:
    """Convert a Linux install path into a Wine Windows path for Agent.exe."""
    resolved = host_path.resolve()
    drive_c = (wine_root / "drive_c").resolve()
    try:
        rel = resolved.relative_to(drive_c)
        return "C:\\" + str(rel).replace("/", "\\")
    except ValueError:
        return "Z:" + str(resolved).replace("/", "\\")


def _loopback_listening_ports(uid: int) -> list[int]:
    """Read listening 127.0.0.1 TCP ports owned by ``uid`` from /proc/net/tcp."""
    ports: list[int] = []
    try:
        with open("/proc/net/tcp", encoding="ascii", errors="replace") as fh:
            next(fh, None)
            for line in fh:
                parts = line.split()
                if len(parts) < 8:
                    continue
                local, state, owner = parts[1], parts[3], parts[7]
                if state != "0A" or owner != str(uid):
                    continue
                ip_hex, _, port_hex = local.partition(":")
                if ip_hex not in ("0100007F", "00000000"):
                    continue
                port = int(port_hex, 16)
                if port > 0 and port not in ports:
                    ports.append(port)
    except OSError:
        return [DEFAULT_AGENT_PORT]
    if DEFAULT_AGENT_PORT in ports:
        ports.remove(DEFAULT_AGENT_PORT)
        ports.insert(0, DEFAULT_AGENT_PORT)
    return ports or [DEFAULT_AGENT_PORT]


def _agent_request(port: int, endpoint: str, method: str = "GET",
                   payload: dict[str, Any] | None = None,
                   auth_token: str = "", timeout: float = 10.0) -> dict[str, Any]:
    url = f"http://127.0.0.1:{port}/{endpoint.lstrip('/')}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"User-Agent": AGENT_USER_AGENT}
    if auth_token:
        headers["Authorization"] = auth_token
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace").strip()
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = {}
        if isinstance(body, dict) and body.get("error"):
            return body
        raise ProviderError(f"Battle.net Agent returned HTTP {err.code} for /{endpoint.lstrip('/')}.") from err
    except OSError as err:
        raise ProviderError(f"Could not reach Battle.net Agent on port {port}: {err}") from err
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError as err:
        raise ProviderError(f"Battle.net Agent returned unexpected output for /{endpoint.lstrip('/')}.") from err


def _check_agent_error(body: dict[str, Any], *, action: str = "install") -> None:
    code = body.get("error")
    if not isinstance(code, (int, float)) or code <= 0:
        return
    code_int = int(code)
    form = body.get("form")
    if isinstance(form, dict):
        for section in ("authentication", "game_dir", "min_spec"):
            node = form.get(section)
            if isinstance(node, dict):
                sec_err = node.get("error")
                if isinstance(sec_err, (int, float)) and sec_err > 0:
                    if section == "authentication":
                        raise ProviderError(
                            "Battle.net runtime needs signing in before installing games. "
                            "Open System › Accounts › Finish Battle.net sign-in."
                        )
                    if section == "game_dir":
                        raise ProviderError("Battle.net Agent rejected the install folder. Choose another drive.")
                    if section == "min_spec":
                        raise ProviderError("Insufficient disk space or system requirements not met for this game.")
    if msg := _AGENT_ERRORS.get(code_int):
        raise ProviderError(msg)
    raise ProviderError(f"Battle.net Agent could not {action} this game (error {code_int}).")


def _extract_progress(stats: dict[str, Any]) -> tuple[bool, float | None, int, int, float]:
    """Parse Agent.exe product stats into (complete, progress_0_to_1, downloaded, total, rate)."""
    complete = bool(stats.get("download_complete"))
    raw_progress = stats.get("progress")
    progress = float(raw_progress) if isinstance(raw_progress, (int, float)) else None
    if progress is not None:
        if progress > 1.0:
            progress = progress / 100.0
        progress = max(0.0, min(1.0, progress))
    downloaded = 0
    for key in ("bytes_downloaded", "downloaded_bytes", "completed_bytes"):
        val = stats.get(key)
        if isinstance(val, (int, float)) and val >= 0:
            downloaded = int(val)
            break
    total = 0
    for key in ("total_bytes", "download_size", "bytes_total"):
        val = stats.get(key)
        if isinstance(val, (int, float)) and val > 0:
            total = int(val)
            break
    rate = 0.0
    for key in ("current_download_rate", "download_rate", "download_speed"):
        val = stats.get(key)
        if isinstance(val, (int, float)) and val >= 0:
            rate = float(val)
            break
    return complete, progress, downloaded, total, rate


class BattleNetAgent:
    """Manages one headless Battle.net Agent.exe session over loopback HTTP."""

    def __init__(self, wine_root: Path, prefix: Path, env: dict[str, str]) -> None:
        self.wine_root = wine_root
        self.prefix = prefix
        self.env = env
        self.proc: asyncio.subprocess.Process | None = None
        self.port: int = 0
        self.auth_token: str = ""

    async def start(self, *, timeout: float = 30.0) -> None:
        exe = find_agent_exe(self.wine_root)
        if not exe:
            raise ProviderError(
                "Battle.net runtime is not set up yet. Open System › Accounts › Finish Battle.net sign-in."
            )
        umu = umu_run()
        if not umu:
            raise ProviderError("Windows game support (umu-run) is required for Battle.net.")
        # Reuse an already running Agent.exe if one responds to /agent.
        if await self._probe_existing():
            return
        run_env = {**os.environ, **self.env, "WINEPREFIX": str(self.prefix), "PROTON_VERB": "run"}
        self.proc = await asyncio.create_subprocess_exec(
            umu, str(exe), "--internalclienttools",
            env=run_env,
            cwd=str(exe.parent),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if await self._probe_existing():
                return
            await asyncio.sleep(0.4)
        await self.stop()
        raise ProviderError(
            "Battle.net Agent did not start in time. Open System › Accounts › Finish Battle.net sign-in and try again."
        )

    async def _probe_existing(self) -> bool:
        uid = os.getuid()
        ports = await asyncio.to_thread(_loopback_listening_ports, uid)
        for port in ports:
            try:
                body = await asyncio.to_thread(_agent_request, port, "agent", "GET", None, "", 1.5)
            except ProviderError:
                continue
            token = str(body.get("authorization") or "").strip()
            if token:
                self.port = port
                self.auth_token = token
                log.info("connected to Battle.net Agent on 127.0.0.1:%d", port)
                return True
        return False

    async def request(self, endpoint: str, method: str = "GET",
                      payload: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        return await asyncio.to_thread(
            _agent_request, self.port, endpoint, method, payload, self.auth_token, timeout
        )

    async def install_product(
        self,
        product: str,
        uid: str,
        install_dir: Path,
        *,
        locale: str = "enUS",
        country: str = "USA",
        geo_ip: str = "US",
        job: Job | None = None,
        poll_interval: float = 1.0,
    ) -> None:
        install_dir.mkdir(parents=True, exist_ok=True)
        win_dir = to_windows_path(install_dir, self.wine_root)
        if job:
            job.update(stage="Preparing Battle.net install", progress=-1, force=True)
        queue_resp = await self.request("install", "POST", {
            "instructions_patch_url": f"http://us.patch.battle.net:1119/{product}",
            "instructions_product": "NGDP",
            "monitor_pid": 12345,
            "uid": uid,
            "priority": {"insert_at_head": True, "value": 900},
        })
        _check_agent_error(queue_resp, action="queue")
        install_uri = str(queue_resp.get("response_uri") or "").strip().lstrip("/")
        if not install_uri:
            raise ProviderError("Battle.net Agent did not accept the install request.")

        loc_lower = locale.lower()
        start_resp = await self.request(install_uri, "POST", {
            "account_country": country,
            "finalized": True,
            "game_dir": win_dir,
            "geo_ip_country": geo_ip,
            "language": [loc_lower],
            "selected_asset_locale": loc_lower,
            "selected_locale": loc_lower,
            "shortcut": "none",
            "tome_torrent": "",
        })
        _check_agent_error(start_resp, action="start")

        update_resp = await self.request("update", "POST", {
            "uid": uid,
            "priority": {"insert_at_head": True, "value": 699},
        })
        _check_agent_error(update_resp, action="download")
        update_uri = str(update_resp.get("response_uri") or "").strip().lstrip("/")

        if not await self._poll_progress(install_uri, job=job, poll_interval=poll_interval) and (
            not update_uri or not await self._poll_progress(update_uri, job=job, poll_interval=poll_interval)
        ):
            raise ProviderError("Battle.net Agent stopped reporting download progress before finishing.")

    async def update_product(self, uid: str, *, job: Job | None = None, poll_interval: float = 1.0) -> None:
        if job:
            job.update(stage="Checking Battle.net update", progress=-1, force=True)
        resp = await self.request("update", "POST", {
            "uid": uid,
            "priority": {"insert_at_head": True, "value": 699},
        })
        _check_agent_error(resp, action="update")
        uri = str(resp.get("response_uri") or "").strip().lstrip("/")
        if not uri:
            return
        if not await self._poll_progress(uri, job=job, poll_interval=poll_interval):
            raise ProviderError("Battle.net Agent stopped reporting update progress before finishing.")

    async def uninstall_product(self, uid: str) -> bool:
        try:
            resp = await self.request("uninstall", "POST", {"uid": uid})
        except ProviderError:
            return False
        code = resp.get("error")
        return not (isinstance(code, (int, float)) and code > 0)

    async def _poll_progress(self, uri: str, *, job: Job | None, poll_interval: float) -> bool:
        missing_ticks = 0
        while True:
            stats = await self.request(uri, "GET")
            _check_agent_error(stats, action="download")
            complete, progress, downloaded, total, rate = _extract_progress(stats)
            if complete:
                if job:
                    job.update(stage="Finishing", progress=1.0, force=True)
                return True
            if progress is None:
                missing_ticks += 1
                if missing_ticks >= 3:
                    return False
            else:
                missing_ticks = 0
                if job:
                    kwargs: dict[str, Any] = {"stage": "Downloading", "progress": progress}
                    if downloaded:
                        kwargs["downloaded"] = downloaded
                    if total:
                        kwargs["total"] = total
                    if rate:
                        kwargs["rate"] = rate
                    job.update(**kwargs)
                if progress >= 1.0:
                    return True
            await asyncio.sleep(poll_interval)

    async def stop(self) -> None:
        if self.port and self.auth_token:
            try:
                await self.request("agent", "DELETE", timeout=5.0)
            except ProviderError:
                pass
        proc, self.proc = self.proc, None
        if proc and proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), timeout=5.0)
            except TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
