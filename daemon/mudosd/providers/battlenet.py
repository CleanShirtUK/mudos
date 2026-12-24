"""Battle.net store provider owned by Mudos.

Sign-in happens once in Mudos's controller web view (``account.battle.net``),
which also reads BattleTag and verifies whether an Xbox account is connected
for Game Pass entitlements. Installs run silently on an invisible ``Xvfb``
display driven inside Mudos's Downloads queue (streaming live byte progress and
download rate from Battle.net's log), and game launches hand off directly to
the game via Battle.net IPC while keeping Battle.net hidden and shutting it
down cleanly when the game exits.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import seed_accounts
from .base import LaunchSpec, ProviderError, SignIn
from .battlenet_agent import (
    BATTLE_PRODUCTS,
    _loopback_listening_ports,
    resolve_battle_product,
    to_windows_path,
)
from .managed_launchers import (
    BATTLE_CODE,
    BATTLE_NET,
    BATTLE_TITLES,
    XBOX_LINK_URLS,
    ManagedLauncher,
    partner_title,
)
from .windows import prepare_prefix, proton_path, umu_env, umu_run

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger("mudosd.battlenet")

CONNECTIONS_URL = XBOX_LINK_URLS[BATTLE_NET]
CAPTURE_PATTERN = r"^https://(?:[a-z0-9-]+\.)*account\.battle\.net/(?:connections|overview)(?:[/?#]|$)"
BATTLETAG_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9]{1,23}#\d{3,8})\b")
LOG_XBOX_RE = re.compile(r"hasActiveXboxConnection=(true|false)", re.IGNORECASE)
LOG_GAMEPASS_RE = re.compile(
    r"Feature changed:\s*external_license_game_pass(?:_pc|_standard|_core)?=true",
    re.IGNORECASE,
)
BATTLENET_QUIET_WINDOWS = (r"^Battle\.net",)
LOCAL_CERT_KEYS = (r"Software\Wow6432Node\Blizzard Entertainment\Battle.net",
                   r"Software\Blizzard Entertainment\Battle.net")
LOGIN_SITE = "https://account.battle.net/login/en/"     # what the client itself signs in with
_MAIN_WINDOW_RE = re.compile(
    r"Attempting to show main window\..*?isExpectingLogin=(true|false)",
    re.IGNORECASE,
)
_LOGGED_IN = b"Logged into Battle.net successfully"
_OFFLINE_RE = re.compile(r"Offline mode changed \(isOffline=(true|false)\)", re.IGNORECASE)
_XBOX_DL_RE = re.compile(
    r"InstallState \((?P<uid>[A-Za-z0-9_.-]+)/[^)]+\):[^\n]*dlProgress=progBytes=(?P<done>\d+)\s+playableBytes=\d+\s+totalBytes=(?P<total>\d+)\s+bps=(?P<bps>\d+)",
)
_PROD_DL_RE = re.compile(
    r"InstallState \((?P<uid>[A-Za-z0-9_.-]+)\):(?P<body>[^\n]+)",
)


def parse_install_log(text: str, uid: str) -> dict[str, Any]:
    """Parse a Battle.net session log for headless install progress and state."""
    uid_l = uid.casefold()
    uid_esc = re.escape(uid)
    flow_started = bool(
        re.search(rf"Starting InstallFlow\.\s+uid={uid_esc}\b", text, re.IGNORECASE)
        or re.search(rf"opType=Install\s+oldStatus=Off\s+newStatus=Pending\s+agentUid={uid_esc}\b", text, re.IGNORECASE)
    )
    started = bool(
        re.search(rf"opType=Install\s+oldStatus=Pending\s+newStatus=On\s+agentUid={uid_esc}\b", text, re.IGNORECASE)
        or re.search(rf"Install started:\s*{uid_esc}\b", text, re.IGNORECASE)
    )
    completed = bool(
        re.search(rf"Install completed:\s*{uid_esc}\b", text, re.IGNORECASE)
        or re.search(
            rf"InstallState \({uid_esc}/[^)]+\):[^\n]*installOpState=Complete[^\n]*state=Installed",
            text,
            re.IGNORECASE,
        )
        or (
            started
            and re.search(
                rf"InstallState \({uid_esc}\):[^\n]*playable=1[^\n]*currentStage=Complete",
                text,
                re.IGNORECASE,
            )
        )
    )
    already_installed = bool(
        not started
        and (
            "This product is already installed" in text
            or (
                "Attempting to show main window" in text
                and re.search(rf"InstallState \({uid_esc}/[^)]+\):[^\n]*state=Installed\b", text, re.IGNORECASE)
                and not flow_started
            )
        )
    )
    login_required = any(m.group(1).lower() == "true" for m in _MAIN_WINDOW_RE.finditer(text))
    flow_cancelled = "InstallFlowCancelled" in text

    downloaded = 0
    total = 0
    rate = 0.0
    progress = -1.0
    stage = "Preparing…"

    for m in _XBOX_DL_RE.finditer(text):
        if m.group("uid").casefold() != uid_l:
            continue
        downloaded = int(m.group("done"))
        total = max(total, int(m.group("total")))
        rate = float(m.group("bps"))
        if total > 0:
            progress = min(1.0, downloaded / total)
        started = True
        stage = "Downloading…"

    for m in _PROD_DL_RE.finditer(text):
        if m.group("uid").casefold() != uid_l:
            continue
        body = m.group("body")
        if sm := re.search(r"currentOperationStatus=(\w+)", body):
            op_status = sm.group(1)
            if op_status == "Initializing":
                stage = "Preparing…"
            elif op_status == "Running":
                stage = "Downloading…"
                started = True
            elif op_status == "Finalizing":
                stage = "Finalizing…"
                started = True
        if bm := re.search(r"bytesToDownload=(\d+)", body):
            total = max(total, int(bm.group(1)))
        if rm := re.search(r"downloadRemaining=(\d+)", body):
            rem = int(rm.group(1))
            if total > 0 and downloaded == 0:
                downloaded = max(0, total - rem)
                progress = min(1.0, downloaded / total)
        if (dm := re.search(r"downloadRate=(\d+)", body)) and rate == 0.0:
            rate = float(dm.group(1))
        if pm := re.search(r"\bprogress=([0-9]+(?:\.[0-9]+)?)", body):
            val = float(pm.group(1))
            if 0.0 <= val <= 1.0 and (progress < 0.0 or val > progress):
                progress = val

    if completed or already_installed:
        stage = "Installed"
        progress = 1.0
        if total > 0:
            downloaded = total

    return {
        "flow_started": flow_started,
        "started": started,
        "completed": completed,
        "already_installed": already_installed,
        "login_required": login_required,
        "flow_cancelled": flow_cancelled,
        "downloaded": downloaded,
        "total": total,
        "rate": rate,
        "progress": progress,
        "stage": stage,
    }


UNREACHABLE = "Can't reach Battle.net. Check the internet connection, then try again."


def _says_offline(text: str) -> bool:
    """The client's last word on it. For an install that has already failed
    only: it may be offline for a moment while it starts."""
    states = _OFFLINE_RE.findall(text)
    return bool(states) and states[-1].lower() == "true"


def _battlenet_answers() -> bool:
    """Whether Battle.net's sign-in site is up and in reach."""
    try:
        with urllib.request.urlopen(urllib.request.Request(LOGIN_SITE, headers={"User-Agent": "mudos"}), timeout=8):
            return True
    except urllib.error.HTTPError as err:
        return err.code < 500 and err.code != 429
    except (OSError, ValueError):       # no network, no name, a bad certificate
        return False


