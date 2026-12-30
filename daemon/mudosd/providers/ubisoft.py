"""Ubisoft Connect provider backed by pinned ``optima-cli`` (v0.4.0).

Mudos owns account sign-in (capturing Ubisoft's ``PRODloginData`` session from
``connect.ubisoft.com`` in the controller-driven web view), Xbox Game Pass link
verification (via UbiServices ``/v3/profiles?userId=...`` looking for
``platformType == "xbl"``), headless catalogue/downloads/uninstalls inside
Mudos's Downloads queue, and direct launches through Ubisoft's official Connect
client with Connect kept behind Mudos's launch cover.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import stat
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import netretry, procutil, seed_accounts
from ..redact import redact
from ..seed_accounts import write_private
from .base import LaunchSpec, Provider, ProviderError, SignIn
from .managed_launchers import (
    UBISOFT,
    UBISOFT_GAME_IDS,
    XBOX_LINK_URLS,
    partner_title,
    ubisoft_games,
)
from .windows import proton_path, umu_run

if TYPE_CHECKING:
    from ..context import Context
    from ..jobs import Job

log = logging.getLogger("mudosd.ubisoft")

CLUB_APP_ID = "82b650c0-6cb3-40c0-9f41-25a53b62b206"
CLUB_GENOME_ID = "42d07c95-9914-4450-8b38-267c4e462b21"
UBI_APP_ID = "685a3038-2b04-47ee-9c5a-6403381a46aa"
GAMEPASS_APP_ID = "9e3466c8-56c7-4e4b-aacc-6c408ec18611"
SESSIONS_URL = "https://public-ubiservices.ubi.com/v3/profiles/sessions"
PROFILES_URL = "https://public-ubiservices.ubi.com/v3/profiles"
GAMEPASS_API_BASE = (
    "https://public-ubiservices.ubi.com/v1/applications/global/webservices/msgamepass/api/user"
)
# Official Ubisoft Game Pass PC probe titles (Far Cry 5, AC Origins, R6 Siege).
GAMEPASS_OWNERSHIP_PROBE_IDS = (1803, 3539, 635)
CONNECT_STORAGE = "ConnectSecureStorage.dat"   # Connect's saved login (remember me)
STALE_SUFFIX = ".mudos-stale"
CONNECT_TICKET = b"RememberMeTicket"           # its entry that signs Connect in
CONNECT_SESSION = b"SessionInfo"               # there with or without a ticket
# Connect's login form (its main window, 1280x720 on the console): the email
# field's centre as fractions of the window, measured on the BC-250.
CONNECT_EMAIL_FIELD = (0.5, 0.306)
# Its login fields in order (email, password): the on-screen keyboard's Tab
# clicks the next one (see client_next_field).
CONNECT_LOGIN_FIELDS = (CONNECT_EMAIL_FIELD, (0.5, 0.451))
CONNECT_MAIN_MIN_WIDTH = 900    # its splash (534x314) and updater (324x164) are smaller
CONNECT_FORM_WAIT = 300         # seconds to wait for the form (first start updates Connect)
CONNECT_FORM_SETTLE = 4.0

# Ubisoft's ownership API (optima-cli list-games) names some products by
# their internal Demux codenames ("Far Cry 03", "Assassin's Creed 15",
# "watch_dogs03") instead of their store titles. Known product IDs get their
# real names; a name is only replaced when it looks like such a codename, so
# a product Ubisoft does name properly keeps its own title. IDs agree with
# managed_launchers.UBISOFT_GAME_IDS (46, 420, 1875) and Ubisoft Connect's
# uplay://launch/<id> links.
UBISOFT_DEMUX_TITLES: dict[int, str] = {
    46: "Far Cry 3",
    273: "Assassin's Creed IV Black Flag",
    420: "Far Cry 4",
    1651: "Assassin's Creed Chronicles: China",
    1847: "Assassin's Creed Chronicles: India",
    1848: "Assassin's Creed Chronicles: Russia",
    1875: "Assassin's Creed Syndicate",
    3353: "Watch Dogs: Legion",
}
# "Far Cry 03", "Assassin's Creed 07", "watch_dogs03": a series name and a
# bare two-digit number, never a store title's roman numeral or subtitle.
_DEMUX_CODENAME = re.compile(r"^[A-Za-z][A-Za-z' _]*?[ _]?\d{2}$")


def ubisoft_display_title(product_id: Any, name: str) -> str:
    """The store title for a Ubisoft product whose name is a Demux codename."""
    name = str(name or "").strip()
    try:
        pid = int(product_id)
    except (TypeError, ValueError):
        return name
    real = UBISOFT_DEMUX_TITLES.get(pid)
    if real and (not name or _DEMUX_CODENAME.match(name) or name == str(pid)):
        return real
    return name


LOGGED_IN_URL = (
    f"https://connect.ubisoft.com/logged-in.html"
    f"?appId={CLUB_APP_ID}&lang=en-US&genomeId={CLUB_GENOME_ID}"
)
LOGIN_URL = (
    f"https://connect.ubisoft.com/login"
    f"?appId={CLUB_APP_ID}&genomeId={CLUB_GENOME_ID}&lang=en-US"
    f"&nextUrl={urllib.parse.quote(LOGGED_IN_URL, safe='')}"
)
CAPTURE_PATTERN = r"^https://connect\.ubisoft\.com/(?:logged-in\.html|ready|login(?:\?|$)|$)"
UBISOFT_QUIET_WINDOWS = (r"^Ubisoft Connect", r"^Uplay")

# Runs inside connect.ubisoft.com in WebSignIn.qml (never touches passwords or
# cookies; only reads Ubisoft's own PRODloginData session written after login).
SIGNIN_CAPTURE_SCRIPT = (
    "(function(){"
    f"var LOGGED_IN={json.dumps(LOGGED_IN_URL)};"
    "var sent=false;"
    "function readData(){"
    "try{var raw=localStorage.getItem('PRODloginData');if(!raw)return null;"
    "var d=JSON.parse(raw);if(!d||!d.ticket||!d.sessionId)return null;"
    "if(d.expiration){var t=Date.parse(d.expiration);if(!isNaN(t)&&t<=Date.now())return null;}"
    "return d;}catch(_){return null;}"
    "}"
    "function emit(d){if(sent)return;sent=true;"
    "console.log('\\u0001mudos-capture\\u0001'+JSON.stringify({url:location.href,loginData:d}));}"
    "var path=location.pathname||'';"
    "if(path.indexOf('/ready')===0){"
    "var rd=readData();if(rd){emit(rd);return;}"
    "location.replace(LOGGED_IN);return;}"
    "if(path.indexOf('/logged-in.html')===0){"
    "var ld=readData();if(ld){emit(ld);return;}"
    "var ltries=0;var ltimer=setInterval(function(){ltries++;var d=readData();"
    "if(d){clearInterval(ltimer);emit(d);}else if(ltries>20){clearInterval(ltimer);}},500);return;}"
    "var initial=(readData()||{}).ticket||'';"
    "var tries=0;"
    "var timer=setInterval(function(){"
    "tries++;if(sent||tries>1800){clearInterval(timer);return;}"
    "var d=readData();"
    "if(d&&d.ticket&&d.ticket!==initial){clearInterval(timer);emit(d);}"
    "},500);"
    "})();"
)

XBOX_LINK_PROBE_SCRIPT = (
    "(function(){"
    "console.log('\\u0001mudos-capture\\u0001'+JSON.stringify({"
    "url:location.href,"
    "text:(document.body?document.body.innerText:'').slice(0,12000)"
    "}));"
    "})();"
)

_PROGRESS_BYTES_RE = re.compile(r"\[(\d+)/(\d+)\s+B\]")
_UI_GAMERTAG_NOISE = re.compile(
    r"\b(link|unlink|connect|disconnect|xbox|learn more|manage|account|ubisoft|connected|linked|refresh|settings)\b",
    re.IGNORECASE,
)
_SAFE_DIR_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_AUTH_TOML_KEYS = (
    "ticket",
    "session_id",
    "profile_id",
    "user_id",
    "name_on_platform",
    "expiration",
    "remember_me_ticket",
)
_CATALOGUE_TTL = 300.0
_DISK_CATALOGUE_TTL = 1800.0
_XBOX_RECHECK_TTL = 900.0
_XBOX_UNLINKED_RECHECK_TTL = 60.0
_LINK_PROBE_MIN_INTERVAL = 15.0
_RATE_LIMIT_COOLDOWN = 180.0
_LAUNCH_TIMEOUT = 45.0
_UBISOFT_HELPER_EXES = {
    "upc.exe",
    "uplaywebcore.exe",
    "ubisoftgamelauncher.exe",
    "ubisoftgamelauncher64.exe",
    "ubisoftconnect.exe",
    "ubisoftextension.exe",
    "crashreporter.exe",
    "crashreport.exe",
    "vcredist_x64.exe",
    "vcredist_x86.exe",
    "dxsetup.exe",
}
_SKIP_EXE_PARTS = ("unins", "redist", "setup", "crash", "eac", "battleye")


def _game_exe_names(install_path: Path) -> set[str]:
    """Return lowercased game executable basenames up to 3 levels deep."""
    names: set[str] = set()
    if not install_path.is_dir():
        return names
    for pattern in ("*.exe", "*/*.exe", "*/*/*.exe"):
        for cand in install_path.glob(pattern):
            if not cand.is_file():
                continue
            low = cand.name.casefold()
            if low in _UBISOFT_HELPER_EXES or any(part in low for part in _SKIP_EXE_PARTS):
                continue
            names.add(low)
    return names
_GP_TICKET_CACHE: dict[str, tuple[float, str]] = {}


def _is_rate_limit_error(text: str) -> bool:
    low = (text or "").lower()
    return "429" in low or "too many calls" in low or "too many requests" in low


def _rate_limit_message() -> str:
    return (
        "Ubisoft temporarily rate-limited account checks (HTTP 429). "
        "Wait 15 minutes and try installing again."
    )


def _clean_gamertag(raw: str) -> str:
    cand = (raw or "").strip()
    if not cand or len(cand) > 20 or len(cand.split()) > 2:
        return ""
    if _UI_GAMERTAG_NOISE.search(cand):
        return ""
    return cand


def _safe_dir_name(title: str, product_id: int) -> str:
    cleaned = _SAFE_DIR_RE.sub("", (title or "").replace(":", " -")).strip(" .-_")
    cleaned = re.sub(r"\s+", " ", cleaned)[:80].strip()
    return cleaned or str(product_id)


def _dir_size(path: Path) -> int:
    total = 0
    seen = 0
    try:
        for root, _, files in os.walk(path):
            for name in files:
                seen += 1
                if seen > 50000:
                    return total
                try:
                    total += (Path(root) / name).stat().st_size
                except OSError:
                    continue
    except OSError:
        return 0
    return total


def _parse_optima_auth_toml(text: str) -> dict[str, str]:
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: str(v) for k, v in raw.items() if isinstance(v, str)}


def _render_optima_auth_toml(data: dict[str, str]) -> str:
    lines: list[str] = []
    for key in _AUTH_TOML_KEYS:
        val = str(data.get(key) or "")
        lines.append(f"{key} = {json.dumps(val)}")
    return "\n".join(lines) + "\n"


def _extract_json_object(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    candidates = [text]
    if "\n" in text:
        _, _, rest = text.partition("\n")
        candidates.insert(0, rest.strip())
    for cand in candidates:
        if cand.startswith("{"):
            try:
                parsed = json.loads(cand)
                if isinstance(parsed, dict):
                    return parsed
            except ValueError:
                continue
    return {}


def parse_ubisoft_capture(captured: str) -> dict[str, str]:
    """Extract normalized UbiServices session fields from WebSignIn capture."""
    payload = _extract_json_object(captured)
    source = payload.get("loginData") if isinstance(payload.get("loginData"), dict) else payload
    if not isinstance(source, dict):
        source = {}
    return {
        "ticket": str(source.get("ticket") or "").strip(),
        "sessionId": str(source.get("sessionId") or source.get("session_id") or "").strip(),
        "profileId": str(source.get("profileId") or source.get("profile_id") or "").strip(),
        "userId": str(source.get("userId") or source.get("user_id") or "").strip(),
        "nameOnPlatform": str(source.get("nameOnPlatform") or source.get("name_on_platform") or "").strip(),
        "expiration": str(source.get("expiration") or "").strip(),
        "rememberMeTicket": str(source.get("rememberMeTicket") or source.get("remember_me_ticket") or "").strip(),
    }


def parse_ubisoft_profiles_xbox(payload: Any) -> tuple[bool | None, str, str]:
    """Inspect UbiServices ``/v3/profiles?userId=...`` JSON.

    Returns ``(xbox_linked_or_None, xbox_gamertag, uplay_username)``.
    """
    if not isinstance(payload, dict):
        return None, "", ""
    profiles = payload.get("profiles")
    if not isinstance(profiles, list):
        return None, "", ""
    entries = [p for p in profiles if isinstance(p, dict)]
    if not entries:
        return None, "", ""
    uplay_name = ""
    xbl_found = False
    xbl_gamertag = ""
    for item in entries:
        platform = str(item.get("platformType") or "").strip().casefold()
        name = str(item.get("nameOnPlatform") or "").strip()
        if platform == "uplay" and name and not uplay_name:
            uplay_name = name
        elif platform == "xbl":
            xbl_found = True
            if name and not xbl_gamertag:
                xbl_gamertag = name
    if xbl_found:
        return True, xbl_gamertag, uplay_name
    return False, "", uplay_name


def parse_ubisoft_link_capture(captured: str) -> tuple[bool | None, str]:
    """DOM fallback parser for ``gamepass.ubisoft.com`` and ``account.ubisoft.com``."""
    payload = _extract_json_object(captured)
    text = str(payload.get("text") or "")
    if not text:
        raw = (captured or "").strip()
        if "\n" in raw:
            _, _, rest = raw.partition("\n")
            text = rest.strip()
        else:
            text = raw
    if not text:
        return None, ""
    if re.search(
        r"your access is already granted|access granted|successfully activated|you(?:'|’)re all set",
        text,
        re.IGNORECASE,
    ):
        return True, ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for idx, line in enumerate(lines):
        if re.search(r"\bxbox(?:\s+network|\s+live)?\b", line, re.IGNORECASE):
            window = lines[idx:idx + 6]
            joined = " ".join(window)
            if re.search(r"\bunlink\b|\bdisconnect\b|\blinked\b|\bconnected\b", joined, re.IGNORECASE):
                gamertag = ""
                for cand in window[1:4]:
                    if clean := _clean_gamertag(cand):
                        gamertag = clean
                        break
                return True, gamertag
            if re.search(r"\blink\b|\bconnect\b", joined, re.IGNORECASE):
                return False, ""
    return None, ""


def parse_optima_install_line(line: str) -> dict[str, Any]:
    """Parse one stdout/stderr line from ``optima-cli install``."""
    out: dict[str, Any] = {}
    if match := _PROGRESS_BYTES_RE.search(line):
        done = int(match.group(1))
        total = int(match.group(2))
        out["downloaded"] = done
        out["total"] = total
        out["progress"] = (done / total) if total > 0 else -1
        out["stage"] = "Downloading…"
        return out
    low = line.lower()
    if "requesting ownership token" in low or "download_service ready" in low:
        out["stage"] = "Preparing download…"
    elif "hash-checked" in low:
        out["stage"] = "Verifying files…"
    elif "wrote connect's install records" in low or line.startswith("Installed "):
        out["stage"] = "Finishing install…"
    return out


def _http_get_profiles(
    user_id: str,
    ticket: str,
    session_id: str,
) -> tuple[int, Any]:
    url = f"{PROFILES_URL}?userId={urllib.parse.quote(user_id, safe='')}"
    headers = {
        "Authorization": f"ubi_v1 t={ticket}",
        "Ubi-AppId": UBI_APP_ID,
        "Ubi-RequestedPlatformType": "uplay",
        "User-Agent": "Mudos/1.0",
        "Accept": "application/json",
    }
    if session_id:
        headers["Ubi-SessionId"] = session_id
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as err:
        return err.code, None
    except (OSError, ValueError):
        return 0, None


def _parse_ticket_ttl(expiration: str) -> float:
    """Return usable TTL in seconds (with a 5 min safety margin), clamped to [60, 7200]."""
    if not expiration:
        return 3300.0
    try:
        exp = datetime.fromisoformat(expiration)
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        remaining = (exp - datetime.now(UTC)).total_seconds() - 300.0
        return max(60.0, min(7200.0, remaining))
    except ValueError:
        return 3300.0


def _http_exchange_gamepass_ticket(ticket: str) -> tuple[int, str, float]:
    ex_req = urllib.request.Request(
        SESSIONS_URL,
        data=b"{}",
        headers={
            "Content-Type": "application/json",
            "Ubi-AppId": GAMEPASS_APP_ID,
            "Ubi-RequestedPlatformType": "uplay",
            "Authorization": f"ubi_v1 t={ticket}",
            "User-Agent": "Mudos/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(ex_req, timeout=15) as resp:
            ex_body = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as err:
        return err.code, "", 0.0
    except (OSError, ValueError):
        return 0, "", 0.0
    gp_ticket = str(ex_body.get("ticket") or "").strip()
    if not gp_ticket:
        return 0, "", 0.0
    ttl = _parse_ticket_ttl(str(ex_body.get("expiration") or "").strip())
    return 200, gp_ticket, ttl


def _http_probe_gamepass_ownership(gp_ticket: str) -> tuple[int, bool | None]:
    saw_false = False
    for pid in GAMEPASS_OWNERSHIP_PROBE_IDS:
        req = urllib.request.Request(
            f"{GAMEPASS_API_BASE}/ownership/{pid}",
            headers={
                "Ubi-AppId": GAMEPASS_APP_ID,
                "Authorization": f"ubi_v1 t={gp_ticket}",
                "User-Agent": "Mudos/1.0",
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
        except urllib.error.HTTPError as err:
            if err.code in (401, 429):
                return err.code, None
            continue
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            if data.get("ownership") is True:
                return 200, True
            if data.get("ownership") is False:
                saw_false = True
    return (200, False) if saw_false else (0, None)


def _http_check_gamepass_ownership(ticket: str) -> tuple[int, bool | None]:
    """Read-only check whether PC Game Pass entitlements are activated on Ubisoft.

    Caches the exchanged ``GAMEPASS_APP_ID`` ticket per source ``ticket`` so
    repeated checks never hit Ubisoft's rate-limited Shipyard session endpoint.
    Never calls ``/delivery`` because activation is irreversible and must be
    confirmed by the user on ``https://gamepass.ubisoft.com``.
    """
    now = time.monotonic()
    cached = _GP_TICKET_CACHE.get(ticket)
    if cached and now < cached[0]:
        gp_ticket = cached[1]
    else:
        status, gp_ticket, ttl = _http_exchange_gamepass_ticket(ticket)
        if status != 200 or not gp_ticket:
            return status, None
        _GP_TICKET_CACHE.clear()
        _GP_TICKET_CACHE[ticket] = (now + ttl, gp_ticket)
    status, owned = _http_probe_gamepass_ownership(gp_ticket)
    if status == 401:
        _GP_TICKET_CACHE.pop(ticket, None)
    return status, owned


async def _connect_login_window(env: dict[str, str]) -> tuple[str, int, int] | None:
    """Connect's main window (where its login form is), once it shows: the
    largest visible "Ubisoft Connect" window, not its splash or updater."""
    try:
        found = await procutil.run(["xdotool", "search", "--onlyvisible", "--name", "^Ubisoft Connect$"],
                                   env=env, timeout=5)
    except procutil.CommandError:
        return None          # xdotool fails when nothing matches
    best = None
    for wid in found.split():
        try:
            shell = await procutil.run(["xdotool", "getwindowgeometry", "--shell", wid], env=env, timeout=5)
        except procutil.CommandError:
            continue
        size = dict(line.split("=", 1) for line in shell.split() if "=" in line)
        try:
            width, height = int(size["WIDTH"]), int(size["HEIGHT"])
        except (KeyError, ValueError):
            continue
        if width >= CONNECT_MAIN_MIN_WIDTH and (best is None or width > best[1]):
            best = (wid, width, height)
    return best


def _friendly_optima_error(output: str, code: int) -> str:
    low = (output or "").lower()
    if _is_rate_limit_error(low):
        return _rate_limit_message()
    if "not enough free space" in low:
        return "Not enough free space on the chosen drive."
    if "not in your owned games" in low:
        return (
            "Ubisoft does not show this game on your account yet. "
            "Activate PC Game Pass access on gamepass.ubisoft.com "
            "(via Link Xbox to Ubisoft Connect in System › Accounts) and try again."
        )
    if "not logged in" in low or "no ticket stored" in low:
        return "Ubisoft sign-in expired. Sign in again in System › Accounts."
    if "steam-linked" in low or "no ubisoft cdn build" in low:
        return "This copy is linked through Steam and must be installed from Steam."
    lines = [ln.strip() for ln in (output or "").splitlines() if ln.strip()]
    tail = lines[-1] if lines else f"exit code {code}"
    return f"Ubisoft download failed: {tail[:240]}"


def _proto_fields(data: bytes) -> list[tuple[int, Any]]:
    """One protobuf message's (number, value) pairs; ValueError when it is not one."""
    def varint(at: int) -> tuple[int, int]:
        value = shift = 0
        while at < len(data) and shift < 64:
            byte = data[at]
            at += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                return value, at
            shift += 7
        raise ValueError("not a protobuf message")

    out: list[tuple[int, Any]] = []
    at = 0
    while at < len(data):
        tag, at = varint(at)
        value: Any
        if tag & 7 == 0:
            value, at = varint(at)
        elif tag & 7 == 2:
            size, at = varint(at)
            if at + size > len(data):
                raise ValueError("cut short")
            value, at = data[at:at + size], at + size
        else:
            raise ValueError("not a field this file uses")
        out.append((tag >> 3, value))
    return out


