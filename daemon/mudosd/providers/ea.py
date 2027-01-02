"""EA app / EA Play provider backed by pinned ``maxima-cli`` (v0.14.4).

Mudos owns EA OAuth sign-in (capturing the PKCE Nucleus authorization URL from
``maxima-cli account-info`` via ``$BROWSER`` and feeding the captured redirect
URL back over stdin), Xbox-link verification (via EA Identity personas REST
API with Connections-page DOM fallback), headless catalogue/downloads/uninstalls
inside Mudos's Downloads queue, and direct launches through Maxima's LSX
server + ``maxima-bootstrap`` shim (no EA app runtime required).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import socket
import stat
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..redact import redact
from ..seed_accounts import write_private
from .base import LaunchSpec, Provider, ProviderError, SignIn
from .managed_launchers import EA, XBOX_LINK_URLS, partner_title
from .windows import proton_path, umu_run

if TYPE_CHECKING:
    from ..context import Context
    from ..jobs import Job

log = logging.getLogger("mudosd.ea")

EA_PERSONAS_URL_TEMPLATE = "https://gateway.ea.com/proxy/identity/pids/{pid}/personas?status=ACTIVE"
CAPTURE_PATTERN = (
    r"(?:qrc:/+html/login_successful\.html"
    r"|https?://(?:127\.0\.0\.1|localhost)(?::\d+)?/auth).*[?&]code="
)
XBOX_LINK_INSTRUCTIONS = (
    "Sign in on EA's Connections page and click Link next to Xbox, then finish "
    "signing in with your Xbox Game Pass account. Mudos checks your link "
    "automatically and returns as soon as Xbox is connected."
)
XBOX_LINK_PROBE_SCRIPT = (
    "(function(){"
    "console.log('\\u0001mudos-capture\\u0001'+JSON.stringify({"
    "url:location.href,"
    "text:(document.body?document.body.innerText:'').slice(0,12000)"
    "}));"
    "})();"
)

_XBOX_NAMESPACES = frozenset({"xbox", "xbl", "xbox_live", "xboxone", "xbox360"})
_INACTIVE_STATUSES = frozenset({"deleted", "disabled", "banned", "suspended", "deactivated"})
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SAFE_DIR_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_UI_GAMERTAG_NOISE = re.compile(
    r"\b(link|unlink|connect|disconnect|xbox|learn more|manage|account|ea|connected|linked|refresh|settings|connections)\b",
    re.IGNORECASE,
)
_USERNAME_RE = re.compile(r"Username:\s*(.+)", re.IGNORECASE)
_USER_ID_RE = re.compile(r"User ID:\s*(\S+)", re.IGNORECASE)

_CATALOGUE_TTL = 300.0
_DISK_CATALOGUE_TTL = 1800.0
_VAULT_CACHE_TTL = 86400.0
_XBOX_RECHECK_TTL = 900.0
_XBOX_UNLINKED_RECHECK_TTL = 60.0
_LINK_PROBE_MIN_INTERVAL = 15.0
_RATE_LIMIT_COOLDOWN = 180.0
_OAUTH_URL_TIMEOUT = 15.0
# maxima-cli's login listens here for EA's redirect. While another
# ``account-info`` holds it (a sign-in left open in another Mudos service, such
# as the USB creator's), a new one prints its login URL, fails to bind and
# exits, and the sign-in can never complete.
_MAXIMA_LOGIN_PORT = 31033
_LOGIN_PORT_BUSY = (
    "Another EA sign-in is still open (EA's sign-in port 127.0.0.1:31033 is in use). "
    "Close any other Mudos EA sign-in window, or restart Mudos, then try again."
)
# Maxima takes any failed check of the saved sign-in, no network included, for
# "signed out": it opens EA's login page and waits on that port for ever. Only
# sign_in_start() wants that. Everywhere else $BROWSER is a program that does
# not exist, so the login ends as it starts it, before it takes the port, and
# auth.toml stays as it is. (Not /usr/bin/true: it would start, and wait.)
_NO_LOGIN_BROWSER = "/nonexistent/mudos-ea-login-not-wanted"
_EA_PING_URL = "https://accounts.ea.com/connect/tokeninfo"    # what Maxima's check asks
_EA_PING_TIMEOUT = 4.0
_UNREACHABLE = "Can't reach EA. Check the internet connection, then try again. You are still signed in."
_SIGN_IN_AGAIN = "EA sign-in expired. Sign in to EA app again in System › Accounts."
_COMPUTER_LIMIT_RE = re.compile(r"[Tt]oo many computers have")
_COMPUTER_LIMIT_MSG = "EA has paused access to this game. Try again later."
_BACK_DELAYS = (5.0, 10.0, 20.0, 40.0, 60.0)    # between looks for EA while it is out of reach
_TOKEN_REFRESH_MIN_INTERVAL = 60.0
_CLAIM_POLL_DELAYS = (0.0, 1.5, 2.5, 4.0)
_JAVELIN_MESSAGE = "This game uses EA Javelin Anticheat, which prevents play on Linux."

EA_SAL_GRAPHQL_URL = "https://service-aggregation-layer.juno.ea.com/graphql"
EA_DROP_API_BASE = "https://drop-api.ea.com"
_GQL_SUBSCRIPTION_STATUS = (
    "query GetSubscriptionStatus {"
    " me { id: pd subscriptions {"
    " start end level status acquisitionMethod offerId platform"
    " } } }"
)
_GQL_GAME_PRODUCTS = (
    "query getGameProducts($offerIds: [String!]!, $locale: Locale) {"
    " gameProducts(offerIds: $offerIds, locale: $locale) {"
    " items { name originOfferId gameSlug baseItem { title baseGameSlug } }"
    " } }"
)
_GQL_GAME_OFFERS = (
    "query GetGameProductOfferIds($slug: String!, $locale: Locale!) {"
    " game(slug: $slug, locale: $locale) {"
    " id slug gameType"
    " products(availabilities: [ACQUIRABLE]) {"
    " items { id originOfferId name edition trialDetails { trialType } purchaseStatus { purchasable } }"
    " } } }"
)
_GQL_GRANT_ENTITLEMENT = (
    "mutation grantEntitlement($input: GrantEntitlementInput!) {"
    " grantEntitlement(input: $input) {"
    " success entitledOfferIds entitlementType"
    " errors {"
    " ... on GrantEntitlementOfferDoesNotExistError { __typename }"
    " ... on GrantEntitlementNotQualifiedError { __typename }"
    " ... on GrantEntitlementNotFreeOrNoAppropriateSubscriptionError { __typename }"
    " ... on GrantEntitlementUpstreamConflictError { __typename }"
    " __typename"
    " } __typename"
    " } }"
)
_TIER_ERROR_TYPES = frozenset({
    "GrantEntitlementNotFreeOrNoAppropriateSubscriptionError",
    "GrantEntitlementNotQualifiedError",
})


def _is_rate_limit_error(text: str) -> bool:
    low = (text or "").lower()
    return "429" in low or "too many calls" in low or "too many requests" in low


def _clean_gamertag(raw: str) -> str:
    cand = (raw or "").strip()
    if not cand or len(cand) > 24 or len(cand.split()) > 2:
        return ""
    if _UI_GAMERTAG_NOISE.search(cand):
        return ""
    return cand


def _safe_dir_name(title: str, slug: str) -> str:
    cleaned = _SAFE_DIR_RE.sub("", (title or "").replace(":", " -")).strip(" .-_")
    cleaned = re.sub(r"\s+", " ", cleaned)[:80].strip()
    fallback = _SAFE_DIR_RE.sub("", (slug or "game")).strip(" .-_") or "game"
    return cleaned or fallback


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


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text or "")


def _javelin_reason(title: str, install_dir: Path | None) -> str:
    if re.match(r"^battlefield 6\b", (title or "").strip(), re.IGNORECASE):
        return _JAVELIN_MESSAGE
    if install_dir and install_dir.is_dir():
        if re.match(r"^battlefield 6\b", install_dir.name, re.IGNORECASE):
            return _JAVELIN_MESSAGE
        try:
            if any(p.name.lower().startswith("eaanticheat.") for p in install_dir.glob("*.exe")):
                return _JAVELIN_MESSAGE
            if (install_dir / "__Installer/EAAntiCheat/EAAntiCheat.Installer.exe").is_file():
                return _JAVELIN_MESSAGE
        except OSError:
            pass
    return ""


def parse_ea_auth_toml(text: str) -> dict[str, Any]:
    """Extract the selected EA account from Maxima's ``auth.toml``."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    if not isinstance(raw, dict):
        return {}
    accounts = raw.get("accounts")
    if not isinstance(accounts, dict):
        return {}
    selected = str(raw.get("selected") or "").strip()
    entry = accounts.get(selected) if selected else None
    if not isinstance(entry, dict):
        return {}
    expires_raw = entry.get("expires_at")
    try:
        expires_at = int(expires_raw) if expires_raw is not None else 0
    except (TypeError, ValueError):
        expires_at = 0
    return {
        "user_id": str(entry.get("user_id") or selected).strip(),
        "access_token": str(entry.get("access_token") or "").strip(),
        "refresh_token": str(entry.get("refresh_token") or "").strip(),
        "expires_at": expires_at,
    }