def not_started_reason(text: str) -> str:
    """Why a confirmed install never began to download. Offline, the client's
    Start Install stays greyed out."""
    if _says_offline(text):
        return UNREACHABLE
    return "Battle.net did not start downloading after confirming installation."


async def _unless_unreachable(text: str, reason: str) -> str:
    """`reason`, unless the network is why. A client with no cached login never
    logs isOffline: it stays on a login page that did not load (UAT 2026-12-24)."""
    if _says_offline(text) or not await asyncio.to_thread(_battlenet_answers):
        return UNREACHABLE
    return reason


def parse_launch_log(text: str, uid: str) -> dict[str, Any]:
    """Parse a Battle.net session log for direct game launch and exit tracking."""
    uid_esc = re.escape(uid)
    main_matches = list(_MAIN_WINDOW_RE.finditer(text))
    login_required = bool(main_matches and main_matches[-1].group(1).lower() == "true")
    ready = bool(
        (main_matches and main_matches[-1].group(1).lower() == "false")
        or ("Active product set to:" in text and not login_required)
    )
    launching = bool(
        re.search(rf"LaunchBinary:\s+uid={uid_esc}\b", text, re.IGNORECASE)
        or re.search(rf"Launched\s+[^\n]+-uid\s+{uid_esc}\b", text, re.IGNORECASE)
    )
    running_matches = list(
        re.finditer(
            rf"(?:Game is running:\s*{uid_esc}\b|opType=Execute\s+oldStatus=Pending\s+newStatus=On\s+agentUid={uid_esc}\b)",
            text,
            re.IGNORECASE,
        )
    )
    exited_matches = list(
        re.finditer(
            rf"(?:Game is no longer running:\s*{uid_esc}\b|opType=Execute\s+oldStatus=On\s+newStatus=Off\s+agentUid={uid_esc}\b)",
            text,
            re.IGNORECASE,
        )
    )
    running = bool(running_matches)
    exited = bool(exited_matches and running_matches and exited_matches[-1].start() > running_matches[-1].start())

    updating = False
    update_progress = -1.0
    uid_l = uid.casefold()
    for m in _PROD_DL_RE.finditer(text):
        if m.group("uid").casefold() != uid_l:
            continue
        body = m.group("body")
        if "currentOperation=Update" in body or "currentOperationStatus=Running" in body:
            updating = True
        if "currentOperation=UpToDate" in body or "playable=1" in body:
            updating = False
        if pm := re.search(r"\bprogress=([0-9]+(?:\.[0-9]+)?)", body):
            val = float(pm.group(1))
            if 0.0 <= val <= 1.0:
                update_progress = val

    return {
        "ready": ready,
        "login_required": login_required,
        "launching": launching,
        "running": running,
        "exited": exited,
        "updating": updating,
        "update_progress": update_progress,
    }


def _pick_xvfb_display() -> str:
    """Return an unused X11 display string (e.g. ``:88``) for silent Xvfb runs."""
    for num in range(88, 120):
        if not Path(f"/tmp/.X11-unix/X{num}").exists() and not Path(f"/tmp/.X{num}-lock").exists():
            return f":{num}"
    raise ProviderError("No free virtual display is available for Battle.net install.")

# Runs inside the authenticated account.battle.net page on capture (never reads
# passwords or cookies; only queries Blizzard's own same-origin account summary,
# connections status and, OBS-08, the account's games: games-and-subs lists
# the modern Battle.net titles the account owns, classic-games the older
# ones).
CAPTURE_SCRIPT = (
    "(function(){"
    "var done=false;"
    "function emit(payload){if(done)return;done=true;"
    "console.log('\\u0001mudos-capture\\u0001'+JSON.stringify(payload));}"
    "function get(path){return fetch(path,{credentials:'include'})"
    ".then(function(r){return r.ok?r.json():null;}).catch(function(){return null;});}"
    "setTimeout(function(){emit({url:location.href,text:(document.body?document.body.innerText:'').slice(0,12000)});},3500);"
    "Promise.all([get('/api/overview'),get('/api/connections'),get('/api/games-and-subs'),get('/api/classic-games')])"
    ".then(function(res){"
    "setTimeout(function(){"
    "emit({url:location.href,overview:res[0],connections:res[1],games:res[2],classicGames:res[3],"
    "text:(document.body?document.body.innerText:'').slice(0,12000)});"
    "},400);"
    "});"
    "})();"
)

# Blizzard's account-site title ids for the products whose id is well known
# (the same ids the client and Blizzard's own account pages use). Entries are
# matched by product code and name first; these cover a game listed by id only.
BATTLE_TITLE_IDS: dict[int, str] = {
    5730135: "wow",
    1465140039: "hsb",
    1214607983: "hero",
    5272175: "pro",
    17459: "d3",
    21298: "s2",
    21297: "s1",
}
# Names the account site uses that differ from the product table's.
BATTLE_OWNED_ALIASES: dict[str, str] = {
    "overwatch": "pro",
    "starcraftremastered": "s1",
    "starcraftanthology": "s1",
    "starcraftii": "s2",
    "starcraft2": "s2",
    "warcraftiii": "w3",
    "warcraftiiireforged": "w3",
    "diabloiiresurrected": "osi",
    "diablo2resurrected": "osi",
    "diabloiv": "fenris",
    "diablo4": "fenris",
    "diabloiii": "d3",
    "diablo3": "d3",
    "crashbandicoot4itsabouttime": "wlby",
    "worldofwarcraftclassic": "wow_classic",
}
# An account entry in these states is not playable, so not offered.
_INACTIVE_STATES = {"cancelled", "canceled", "banned", "suspended", "closed", "refunded", "revoked"}