def connect_ticket(data: bytes) -> bool | None:
    """Whether a ConnectSecureStorage.dat holds a remember-me ticket, without
    which Connect asks for the sign-in; None when the file is not understood.

    Seen in Connect 175 (B36): {1: {1: {1: id, 2: {1: entry, 1: entry…}}}},
    an entry being {1: name, 2: {1: type, 3: encrypted value}}. Only the names
    and whether a value is there are read."""
    def inside(message: Any, number: int) -> list[bytes]:
        if not isinstance(message, bytes):
            raise ValueError("not a message")   # noqa: TRY004 - one error for "not understood"
        return [value for n, value in _proto_fields(message) if n == number]

    names = set()
    try:
        for store in inside(data, 1):
            for owner in inside(store, 1):
                for entries in inside(owner, 2):
                    for entry in inside(entries, 1):
                        if any(value for box in inside(entry, 2) for value in inside(box, 3)):
                            names.update(inside(entry, 1))
    except ValueError:
        return None
    if CONNECT_TICKET in names:
        return True
    return False if CONNECT_SESSION in names else None


class UbisoftProvider(Provider):
    """First-class Mudos Ubisoft Connect provider backed by ``optima-cli``."""

    id = UBISOFT
    name = "Ubisoft Connect"
    kind = "store"
    needs_account = True
    managed_launcher = False
    supports_native_install = True
    supports_guided_install = False
    # Connect's login form once clicked: (env, window, width, height, field, handle).
    _login_form: tuple | None = None

    def __init__(self, ctx: Context) -> None:
        super().__init__(ctx)
        self._catalogue_cache: tuple[float, list[dict[str, Any]]] = (0.0, [])
        self._last_link_rest_at: float = 0.0
        self._rate_limit_until: float = 0.0

    # ---- paths & runtime helpers -------------------------------------------
    def _optima(self) -> str:
        bundled = self.ctx.paths.libexec / "bin" / "optima-cli"
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return str(bundled)
        return shutil.which("optima-cli") or ""

    def _optima_data_dir(self) -> Path:
        base = os.environ.get("XDG_DATA_HOME") or str(self.ctx.paths.home / ".local/share")
        return Path(base) / "optima"

    def _optima_auth_path(self) -> Path:
        return self._optima_data_dir() / "auth.toml"

    @property
    def connect_prefix(self) -> Path:
        return self._optima_data_dir() / "connect-prefix"

    @property
    def auth_file(self) -> Path:
        d = self.ctx.paths.provider_config(self.id)
        d.mkdir(parents=True, exist_ok=True)
        return d / "auth.json"

    @property
    def installed_file(self) -> Path:
        d = self.ctx.paths.provider_config(self.id)
        d.mkdir(parents=True, exist_ok=True)
        return d / "installed.json"

    @property
    def catalogue_file(self) -> Path:
        d = self.ctx.paths.provider_config(self.id)
        d.mkdir(parents=True, exist_ok=True)
        return d / "catalogue.json"

    def _load_cached_catalogue(self) -> tuple[float, list[dict[str, Any]]]:
        try:
            raw = json.loads(self.catalogue_file.read_text(encoding="utf-8")) if self.catalogue_file.is_file() else {}
        except (OSError, ValueError):
            return 0.0, []
        if not isinstance(raw, dict):
            return 0.0, []
        items = raw.get("items")
        if not isinstance(items, list):
            return 0.0, []
        fetched_at = float(raw.get("fetchedAt") or 0.0)
        clean = [g for g in items if isinstance(g, dict) and g.get("product_id") is not None]
        return fetched_at, clean

    def _save_cached_catalogue(self, items: list[dict[str, Any]]) -> None:
        self.catalogue_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.catalogue_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fetchedAt": time.time(), "items": items}) + "\n", encoding="utf-8")
        tmp.replace(self.catalogue_file)

    def _invalidate_catalogue(self) -> None:
        self._catalogue_cache = (0.0, [])
        self.catalogue_file.unlink(missing_ok=True)

    def _optima_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["HOME"] = str(self.ctx.paths.home)
        env["XDG_DATA_HOME"] = str(self._optima_data_dir().parent)
        pp = proton_path(self.ctx.paths.home)
        if pp:
            env["PROTONPATH"] = pp
            env["OPTIMA_PROTON"] = pp
            env["OPTIMA_CONNECT_PROTON"] = pp
        return env

    # ---- persistence -------------------------------------------------------
    def _auth(self) -> dict[str, Any]:
        try:
            return json.loads(self.auth_file.read_text(encoding="utf-8")) if self.auth_file.is_file() else {}
        except (OSError, ValueError):
            return {}

    def _save_auth(self, data: dict[str, Any]) -> None:
        write_private(self.auth_file, (json.dumps(data, indent=2) + "\n").encode())

    def _load_optima_auth(self) -> dict[str, str]:
        path = self._optima_auth_path()
        try:
            meta = path.lstat()
        except OSError:
            return {}
        if stat.S_ISLNK(meta.st_mode) or not stat.S_ISREG(meta.st_mode):
            return {}
        try:
            return _parse_optima_auth_toml(path.read_text(encoding="utf-8"))
        except OSError:
            return {}

    def _write_optima_auth(self, data: dict[str, str]) -> None:
        path = self._optima_auth_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise ProviderError(f"Refusing to write Ubisoft credentials through symlink: {path}")
        tmp = path.parent / f".{path.name}.tmp{os.getpid()}"
        tmp.unlink(missing_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(_render_optima_auth_toml(data))
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def _load_installed(self) -> dict[str, dict[str, str]]:
        try:
            raw = json.loads(self.installed_file.read_text(encoding="utf-8")) if self.installed_file.is_file() else {}
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        out: dict[str, dict[str, str]] = {}
        for k, v in raw.items():
            if isinstance(v, dict) and v.get("path"):
                out[str(k)] = {"path": str(v["path"]), "title": str(v.get("title") or "")}
        return out

    def _save_installed(self, data: dict[str, dict[str, str]]) -> None:
        self.installed_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.installed_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.installed_file)

    # ---- status & account --------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not self._optima():
            return False, "optima-cli is not installed."
        if not umu_run():
            return False, "Windows game support (umu-run) is required."
        return True, ""

    def has_credentials(self) -> bool:
        return bool(self._auth().get("signedIn") or self._optima_auth_path().is_file())

    def recheck_account(self) -> None:
        super().recheck_account()
        self._catalogue_cache = (0.0, [])

    async def account(self) -> dict[str, Any] | None:
        data = self._auth()
        if data.get("signedIn"):
            name = str(data.get("username") or "").strip()
            if not name:
                name = str(self._load_optima_auth().get("name_on_platform") or "").strip()
            return {"name": name or "Ubisoft Account"}
        opt_auth = self._load_optima_auth()
        if opt_auth.get("ticket"):
            return {"name": opt_auth.get("name_on_platform") or "Ubisoft Account"}
        return None

    # ---- Optima subprocess helper ------------------------------------------
    def _auth_lock(self) -> asyncio.Lock:
        """One optima-cli call that can refresh the sign-in at a time (v1
        review P1-14): Ubisoft's remember-me ticket is single-use, so two
        overlapping refreshes (an Xbox-link check during list-games or an
        install's start) signed the console out."""
        lock = getattr(self, "_optima_lock", None)
        if lock is None:
            lock = self._optima_lock = asyncio.Lock()
        return lock

    async def _run_optima(self, *args: str, timeout: float = 60.0) -> tuple[int, str, str]:
        # "connect setup" installs the client (up to 15 minutes) and signs
        # nothing in: it does not hold the others up.
        if args[:2] == ("connect", "setup"):
            return await self._run_optima_unlocked(*args, timeout=timeout)
        async with self._auth_lock():
            return await self._run_optima_unlocked(*args, timeout=timeout)

    async def _run_optima_unlocked(self, *args: str, timeout: float = 60.0) -> tuple[int, str, str]:
        optima = self._optima()
        if not optima:
            raise ProviderError("optima-cli is not installed.")
        proc = await asyncio.create_subprocess_exec(
            optima,
            *args,
            env=self._optima_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise ProviderError(f"optima-cli {args[0] if args else ''} timed out.") from None
        return (
            proc.returncode or 0,
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )

    # ---- Xbox link verification --------------------------------------------
    async def _fetch_xbox_link_rest(self, allow_refresh: bool = True) -> tuple[bool | None, str, str]:
        now = time.monotonic()
        if now < self._rate_limit_until:
            return None, "", ""
        opt_auth = self._load_optima_auth()
        mudos_auth = self._auth()
        ticket = opt_auth.get("ticket") or ""
        session_id = opt_auth.get("session_id") or ""
        user_id = opt_auth.get("user_id") or str(mudos_auth.get("userId") or "")
        if not ticket or not user_id:
            return None, "", ""
        self._last_link_rest_at = now
        status, payload = await asyncio.to_thread(_http_get_profiles, user_id, ticket, session_id)
        if status == 429:
            self._rate_limit_until = time.monotonic() + _RATE_LIMIT_COOLDOWN
            log.warning("UbiServices rate-limited profiles query (HTTP 429); backing off %ss", int(_RATE_LIMIT_COOLDOWN))
            return None, "", ""
        if status == 401 and allow_refresh and opt_auth.get("remember_me_ticket") and self._optima():
            rc, _, err = await self._run_optima("refresh", timeout=30.0)
            if rc == 0:
                return await self._fetch_xbox_link_rest(allow_refresh=False)
            log.info("optima refresh failed during Xbox-link check: %s", err.strip()[:200])
            return None, "", ""
        if status != 200 or payload is None:
            if status:
                log.warning("UbiServices profiles query returned HTTP %s", status)
            return None, "", ""
        xbl_linked, xbl_tag, uplay_name = parse_ubisoft_profiles_xbox(payload)
        if xbl_linked is True:
            gp_status, gp_owned = await asyncio.to_thread(_http_check_gamepass_ownership, ticket)
            if gp_status == 429:
                self._rate_limit_until = time.monotonic() + _RATE_LIMIT_COOLDOWN
                log.warning("UbiServices rate-limited Game Pass check (HTTP 429); backing off %ss", int(_RATE_LIMIT_COOLDOWN))
                return None, xbl_tag, uplay_name
            if gp_status == 401 and allow_refresh and opt_auth.get("remember_me_ticket") and self._optima():
                rc, _, err = await self._run_optima("refresh", timeout=30.0)
                if rc == 0:
                    return await self._fetch_xbox_link_rest(allow_refresh=False)
                log.info("optima refresh failed during Game Pass ownership check: %s", err.strip()[:200])
                return None, xbl_tag, uplay_name
            if gp_owned is False:
                return False, xbl_tag, uplay_name
        return xbl_linked, xbl_tag, uplay_name

    def _format_xbox_link(self, data: dict[str, Any]) -> dict[str, Any]:
        linked = data.get("xboxLinked")
        return {
            "linked": bool(linked) if linked is not None else False,
            "known": linked is not None,
            "gamertag": str(data.get("xboxGamertag") or ""),
            "linkUrl": XBOX_LINK_URLS[UBISOFT],
            "probeScript": XBOX_LINK_PROBE_SCRIPT,
            "instructions": (
                "Sign in on gamepass.ubisoft.com with your Xbox and Ubisoft accounts, "
                "tick the confirmation box, and click Confirm and activate. "
                "Mudos detects activation automatically (or press B to return)."
            ),
        }

    async def xbox_link_status(self) -> dict[str, Any] | None:
        if not await self.account():
            return None
        data = self._auth()
        linked = data.get("xboxLinked")
        checked_at = float(data.get("checkedAt") or 0.0)
        ttl = _XBOX_RECHECK_TTL if linked is True else _XBOX_UNLINKED_RECHECK_TTL
        now_mono = time.monotonic()
        should_check = (
            (linked is None or (time.time() - checked_at) > ttl)
            and now_mono >= self._rate_limit_until
            and (self._last_link_rest_at == 0.0 or (now_mono - self._last_link_rest_at) >= _LINK_PROBE_MIN_INTERVAL)
        )
        if should_check:
            rest_linked, rest_tag, uplay_name = await self._fetch_xbox_link_rest(allow_refresh=True)
            if rest_linked is not None:
                data["xboxLinked"] = rest_linked
                data["xboxGamertag"] = rest_tag or ("" if rest_linked is False and not rest_tag else str(data.get("xboxGamertag") or ""))
                if uplay_name:
                    data["username"] = uplay_name
                data["checkedAt"] = time.time()
                self._save_auth(data)
        return self._format_xbox_link(data)

    # ---- sign in & sign out ------------------------------------------------
    async def sign_in_start(self) -> SignIn:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        return SignIn(
            method="webview",
            url=LOGIN_URL,
            capture=CAPTURE_PATTERN,
            capture_script=SIGNIN_CAPTURE_SCRIPT,
            message="Sign in to your Ubisoft account.",
        )

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        parsed = parse_ubisoft_capture(captured)
        ticket = parsed["ticket"]
        if not ticket:
            raise ProviderError("Ubisoft sign-in did not return a session ticket. Please try again.")
        args = ["login", "--ticket", ticket]
        if parsed["sessionId"]:
            args.extend(["--session-id", parsed["sessionId"]])
        rc, stdout, stderr = await self._run_optima(*args, timeout=45.0)
        if rc != 0:
            # What it said can hold the session Ubisoft answered with.
            log.warning("optima-cli login failed (exit %s)", rc)
            raise ProviderError("Ubisoft temporarily refused more sign-ins. Try again in 15 minutes."
                                if _is_rate_limit_error(redact(stderr or stdout))
                                else "Ubisoft sign-in could not be saved. Please try again.")

        # Merge any metadata from PRODloginData that Optima's exchange may have omitted.
        merged = self._load_optima_auth()
        fallback = {
            "ticket": ticket,
            "session_id": parsed["sessionId"],
            "profile_id": parsed["profileId"],
            "user_id": parsed["userId"],
            "name_on_platform": parsed["nameOnPlatform"],
            "expiration": parsed["expiration"],
            "remember_me_ticket": parsed["rememberMeTicket"],
        }
        changed = not merged
        for key, val in fallback.items():
            if not merged.get(key) and val:
                merged[key] = val
                changed = True
        if changed:
            self._write_optima_auth(merged)

        rest_linked, rest_tag, uplay_name = await self._fetch_xbox_link_rest(allow_refresh=True)
        username = uplay_name or merged.get("name_on_platform") or parsed["nameOnPlatform"] or "Ubisoft Account"
        self._save_auth({
            "signedIn": True,
            "username": username,
            "profileId": merged.get("profile_id") or parsed["profileId"],
            "userId": merged.get("user_id") or parsed["userId"],
            "xboxLinked": rest_linked,
            "xboxGamertag": rest_tag,
            "checkedAt": time.time(),
        })
        self._invalidate_catalogue()
        self._last_link_rest_at = 0.0
        self._rate_limit_until = 0.0

    async def complete_xbox_link(self, captured: str) -> dict[str, Any]:
        data = self._auth()
        if not data.get("signedIn") and self._load_optima_auth().get("ticket"):
            data["signedIn"] = True
        dom_linked, dom_tag = parse_ubisoft_link_capture(captured)
        raw_stripped = (captured or "").strip()
        force_rest = dom_linked is True or raw_stripped in ("", "{}")
        now_mono = time.monotonic()
        interval_ok = self._last_link_rest_at == 0.0 or (now_mono - self._last_link_rest_at) >= _LINK_PROBE_MIN_INTERVAL
        if not (force_rest or interval_ok) or now_mono < self._rate_limit_until:
            return self._format_xbox_link(data)
        rest_linked, rest_tag, uplay_name = await self._fetch_xbox_link_rest(allow_refresh=True)
        if rest_linked is not None:
            data["xboxLinked"] = rest_linked
            data["xboxGamertag"] = rest_tag
            if uplay_name:
                data["username"] = uplay_name
            data["checkedAt"] = time.time()
            self._save_auth(data)
            if data.get("xboxLinked") is True:
                self._invalidate_catalogue()
            return self._format_xbox_link(data)
        if dom_linked is not None:
            data["xboxLinked"] = dom_linked
            data["xboxGamertag"] = dom_tag if dom_linked else str(data.get("xboxGamertag") or "")
            data["checkedAt"] = time.time()
            self._save_auth(data)
            if data.get("xboxLinked") is True:
                self._invalidate_catalogue()
        return self._format_xbox_link(data)

    async def sign_out(self) -> None:
        self.auth_file.unlink(missing_ok=True)
        self._optima_auth_path().unlink(missing_ok=True)
        _GP_TICKET_CACHE.clear()
        self._invalidate_catalogue()
        self._last_link_rest_at = 0.0
        self._rate_limit_until = 0.0

    # ---- one-time Ubisoft Connect runtime sign-in --------------------------
    # Said when its sign-in window closed without a login it can use again.
    client_sign_in_hint = "Tick “Remember me” in Ubisoft Connect when you sign in."

    def client_installed(self) -> bool:
        return (
            self.connect_prefix
            / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
        ).is_file()

    def _connect_storage(self) -> list[Path]:
        """Connect's saved logins (ConnectSecureStorage.dat), any Wine user."""
        users_dir = self.connect_prefix / "drive_c/users"
        if not users_dir.is_dir():
            return []
        found = []
        for dat in users_dir.glob("*/AppData/Local/Ubisoft Game Launcher/" + CONNECT_STORAGE):
            try:
                if dat.is_file() and dat.stat().st_size > 0:
                    found.append(dat)
            except OSError:
                continue
        return found

    def client_signed_in(self) -> bool:
        """A saved login with its remember-me ticket. One Ubisoft refused
        stays behind without it (B36). A file that cannot be read or is not
        understood counts as signed in: Connect itself decides then."""
        if not self.client_installed():
            return False
        for dat in self._connect_storage():
            try:
                if connect_ticket(dat.read_bytes()) is not False:
                    return True
            except OSError:
                return True
        return False

    def _set_aside_connect_login(self) -> list[Path]:
        """The player is signing Connect in again: a saved login it can no
        longer use (its remember-me token is single use, so a copy another
        machine started first is dead) makes `optima-cli connect signin`
        think it is signed in and exit at once. Moved aside, not deleted:
        restore_connect_login() puts it back if no new login is saved."""
        moved = []
        for dat in self._connect_storage():
            old = dat.with_name(CONNECT_STORAGE + STALE_SUFFIX)
            try:
                dat.replace(old)
                moved.append(old)
            except OSError as err:
                log.warning("could not set Connect's saved login aside: %s", err)
        if moved:
            log.info("Ubisoft Connect: saved login set aside for a fresh sign-in")
        return moved

    def _restore_connect_login(self, moved: list[Path]) -> None:
        """After the sign-in window closes: a new login stays (the old one is
        removed); none, and the old one comes back."""
        signed_in = bool(self._connect_storage())
        for old in moved:
            try:
                if signed_in:
                    old.unlink(missing_ok=True)
                elif old.exists():
                    old.replace(old.with_name(CONNECT_STORAGE))
                    log.info("Ubisoft Connect: no new login saved; the previous one is back")
            except OSError as err:
                log.warning("Connect's earlier login: %s", err)

    def client_ready(self) -> bool:
        return self.client_installed() and self.client_signed_in()

    async def client(self) -> dict[str, Any] | None:
        if not await self.account():
            return None
        return {
            "name": "Ubisoft Connect runtime",
            "why": "Ubisoft games need Ubisoft Connect signed in once so Mudos can verify ownership and launch them directly.",
            "signedIn": self.client_ready(),
            # Its saved login can go stale (single-use token): offer signing in again.
            "canSignInAgain": self.client_ready(),
        }

    async def client_sign_in(self, on_stage=None) -> LaunchSpec:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        env = {**self._optima_env(), "PROTON_USE_XALIA": "0"}
        if not self.client_installed():
            if on_stage:
                on_stage("Installing Ubisoft Connect…", "One-time silent setup")
            rc, stdout, stderr = await self._run_optima("connect", "setup", timeout=900.0)
            if rc != 0 or not self.client_installed():
                detail = (stderr or stdout).strip()[:240]
                raise ProviderError(f"Could not install Ubisoft Connect: {detail or f'exit {rc}'}")
        # Signed in on the USB stick (mudos-accounts.enc): Connect starts signed in.
        applied = await seed_accounts.apply_seeded_runtime(self.ctx, seed_accounts.UBISOFT_RUNTIME, self.connect_prefix)
        # Asked to sign in while a login is saved: that login is the problem
        # (consumed or revoked), or `connect signin` would do nothing at all.
        moved = [] if applied else await asyncio.to_thread(self._set_aside_connect_login)

        async def restore() -> None:
            await asyncio.to_thread(self._restore_connect_login, moved)

        return LaunchSpec(
            argv=[self._optima(), "connect", "signin"],
            env=env,
            pointer=True,
            after_exit=restore if moved else None,
            # A login form to fill: ready it for the on-screen keyboard.
            background_task=None if applied or self._connect_storage() else self._focus_login_form,
        )

    async def _focus_login_form(self, handle: Any) -> None:
        """Connect's login form looks ready (its email field shows a focus
        ring) but takes no keys until it has been clicked: Wine gives its
        CEF view the keyboard on a click, not on X focus or WM_TAKE_FOCUS
        (BC-250, dev.7). XTest keys from the on-screen keyboard then went
        nowhere. Once the form is up, click its email field (as a player
        would), then have the shell open the keyboard."""
        if not shutil.which("xdotool"):
            return
        env = {**os.environ, **handle.session_env}
        loop = asyncio.get_running_loop()
        end = loop.time() + CONNECT_FORM_WAIT
        while handle.is_running() and loop.time() < end:
            await asyncio.sleep(2)
            window = await _connect_login_window(env)
            if not window:
                continue
            await asyncio.sleep(CONNECT_FORM_SETTLE)   # the page draws after the window maps
            if not handle.is_running() or self._connect_storage():
                return
            wid, width, height = window
            x, y = int(width * CONNECT_EMAIL_FIELD[0]), int(height * CONNECT_EMAIL_FIELD[1])
            try:
                await procutil.run(["xdotool", "mousemove", "--window", wid, str(x), str(y), "click", "1"],
                                   env=env, timeout=10)
            except procutil.CommandError as err:
                log.info("Ubisoft Connect: could not click its login form: %s", err)
                return
            log.info("Ubisoft Connect: login form focused for the on-screen keyboard")
            self._login_form = (env, wid, width, height, 0, handle)
            self.ctx.rpc.notify("launcher.keyboard", {"gameId": handle.game_id})
            return

    async def client_next_field(self, backwards: bool = False) -> bool:
        """Move to Connect's next login field (the on-screen keyboard's Tab).
        A Tab key moves its focus ring to the password field, but that field
        then takes no keys, from any source, until clicked; Shift+Tab back
        to the email field works (BC-250, dev.9). So click it, as a player
        with a mouse would. False when no login form is showing: send a
        real Tab then."""
        form = self._login_form
        if not form or not form[5].is_running() or self._connect_storage():
            self._login_form = None
            return False
        env, wid, width, height, index, handle = form
        index = (index + (-1 if backwards else 1)) % len(CONNECT_LOGIN_FIELDS)
        fx, fy = CONNECT_LOGIN_FIELDS[index]
        try:
            await procutil.run(["xdotool", "mousemove", "--window", wid, str(int(width * fx)),
                                str(int(height * fy)), "click", "1"], env=env, timeout=10)
        except procutil.CommandError as err:
            log.info("Ubisoft Connect: could not click its next login field: %s", err)
            self._login_form = None
            return False
        self._login_form = (env, wid, width, height, index, handle)
        return True

    def _wine_bin(self) -> str:
        pp = proton_path(self.ctx.paths.home)
        if pp:
            cand = Path(pp) / "files/bin/wine"
            if cand.is_file():
                return str(cand)
        return shutil.which("wine") or ""

    def _upc_running(self) -> bool:
        proc_root = Path("/proc")
        if not proc_root.is_dir():
            return False
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                cmd = (entry / "cmdline").read_bytes().decode("utf-8", errors="replace").lower()
            except OSError:
                continue
            if "upc.exe" in cmd:
                return True
        return False

    async def client_close(self) -> None:
        # Give `optima-cli connect signin`'s 10s grace window time to flush
        # ConnectSecureStorage.dat and shut Connect down cleanly.
        for _ in range(24):
            if not self._upc_running():
                return
            await asyncio.sleep(0.5)
        wine = self._wine_bin()
        if not wine:
            return
        env = {
            **self._optima_env(),
            "WINEPREFIX": str(self.connect_prefix),
            "WINEDLLOVERRIDES": "mscoree,mshtml=",
            "WINEDEBUG": "-all",
        }
        try:
            proc = await asyncio.create_subprocess_exec(
                wine,
                "taskkill",
                "/IM",
                "upc.exe",
                env=env,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except (TimeoutError, OSError):
            pass

    # ---- catalogue ---------------------------------------------------------
    async def _list_owned_games(self, force: bool = False) -> list[dict[str, Any]]:
        now = time.monotonic()
        if not force and self._catalogue_cache[1] and (now - self._catalogue_cache[0]) < _CATALOGUE_TTL:
            return self._catalogue_cache[1]
        disk_at, disk_items = self._load_cached_catalogue()
        if not force and disk_items and (time.time() - disk_at) < _DISK_CATALOGUE_TTL:
            self._catalogue_cache = (now, disk_items)
            return disk_items
        if now < self._rate_limit_until:
            return self._catalogue_cache[1] or disk_items
        if not self._optima() or not self.has_credentials():
            return self._catalogue_cache[1] or disk_items
        try:
            rc, stdout, stderr = await self._run_optima("list-games", "--json", timeout=60.0)
        except ProviderError as err:
            log.info("optima list-games unavailable: %s", err)
            return self._catalogue_cache[1] or disk_items
        if rc != 0:
            detail = (stderr or stdout).strip()
            if _is_rate_limit_error(detail):
                self._rate_limit_until = time.monotonic() + _RATE_LIMIT_COOLDOWN
                log.warning("optima list-games rate-limited (HTTP 429); backing off %ss", int(_RATE_LIMIT_COOLDOWN))
            else:
                log.info("optima list-games returned %s: %s", rc, detail[:200])
            return self._catalogue_cache[1] or disk_items
        text = stdout.strip()
        start = text.find("[")
        if start < 0:
            return self._catalogue_cache[1] or disk_items
        try:
            parsed = json.loads(text[start:])
        except ValueError:
            return self._catalogue_cache[1] or disk_items
        if not isinstance(parsed, list):
            return self._catalogue_cache[1] or disk_items
        items = [g for g in parsed if isinstance(g, dict) and g.get("product_id") is not None]
        self._catalogue_cache = (now, items)
        self._save_cached_catalogue(items)
        return items

    def _connect_installed_map(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not self.connect_prefix.is_dir():
            return out
        for entry in ubisoft_games(self.connect_prefix):
            out[str(entry["key"])] = entry
        return out

    async def catalogue(self) -> list[dict[str, Any]]:
        owned = await self._list_owned_games() if await self.account() else []
        recorded = self._load_installed()
        connect_entries = self._connect_installed_map()
        entries: dict[str, dict[str, Any]] = {}

        for item in owned:
            try:
                pid = str(int(item["product_id"]))
            except (TypeError, ValueError):
                continue
            title = ubisoft_display_title(pid, str(item.get("name") or pid)) or pid
            rec = recorded.get(pid)
            inst_path = ""
            if rec and Path(rec["path"]).is_dir():
                inst_path = rec["path"]
            elif pid in connect_entries and Path(connect_entries[pid]["install_path"]).is_dir():
                inst_path = connect_entries[pid]["install_path"]
            installed = bool(inst_path)
            size = await asyncio.to_thread(_dir_size, Path(inst_path)) if installed else 0
            entries[pid] = {
                "key": pid,
                "title": title,
                "platform": "windows",
                "installed": installed,
                "install_path": inst_path,
                "install_size": size,
                "download_size": 0,
                "art": {},
                "extra": {"ubisoftId": pid},
            }

        for pid, rec in recorded.items():
            if pid in entries:
                continue
            path = Path(rec["path"])
            if not path.is_dir():
                continue
            size = await asyncio.to_thread(_dir_size, path)
            entries[pid] = {
                "key": pid,
                "title": ubisoft_display_title(pid, rec.get("title") or "") or pid,
                "platform": "windows",
                "installed": True,
                "install_path": str(path),
                "install_size": size,
                "download_size": 0,
                "art": {},
                "extra": {"ubisoftId": pid},
            }

        for pid, centry in connect_entries.items():
            if pid in entries:
                continue
            inst_path = str(centry.get("install_path") or "")
            if not inst_path or not Path(inst_path).is_dir():
                continue
            size = await asyncio.to_thread(_dir_size, Path(inst_path))
            entries[pid] = {
                "key": pid,
                "title": ubisoft_display_title(pid, str(centry.get("title") or "")) or pid,
                "platform": "windows",
                "installed": True,
                "install_path": inst_path,
                "install_size": size,
                "download_size": 0,
                "art": {},
                "extra": {"ubisoftId": pid},
            }

        return list(entries.values())

    # ---- product resolution ------------------------------------------------
    async def _resolve_product(self, game: dict[str, Any]) -> tuple[int, str]:
        extra = game.get("extra") or {}
        if game.get("provider") == self.id:
            try:
                return int(game["key"]), str(game.get("title") or game["key"])
            except (TypeError, ValueError) as err:
                raise ProviderError(f"Invalid Ubisoft product ID: {game.get('key')}") from err

        if uid := str(extra.get("ubisoftId") or "").strip():
            try:
                return int(uid), str(game.get("title") or uid)
            except ValueError:
                pass

        want = partner_title(str(game.get("title") or ""))

        def _name(g: dict[str, Any]) -> str:
            return ubisoft_display_title(g.get("product_id"), str(g.get("name") or ""))

        def _match_owned(items: list[dict[str, Any]]) -> tuple[int, str] | None:
            if not items or not want:
                return None
            exact = [g for g in items if partner_title(_name(g)) == want]
            if len(exact) == 1:
                g = exact[0]
                return int(g["product_id"]), _name(g) or str(game.get("title") or g["product_id"])
            prefix = [
                g for g in items
                if (cand := partner_title(_name(g)))
                and (cand.startswith(want) or want.startswith(cand))
            ]
            if len(prefix) == 1:
                g = prefix[0]
                return int(g["product_id"]), _name(g) or str(game.get("title") or g["product_id"])
            return None

        # Prefer cached catalogue or static ID map before spawning `optima-cli list-games`
        # so installing a known title doesn't burn an extra Shipyard session exchange.
        cached_owned = self._catalogue_cache[1] or self._load_cached_catalogue()[1]
        if matched := _match_owned(cached_owned):
            return matched

        mapped = UBISOFT_GAME_IDS.get(want, "")
        if mapped:
            pid = int(mapped)
            if cached_owned and not any(int(g["product_id"]) == pid for g in cached_owned):
                raise ProviderError(
                    f"{game.get('title', 'This game')} is not in your Ubisoft account yet. "
                    "Activate PC Game Pass access on gamepass.ubisoft.com "
                    "(via Link Xbox to Ubisoft Connect in System › Accounts) and try again."
                )
            return pid, str(game.get("title") or pid)

        owned = await self._list_owned_games()
        if matched := _match_owned(owned):
            return matched

        if owned:
            raise ProviderError(
                f"{game.get('title', 'This game')} was not found in your Ubisoft account. "
                "Activate PC Game Pass access on gamepass.ubisoft.com "
                "(via Link Xbox to Ubisoft Connect in System › Accounts) and try again."
            )
        raise ProviderError(
            f"Could not match {game.get('title', 'this game')} to a Ubisoft product ID."
        )

    # ---- install & uninstall -----------------------------------------------
    async def install(self, game: dict[str, Any], job: Job, install_root: Path | None = None) -> None:
        if not await self.account():
            raise ProviderError("Sign in to Ubisoft Connect in System › Accounts first.")
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        if time.monotonic() < self._rate_limit_until:
            raise ProviderError(_rate_limit_message())
        pid, resolved_title = await self._resolve_product(game)
        title = str(game.get("title") or resolved_title or pid)
        pid_str = str(pid)

        recorded = self._load_installed()
        existing = recorded.get(pid_str, {}).get("path", "")
        if existing and Path(existing).is_dir():
            dest = Path(existing)
        else:
            root = Path(install_root) if install_root else self.ctx.paths.install_root(self.id)
            dest = root / _safe_dir_name(resolved_title or title, pid)
        dest.mkdir(parents=True, exist_ok=True)

        async def attempt() -> tuple[int, str]:
            job.update(stage="Preparing download…", progress=-1, force=True)
            # The install's start signs in (and may refresh the single-use
            # ticket): it holds the optima lock until the download is under way,
            # 90 s at most, not for the hours a download takes (P1-14).
            lock = self._auth_lock()
            await lock.acquire()
            held = True

            def let_go() -> None:
                nonlocal held
                if held:
                    held = False
                    lock.release()
            release_timer = asyncio.get_running_loop().call_later(90.0, let_go)
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._optima(),
                    "install",
                    pid_str,
                    "--path",
                    str(dest),
                    env=self._optima_env(),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
            except BaseException:
                release_timer.cancel()
                let_go()
                raise
            lines: list[str] = []
            last_bytes = 0
            last_time = time.monotonic()
            try:
                assert proc.stdout is not None
                while raw_line := await proc.stdout.readline():
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    lines.append(line)
                    if len(lines) > 80:
                        del lines[:40]
                    parsed = parse_optima_install_line(line)
                    if not parsed:
                        continue
                    if "downloaded" in parsed:
                        let_go()
                        now = time.monotonic()
                        dt = now - last_time
                        rate = 0.0
                        if dt > 0.25 and parsed["downloaded"] >= last_bytes:
                            rate = (parsed["downloaded"] - last_bytes) / dt
                            last_bytes = parsed["downloaded"]
                            last_time = now
                            parsed["rate"] = rate
                    job.update(**parsed)
                rc = await proc.wait()
            except asyncio.CancelledError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
                raise
            finally:
                release_timer.cancel()
                let_go()
            return rc, "\n".join(lines)

        for n in range(len(netretry.PAUSES) + 1):
            rc, output = await attempt()
            if rc == 0 or n == len(netretry.PAUSES) or not netretry.transient(output):
                break
            pause = netretry.PAUSES[n]
            log.info("ubisoft %s: network fault, trying again in %ss: %s", pid_str, int(pause), output[-200:])
            job.update(stage=netretry.retry_stage(n + 1, pause), progress=-1, force=True)
            await asyncio.sleep(pause)

        if rc != 0:
            if _is_rate_limit_error(output):
                self._rate_limit_until = time.monotonic() + _RATE_LIMIT_COOLDOWN
            raise ProviderError(_friendly_optima_error(output, rc))

        recorded[pid_str] = {"path": str(dest), "title": resolved_title or title}
        self._save_installed(recorded)
        self._catalogue_cache = (0.0, [])

        if self.client_installed():
            try:
                await self._run_optima("connect", "register", pid_str, "--path", str(dest), timeout=30.0)
            except ProviderError as err:
                log.info("optima connect register skipped for %s: %s", pid_str, err)

        job.update(stage="Installed", progress=1.0, force=True)

    async def after_move(self, game: dict[str, Any], old_path: Path, new_path: Path) -> None:
        pid_str = str(game.get("key") or "").strip()
        if not pid_str:
            return
        recorded = self._load_installed()
        existing = recorded.get(pid_str) if isinstance(recorded.get(pid_str), dict) else {}
        recorded[pid_str] = {
            **existing,
            "path": str(new_path),
            "title": existing.get("title") or str(game.get("title") or pid_str),
        }
        self._save_installed(recorded)
        self._catalogue_cache = (0.0, [])
        if self.client_installed() and self.connect_prefix.is_dir():
            try:
                await self._run_optima("connect", "register", pid_str, "--path", str(new_path), timeout=30.0)
            except ProviderError as err:
                log.info("optima connect re-register after move skipped for %s: %s", pid_str, err)

    def _uninstall_allowed(self, target: Path) -> bool:
        """target is one game's folder: directly in Mudos's Ubisoft folder
        (any drive's .../ubisoft/<game>), or in Connect's own games folder."""
        parents: list[Path] = []
        for root in (self.ctx.paths.install_root(self.id), Path(self.ctx.paths.games) / self.id,
                     self.connect_prefix / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/games"):
            try:
                parents.append(root.resolve())
            except OSError:
                pass
        if any(target.parent == parent for parent in parents):
            return True
        return target.parent.name == self.id and len(target.parts) >= 4

    async def uninstall(self, game: dict[str, Any]) -> None:
        pid_str = str(game.get("key") or "")
        recorded = self._load_installed()
        raw_path = str(game.get("install_path") or recorded.get(pid_str, {}).get("path") or "").strip()
        if raw_path:
            candidate = Path(raw_path)
            if candidate.is_symlink():
                raise ProviderError(f"Refusing to remove symlinked install path: {candidate}")
            target = candidate.resolve()
            home = self.ctx.paths.home.resolve()
            if target == Path("/") or target == home:
                raise ProviderError(f"Refusing to remove unsafe install path: {target}")
            # A strict child of a Ubisoft library folder only, as for EA
            # (P2-18): a bad record or a registry InstallDir (z: is /) must
            # never remove anything else.
            if not self._uninstall_allowed(target):
                raise ProviderError(f"Refusing to remove install path outside the Ubisoft library: {target}")
            if target.exists():
                await asyncio.to_thread(shutil.rmtree, target)
        if pid_str in recorded:
            recorded.pop(pid_str, None)
            self._save_installed(recorded)
        self._catalogue_cache = (0.0, [])

    # ---- direct launch via official Connect --------------------------------
    def _launcher_log_file(self) -> Path | None:
        candidates = list(
            self.connect_prefix.glob("drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/logs/launcher_log.txt")
        )
        return candidates[0] if candidates else None

    def _game_process_running(self, install_path: str, exe_names: set[str]) -> bool:
        proc_root = Path("/proc")
        if not proc_root.is_dir():
            return False
        norm_root = install_path.replace("\\", "/").rstrip("/").casefold()
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                raw = (entry / "cmdline").read_bytes().decode("utf-8", errors="replace")
            except OSError:
                continue
            if not raw:
                continue
            cmd = raw.replace("\\", "/").casefold()
            if any(h in cmd for h in ("optima-cli", "upc.exe", "uplaywebcore.exe", "ubisoftgamelauncher")):
                continue
            if norm_root and norm_root in cmd and ".exe" in cmd:
                return True
            if exe_names:
                parts = {p.rsplit("/", 1)[-1] for p in cmd.split("\0") if p}
                if parts & exe_names:
                    return True
        return False

    async def _drive_launch(self, handle: Any, raw_path: str, title: str, exe_names: set[str],
                            signed_in: bool | None = None) -> None:
        """``signed_in``: as it was before Connect started. Connect spends its
        ticket and saves a new one as it starts, so while it runs only a login
        file that is gone counts as signed out."""
        if signed_in is None:
            signed_in = self.client_signed_in()
        started_at = time.monotonic()
        revealed = False
        while handle.is_running():
            if self._game_process_running(raw_path, exe_names):
                if revealed:
                    handle.restore_gamepad()
                return
            if not revealed:
                elapsed = time.monotonic() - started_at
                if not signed_in or not self._connect_storage():
                    revealed = True
                    handle.set_stage(
                        "Sign in to Ubisoft Connect…",
                        "Complete sign-in so the game can launch.",
                    )
                    handle.reveal_launcher(UBISOFT_QUIET_WINDOWS)
                elif elapsed >= _LAUNCH_TIMEOUT:
                    revealed = True
                    handle.set_stage(
                        f"Waiting for {title}…",
                        "Showing Ubisoft Connect so you can check its status.",
                    )
                    handle.reveal_launcher(UBISOFT_QUIET_WINDOWS)
            await asyncio.sleep(0.5)

    async def launch(self, game: dict[str, Any]) -> LaunchSpec:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        pid, _ = await self._resolve_product(game)
        pid_str = str(pid)
        recorded = self._load_installed()
        raw_path = str(game.get("install_path") or recorded.get(pid_str, {}).get("path") or "").strip()
        if not raw_path or not Path(raw_path).is_dir():
            raise ProviderError(f"{game.get('title', 'This game')} is not installed.")

        env = {
            **self._optima_env(),
            "PROTON_USE_XALIA": "0",
            "WINEDEBUG": "-all",
        }
        title = str(game.get("title") or pid_str)
        exe_names = _game_exe_names(Path(raw_path))
        signed_in = await asyncio.to_thread(self.client_signed_in)

        async def drive_launch(handle: Any) -> None:
            await self._drive_launch(handle, raw_path, title, exe_names, signed_in)

        return LaunchSpec(
            argv=[self._optima(), "launch", pid_str, "--path", raw_path],
            env=env,
            quiet_windows=UBISOFT_QUIET_WINDOWS,
            background_task=drive_launch,
            failure_reasons=(
                (r"not in your owned games", "Ubisoft does not show this game on your account."),
                (r"did not start within", "The game did not start in Ubisoft Connect."),
                (r"not installed", "Ubisoft Connect is not set up yet. Finish sign-in in System › Accounts."),
            ),
        )