def parse_ea_personas_xbox(payload: Any) -> tuple[bool | None, str, str]:
    """Inspect EA Identity ``/pids/{id}/personas`` JSON.

    Returns ``(xbox_linked_or_None, xbox_gamertag, ea_username)``.
    """
    if not isinstance(payload, dict):
        return None, "", ""
    personas_wrap = payload.get("personas")
    if not isinstance(personas_wrap, dict):
        return None, "", ""
    persona_list = personas_wrap.get("persona")
    if not isinstance(persona_list, list):
        return None, "", ""
    entries = [p for p in persona_list if isinstance(p, dict)]
    if not entries:
        return None, "", ""
    ea_username = ""
    xbox_found = False
    xbox_gamertag = ""
    for item in entries:
        ns = str(item.get("namespaceName") or "").strip().casefold()
        status = str(item.get("status") or "ACTIVE").strip().casefold()
        if status in _INACTIVE_STATUSES:
            continue
        display = str(item.get("displayName") or "").strip()
        if ns == "cem_ea_id" and display and not ea_username:
            ea_username = display
        elif ns in _XBOX_NAMESPACES:
            xbox_found = True
            if display and not xbox_gamertag:
                xbox_gamertag = display
    if xbox_found:
        return True, xbox_gamertag, ea_username
    return False, "", ea_username


def parse_ea_link_capture(captured: str) -> tuple[bool | None, str]:
    """DOM fallback parser for ``myaccount.ea.com/cp-ui/connectaccounts/index``."""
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
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for idx, line in enumerate(lines):
        if re.search(r"\bxbox(?:\s+network|\s+live|\s+account)?\b", line, re.IGNORECASE):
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


def parse_maxima_install_line(line: str) -> dict[str, Any]:
    """Parse one stdout JSONL line from ``maxima-cli install --json``."""
    text = (line or "").strip()
    if not text.startswith("{"):
        return {}
    try:
        payload = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    event = str(payload.get("event") or "").strip().lower()
    if event == "progress":
        raw_pct = payload.get("percent")
        try:
            pct = float(raw_pct)
        except (TypeError, ValueError):
            return {"stage": "Downloading…"}
        return {
            "progress": max(0.0, min(1.0, pct / 100.0)),
            "stage": "Downloading…",
        }
    if event == "done":
        return {"progress": 1.0, "stage": "Finishing install…", "done": True}
    if event == "error":
        return {"error": str(payload.get("message") or "EA install failed.")}
    return {}


def parse_maxima_games_json(stdout: str) -> list[dict[str, Any]]:
    """Parse ``maxima-cli list-games --json`` stdout, tolerating leading noise."""
    text = (stdout or "").strip()
    if not text:
        return []
    start = text.find("[")
    if start < 0:
        return []
    try:
        parsed = json.loads(text[start:])
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict) and item.get("slug")]


def _has_games_json(stdout: str) -> bool:
    """Whether ``list-games --json`` answered at all: an account without games
    prints ``[]``; a check of the sign-in that failed prints nothing, and
    exits 0 like everything maxima-cli does."""
    text = stdout or ""
    return any(text.startswith(("[]", "[{", "[\n", "[ "), m.start()) for m in re.finditer(r"\[", text))


def _login_wanted(output: str) -> bool:
    """Whether maxima-cli gave up because it did not get the saved sign-in accepted."""
    text = _strip_ansi(output or "")
    at = text.rfind("Logging in...")
    return at >= 0 and "os error 2)" in text[at:]


def _ea_answers(tries: int = 2) -> bool:
    """Whether EA's account server answers. No sign-in is sent: a refusal is an
    answer. A captive portal, a server error or silence is not."""
    for _ in range(tries):
        try:
            with urllib.request.urlopen(
                    urllib.request.Request(_EA_PING_URL, headers={"User-Agent": "Mudos/1.0"}), timeout=_EA_PING_TIMEOUT):
                return True
        except urllib.error.HTTPError as err:
            return err.code < 500 and err.code != 429
        except (OSError, ValueError):
            continue
    return False


def _ea_connects() -> bool:
    """The quick look before a launch: a connection to EA opens at all."""
    host = urllib.parse.urlsplit(_EA_PING_URL).hostname
    for _ in range(2):
        try:
            with socket.create_connection((host, 443), timeout=_EA_PING_TIMEOUT):
                return True
        except OSError:
            continue
    return False


def parse_ea_active_pc_subscription(payload: Any) -> dict[str, Any] | None:
    """Return an active PC EA Play subscription from ``GetSubscriptionStatus`` JSON."""
    if not isinstance(payload, dict):
        return None
    me = (payload.get("data") or {}).get("me") if isinstance(payload.get("data"), dict) else None
    subs = me.get("subscriptions") if isinstance(me, dict) else None
    if not isinstance(subs, list):
        return None
    active_pc = [
        s for s in subs
        if isinstance(s, dict)
        and str(s.get("status") or "").strip().upper() == "ACTIVE"
        and str(s.get("platform") or "").strip().upper() == "PC"
    ]
    if not active_pc:
        return None
    for sub in active_pc:
        if str(sub.get("acquisitionMethod") or "").strip().upper() == "XGP_LINKING":
            return sub
    return active_pc[0]


def _is_pro_or_trial_edition(*labels: Any) -> bool:
    combined = " ".join(str(x or "") for x in labels).casefold()
    return "ea play pro" in combined or "trial" in combined


def parse_drop_game_offers(detail: Any) -> list[str]:
    """Extract candidate standard offer IDs from ``drop-api.ea.com/game/<slug>``."""
    if not isinstance(detail, dict):
        return []
    preferred: list[str] = []
    fallback: list[str] = []

    def _record(oid: Any, *labels: Any) -> None:
        val = str(oid or "").strip()
        if not _OFFER_ID.fullmatch(val):
            return
        bucket = fallback if _is_pro_or_trial_edition(*labels) else preferred
        if val not in preferred and val not in fallback:
            bucket.append(val)

    lowest = detail.get("lowestPriceGameEdition")
    if isinstance(lowest, dict):
        _record(lowest.get("checkoutId"), lowest.get("title"), lowest.get("edition"), lowest.get("slug"))

    for ed in detail.get("editions") or []:
        if isinstance(ed, dict):
            _record(ed.get("checkoutId"), ed.get("title"), ed.get("edition"), ed.get("slug"))

    for plat in detail.get("platformDetails") or []:
        if not isinstance(plat, dict):
            continue
        for ed in plat.get("editions") or []:
            if isinstance(ed, dict):
                _record(ed.get("checkoutId"), ed.get("title"), ed.get("edition"), ed.get("slug"))

    return preferred or fallback


def parse_sal_game_offers(payload: Any) -> tuple[str, list[str]]:
    """Extract ``(game_slug, offer_ids)`` from EA SAL ``GetGameProductOfferIds`` JSON."""
    if not isinstance(payload, dict):
        return "", []
    game = (payload.get("data") or {}).get("game") if isinstance(payload.get("data"), dict) else None
    if not isinstance(game, dict):
        return "", []
    game_slug = str(game.get("slug") or "").strip()
    items = (game.get("products") or {}).get("items") if isinstance(game.get("products"), dict) else None
    if not isinstance(items, list):
        return game_slug, []
    preferred: list[str] = []
    secondary: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("trialDetails"):
            continue
        oid = str(item.get("originOfferId") or "").strip()
        if not _OFFER_ID.fullmatch(oid):
            continue
        if _is_pro_or_trial_edition(item.get("edition"), item.get("name")):
            continue
        purch = item.get("purchaseStatus")
        is_standard = "standard" in str(item.get("edition") or "").casefold()
        if is_standard or (isinstance(purch, dict) and purch.get("purchasable")):
            if oid not in preferred:
                preferred.append(oid)
        elif oid not in preferred and oid not in secondary:
            secondary.append(oid)
    return game_slug, preferred + [o for o in secondary if o not in preferred]


def parse_grant_entitlement_result(payload: Any) -> tuple[bool, list[str], list[str]]:
    """Return ``(granted_or_already_owned, entitled_offer_ids, error_typenames)``."""
    if not isinstance(payload, dict):
        return False, [], []
    data = payload.get("data")
    res = data.get("grantEntitlement") if isinstance(data, dict) else None
    if not isinstance(res, dict):
        return False, [], []
    entitled = [str(x).strip() for x in (res.get("entitledOfferIds") or []) if str(x).strip()]
    errors = [
        str(e.get("__typename") or "").strip()
        for e in (res.get("errors") or [])
        if isinstance(e, dict) and e.get("__typename")
    ]
    granted = bool(res.get("success")) or "GrantEntitlementUpstreamConflictError" in errors
    return granted, entitled, errors