def _owned_product_for(node: dict[str, Any]) -> str:
    """The BATTLE_PRODUCTS key one account-site game entry stands for, or ""."""
    uid_to_key = {uid.casefold(): key for key, (_t, _code, uid, _f) in BATTLE_PRODUCTS.items()}
    code_to_key = {code.casefold(): key for key, (_t, code, _u, _f) in BATTLE_PRODUCTS.items()}
    for field in ("productCode", "product", "programId", "uid", "titleCode", "gameCode"):
        raw = str(node.get(field) or "").strip().casefold()
        if not raw:
            continue
        if raw in BATTLE_PRODUCTS:
            return raw
        if raw in uid_to_key:
            return uid_to_key[raw]
        if raw in code_to_key:
            return code_to_key[raw]
    for field in ("localizedGameName", "gameName", "titleName", "name", "title"):
        name = str(node.get(field) or "").strip()
        if not name:
            continue
        norm = partner_title(name)
        if norm in BATTLE_OWNED_ALIASES:
            return BATTLE_OWNED_ALIASES[norm]
        if resolved := resolve_battle_product({"title": name}):
            return resolved[0]
    title_id = node.get("titleId")
    if isinstance(title_id, (int, str)) and str(title_id).isdigit():
        return BATTLE_TITLE_IDS.get(int(title_id), "")
    return ""


def parse_owned_products(payload: dict[str, Any]) -> list[str] | None:
    """Battle.net products the signed-in account owns, from the capture's
    games-and-subs / classic-games answers. None when neither answered (the
    page was not signed in, or Blizzard moved the endpoints): the list last
    known is kept then, never replaced by an empty one."""
    sources = [payload.get(key) for key in ("games", "classicGames")]
    if all(src is None for src in sources):
        return None
    owned: set[str] = set()
    for src in sources:
        for node in _walk_values(src):
            if not any(k in node for k in ("titleId", "localizedGameName", "gameName", "productCode", "uid")):
                continue
            status = str(node.get("gameAccountStatus") or node.get("status") or "").strip().casefold()
            if status in _INACTIVE_STATES:
                continue
            if key := _owned_product_for(node):
                owned.add(key)
    return sorted(owned)


def _walk_values(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for val in obj.values():
            yield from _walk_values(val)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_values(item)


def _extract_battletag(payload: dict[str, Any], text: str) -> str:
    for source in (payload.get("overview"), payload.get("connections")):
        for node in _walk_values(source):
            for key in ("battleTag", "battletag", "fullBattleTag"):
                val = node.get(key)
                if isinstance(val, str) and "#" in val:
                    return val.strip()
            bt = node.get("battleTag")
            if isinstance(bt, dict):
                name = str(bt.get("name") or "").strip()
                code = str(bt.get("code") or "").strip()
                if name and code:
                    return f"{name}#{code}"
    if m := BATTLETAG_RE.search(text or ""):
        return m.group(1)
    return ""


_UI_GAMERTAG_NOISE = re.compile(
    r"\b(connect|disconnect|unlink|xbox|learn more|manage|check|status|game pass|account|blizzard|connected|refresh)\b",
    re.IGNORECASE,
)


def _clean_gamertag(raw: str) -> str:
    cand = (raw or "").strip()
    if not cand or len(cand) > 20 or len(cand.split()) > 2:
        return ""
    if _UI_GAMERTAG_NOISE.search(cand):
        return ""
    return cand


def _extract_xbox_connection(payload: dict[str, Any], text: str) -> tuple[bool | None, str]:
    """Return (xbox_linked_or_None_if_unknown, xbox_gamertag)."""
    connections = payload.get("connections")
    if connections is not None:
        saw_xbox_entry = False
        for node in _walk_values(connections):
            # Look for a connection entry describing Xbox / Xbox Live / XBL.
            ident = " ".join(
                str(node.get(k) or "")
                for k in ("platform", "provider", "type", "name", "id", "network", "accountType", "externalAccountType")
            ).casefold()
            if not any(tok in ident for tok in ("xbox", "xbl", "microsoft")):
                continue
            saw_xbox_entry = True
            gamertag = ""
            for gkey in ("accountName", "displayName", "gamertag", "nameOnPlatform", "username", "externalAccountName"):
                val = node.get(gkey)
                if isinstance(val, str) and val.strip() and val.strip().casefold() not in ("xbox", "xbox network", "xbox live"):
                    gamertag = val.strip()
                    break
            for bkey in ("connected", "isConnected", "linked", "isLinked", "active"):
                if isinstance(node.get(bkey), bool):
                    return bool(node[bkey]), gamertag if node[bkey] else ""
            status = str(node.get("status") or node.get("state") or "").casefold()
            if status in ("connected", "linked", "active"):
                return True, gamertag
            if status in ("disconnected", "unlinked", "not_connected", "none"):
                return False, ""
            if gamertag or node.get("externalAccountId") or node.get("accountId"):
                return True, gamertag
        if saw_xbox_entry:
            return False, ""

    # Fallback: parse visible text on account.battle.net/connections.
    if text:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for idx, line in enumerate(lines):
            if re.search(r"\bxbox(?:\s+network|\s+live)?\b", line, re.IGNORECASE):
                window = lines[idx:idx + 6]
                joined = " ".join(window)
                if re.search(r"\bdisconnect\b|\bunlink\b|\bconnected\b", joined, re.IGNORECASE):
                    gamertag = ""
                    for cand in window[1:4]:
                        if clean := _clean_gamertag(cand):
                            gamertag = clean
                            break
                    return True, gamertag
                if re.search(r"\+\s*connect\b|\bconnect\b", joined, re.IGNORECASE):
                    return False, ""
    return None, ""


def parse_battlenet_capture(captured: str) -> dict[str, Any]:
    """Extract BattleTag and Xbox-link state from WebSignIn capture text/JSON."""
    raw = (captured or "").strip()
    payload: dict[str, Any] = {}
    text = raw
    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
                text = str(parsed.get("text") or "")
        except ValueError:
            pass
    elif "\n" in raw:
        _, _, rest = raw.partition("\n")
        rest = rest.strip()
        if rest.startswith("{"):
            try:
                parsed = json.loads(rest)
                if isinstance(parsed, dict):
                    payload = parsed
                    text = str(parsed.get("text") or "")
            except ValueError:
                text = rest
        else:
            text = rest
    battle_tag = _extract_battletag(payload, text)
    xbox_linked, xbox_gamertag = _extract_xbox_connection(payload, text)
    return {
        "battleTag": battle_tag,
        "xboxLinked": xbox_linked,
        "xboxGamertag": xbox_gamertag,
        "ownedProducts": parse_owned_products(payload),
    }


class BattleNetProvider(ManagedLauncher):
    """First-class Mudos Battle.net provider with silent installs & direct launch."""

    id = BATTLE_NET
    name = "Battle.net"
    kind = "store"
    needs_account = True
    managed_launcher = False
    supports_native_install = True
    supports_guided_install = False

    def __init__(self, ctx) -> None:
        super().__init__(ctx, BATTLE_NET)
        self._trusted_cert_sha256: str = ""
        self.making_callback_cert = False     # this start is only for making it (B40)
        self._callback_cert_tried = False

    def sync_local_callback_cert(self) -> bool:
        """Trust Battle.net's loopback ``localbattle.net`` peer cert in NSS (``P,,`` only).

        Battle.net's external OAuth callback posts to ``https://localbattle.net:<port>``
        using a per-prefix self-signed cert stored in Wine's registry. QtWebEngine reads
        the user's NSS database (``~/.pki/nssdb``), so without trusting that exact peer
        certificate, subresource fetch/XHR callbacks fail with ``ERR_CERT_AUTHORITY_INVALID``.
        """
        certutil = shutil.which("certutil")
        if not certutil:
            return False
        der_cert = self.find_local_callback_cert()
        if not der_cert:
            return False
        digest = hashlib.sha256(der_cert).hexdigest()
        if digest == self._trusted_cert_sha256:
            return True
        nssdb = self.ctx.paths.home / ".pki/nssdb"
        nssdb.mkdir(parents=True, exist_ok=True)
        db_spec = f"sql:{nssdb}"
        if not (nssdb / "cert9.db").is_file():
            subprocess.run([certutil, "-N", "--empty-password", "-d", db_spec],
                           capture_output=True, timeout=5, check=False)
        nickname = "Mudos Battle.net Local Cert"
        subprocess.run([certutil, "-D", "-d", db_spec, "-n", nickname],
                       capture_output=True, timeout=5, check=False)
        with tempfile.NamedTemporaryFile(suffix=".der", delete=False) as tmp:
            tmp.write(der_cert)
            tmp_path = tmp.name
        try:
            res = subprocess.run(
                [certutil, "-A", "-d", db_spec, "-n", nickname, "-t", "P,,", "-i", tmp_path],
                capture_output=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                self._trusted_cert_sha256 = digest
                log.info("trusted Battle.net localbattle.net loopback peer certificate in NSS")
                return True
            log.warning("could not trust Battle.net local cert in NSS: %s",
                        res.stderr.decode("utf-8", errors="replace").strip())
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return False

    def callback_cert_saved(self) -> bool:
        """Whether the prefix holds the certificate Battle.net's browser
        sign-ins (Steam, Google…) are called back on. Blizzard's Agent makes it
        as Setup finishes; the client looks for it only as it starts (B40)."""
        try:
            text = (self.wine_root / "system.reg").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        for key in LOCAL_CERT_KEYS:
            body = seed_accounts.reg_section(text, key) or []
            if all(any(line.startswith(f'"{name}"=') and not line.endswith(('=""', "=hex:")) for line in body)
                   for name in ("LocalBattlenetCertificate", "LocalBattlenetPrivateKey")):
                return True
        return False

    def can_check_callback_cert(self) -> bool:
        """find_local_callback_cert can tell "none" from "could not look"."""
        return bool(shutil.which("openssl"))

    def find_local_callback_cert(self) -> bytes:
        """The DER certificate Battle.net's loopback ``localbattle.net`` callback
        listener presents (b"" while none is listening). Only Blizzard's own
        local cert counts: its subject and a single ``DNS:localbattle.net`` SAN."""
        openssl = shutil.which("openssl")
        if not openssl:
            return b""
        ports = _loopback_listening_ports(os.getuid())
        der_cert = b""
        for port in ports:
            if port in (22, 8090):
                continue
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with socket.create_connection(("127.0.0.1", port), timeout=0.4) as raw, ctx.wrap_socket(
                    raw, server_hostname="localbattle.net"
                ) as tls:
                    candidate = tls.getpeercert(binary_form=True)
            except OSError:
                continue
            if not candidate:
                continue
            try:
                check = subprocess.run(
                    [openssl, "x509", "-inform", "DER", "-noout", "-subject", "-ext", "subjectAltName"],
                    input=candidate,
                    capture_output=True,
                    timeout=3,
                    check=False,
                )
            except OSError:
                continue
            info = check.stdout.decode("utf-8", errors="replace")
            sans = {
                tok.strip()
                for line in info.splitlines()
                if "DNS:" in line
                for tok in line.split(",")
                if tok.strip()
            }
            if (
                check.returncode == 0
                and "Blizzard Battle.net Local Cert" in info
                and sans == {"DNS:localbattle.net"}
            ):
                der_cert = candidate
                break
        return der_cert

    def local_callback_cert_pem(self) -> str:
        """Mudos Desktop's sign-in window trusts this one certificate for
        ``localbattle.net`` (WebKit's own trust, not the user's NSS database)."""
        der = self.find_local_callback_cert()
        return ssl.DER_cert_to_PEM_cert(der) if der else ""

    @property
    def exe(self) -> Path:
        base = super().exe
        direct = base.with_name("Battle.net.exe")
        return direct if direct.is_file() else base

    @property
    def auth_file(self) -> Path:
        d = self.ctx.paths.provider_config(self.id)
        d.mkdir(parents=True, exist_ok=True)
        return d / "auth.json"

    def _auth(self) -> dict[str, Any]:
        try:
            return json.loads(self.auth_file.read_text(encoding="utf-8")) if self.auth_file.is_file() else {}
        except (OSError, ValueError):
            return {}

    def _save_auth(self, data: dict[str, Any]) -> None:
        self.auth_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.auth_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(self.auth_file)

    def _saved_client_account_name(self) -> str:
        users_dir = self.wine_root / "drive_c/users"
        if not users_dir.is_dir():
            return ""
        for cfg in users_dir.glob("*/AppData/Roaming/Battle.net/Battle.net.config"):
            try:
                data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            saved = str(((data.get("Client") or {}).get("SavedAccountNames")) or "").strip()
            if saved:
                return saved.split(",")[0].strip()
        return ""

    def _log_xbox_connection(self) -> tuple[bool | None, float]:
        """Read the newest Battle.net log for active Xbox / Game Pass entitlement."""
        logs = self.auth_log_files()
        if not logs:
            return None, 0.0
        latest = max(logs, key=lambda p: p.stat().st_mtime if p.is_file() else 0.0)
        try:
            mtime = latest.stat().st_mtime
            with latest.open("rb") as fh:
                size = fh.seek(0, 2)
                fh.seek(max(0, size - (512 << 10)))
                tail = fh.read().decode("utf-8", errors="replace")
        except OSError:
            return None, 0.0
        if LOG_GAMEPASS_RE.search(tail):
            return True, mtime
        matches = LOG_XBOX_RE.findall(tail)
        if not matches:
            return None, mtime
        return matches[-1].lower() == "true", mtime

    # ---- status & account --------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not umu_run():
            return False, "Windows game support (umu-run) is required."
        return True, ""

    async def account(self) -> dict[str, Any] | None:
        data = self._auth()
        if data.get("signedIn"):
            name = str(data.get("battleTag") or "").strip() or self._saved_client_account_name() or "Battle.net Account"
            return {"name": name}
        return None

    def has_credentials(self) -> bool:
        return bool(self._auth().get("signedIn"))

    async def xbox_link_status(self) -> dict[str, Any] | None:
        data = self._auth()
        if not data.get("signedIn"):
            return None
        linked = data.get("xboxLinked")
        checked_at = float(data.get("checkedAt") or 0.0)
        log_linked, log_mtime = await asyncio.to_thread(self._log_xbox_connection)
        if log_linked is True and (linked is not True or log_mtime > checked_at):
            linked = True
            data["xboxLinked"] = True
            data["checkedAt"] = max(checked_at, log_mtime)
            self._save_auth(data)
        elif log_linked is False and linked is None:
            linked = False
            data["xboxLinked"] = False
            data["checkedAt"] = max(checked_at, log_mtime)
            self._save_auth(data)
        return {
            "linked": bool(linked) if linked is not None else False,
            "known": linked is not None,
            "gamertag": _clean_gamertag(str(data.get("xboxGamertag") or "")),
            "linkUrl": CONNECTIONS_URL,
            "probeScript": CAPTURE_SCRIPT,
            "instructions": (
                "On Battle.net Connections, scroll to Xbox Network and click Connect. "
                "When Xbox shows as connected, press B to return."
            ),
        }

    # ---- sign in & Xbox linking --------------------------------------------
    async def sign_in_start(self) -> SignIn:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        return SignIn(
            method="webview",
            url=CONNECTIONS_URL,
            capture=CAPTURE_PATTERN,
            capture_script=CAPTURE_SCRIPT,
            message="Sign in to your Battle.net account.",
        )

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        parsed = parse_battlenet_capture(captured)
        existing = self._auth()
        battle_tag = (
            parsed["battleTag"]
            or str(existing.get("battleTag") or "").strip()
            or self._saved_client_account_name()
            or "Battle.net Account"
        )
        xbox_linked = parsed["xboxLinked"]
        if xbox_linked is None:
            log_linked, _ = await asyncio.to_thread(self._log_xbox_connection)
            xbox_linked = log_linked if log_linked is not None else existing.get("xboxLinked")
        data = {
            "signedIn": True,
            "battleTag": battle_tag,
            "xboxLinked": xbox_linked,
            "xboxGamertag": parsed["xboxGamertag"] or (str(existing.get("xboxGamertag") or "") if xbox_linked else ""),
            "checkedAt": time.time(),
        }
        self._remember_owned(data, parsed["ownedProducts"], existing)
        self._save_auth(data)

    @staticmethod
    def _remember_owned(data: dict[str, Any], owned: list[str] | None, existing: dict[str, Any]) -> None:
        """Keep the account's owned products: the capture's when it read them,
        else the list known before (same account), else none."""
        if owned is not None:
            data["ownedProducts"] = owned
            data["ownedCheckedAt"] = time.time()
        elif isinstance(existing.get("ownedProducts"), list):
            data["ownedProducts"] = existing["ownedProducts"]
            data["ownedCheckedAt"] = existing.get("ownedCheckedAt") or 0.0

    def owned_products(self) -> list[str]:
        owned = self._auth().get("ownedProducts")
        return [str(k) for k in owned if str(k) in BATTLE_PRODUCTS] if isinstance(owned, list) else []

    async def complete_xbox_link(self, captured: str) -> dict[str, Any]:
        parsed = parse_battlenet_capture(captured)
        data = self._auth()
        if not data.get("signedIn"):
            data["signedIn"] = True
        if parsed["battleTag"]:
            data["battleTag"] = parsed["battleTag"]
        elif not data.get("battleTag"):
            data["battleTag"] = self._saved_client_account_name() or "Battle.net Account"
        if parsed["xboxLinked"] is not None:
            data["xboxLinked"] = parsed["xboxLinked"]
        if parsed["xboxGamertag"]:
            data["xboxGamertag"] = parsed["xboxGamertag"]
        elif data.get("xboxLinked") is False:
            data["xboxGamertag"] = ""
        data["checkedAt"] = time.time()
        # The connections page re-run here reads the owned games again too.
        self._remember_owned(data, parsed["ownedProducts"], data)
        self._save_auth(data)
        return await self.xbox_link_status() or {"linked": False, "known": False, "gamertag": "", "linkUrl": CONNECTIONS_URL}

    async def sign_out(self) -> None:
        self.auth_file.unlink(missing_ok=True)

    # ---- one-time Battle.net runtime sign-in (matches Steam's client()) ----
    def has_unified_auth_token(self) -> bool:
        """Return True when Wine's user.reg holds a live Battle.net UnifiedAuth token."""
        reg = self.wine_root / "user.reg"
        if not reg.is_file():
            return False
        in_section = False
        try:
            with reg.open(encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    line = raw.strip()
                    if line.startswith("["):
                        sec = line.split("]", 1)[0][1:].replace("\\\\", "\\").casefold()
                        in_section = sec == r"software\blizzard entertainment\battle.net\unifiedauth"
                    elif in_section and line.startswith('"') and "=" in line:
                        return True
        except OSError:
            return False
        return False

    def client_signed_in(self) -> bool:
        if not self.client_installed():
            return False
        if (self.wine_root / "user.reg").is_file():
            return self.has_unified_auth_token()
        return super().client_signed_in()

    def client_ready(self) -> bool:
        return self.client_installed() and self.client_signed_in()

    def client_login_signs(self, since: float) -> tuple[bool, bool]:
        """(an account name was saved, the client logged itself in) since
        ``since``. Neither says the sign-in was saved: its token waits for
        wineserver's 30 s registry save (P11, B39)."""
        name = False
        for cfg in self._config_files():
            try:
                if cfg.stat().st_mtime < since:
                    continue
                data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            client = data.get("Client") if isinstance(data, dict) else None
            if isinstance(client, dict) and str(client.get("SavedAccountNames") or "").strip():
                name = True
        for path in self.auth_log_files():
            try:
                if path.stat().st_mtime >= since and _LOGGED_IN in path.read_bytes():
                    return name, True
            except OSError:
                continue
        return name, False

    async def client(self) -> dict[str, Any] | None:
        if not await self.account():
            return None
        return {
            "name": "Battle.net runtime",
            "why": "Battle.net games need Blizzard's runtime signed in once so Mudos can install and launch them.",
            "signedIn": self.client_ready(),
            # B32: downloads refuse without it, so Install asks for it first.
            "neededToInstall": True,
            # Signed in on the USB stick: put in as the runtime first opens.
            "seeded": self._runtime_seeded(),
        }

    def _runtime_seeded(self) -> bool:
        config = getattr(getattr(self.ctx, "paths", None), "config", None)
        try:
            return config is not None and seed_accounts.BATTLENET_RUNTIME in seed_accounts.pending_runtimes(Path(config))
        except OSError:
            return False

    def _clear_stale_saved_accounts(self) -> None:
        """Clear stale SavedAccountNames when no UnifiedAuth token is active."""
        self._update_client_config({"SavedAccountNames": ""})

    def _config_files(self) -> list[Path]:
        users_dir = self.wine_root / "drive_c/users"
        if not users_dir.is_dir():
            return []
        return sorted(users_dir.glob("*/AppData/Roaming/Battle.net/Battle.net.config"))

    def _update_client_config(self, updates: dict[str, Any]) -> bool:
        """Patch nested keys under ``Client`` in every prefix Battle.net.config."""
        updated = False
        for cfg in self._config_files():
            try:
                data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            client_cfg = data.setdefault("Client", {})
            if not isinstance(client_cfg, dict):
                continue
            changed = False
            for key, val in updates.items():
                if isinstance(val, dict):
                    sub = client_cfg.setdefault(key, {})
                    if not isinstance(sub, dict):
                        sub = {}
                        client_cfg[key] = sub
                    for skey, sval in val.items():
                        if sub.get(skey) != sval:
                            sub[skey] = sval
                            changed = True
                elif client_cfg.get(key) != val:
                    client_cfg[key] = val
                    changed = True
            if changed:
                try:
                    tmp = cfg.with_suffix(".tmp")
                    tmp.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
                    tmp.replace(cfg)
                    updated = True
                except OSError:
                    continue
        return updated

    def _wine_bin(self) -> str:
        pp = proton_path(self.ctx.paths.home)
        if pp:
            cand = Path(pp) / "files/bin/wine"
            if cand.is_file():
                return str(cand)
        return shutil.which("wine") or ""

    def _wineserver_bin(self) -> str:
        pp = proton_path(self.ctx.paths.home)
        if pp:
            cand = Path(pp) / "files/bin/wineserver"
            if cand.is_file():
                return str(cand)
        return shutil.which("wineserver") or ""

    def _newest_log_since(self, known_names: set[str]) -> Path | None:
        fresh = [p for p in self.auth_log_files() if p.name not in known_names and p.is_file()]
        if not fresh:
            return None
        return max(fresh, key=lambda p: p.stat().st_mtime)

    async def _send_ipc(self, arg: str, *, display: str = "", timeout: float = 12.0) -> bool:
        """Deliver a Battle.net IPC command (e.g. ``--exec=launch WLBY`` or ``--exec=shutdown``)."""
        wine = self._wine_bin()
        exe = self.exe
        if not wine or not exe.is_file():
            return False
        env = dict(os.environ)
        env["WINEPREFIX"] = str(self.wine_root)
        env["PROTON_USE_XALIA"] = "0"
        if display:
            env["DISPLAY"] = display
            env.pop("WAYLAND_DISPLAY", None)
            env.pop("GAMESCOPE_WAYLAND_DISPLAY", None)
        proc = await asyncio.create_subprocess_exec(
            wine, str(exe), arg,
            env=env,
            cwd=str(exe.parent),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
            return True
        except TimeoutError:
            proc.kill()
            with contextlib.suppress(ProcessLookupError, OSError):
                await proc.wait()
            return False

    async def _kill_wineserver(self) -> None:
        ws = self._wineserver_bin()
        if not ws:
            return
        env = dict(os.environ)
        env["WINEPREFIX"] = str(self.wine_root)
        proc = await asyncio.create_subprocess_exec(
            ws, "-k",
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        with contextlib.suppress(asyncio.TimeoutError, OSError):
            await asyncio.wait_for(proc.wait(), timeout=5.0)

    async def _click_install_dialog(self, display: str) -> bool:
        """Locate Battle.net's ``<Game> Installation`` dialog on Xvfb and click Start Install."""
        xdotool = shutil.which("xdotool")
        if not xdotool:
            return False
        env = dict(os.environ)
        env["DISPLAY"] = display
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("GAMESCOPE_WAYLAND_DISPLAY", None)

        async def run_xdo(*args: str) -> tuple[int, str]:
            proc = await asyncio.create_subprocess_exec(
                xdotool, *args,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            except TimeoutError:
                proc.kill()
                await proc.wait()
                return -1, ""
            return proc.returncode or 0, out.decode("utf-8", errors="replace")

        rc, out = await run_xdo("search", "--onlyvisible", "--name", "Installation")
        wids = [line.strip() for line in out.splitlines() if line.strip().isdigit()]
        if rc != 0 or not wids:
            return False

        best: tuple[int, str, int, int, int, int] | None = None
        for wid in wids:
            grc, gout = await run_xdo("getwindowgeometry", "--shell", wid)
            if grc != 0:
                continue
            vals: dict[str, int] = {}
            for line in gout.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    if v.strip().lstrip("-").isdigit():
                        vals[k.strip()] = int(v.strip())
            w, h = vals.get("WIDTH", 0), vals.get("HEIGHT", 0)
            if w >= 400 and h >= 300:
                area = w * h
                if best is None or area > best[0]:
                    best = (area, wid, vals.get("X", 0), vals.get("Y", 0), w, h)
        if best is None:
            return False

        _, wid, x, y, w, h = best
        # Blizzard's Installation dialog anchors its primary "Start Install" button
        # in the bottom-right footer bar (verified 920x562 -> offset -100, -42).
        cx = x + max(40, w - 100)
        cy = y + max(20, h - 42)
        log.info("battlenet: clicking Start Install on dialog wid=%s at (%d, %d) [%dx%d @ %d,%d]",
                 wid, cx, cy, w, h, x, y)
        await run_xdo("windowfocus", wid)
        await asyncio.sleep(0.2)
        crc, _ = await run_xdo("mousemove", "--sync", str(cx), str(cy), "click", "1")
        return crc == 0

    async def client_sign_in(self, on_stage=None) -> LaunchSpec:
        if not self.has_unified_auth_token():
            await asyncio.to_thread(self._clear_stale_saved_accounts)
        # B40: a client whose Setup was cut short has no callback certificate.
        # Its Agent makes one a few seconds into a start, too late for that
        # start: do one out of sight, then the real one (the library does both).
        missing = (self.client_installed() and not self.has_unified_auth_token()
                   and not await asyncio.to_thread(self.callback_cert_saved))
        self.making_callback_cert = missing and not self._callback_cert_tried
        self._callback_cert_tried = missing
        spec = await self.open_client(on_stage=on_stage)
        if self.making_callback_cert:
            spec.quiet_windows = BATTLENET_QUIET_WINDOWS
        spec.retry_quick_exit = True
        return spec

    # ---- Silent background install in Mudos's Downloads queue --------------
    async def install(self, game: dict, job: Job, install_root: Path | None = None,
                      *, poll_interval: float = 0.5, dialog_settle: float = 2.0,
                      click_retry: float = 2.5, xvfb_ready_wait: float = 0.1) -> None:
        """Install a Battle.net game silently on an invisible Xvfb display."""
        if not await self.account():
            raise ProviderError("Sign in to Battle.net in System › Accounts first.")
        resolved = resolve_battle_product(game)
        if not resolved:
            raise ProviderError(
                f"{game.get('title') or 'This game'} does not have a mapped Battle.net download code yet."
            )
        _, _, uid, _ = resolved
        if not self.client_ready():
            raise ProviderError(
                "Battle.net's runtime is not set up on this console yet. Open the Battle.net runtime "
                "in System › Accounts once (a sign-in from your USB stick is used as it opens), then install again."
                if self._runtime_seeded() else
                "Finish the one-time Battle.net runtime sign-in in System › Accounts first."
            )
        launcher = getattr(self.ctx, "launcher", None)
        cur = getattr(launcher, "current", None) if launcher else None
        if cur and str(cur.get("gameId") or "").startswith(("battlenet:", "system:battlenet")):
            raise ProviderError("Close the running Battle.net game before starting a Battle.net download.")
        xvfb_bin = shutil.which("Xvfb")
        xdotool_bin = shutil.which("xdotool")
        umu = umu_run()
        if not umu:
            raise ProviderError("Windows game support (umu-run) is required.")
        if not xvfb_bin or not xdotool_bin:
            raise ProviderError("Xvfb and xdotool are required for silent Battle.net installs.")

        base = Path(install_root) if install_root else self.ctx.paths.install_root(self.id)
        base.mkdir(parents=True, exist_ok=True)
        win_base = to_windows_path(base, self.wine_root).replace("\\", "/")
        await asyncio.to_thread(
            self._update_client_config,
            {
                "Install": {"DefaultInstallPath": win_base},
                "CreateSharedDesktopShortcut": "false",
            },
        )

        display = _pick_xvfb_display()
        job.update(stage="Starting Battle.net…", progress=-1.0, force=True)
        xvfb_proc = await asyncio.create_subprocess_exec(
            xvfb_bin, display, "-screen", "0", "1280x960x24", "-nolisten", "tcp",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        bnet_proc: asyncio.subprocess.Process | None = None
        try:
            sock = Path(f"/tmp/.X11-unix/X{display.lstrip(':')}")
            if xvfb_ready_wait > 0:
                for _ in range(30):
                    if sock.exists():
                        break
                    if xvfb_proc.returncode is not None:
                        raise ProviderError("Could not start virtual display for Battle.net install.")
                    await asyncio.sleep(xvfb_ready_wait)

            env = dict(os.environ)
            env.update({
                "DISPLAY": display,
                "WINEPREFIX": str(self.prefix),
                "PROTONPATH": proton_path(self.ctx.paths.home),
                "GAMEID": "umu-default",
                "PROTON_LOG": "0",
                "PROTON_USE_XALIA": "0",
            })
            env.pop("WAYLAND_DISPLAY", None)
            env.pop("GAMESCOPE_WAYLAND_DISPLAY", None)
            if getattr(self.ctx, "mode", "console") == "console":
                await prepare_prefix(self.ctx.paths.home, self.prefix, env)

            known_logs = {p.name for p in self.auth_log_files()}
            exe = self.exe
            bnet_proc = await asyncio.create_subprocess_exec(
                umu, str(exe), "--install", f"--game={uid}", "--webinstall",
                env=env,
                cwd=str(exe.parent),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )

            log_path: Path | None = None
            start_ts = time.monotonic()
            flow_seen_at = 0.0
            last_click_at = 0.0
            click_attempts = 0
            last_text_len = 0
            text = ""

            while True:
                await asyncio.sleep(poll_interval)
                if log_path is None:
                    log_path = await asyncio.to_thread(self._newest_log_since, known_logs)
                if log_path is not None:
                    try:
                        size = log_path.stat().st_size
                        if size != last_text_len:
                            text = await asyncio.to_thread(log_path.read_text, encoding="utf-8", errors="replace")
                            last_text_len = size
                    except OSError:
                        pass

                state = parse_install_log(text, uid) if text else {
                    "flow_started": False, "started": False, "completed": False,
                    "already_installed": False, "login_required": False, "flow_cancelled": False,
                    "downloaded": 0, "total": 0, "rate": 0.0, "progress": -1.0, "stage": "Starting Battle.net…",
                }

                if state["completed"] or state["already_installed"]:
                    job.update(
                        stage="Installed",
                        progress=1.0,
                        downloaded=state["downloaded"] or state["total"],
                        total=state["total"],
                        rate=0.0,
                        force=True,
                    )
                    return

                if state["login_required"]:
                    raise ProviderError(
                        "Battle.net runtime sign-in expired. Sign in again in System › Accounts."
                    )
                if state["flow_cancelled"]:
                    raise ProviderError("Battle.net cancelled the installation before it started.")

                now = time.monotonic()
                if state["flow_started"] and not state["started"]:
                    if flow_seen_at == 0.0:
                        flow_seen_at = now
                        job.update(stage="Preparing installation…", progress=-1.0, force=True)
                    elif now - flow_seen_at >= dialog_settle and now - last_click_at >= click_retry and click_attempts < 8:
                        last_click_at = now
                        click_attempts += 1
                        await self._click_install_dialog(display)
                elif state["started"]:
                    job.update(
                        stage=state["stage"],
                        progress=state["progress"],
                        downloaded=state["downloaded"],
                        total=state["total"],
                        rate=state["rate"],
                    )
                elif now - start_ts > 60.0:
                    raise ProviderError(await _unless_unreachable(
                        text, "Battle.net did not open the install flow. "
                              "Make sure your Xbox account is linked in System › Accounts."))

                if flow_seen_at > 0.0 and not state["started"] and click_attempts >= 8 and now - last_click_at > 6.0:
                    raise ProviderError(not_started_reason(text))

                if bnet_proc.returncode is not None:
                    raise ProviderError(await _unless_unreachable(
                        text, f"Battle.net closed before finishing installation (exit code {bnet_proc.returncode})."))
        finally:
            if bnet_proc is not None and bnet_proc.returncode is None:
                await self._send_ipc("--exec=shutdown", display=display, timeout=6.0)
                try:
                    await asyncio.wait_for(bnet_proc.wait(), timeout=5.0)
                except TimeoutError:
                    bnet_proc.terminate()
                    with contextlib.suppress(TimeoutError, ProcessLookupError, OSError):
                        await asyncio.wait_for(bnet_proc.wait(), timeout=3.0)
                    if bnet_proc.returncode is None:
                        bnet_proc.kill()
                        with contextlib.suppress(ProcessLookupError, OSError):
                            await bnet_proc.wait()
                await self._kill_wineserver()
            if xvfb_proc.returncode is None:
                xvfb_proc.terminate()
                with contextlib.suppress(TimeoutError, ProcessLookupError, OSError):
                    await asyncio.wait_for(xvfb_proc.wait(), timeout=3.0)
                if xvfb_proc.returncode is None:
                    xvfb_proc.kill()
                    with contextlib.suppress(ProcessLookupError, OSError):
                        await xvfb_proc.wait()

    # ---- Direct game launch (hidden Battle.net + IPC launch + auto-exit) ---
    async def launch(self, game: dict) -> LaunchSpec:
        if not umu_run() or not self.client_installed():
            raise ProviderError(f"Open {self.name} from Accounts to set it up.")
        key = str(game.get("key") or "")
        if not BATTLE_CODE.fullmatch(key):
            raise ProviderError("Refresh the library to repair this game's launch entry.")
        code = BATTLE_TITLES.get(key, ("", key))[1] or key
        title = str(game.get("title") or BATTLE_TITLES.get(key, (key, ""))[0] or key)
        await asyncio.to_thread(
            self._update_client_config,
            {
                "GameLaunchWindowBehavior": "1",
                "RestoreWindowOnGameEnd": "false",
            },
        )
        known_logs = {p.name for p in self.auth_log_files()}
        env = await umu_env(self.id, key, self.prefix)
        env["PROTON_USE_XALIA"] = "0"
        if self.routes_links():
            await prepare_prefix(self.ctx.paths.home, self.prefix, env)
        exe = self.exe

        async def drive_launch(handle) -> None:
            await self._drive_game_launch(handle, key, code, title, known_logs)

        return LaunchSpec(
            [umu_run(), str(exe), f"--exec=launch {code}"],
            env=env,
            cwd=str(exe.parent),
            quiet_windows=BATTLENET_QUIET_WINDOWS,
            background_task=drive_launch,
        )

    async def _drive_game_launch(
        self,
        handle: Any,
        uid: str,
        code: str,
        title: str,
        known_logs: set[str],
        *,
        poll_interval: float = 0.5,
        ipc_retry_interval: float = 4.0,
        ready_settle: float = 1.0,
        exit_grace: float = 2.0,
    ) -> None:
        """Fire Battle.net IPC launch once Battle.net is ready and shut it down on game exit."""
        log_path: Path | None = None
        last_size = -1
        text = ""
        display = handle.session_env.get("DISPLAY", "")
        started_at = time.monotonic()
        ready_at = 0.0
        last_ipc_at = 0.0
        ipc_attempts = 0
        revealed = False
        saw_running = False

        while handle.is_running():
            await asyncio.sleep(poll_interval)
            if log_path is None:
                log_path = await asyncio.to_thread(self._newest_log_since, known_logs)
            if log_path is not None:
                try:
                    size = log_path.stat().st_size
                    if size != last_size:
                        text = await asyncio.to_thread(log_path.read_text, encoding="utf-8", errors="replace")
                        last_size = size
                except OSError:
                    pass

            state = parse_launch_log(text, uid) if text else {
                "ready": False, "login_required": False, "launching": False,
                "running": False, "exited": False, "updating": False, "update_progress": -1.0,
            }

            if state["login_required"] and not revealed:
                revealed = True
                log.info("battlenet: login required while launching %s; revealing launcher", uid)
                handle.set_stage("Sign in to Battle.net…", "Finish signing in to start the game")
                handle.reveal_launcher(BATTLENET_QUIET_WINDOWS)
                continue

            if state["running"]:
                saw_running = True
                if revealed:
                    revealed = False
                    handle.restore_gamepad()

            if saw_running and state["exited"]:
                log.info("battlenet: %s exited; shutting down Battle.net runtime", uid)
                await asyncio.sleep(exit_grace)
                if not handle.is_running():
                    return
                await self._send_ipc("--exec=shutdown", display=display, timeout=8.0)
                for _ in range(12):
                    if not handle.is_running():
                        return
                    await asyncio.sleep(0.5)
                if handle.is_running():
                    await handle.stop()
                return

            if state["updating"] and not state["running"]:
                pct = int(state["update_progress"] * 100) if state["update_progress"] >= 0.0 else -1
                detail = f"{pct}% complete" if pct >= 0 else "Downloading update"
                handle.set_stage(f"Updating {title}…", detail)
                continue

            now = time.monotonic()
            if state["ready"] and not state["launching"] and not state["running"]:
                if ready_at == 0.0:
                    ready_at = now
                elif now - ready_at >= ready_settle and now - last_ipc_at >= ipc_retry_interval:
                    if ipc_attempts < 4:
                        ipc_attempts += 1
                        last_ipc_at = now
                        handle.set_stage(f"Launching {title}…", "Starting game")
                        log.info("battlenet: sending IPC launch %s (attempt %d)", code, ipc_attempts)
                        await self._send_ipc(f"--exec=launch {code}", display=display, timeout=12.0)
                    elif not revealed:
                        revealed = True
                        log.warning("battlenet: IPC launch for %s did not start game; revealing Battle.net", uid)
                        handle.reveal_launcher(BATTLENET_QUIET_WINDOWS)
            elif not state["ready"] and not revealed and now - started_at > 45.0:
                revealed = True
                log.warning("battlenet: timed out waiting for main window for %s; revealing Battle.net", uid)
                handle.reveal_launcher(BATTLENET_QUIET_WINDOWS)

    async def update(self, game: dict, job: Job) -> None:
        return

    async def uninstall(self, game: dict) -> None:
        raw_path = str(game.get("install_path") or "").strip()
        if not raw_path:
            return
        target = Path(raw_path).resolve()
        home = self.ctx.paths.home.resolve()
        if target in (Path("/"), home) or not target.is_dir():
            return
        await asyncio.to_thread(shutil.rmtree, target, True)

    async def catalogue(self) -> list[dict]:
        entries = await super().catalogue()
        # Native Battle.net installs are owned by Mudos (uninstall/update/storage managed in Mudos).
        for item in entries:
            extra = item.setdefault("extra", {})
            extra.pop("managedInstall", None)
        # OBS-08: what the account owns and is not installed, for Available.
        # Each installs through the silent Agent UID install (resolve_battle_product).
        if self.has_credentials():
            installed = {resolved[0] for item in entries if (resolved := resolve_battle_product(item))}
            for key in self.owned_products():
                if key in installed:
                    continue
                title = BATTLE_PRODUCTS[key][0]
                extra: dict[str, Any] = {"battleProduct": key, "owned": True}
                if key == "codhq":
                    extra["unsupported"] = "This game uses RICOCHET Anti-Cheat, which prevents play on Linux."
                entries.append({"key": key, "title": title, "platform": "windows",
                                "installed": False, "extra": extra})
        return entries