def _http_ea_graphql(
    access_token: str,
    operation: str,
    query: str,
    variables: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    body = json.dumps({
        "operationName": operation,
        "query": query,
        "variables": variables or {},
    }).encode("utf-8")
    req = urllib.request.Request(
        EA_SAL_GRAPHQL_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(text) if text else {}
    except urllib.error.HTTPError as err:
        try:
            err_text = err.read().decode("utf-8", errors="replace")
            return err.code, json.loads(err_text) if err_text else None
        except (OSError, ValueError):
            return err.code, None
    except (OSError, ValueError):
        return 0, None


def _http_fetch_ea_play_vault() -> list[dict[str, str]]:
    """Fetch the public EA Play PC Vault catalog from ``drop-api.ea.com``."""
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    limit = 20  # EA ValidationFilter rejects limit > 20
    for page in range(15):
        offset = page * limit
        url = (
            f"{EA_DROP_API_BASE}/game/list/subscription"
            f"?subscriptionLevel=ea-play&limit={limit}&offset={offset}&locale=en"
        )
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except (OSError, ValueError):
            break
        if not isinstance(data, dict):
            break
        batch = data.get("items")
        if not isinstance(batch, list) or not batch:
            break
        for entry in batch:
            if not isinstance(entry, dict):
                continue
            slug = str(entry.get("slug") or "").strip()
            title = str(entry.get("title") or "").strip()
            if slug and slug not in seen:
                seen.add(slug)
                items.append({"slug": slug, "title": title})
        total = int(data.get("totalItems") or 0)
        if total and (offset + len(batch)) >= total:
            break
    return items


def _http_fetch_drop_game(drop_slug: str) -> dict[str, Any]:
    url = f"{EA_DROP_API_BASE}/game/{urllib.parse.quote(drop_slug, safe='')}?locale=en"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            data = json.loads(text) if text else {}
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _http_get_ea_personas(user_id: str, access_token: str) -> tuple[int, Any]:
    targets = [urllib.parse.quote(user_id, safe="")] if user_id else []
    if "me" not in targets:
        targets.append("me")
    last_status = 0
    for pid in targets:
        url = EA_PERSONAS_URL_TEMPLATE.format(pid=pid)
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "X-Expand-Results": "true",
            "User-Agent": "Mudos/1.0",
        }
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as err:
            last_status = err.code
            if err.code == 404 and pid != "me":
                continue
            return err.code, None
        except (OSError, ValueError):
            return 0, None
    return last_status, None


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _sanitize_cookie_val(raw: Any) -> str:
    return re.sub(r"[\r\n;]+", "", str(raw or "")).strip()


def _exchange_ea_cookies_for_redirect(oauth_url: str, cookies: dict[str, Any]) -> str:
    """Follow EA's OAuth authorize URL with captured ``remid``/``sid`` cookies without following ``qrc://``."""
    parts: list[str] = []
    for key in ("remid", "sid"):
        val = _sanitize_cookie_val(cookies.get(key))
        if val:
            parts.append(f"{key}={val}")
    if not parts:
        return ""
    cookie_header = "; ".join(parts)
    opener = urllib.request.build_opener(_NoRedirectHandler())
    url = oauth_url
    for _ in range(3):
        req = urllib.request.Request(
            url,
            headers={
                "Cookie": cookie_header,
                "User-Agent": "Mozilla/5.0",
            },
            method="GET",
        )
        try:
            with opener.open(req, timeout=15):
                return ""
        except urllib.error.HTTPError as err:
            if err.code not in (301, 302, 303, 307, 308):
                return ""
            loc = (err.headers.get("Location") or "").strip()
            if "code=" in loc:
                return loc
            if loc.startswith("https://accounts.ea.com/"):
                url = loc
                continue
            return ""
        except OSError:
            return ""
    return ""


def _login_port_free(port: int = _MAXIMA_LOGIN_PORT) -> bool:
    """Nothing else is listening on maxima-cli's login port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _signin_failure(output: str, rc: int | None) -> str:
    """Why maxima-cli's login failed, in Mudos's words: its own can repeat
    the code or cookie it was given."""
    clean = _strip_ansi(output)
    if "address in use" in clean.lower() or "os error 98" in clean.lower():
        return _LOGIN_PORT_BUSY
    if _is_rate_limit_error(redact(clean)):
        return "EA temporarily refused more sign-ins (HTTP 429). Wait a few minutes and try again."
    if re.search(r"(?i)unreachable|error sending request|dns error|timed out|connection (?:refused|reset)", clean):
        return "Can't reach EA. Check the internet connection, then try again."
    log.warning("EA sign-in: maxima-cli stopped (exit %s)", rc)
    return f"EA sign-in did not finish (error {rc}). Please try again."


def _friendly_maxima_error(output: str, rc: int) -> str:
    clean = _strip_ansi(output).strip()
    low = clean.lower()
    if _is_rate_limit_error(clean):
        return "EA temporarily rate-limited account checks (HTTP 429). Wait a few minutes and try again."
    if "no game found" in low or "offer" in low and "not found" in low:
        return (
            "EA does not show this game on your account yet. Make sure your Xbox account "
            "is linked on EA's Connections page and your Game Pass / EA Play subscription is active."
        )
    if "not logged in" in low or "unauthorized" in low or "401" in low:
        return _SIGN_IN_AGAIN
    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    tail = lines[-1] if lines else f"exit {rc}"
    return f"EA install failed: {tail[:240]}"



# What an edition adds to a title ("Deluxe Edition", "Game of the Year"):
# Xbox's "Need for Speed™ Payback - Deluxe Edition" is EA Play's "Need for Speed™ Payback".
_EDITION_WORDS = re.compile(
    r"(?:deluxe|standard|ultimate|gold|silver|complete|definitive|premium|digital|special|collectors?"
    r"|champions?|legendary|anniversary|enhanced|remastered|gameoftheyear|goty|edition|bundle|pack"
    r"|revolution|maximum|celebration|starter|planetary|unlimited|cozy|eaplay|year[0-9]"
    r"|version|pc|windows|xboxseriesxs|xboxone|and|for)+")


_NUMERALS = {"ii": "2", "iii": "3", "iv": "4"}
_YEAR = re.compile(r"[\s(-]+(?:19|20)[0-9]{2}\)?\s*$")


def _ea_title(title: str, *, year: bool = True) -> str:
    """A title as it is compared: "Dragon Age II" is "Dragon Age 2", and
    without ``year`` "Mass Effect (2007)" is "Mass Effect"."""
    title = re.sub(r"\b(ii|iii|iv)\b", lambda m: _NUMERALS[m[0].lower()], title.translate(str.maketrans("", "", "™®©")), flags=re.I)
    return partner_title(title if year else _YEAR.sub("", title))


def _match_title(title: str, items: list[Any], labels: Any) -> Any:
    """The item that is this game, by what EA calls it (``labels``)."""
    want = _ea_title(title)
    if not want:
        return None
    for year in (True, False):     # "Dead Space" and "Dead Space (2008)" are two games
        exact = [i for i in items if want in {_ea_title(name, year=year) for name in labels(i)}]
        if len(exact) == 1:
            return exact[0]
    return _closest_title(want, items, lambda i: {_ea_title(name) for name in labels(i)} - {""})


# What EA sells is numbered three ways, by how old it is.
_OFFER_ID = re.compile(r"(?:Origin\.OFR\.|OFB-EAST:|DR:)[\w.:-]+")


def _closest_title(want: str, items: list[Any], names: Any) -> Any:
    """The one item one of whose normalised titles differs from the wanted
    one only by an edition's words, longer or shorter ("Need for Speed
    Carbon" is not "Need for Speed", nor is "Peggle Nights" "Peggle").
    Several: the one closest in length (UAT 2026-12-22: "Need for Speed"
    and "Need for Speed Payback" both start "Need for Speed Payback Deluxe
    Edition", so it found neither)."""
    found: list[tuple[int, int, Any]] = []
    for at, item in enumerate(items):
        gaps = []
        for cand in names(item):
            short, long = sorted((want, cand), key=len)
            if long.startswith(short) and _EDITION_WORDS.fullmatch(long[len(short):] or "edition"):
                gaps.append(len(long) - len(short))
        if gaps:
            found.append((min(gaps), at, item))
    found.sort(key=lambda f: f[:2])
    if found and (len(found) == 1 or found[0][0] < found[1][0]):
        return found[0][2]
    return None

def _stage_post_locale_files(folder: Path) -> int:
    """Copy locale-specific payload files from ``POST/<locale>/`` into ``folder``.

    EA installers for PopCap/Origin titles (e.g. Peggle) can place essential
    assets like ``main.pak`` and ``properties/*`` inside ``POST/<locale>/``
    while leaving only the launcher executable at the root. Copies missing or
    0-byte files idempotently without overwriting existing non-empty root files.
    """
    post_dir = folder / "POST"
    if not post_dir.is_dir():
        return 0
    subdirs = sorted((p for p in post_dir.iterdir() if p.is_dir()), key=lambda p: p.name)
    if not subdirs:
        return 0

    by_lower = {p.name.lower(): p for p in subdirs}
    chosen: Path | None = None
    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        raw = os.environ.get(env_key, "").strip()
        if not raw:
            continue
        loc = raw.split(".", 1)[0].split("@", 1)[0].replace("-", "_")
        if not loc:
            continue
        if (exact := by_lower.get(loc.lower())) is not None:
            chosen = exact
            break
        lang = loc.split("_", 1)[0].lower()
        if lang:
            match = next((p for p in subdirs if p.name.lower() == lang or p.name.lower().startswith(lang + "_")), None)
            if match is not None:
                chosen = match
                break
    if chosen is None:
        chosen = by_lower.get("en_us") or subdirs[0]

    copied = 0
    for src in chosen.rglob("*"):
        if not src.is_file() or src.is_symlink():
            continue
        rel = src.relative_to(chosen)
        dst = folder / rel
        if dst.exists():
            if not dst.is_file():
                continue
            try:
                if dst.stat().st_size > 0 or src.stat().st_size == 0:
                    continue
            except OSError:
                continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
    if copied:
        log.info("Staged %d file(s) from %s into %s", copied, chosen, folder)
    return copied


class EaProvider(Provider):
    id = EA
    name = "EA app"
    kind = "store"
    needs_account = True
    managed_launcher = False
    supports_native_install = True
    supports_guided_install = False

    def __init__(self, ctx: Context) -> None:
        super().__init__(ctx)
        self._recent_launches: dict[str, list[float]] = {}
        self._catalogue_cache: tuple[float, list[dict[str, Any]]] = (0.0, [])
        self._last_link_rest_at = 0.0
        self._last_token_refresh_at = 0.0
        self._trouble = ""              # why the last library read did not reach EA
        self._back_task: asyncio.Task | None = None
        self._back_tries = 0
        self._rate_limit_until = 0.0
        self._pending_signin: tuple[asyncio.subprocess.Process, Path, str] | None = None

    # ---- paths & runtime helpers -------------------------------------------
    def _maxima(self) -> str:
        bundled = self.ctx.paths.libexec / "bin" / "maxima-cli"
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return str(bundled)
        return shutil.which("maxima-cli") or ""

    def _bootstrap(self) -> str:
        return self._tool("maxima-bootstrap")

    def _tool(self, name: str) -> str:
        """One of Mudos's helpers for maxima-cli: beside it, or in our bin."""
        maxima = self._maxima()
        if maxima:
            sibling = Path(maxima).parent / name
            if sibling.is_file() and os.access(sibling, os.X_OK):
                return str(sibling)
        bundled = self.ctx.paths.libexec / "bin" / name
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return str(bundled)
        return ""

    def _maxima_dir(self) -> Path:
        return self.ctx.paths.home / ".local/share/maxima"

    def _maxima_auth_path(self) -> Path:
        return self._maxima_dir() / "auth.toml"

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

    @property
    def vault_file(self) -> Path:
        d = self.ctx.paths.provider_config(self.id)
        d.mkdir(parents=True, exist_ok=True)
        return d / "vault.json"

    def _sync_wine_links(self, proton_dir: str | Path) -> None:
        wine_dir = self._maxima_dir() / "wine"
        prefix_dir = wine_dir / "prefix"
        proton_link = wine_dir / "proton"
        try:
            prefix_dir.mkdir(parents=True, exist_ok=True)
            target = Path(proton_dir)
            if proton_link.is_symlink():
                try:
                    if proton_link.resolve() == target.resolve():
                        return
                except OSError:
                    pass
            elif proton_link.exists():
                # Never replace a real directory created by Maxima itself.
                return
            tmp = wine_dir / f".proton.link.{os.getpid()}"
            tmp.unlink(missing_ok=True)
            tmp.symlink_to(target)
            os.replace(tmp, proton_link)
        except OSError as err:
            log.warning("Could not sync Maxima Proton symlink: %s", err)

    def _give_client(self, proton_dir: str | Path) -> None:
        """A game that looks for EA's client starts what Maxima named as it, a
        conhost.exe that does nothing, and then talks to Maxima. Wine has that
        only for 64-bit games; a 32-bit one ended at once (Burnout Paradise)."""
        windows = self._maxima_dir() / "wine/prefix/drive_c/windows/syswow64"
        target = windows / "conhost.exe"
        if not windows.is_dir() or target.exists():
            return
        for wine in ("files/lib/wine", "files/lib", "dist/lib/wine"):
            source = Path(proton_dir) / wine / "i386-windows/conhost.exe"
            if source.is_file():
                try:
                    target.unlink(missing_ok=True)      # a link to a Proton since removed
                    shutil.copyfile(source, target)
                except OSError as err:
                    log.warning("EA: no client for 32-bit games: %s", err)
                return
        log.warning("EA: this Proton has no 32-bit conhost.exe; 32-bit games may not start")

    def _maxima_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["HOME"] = str(self.ctx.paths.home)
        env["XDG_DATA_HOME"] = str(self.ctx.paths.home / ".local/share")
        env["MAXIMA_DISABLE_QRC"] = "1"
        env["MAXIMA_PACKAGED"] = "1"
        env["MAXIMA_SKIP_TOUCHUP"] = "1"
        env["MAXIMA_DISABLE_WINE_VERIFICATION"] = "1"
        env["NO_COLOR"] = "1"
        env["LANG"] = "C.UTF-8"
        env["LC_ALL"] = "C.UTF-8"
        # maxima-umu-run gives the game its own $BROWSER back, for its links.
        launcher = getattr(self.ctx, "launcher", None)
        env["MUDOS_GAME_BROWSER"] = getattr(launcher, "session_env", {}).get("BROWSER") or env.get("BROWSER", "")
        env["BROWSER"] = _NO_LOGIN_BROWSER
        if umu := umu_run():
            # umu-run without the registry import Maxima repeats every launch.
            env["MAXIMA_WINE_COMMAND"] = self._tool("maxima-umu-run") or umu
        if pp := proton_path(self.ctx.paths.home):
            env["PROTONPATH"] = pp
            self._sync_wine_links(pp)
        return env

    # ---- persistence -------------------------------------------------------
    def _auth(self) -> dict[str, Any]:
        try:
            return json.loads(self.auth_file.read_text(encoding="utf-8")) if self.auth_file.is_file() else {}
        except (OSError, ValueError):
            return {}

    def _save_auth(self, data: dict[str, Any]) -> None:
        write_private(self.auth_file, (json.dumps(data, indent=2) + "\n").encode())

    def _read_maxima_auth(self) -> dict[str, Any]:
        path = self._maxima_auth_path()
        try:
            meta = path.lstat()
        except OSError:
            return {}
        if stat.S_ISLNK(meta.st_mode) or not stat.S_ISREG(meta.st_mode):
            return {}
        try:
            return parse_ea_auth_toml(path.read_text(encoding="utf-8"))
        except OSError:
            return {}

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
                out[str(k)] = {
                    "path": str(v["path"]),
                    "title": str(v.get("title") or ""),
                    "offerId": str(v.get("offerId") or ""),
                    "contentId": str(v.get("contentId") or ""),
                }
        return out

    def _save_installed(self, data: dict[str, dict[str, str]]) -> None:
        self.installed_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.installed_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.installed_file)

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
        clean = [g for g in items if isinstance(g, dict) and g.get("slug")]
        return fetched_at, clean

    def _save_cached_catalogue(self, items: list[dict[str, Any]]) -> None:
        self.catalogue_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.catalogue_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"fetchedAt": time.time(), "items": items}) + "\n", encoding="utf-8")
        tmp.replace(self.catalogue_file)

    def _invalidate_catalogue(self) -> None:
        self._catalogue_cache = (0.0, [])
        self.catalogue_file.unlink(missing_ok=True)

    # ---- status & account --------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not self._maxima():
            return False, "EA support (maxima-cli) is not installed on this console."
        return True, ""

    def has_credentials(self) -> bool:
        acct = self._read_maxima_auth()
        return bool(acct.get("refresh_token") or acct.get("access_token"))

    def recheck_account(self) -> None:
        super().recheck_account()
        self._catalogue_cache = (0.0, [])

    async def account(self) -> dict[str, Any] | None:
        if not self.has_credentials():
            return None
        acct = self._read_maxima_auth()
        meta = self._auth()
        name = str(meta.get("username") or "").strip() or str(acct.get("user_id") or "").strip() or "EA account"
        out: dict[str, Any] = {"name": name}
        user_id = str(acct.get("user_id") or meta.get("userId") or "").strip()
        if user_id:
            out["id"] = user_id
        return out

    # No separate EA app runtime client is needed with Maxima.
    def client_installed(self) -> bool:
        return bool(self._maxima())

    def client_signed_in(self) -> bool:
        return self.has_credentials()

    def client_ready(self) -> bool:
        return bool(self._maxima())

    # ---- Maxima subprocess helper ------------------------------------------
    def _install_registered(self, install_dir: Path) -> bool:
        """Whether Maxima's prefix already has what ``register-install`` writes
        for this folder: "Install Dir", in the 64-bit and 32-bit registry."""
        prefix = "\"Install Dir\"=\""
        want = "Z:" + str(install_dir).replace("/", "\\")
        views: set[bool] = set()
        section = ""
        try:
            with (self._maxima_dir() / "wine/prefix/system.reg").open(encoding="utf-8", errors="replace") as reg:
                for line in reg:
                    if line.startswith("["):
                        section = line.casefold()
                    elif line.startswith(prefix):
                        value = line.rstrip()[len(prefix):-1].replace("\\\\", "\\")
                        if value.rstrip("\\") == want:
                            views.add("wow6432node" in section)
        except OSError:
            return False
        return views == {True, False}

    async def _run_maxima(self, *args: str, timeout: float = 60.0) -> tuple[int, str, str]:
        maxima = self._maxima()
        if not maxima:
            raise ProviderError("EA support (maxima-cli) is not installed on this console.")
        proc = await asyncio.create_subprocess_exec(
            maxima,
            *args,
            env=self._maxima_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise ProviderError(f"maxima-cli {args[0] if args else ''} timed out.") from None
        return (
            proc.returncode or 0,
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )

    # ---- EA out of reach ---------------------------------------------------
    async def _why_no_login(self) -> str:
        """Maxima did not get the saved sign-in accepted: EA out of reach, or
        refusing it. Refused only if EA answers and says so a second time: a
        connection that dropped for a moment must not read as signed out."""
        if await asyncio.to_thread(_ea_answers):
            try:
                _, stdout, stderr = await self._run_maxima("account-info", timeout=30.0)
            except ProviderError:
                return _UNREACHABLE
            if _login_wanted(f"{stdout}\n{stderr}") and await asyncio.to_thread(_ea_answers):
                return _SIGN_IN_AGAIN
        return _UNREACHABLE

    async def _explain_launch(self, lines: list[str]) -> str:
        text = "\n".join(lines)
        if _COMPUTER_LIMIT_RE.search(text):
            return _COMPUTER_LIMIT_MSG
        return await self._why_no_login() if _login_wanted(text) else ""

    def _look_for_ea(self) -> None:
        """Read the library again once EA answers (one watch at a time)."""
        if self._back_task and not self._back_task.done():
            return
        self._back_task = asyncio.create_task(self._refresh_when_back())

    async def _refresh_when_back(self) -> None:
        while self.has_credentials():
            delay = _BACK_DELAYS[min(self._back_tries, len(_BACK_DELAYS) - 1)]
            self._back_tries += 1
            await asyncio.sleep(delay)
            if await asyncio.to_thread(_ea_answers, 1):
                log.info("EA answers again: reading the library")
                self.ctx.library.refresh(self.id)
                return

    def _ea_back(self) -> None:
        self._trouble = ""
        self._back_tries = 0
        task, self._back_task = self._back_task, None
        if task:
            task.cancel()

    # ---- OAuth sign in & sign out ------------------------------------------
    async def sign_in_start(self) -> SignIn:
        await self.sign_in_cancel()
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        if not await asyncio.to_thread(_login_port_free):
            raise ProviderError(_LOGIN_PORT_BUSY)
        if not await asyncio.to_thread(_ea_answers):
            # Before the saved sign-in goes: nothing could replace it now.
            raise ProviderError("Can't reach EA. Check the internet connection, then try again.")

        # Remove any existing auth.toml so `account-info` runs begin_oauth_login_flow().
        self._maxima_auth_path().unlink(missing_ok=True)
        tmpdir = Path(tempfile.mkdtemp(prefix="mudos-ea-auth-"))
        tmpdir.chmod(0o700)
        url_file = tmpdir / "oauth.url"
        browser_sh = tmpdir / "browser.sh"
        browser_sh.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$1\" > {json.dumps(str(url_file))}.tmp\n"
            f"mv {json.dumps(str(url_file))}.tmp {json.dumps(str(url_file))}\n",
            encoding="utf-8",
        )
        browser_sh.chmod(0o700)

        env = {**self._maxima_env(), "BROWSER": str(browser_sh)}
        proc = await asyncio.create_subprocess_exec(
            self._maxima(),
            "account-info",
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )

        oauth_url = ""
        deadline = time.monotonic() + _OAUTH_URL_TIMEOUT
        while time.monotonic() < deadline:
            if url_file.is_file():
                try:
                    oauth_url = url_file.read_text(encoding="utf-8").strip()
                except OSError:
                    oauth_url = ""
                if oauth_url:
                    break
            if proc.returncode is not None:
                break
            await asyncio.sleep(0.05)

        if not oauth_url:
            out = ""
            try:
                if proc.returncode is None:
                    proc.terminate()
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
                out = _strip_ansi(stdout.decode("utf-8", errors="replace")).strip()
            except (TimeoutError, ProcessLookupError):
                proc.kill()
                await proc.wait()
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise ProviderError(
                _signin_failure(out, proc.returncode) if out else "Could not start EA sign-in (timed out waiting for EA login URL)."
            )

        parsed_url = urllib.parse.urlparse(oauth_url)
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            await self._terminate_proc(proc)
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise ProviderError("EA sign-in returned an invalid login URL.")

        self._pending_signin = (proc, tmpdir, oauth_url)
        return SignIn(
            method="webview",
            url=oauth_url,
            capture=CAPTURE_PATTERN,
            message="Sign in with your EA account. Mudos will return automatically once sign-in finishes.",
            capture_cookie_domain="ea.com",
            capture_cookie_names=["remid", "sid"],
        )

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        pending = self._pending_signin
        self._pending_signin = None
        if not pending:
            raise ProviderError("No EA sign-in is in progress.")
        proc, tmpdir, oauth_url = pending

        payload = _extract_json_object(captured)
        cookies = payload.get("cookies") if isinstance(payload.get("cookies"), dict) else None
        if cookies is not None:
            redirect_url = await asyncio.to_thread(_exchange_ea_cookies_for_redirect, oauth_url, cookies)
            remid = _sanitize_cookie_val(cookies.get("remid"))
            if "code=" in redirect_url:
                line = redirect_url
            elif len(remid) > 30:
                line = f"remid={remid}"
            else:
                await self._terminate_proc(proc)
                shutil.rmtree(tmpdir, ignore_errors=True)
                raise ProviderError("EA sign-in did not produce a valid session cookie. Please try again.")
        else:
            line = next((part.strip() for part in (captured or "").splitlines() if part.strip()), "")
            if not line or ("code=" not in line and len(line) <= 30):
                await self._terminate_proc(proc)
                shutil.rmtree(tmpdir, ignore_errors=True)
                raise ProviderError("EA sign-in did not return an authorization code. Please try again.")

        try:
            assert proc.stdin is not None
            handed_over = False
            if proc.returncode is None:
                try:
                    proc.stdin.write((line + "\n").encode("utf-8"))
                    await proc.stdin.drain()
                    proc.stdin.close()
                    handed_over = True
                except (ConnectionResetError, BrokenPipeError):
                    pass    # it exited while the user signed in: its output says why
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=30.0)
            if not handed_over:
                raise ProviderError(_signin_failure(stdout.decode("utf-8", errors="replace"), proc.returncode))
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise ProviderError("EA sign-in timed out completing authentication.") from None
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

        text = _strip_ansi(stdout.decode("utf-8", errors="replace"))
        if proc.returncode != 0:
            raise ProviderError(_signin_failure(text, proc.returncode))

        acct = self._read_maxima_auth()
        if not (acct.get("refresh_token") or acct.get("access_token")):
            raise ProviderError("EA sign-in completed, but no credentials were saved.")

        username = ""
        user_id = str(acct.get("user_id") or "")
        if match := _USERNAME_RE.search(text):
            username = match.group(1).strip()
        if not user_id and (match := _USER_ID_RE.search(text)):
            user_id = match.group(1).strip()

        self._save_auth({
            "signedIn": True,
            "username": username or user_id or "EA account",
            "userId": user_id,
            "xboxLinked": None,
            "xboxGamertag": "",
            "xboxCheckedAt": 0.0,
            "xboxCheckSource": "",
            "xboxCheckError": "",
        })
        self._invalidate_catalogue()
        self._last_link_rest_at = 0.0
        self._rate_limit_until = 0.0

        try:
            await self._refresh_xbox_link(force=True)
        except (ProviderError, OSError, ValueError) as err:
            log.info("Initial EA Xbox-link check failed: %s", err)

    async def _terminate_proc(self, proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except (TimeoutError, ProcessLookupError):
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass

    async def sign_in_cancel(self) -> None:
        pending = self._pending_signin
        self._pending_signin = None
        if not pending:
            return
        proc, tmpdir, _ = pending
        await self._terminate_proc(proc)
        shutil.rmtree(tmpdir, ignore_errors=True)

    async def sign_out(self) -> None:
        await self.sign_in_cancel()
        self._ea_back()
        self._maxima_auth_path().unlink(missing_ok=True)
        self.auth_file.unlink(missing_ok=True)
        self._invalidate_catalogue()
        self._last_link_rest_at = 0.0
        self._rate_limit_until = 0.0

    # ---- Xbox link verification --------------------------------------------
    async def _maybe_refresh_token(self, acct: dict[str, Any]) -> dict[str, Any]:
        expires_at = int(acct.get("expires_at") or 0)
        if not expires_at or expires_at - time.time() > 60:
            return acct
        now_mono = time.monotonic()
        if self._last_token_refresh_at and (now_mono - self._last_token_refresh_at) < _TOKEN_REFRESH_MIN_INTERVAL:
            return acct
        if not self._maxima():
            return acct
        self._last_token_refresh_at = now_mono
        try:
            rc, _, stderr = await self._run_maxima("account-info", timeout=30.0)
            if rc != 0:
                log.info("EA token refresh via account-info exited %s: %s", rc, stderr.strip()[:200])
        except ProviderError as err:
            log.info("EA token refresh skipped: %s", err)
        return self._read_maxima_auth() or acct

    async def _fetch_xbox_link_rest(self) -> tuple[bool | None, str, str, str]:
        now = time.monotonic()
        if now < self._rate_limit_until:
            return None, "", "", "EA rate-limited account checks (HTTP 429)."
        acct = self._read_maxima_auth()
        if not acct.get("access_token") and not acct.get("refresh_token"):
            return None, "", "", ""
        acct = await self._maybe_refresh_token(acct)
        token = str(acct.get("access_token") or "").strip()
        user_id = str(acct.get("user_id") or "").strip()
        if not token:
            return None, "", "", ""
        self._last_link_rest_at = time.monotonic()
        status, payload = await asyncio.to_thread(_http_get_ea_personas, user_id, token)
        if status == 429:
            self._rate_limit_until = time.monotonic() + _RATE_LIMIT_COOLDOWN
            log.warning("EA rate-limited personas query (HTTP 429); backing off %ss", int(_RATE_LIMIT_COOLDOWN))
            return None, "", "", "EA temporarily rate-limited account checks (HTTP 429)."
        if status != 200 or payload is None:
            if status:
                log.warning("EA identity personas query returned HTTP %s", status)
            return None, "", "", f"HTTP {status}" if status else "Network error"
        linked, gamertag, ea_username = parse_ea_personas_xbox(payload)
        return linked, gamertag, ea_username, ""

    def _format_xbox_link(self, data: dict[str, Any]) -> dict[str, Any]:
        linked = data.get("xboxLinked")
        return {
            "linked": bool(linked) if linked is not None else False,
            "known": linked is not None,
            "gamertag": str(data.get("xboxGamertag") or ""),
            "linkUrl": XBOX_LINK_URLS[EA],
            "probeScript": XBOX_LINK_PROBE_SCRIPT,
            "instructions": XBOX_LINK_INSTRUCTIONS,
            "checkedAt": int(float(data.get("xboxCheckedAt") or 0.0)),
            "source": str(data.get("xboxCheckSource") or ""),
            "error": str(data.get("xboxCheckError") or ""),
        }

    async def _refresh_xbox_link(self, force: bool = False) -> dict[str, Any]:
        data = self._auth()
        if not self.has_credentials():
            return self._format_xbox_link(data)
        linked = data.get("xboxLinked")
        checked_at = float(data.get("xboxCheckedAt") or 0.0)
        ttl = _XBOX_RECHECK_TTL if linked is True else _XBOX_UNLINKED_RECHECK_TTL
        now_mono = time.monotonic()
        if now_mono < self._rate_limit_until:
            return self._format_xbox_link(data)
        interval_ok = self._last_link_rest_at == 0.0 or (now_mono - self._last_link_rest_at) >= _LINK_PROBE_MIN_INTERVAL
        should_check = force or ((linked is None or (time.time() - checked_at) > ttl) and interval_ok)
        if not should_check:
            return self._format_xbox_link(data)
        rest_linked, rest_tag, ea_username, error = await self._fetch_xbox_link_rest()
        if ea_username and (not data.get("username") or data.get("username") == data.get("userId")):
            data["username"] = ea_username
        if rest_linked is not None:
            data["xboxLinked"] = rest_linked
            data["xboxGamertag"] = rest_tag or ("" if rest_linked is False else str(data.get("xboxGamertag") or ""))
            data["xboxCheckedAt"] = time.time()
            data["xboxCheckSource"] = "ea_identity"
            data["xboxCheckError"] = ""
            self._save_auth(data)
            if rest_linked is True:
                self._invalidate_catalogue()
        elif error:
            data["xboxCheckError"] = error
            self._save_auth(data)
        return self._format_xbox_link(data)

    async def xbox_link_status(self, refresh: bool = False) -> dict[str, Any] | None:
        if not self.has_credentials():
            return None
        return await self._refresh_xbox_link(force=refresh)

    async def complete_xbox_link(self, captured: str = "") -> dict[str, Any]:
        data = self._auth()
        if self.has_credentials() and not data.get("signedIn"):
            data["signedIn"] = True
        dom_linked, dom_tag = parse_ea_link_capture(captured)
        raw_stripped = (captured or "").strip()
        force_rest = dom_linked is True or raw_stripped in ("", "{}")
        now_mono = time.monotonic()
        interval_ok = self._last_link_rest_at == 0.0 or (now_mono - self._last_link_rest_at) >= _LINK_PROBE_MIN_INTERVAL
        if not (force_rest or interval_ok) or now_mono < self._rate_limit_until:
            return self._format_xbox_link(data)

        rest_linked, rest_tag, ea_username, error = await self._fetch_xbox_link_rest()
        if ea_username and (not data.get("username") or data.get("username") == data.get("userId")):
            data["username"] = ea_username
        if rest_linked is not None:
            data["xboxLinked"] = rest_linked
            data["xboxGamertag"] = rest_tag or ("" if rest_linked is False else str(data.get("xboxGamertag") or ""))
            data["xboxCheckedAt"] = time.time()
            data["xboxCheckSource"] = "ea_identity"
            data["xboxCheckError"] = ""
            self._save_auth(data)
            if rest_linked is True:
                self._invalidate_catalogue()
            return self._format_xbox_link(data)

        if dom_linked is not None:
            data["xboxLinked"] = dom_linked
            data["xboxGamertag"] = dom_tag if dom_linked else str(data.get("xboxGamertag") or "")
            data["xboxCheckedAt"] = time.time()
            data["xboxCheckSource"] = "connections_page"
            data["xboxCheckError"] = ""
            self._save_auth(data)
            if dom_linked is True:
                self._invalidate_catalogue()
        elif error:
            data["xboxCheckError"] = error
            self._save_auth(data)
        return self._format_xbox_link(data)

    # ---- catalogue ---------------------------------------------------------
    async def _list_owned_games(self, force: bool = False) -> list[dict[str, Any]]:
        if not self.has_credentials() or not self._maxima():
            return []
        now = time.monotonic()
        cached_at, cached_items = self._catalogue_cache
        if not force and cached_items and (now - cached_at) < _CATALOGUE_TTL:
            return cached_items

        disk_at, disk_items = self._load_cached_catalogue()
        if not force and disk_items and (time.time() - disk_at) < _DISK_CATALOGUE_TTL:
            self._catalogue_cache = (now, disk_items)
            return disk_items

        try:
            rc, stdout, stderr = await self._run_maxima("list-games", "--json", timeout=60.0)
        except ProviderError as err:
            log.warning("maxima-cli list-games failed: %s", err)
            if not await asyncio.to_thread(_ea_answers):
                self._trouble = _UNREACHABLE
            return cached_items or disk_items
        if rc != 0:
            log.warning("maxima-cli list-games exited %s: %s", rc, _strip_ansi(stderr or stdout).strip()[:240])
            return cached_items or disk_items
        if not _has_games_json(stdout):
            self._trouble = await self._why_no_login()
            log.warning("maxima-cli list-games got no sign-in: %s", self._trouble)
            return cached_items or disk_items

        self._ea_back()
        items = parse_maxima_games_json(stdout)
        if items:
            self._catalogue_cache = (now, items)
            self._save_cached_catalogue(items)
            return items
        return cached_items or disk_items

    async def catalogue(self) -> list[dict]:
        if not self.has_credentials() or not self._maxima():
            return []
        self._trouble = ""
        owned = await self._list_owned_games()
        if self._trouble:
            # The library keeps the games it has, and says why if this lasts.
            if self._trouble == _UNREACHABLE:
                self._look_for_ea()
            raise ProviderError(self._trouble)
        recorded = self._load_installed()
        entries: dict[str, dict[str, Any]] = {}

        for item in owned:
            slug = str(item.get("slug") or "").strip()
            if not slug:
                continue
            title = str(item.get("name") or item.get("display_name") or slug).strip()
            display_name = str(item.get("display_name") or "").strip()
            rec = recorded.get(slug, {})
            inst_path = str(rec.get("path") or "").strip()
            installed = bool(inst_path and Path(inst_path).is_dir())
            size = await asyncio.to_thread(_dir_size, Path(inst_path)) if installed else 0
            unsupported = _javelin_reason(title, Path(inst_path) if installed else None)
            partner_titles = [t for t in dict.fromkeys((title, display_name)) if t]
            extra: dict[str, Any] = {
                "slug": slug,
                "offerId": str(item.get("offer_id") or rec.get("offerId") or ""),
                "contentId": str(item.get("content_id") or rec.get("contentId") or ""),
                "installDir": inst_path if installed else "",
                "hasCloudSave": bool(item.get("has_cloud_save")),
                "partnerTitles": partner_titles,
                "managedInstall": False,
            }
            if unsupported:
                extra["unsupported"] = unsupported
            entries[slug] = {
                "key": slug,
                "title": title,
                "platform": "windows",
                "installed": installed,
                "install_path": inst_path if installed else "",
                "install_size": size,
                "download_size": 0,
                "art": {},
                "extra": extra,
            }

        for slug, rec in recorded.items():
            if slug in entries:
                continue
            inst_path = str(rec.get("path") or "").strip()
            if not inst_path or not Path(inst_path).is_dir():
                continue
            title = str(rec.get("title") or slug).strip()
            size = await asyncio.to_thread(_dir_size, Path(inst_path))
            unsupported = _javelin_reason(title, Path(inst_path))
            extra = {
                "slug": slug,
                "offerId": str(rec.get("offerId") or ""),
                "contentId": str(rec.get("contentId") or ""),
                "installDir": inst_path,
                "hasCloudSave": False,
                "partnerTitles": [title] if title else [],
                "managedInstall": False,
            }
            if unsupported:
                extra["unsupported"] = unsupported
            entries[slug] = {
                "key": slug,
                "title": title,
                "platform": "windows",
                "installed": True,
                "install_path": inst_path,
                "install_size": size,
                "download_size": 0,
                "art": {},
                "extra": extra,
            }

        return list(entries.values())

    # ---- product resolution ------------------------------------------------
    def _match_owned_game(self, title: str, items: list[dict[str, Any]]) -> dict[str, Any] | None:
        return _match_title(title, items, lambda g: [str(g.get(f) or "") for f in ("name", "display_name")])

    # ---- EA Play Vault auto-claim -----------------------------------------
    async def _load_ea_play_vault(self) -> list[dict[str, str]]:
        try:
            raw = json.loads(self.vault_file.read_text(encoding="utf-8")) if self.vault_file.is_file() else {}
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            fetched_at = float(raw.get("fetchedAt") or 0.0)
            items = raw.get("items")
            if isinstance(items, list) and items and (time.time() - fetched_at) < _VAULT_CACHE_TTL:
                return [
                    {"slug": str(x["slug"]), "title": str(x.get("title") or "")}
                    for x in items
                    if isinstance(x, dict) and x.get("slug")
                ]
        fetched = await asyncio.to_thread(_http_fetch_ea_play_vault)
        if fetched:
            self.vault_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.vault_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"fetchedAt": time.time(), "items": fetched}) + "\n", encoding="utf-8")
            tmp.replace(self.vault_file)
            return fetched
        if isinstance(raw, dict) and isinstance(raw.get("items"), list):
            return [
                {"slug": str(x["slug"]), "title": str(x.get("title") or "")}
                for x in raw["items"]
                if isinstance(x, dict) and x.get("slug")
            ]
        return []

    def _match_vault_entry(self, title: str, items: list[dict[str, str]]) -> dict[str, str] | None:
        return _match_title(title, items, lambda g: [g.get("title") or ""])

    async def _claim_ea_play_game(self, title: str) -> dict[str, Any] | None:
        now_mono = time.monotonic()
        if now_mono < self._rate_limit_until:
            raise ProviderError("EA temporarily rate-limited account checks (HTTP 429). Wait a few minutes and try again.")
        acct = await self._maybe_refresh_token(self._read_maxima_auth())
        token = str(acct.get("access_token") or "").strip()
        if not token:
            return None

        sub_status, sub_payload = await asyncio.to_thread(
            _http_ea_graphql, token, "GetSubscriptionStatus", _GQL_SUBSCRIPTION_STATUS
        )
        if sub_status == 429:
            self._rate_limit_until = time.monotonic() + _RATE_LIMIT_COOLDOWN
            raise ProviderError("EA temporarily rate-limited account checks (HTTP 429). Wait a few minutes and try again.")
        active_sub = parse_ea_active_pc_subscription(sub_payload) if sub_status == 200 else None
        if sub_status == 200 and active_sub is None:
            raise ProviderError(
                "EA does not show an active EA Play / Xbox Game Pass subscription on your account. "
                "Confirm your Xbox link on EA's Connections page and that your Game Pass subscription is active, then try again."
            )
        grant_source = (
            "XGP"
            if active_sub and str(active_sub.get("acquisitionMethod") or "").strip().upper() == "XGP_LINKING"
            else "EA"
        )

        vault = await self._load_ea_play_vault()
        entry = self._match_vault_entry(title, vault)
        drop_slug = entry["slug"] if entry else re.sub(r"[^a-z0-9]+", "-", re.sub("[™®©'’]", "", title).lower()).strip("-")
        if not drop_slug:
            return None

        detail = await asyncio.to_thread(_http_fetch_drop_game, drop_slug)
        candidate_offers = parse_drop_game_offers(detail)

        game_slug = ""
        if candidate_offers:
            gp_status, gp_payload = await asyncio.to_thread(
                _http_ea_graphql,
                token,
                "getGameProducts",
                _GQL_GAME_PRODUCTS,
                {"offerIds": [candidate_offers[0]], "locale": "DEFAULT"},
            )
            if gp_status == 200 and isinstance(gp_payload, dict):
                gp_items = ((gp_payload.get("data") or {}).get("gameProducts") or {}).get("items") or []
                if gp_items and isinstance(gp_items[0], dict):
                    game_slug = str(gp_items[0].get("gameSlug") or "").strip()

        lookup_slug = game_slug or drop_slug
        off_status, off_payload = await asyncio.to_thread(
            _http_ea_graphql,
            token,
            "GetGameProductOfferIds",
            _GQL_GAME_OFFERS,
            {"slug": lookup_slug, "locale": "DEFAULT"},
        )
        if off_status == 200:
            sal_slug, sal_offers = parse_sal_game_offers(off_payload)
            if sal_slug and not game_slug:
                game_slug = sal_slug
            for oid in sal_offers:
                if oid not in candidate_offers:
                    candidate_offers.append(oid)

        if not candidate_offers:
            return None

        all_errors: list[str] = []
        for offer_id in candidate_offers:
            gr_status, gr_payload = await asyncio.to_thread(
                _http_ea_graphql,
                token,
                "grantEntitlement",
                _GQL_GRANT_ENTITLEMENT,
                {"input": {"offerId": offer_id, "source": grant_source}},
            )
            if gr_status == 429:
                self._rate_limit_until = time.monotonic() + _RATE_LIMIT_COOLDOWN
                raise ProviderError("EA temporarily rate-limited account checks (HTTP 429). Wait a few minutes and try again.")
            if gr_status != 200:
                log.warning(
                    "EA grantEntitlement(%s, source=%s) returned HTTP %s: %s",
                    offer_id,
                    grant_source,
                    gr_status,
                    json.dumps(gr_payload)[:300] if gr_payload is not None else "",
                )
                continue
            granted, entitled_ids, errors = parse_grant_entitlement_result(gr_payload)
            if not granted:
                log.warning(
                    "EA grantEntitlement(%s, source=%s) denied: %s",
                    offer_id,
                    grant_source,
                    errors or json.dumps(gr_payload)[:300],
                )
            all_errors.extend(errors)
            if granted:
                log.info("Granted EA Play entitlement for %s (%s -> %s)", title, offer_id, entitled_ids)
                wanted_ids = set(entitled_ids) | {offer_id}
                for delay in _CLAIM_POLL_DELAYS:
                    if delay > 0:
                        await asyncio.sleep(delay)
                    self._invalidate_catalogue()
                    owned = await self._list_owned_games(force=True)
                    for item in owned:
                        if str(item.get("offer_id") or "") in wanted_ids:
                            return item
                    if game_slug:
                        for item in owned:
                            if str(item.get("slug") or "") == game_slug:
                                return item
                    matched = self._match_owned_game(title, owned)
                    if matched:
                        return matched
                raise ProviderError(
                    f"Added {title} to your EA library, but EA is still syncing it. "
                    "Try installing again in a moment."
                )

        if all_errors and all(err in _TIER_ERROR_TYPES for err in all_errors):
            raise ProviderError(f"{title} is not included in your current EA Play / Xbox Game Pass tier.")
        return None

    async def _resolve_game(self, game: dict[str, Any], *, allow_claim: bool = False) -> tuple[str, str, str, str]:
        extra = game.get("extra") or {}
        if game.get("provider") == self.id:
            slug = str(extra.get("slug") or game.get("key") or "").strip()
            if not slug:
                gid = str(game.get("id") or "")
                slug = gid.split(":", 1)[1] if ":" in gid else gid
            if not slug:
                raise ProviderError("Invalid EA game identifier.")
            return (
                slug,
                str(game.get("title") or slug),
                str(extra.get("offerId") or ""),
                str(extra.get("contentId") or ""),
            )

        if slug := str(extra.get("slug") or "").strip():
            return (
                slug,
                str(game.get("title") or slug),
                str(extra.get("offerId") or ""),
                str(extra.get("contentId") or ""),
            )

        title = str(game.get("title") or "")
        self._trouble = ""
        owned = await self._list_owned_games(force=False)
        matched = self._match_owned_game(title, owned)
        if not matched:
            owned = await self._list_owned_games(force=True)
            matched = self._match_owned_game(title, owned)
        if not matched and allow_claim:
            matched = await self._claim_ea_play_game(title)
        if not matched:
            if self._trouble:
                raise ProviderError(self._trouble)
            if self._auth().get("xboxLinked"):
                raise ProviderError(f"EA does not offer {title or 'this game'} for PC on your account, though Xbox lists it.")
            raise ProviderError(
                "EA does not show this game on your account yet. Make sure your Xbox account "
                "is linked on EA's Connections page and your Xbox Game Pass / EA Play "
                "subscription is active, then try again."
            )
        return (
            str(matched["slug"]),
            str(matched.get("name") or matched.get("display_name") or title or matched["slug"]),
            str(matched.get("offer_id") or ""),
            str(matched.get("content_id") or ""),
        )

    async def _peggle_executable(self, slug: str, title: str, folder: Path) -> Path | None:
        """Peggle reads properties\\resources.xml relative to its executable.

        PopCap normally packs this file in main.pak. Peggle.par belongs to
        EA's launcher and can be present even when the download is incomplete.
        """
        if not (_ea_title(title).startswith("peggle") or slug.lower().startswith("peggle")) or not folder.is_dir():
            return None
        await asyncio.to_thread(_stage_post_locale_files, folder)
        exe = next((p for p in folder.iterdir() if p.name.lower() == "peggle.exe" and p.is_file()), None)
        if not exe:
            return None

        def has_resources() -> bool:
            if (folder / "properties/resources.xml").is_file():
                return True
            return any(p.name.lower() == "main.pak" and p.is_file() and p.stat().st_size for p in folder.iterdir())

        if not has_resources():
            # Also repair installs made before this check. register-install
            # only writes registry entries, it never restores missing files.
            rc, _, _ = await self._run_maxima("verify", slug, "--path", str(folder), "--repair", "--json", timeout=180)
            if rc or not has_resources():
                raise ProviderError("Peggle's game resources are missing. EA could not repair them. "
                                    "Check your connection and reinstall Peggle.")
        return exe

    # ---- install & uninstall -----------------------------------------------
    async def install(self, game: dict[str, Any], job: Job, install_root: Path | None = None) -> None:
        if not self.has_credentials():
            raise ProviderError("Sign in to EA app in System › Accounts first.")
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)

        job.update(stage="Preparing download…", progress=-1, force=True)
        slug, resolved_title, offer_id, content_id = await self._resolve_game(game, allow_claim=True)
        title = str(game.get("title") or resolved_title or slug)

        recorded = self._load_installed()
        existing = recorded.get(slug, {}).get("path", "")
        if existing and Path(existing).is_dir():
            dest = Path(existing).resolve()
        else:
            root = Path(install_root) if install_root else self.ctx.paths.install_root(self.id)
            dest = (root / _safe_dir_name(resolved_title or title, slug)).resolve()
        dest.mkdir(parents=True, exist_ok=True)

        job.update(stage="Preparing download…", progress=-1, force=True)
        proc = await asyncio.create_subprocess_exec(
            self._maxima(),
            "install",
            slug,
            "--path",
            str(dest),
            "--json",
            env=self._maxima_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stderr_lines: list[str] = []
        json_error = ""
        finished = False

        async def _drain_stderr() -> None:
            assert proc.stderr is not None
            while raw := await proc.stderr.readline():
                text = _strip_ansi(raw.decode("utf-8", errors="replace")).strip()
                if text:
                    stderr_lines.append(text)
                    if len(stderr_lines) > 80:
                        del stderr_lines[:40]

        stderr_task = asyncio.create_task(_drain_stderr())
        try:
            assert proc.stdout is not None
            while raw_line := await proc.stdout.readline():
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                parsed = parse_maxima_install_line(line)
                if not parsed:
                    continue
                if "error" in parsed:
                    json_error = parsed["error"]
                    continue
                if parsed.get("done"):
                    finished = True
                    job.update(stage=parsed["stage"], progress=1.0, force=True)
                else:
                    job.update(stage=parsed["stage"], progress=parsed.get("progress", -1))
            rc = await proc.wait()
            await stderr_task
        except asyncio.CancelledError:
            stderr_task.cancel()
            await self._terminate_proc(proc)
            try:
                await stderr_task
            except asyncio.CancelledError:
                pass
            raise

        if rc != 0:
            if json_error:
                raise ProviderError(f"EA install failed: {json_error[:240]}")
            raise ProviderError(_friendly_maxima_error("\n".join(stderr_lines), rc))
        if not finished:
            # It exits 0 whatever happened; only "done" means the files are there.
            raise ProviderError(f"EA install failed: {json_error[:240]}" if json_error else await self._why_no_login())

        await asyncio.to_thread(_stage_post_locale_files, dest)
        await self._peggle_executable(slug, resolved_title or title, dest)

        # Best-effort registry self-heal so Maxima recognizes the install path.
        try:
            reg_rc, _, reg_err = await self._run_maxima("register-install", slug, "--path", str(dest), timeout=30.0)
            if reg_rc != 0:
                log.info("maxima-cli register-install exited %s for %s: %s", reg_rc, slug, reg_err.strip()[:200])
        except ProviderError as err:
            log.info("maxima-cli register-install skipped for %s: %s", slug, err)

        recorded[slug] = {
            "path": str(dest),
            "title": resolved_title or title,
            "offerId": offer_id,
            "contentId": content_id,
        }
        self._save_installed(recorded)
        self._invalidate_catalogue()
        job.update(stage="Installed", progress=1.0, force=True)

    async def after_move(self, game: dict[str, Any], old_path: Path, new_path: Path) -> None:
        extra = game.get("extra") or {}
        slug = str(extra.get("slug") or game.get("key") or "").strip()
        if not slug:
            return
        recorded = self._load_installed()
        existing = recorded.get(slug) if isinstance(recorded.get(slug), dict) else {}
        recorded[slug] = {
            **existing,
            "path": str(new_path),
            "title": existing.get("title") or str(game.get("title") or slug),
        }
        self._save_installed(recorded)
        self._invalidate_catalogue()

    def _allowed_install_parents(self) -> list[Path]:
        parents: list[Path] = []
        default_root = self.ctx.paths.install_root(self.id)
        try:
            parents.append(default_root.resolve())
        except OSError:
            pass
        games_dir = getattr(self.ctx.paths, "games", None)
        if games_dir:
            try:
                parents.append((Path(games_dir) / self.id).resolve())
            except OSError:
                pass
        return list(dict.fromkeys(parents))

    async def uninstall(self, game: dict[str, Any]) -> None:
        extra = game.get("extra") or {}
        slug = str(extra.get("slug") or game.get("key") or "").strip()
        recorded = self._load_installed()
        raw_path = str(
            game.get("install_path")
            or extra.get("installDir")
            or recorded.get(slug, {}).get("path")
            or ""
        ).strip()
        if raw_path:
            candidate = Path(raw_path)
            if candidate.is_symlink():
                raise ProviderError(f"Refusing to remove symlinked install path: {candidate}")
            target = candidate.resolve()
            home = self.ctx.paths.home.resolve()
            if target == Path("/") or target == home:
                raise ProviderError(f"Refusing to remove unsafe install path: {target}")
            allowed_parents = self._allowed_install_parents()
            # Ensure target is a strict child directory of an EA install root
            # (or a custom storage root ending in /ea/<game_dir>).
            if (
                not any(target.parent == parent and target != parent for parent in allowed_parents)
                and (target.parent.name != self.id or len(target.parts) < 3)
            ):
                raise ProviderError(f"Refusing to remove install path outside EA library: {target}")
            if target.exists():
                await asyncio.to_thread(shutil.rmtree, target)
        if slug in recorded:
            recorded.pop(slug, None)
            self._save_installed(recorded)
        self._invalidate_catalogue()

    # ---- direct launch via Maxima LSX + bootstrap shim ---------------------
    def _check_recent_launches(self, game_id: str) -> None:
        # Count launch attempts in this session. EA's activation limit is unknown.
        now = time.monotonic()
        recent = [t for t in self._recent_launches.get(game_id, []) if now - t < 20 * 60]
        if len(recent) >= 3:
            self._recent_launches.pop(game_id)
            raise ProviderError(
                "Three starts in 20 minutes. EA may block this game. "
                "Wait or press Play again."
            )
        self._recent_launches[game_id] = [*recent, now]

    async def launch(self, game: dict[str, Any]) -> LaunchSpec:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        if not self.has_credentials():
            raise ProviderError("Sign in to EA app in System › Accounts first.")
        if not self._bootstrap():
            raise ProviderError("EA launcher shim (maxima-bootstrap) is not installed on this console.")
        if not umu_run():
            raise ProviderError("Windows game support (umu-run) is required to launch EA games.")
        pp = proton_path(self.ctx.paths.home)
        if not pp:
            raise ProviderError("A Proton runner is required to launch EA games.")

        slug, title, _, _ = await self._resolve_game(game)
        extra = game.get("extra") or {}
        recorded = self._load_installed()
        raw_path = str(
            game.get("install_path")
            or extra.get("installDir")
            or recorded.get(slug, {}).get("path")
            or ""
        ).strip()
        install_dir = Path(raw_path) if raw_path else None

        blocked = _javelin_reason(title, install_dir)
        if blocked:
            raise ProviderError(blocked)

        # Maxima starts nothing without EA's answer, and without a route it can
        # wait minutes for one: say so now.
        if not await asyncio.to_thread(_ea_connects):
            raise ProviderError(_UNREACHABLE)

        env = self._maxima_env()
        argv = [self._maxima(), "launch", slug]
        if install_dir and install_dir.is_dir():
            await asyncio.to_thread(_stage_post_locale_files, install_dir)
        if install_dir and (exe := await self._peggle_executable(slug, title, install_dir)):
            # Maxima uses the selected executable's parent as the bootstrap
            # working directory, even when the CLI itself has a different cwd.
            argv += ["--game-path", str(exe)]
            env["STEAM_COMPAT_INSTALL_PATH"] = str(exe.parent)

        # Four Proton starts one after another (about 15 s on a Steam Deck), so
        # only when the prefix does not say so already: a game that moved, a
        # new prefix, an install whose registration failed.
        if install_dir and install_dir.is_dir() and not await asyncio.to_thread(self._install_registered, install_dir):
            try:
                reg_rc, _, reg_err = await self._run_maxima(
                    "register-install", slug, "--path", str(install_dir), timeout=30.0
                )
                if reg_rc != 0:
                    log.info("maxima-cli register-install exited %s for %s: %s", reg_rc, slug, reg_err.strip()[:200])
            except ProviderError as err:
                log.info("maxima-cli register-install skipped for %s: %s", slug, err)

        await asyncio.to_thread(self._give_client, pp)
        self._check_recent_launches(slug)
        return LaunchSpec(
            argv=argv,
            env=env,
            cwd=str(install_dir) if install_dir and install_dir.is_dir() else None,
            failure_reasons=(
                (_COMPUTER_LIMIT_RE.pattern, _COMPUTER_LIMIT_MSG),
                (r"(?i)resource file not found.*properties[\\/]+resources\.xml",
                 "Peggle could not read its game resources. Try repairing or reinstalling it."),
                (r"is not installed", "EA could not find this game's installation. Try repairing or reinstalling it."),
                (r"no offer was found", "EA does not show this game on your account. Check your Xbox link and EA Play subscription."),
                (r"bootstrap was not found", "EA launcher shim (maxima-bootstrap) is missing."),
                (r"unauthorized|401|not logged in", _SIGN_IN_AGAIN),
            ),
            # Or the connection dropped after that check.
            explain_failure=self._explain_launch,
        )
