"""What Mudos Desktop's sign-in windows decide, without GTK (so it is testable).

The dialogs in ``dialogs.py`` ask these helpers what to do with a navigation,
which cookies finish a sign-in, when a background sign-in is done and where a
launcher's browser request belongs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

# Schemes a sign-in page may load in place. Anything else (EA's
# ``qrc:///html/login_successful.html``, ``origin2://``, ``uplay://``…) is an
# app hand-off WebKit cannot follow: it refuses the redirect and shows an
# error page instead of letting the sign-in finish.
WEB_SCHEMES = frozenset({"http", "https"})
IN_PAGE_SCHEMES = frozenset({"about", "data", "blob", "javascript"})


def uri_scheme(uri: str) -> str:
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*):", uri or "")
    return match.group(1).lower() if match else ""


def safe_url(uri: str) -> str:
    """``uri`` for a log: scheme, host and path only (queries and fragments
    of sign-in URLs carry codes, tickets and OpenID signatures)."""
    return re.split(r"[?#]", uri or "", maxsplit=1)[0]


def safe_text(text: str) -> str:
    """WebKit's own words for a log: they can quote the address that failed."""
    return re.sub(r"[A-Za-z][A-Za-z0-9+.-]*:/[^\s\"'<>]+", lambda m: safe_url(m.group()), text or "")


def navigation_verdict(uri: str, capture: re.Pattern[str] | None) -> str:
    """``capture``: the URL itself finishes the sign-in (it carries ``code=``
    or Amazon's ``openid.oa2.authorization_code=``);
    ``block``: a non-web hand-off the view must not follow; ``allow``."""
    if (
        capture is not None
        and uri
        and capture.search(uri)
        and re.search(r"[?&](?:openid\.oa2\.authorization_code|code)=", uri)
    ):
        return "capture"
    scheme = uri_scheme(uri)
    if not scheme or scheme in WEB_SCHEMES or scheme in IN_PAGE_SCHEMES:
        return "allow"
    return "block"


_HANDOFF_ERROR = re.compile(r"redirect|scheme|protocol|not allowed|unsafe|unsupported", re.IGNORECASE)


def handoff_failure(message: str) -> bool:
    """A load error that means "a redirect to an app's own scheme was
    refused" (WebKit's wording varies by version), not a network failure."""
    return bool(message) and bool(_HANDOFF_ERROR.search(message))


def cookie_capture(cookies: Iterable[tuple[str, str, str]], domain: str, names: Iterable[str]) -> dict[str, str]:
    """The named cookies (``(domain, name, value)`` triples) set for ``domain``
    or one of its subdomains: EA's ``remid``/``sid`` on ``.ea.com``."""
    want = {str(n) for n in names}
    dom = (domain or "").lower().lstrip(".")
    found: dict[str, str] = {}
    if not dom or not want:
        return found
    for c_domain, name, value in cookies:
        d = (c_domain or "").lower().lstrip(".")
        if name in want and value and (d == dom or d.endswith("." + dom)):
            found[name] = value
    return found


def cookie_payload(found: dict[str, str], names: Iterable[str]) -> str:
    """What ``library.completeSignIn`` gets for a cookie sign-in (as the
    console's WebSignIn.qml sends it), or "" while none of them is set yet."""
    if any(found.get(n) for n in names):
        return json.dumps({"cookies": found})
    return ""


def network_signed_in(overview: Any, network: str) -> bool:
    """A ``social.overview`` (or ``social.changed``) says ``network`` is
    signed in: Fluxer by ``signedIn``, Discord once it is ``ready``."""
    if not isinstance(overview, dict):
        return False
    for net in overview.get("networks") or []:
        if isinstance(net, dict) and net.get("id") == network:
            if network == "fluxer":
                return bool(net.get("signedIn"))
            return net.get("state") == "ready"
    return False


def network_offered(overview: Any, network: str) -> bool:
    if not isinstance(overview, dict):
        return False
    return any(isinstance(n, dict) and n.get("id") == network for n in overview.get("networks") or [])


# ---- a provider's capture script (Ubisoft) ----------------------------------
# A provider may send ``captureScript``: JavaScript run on every capture-URL
# page that reports the sign-in itself by ``console.log(CAPTURE_TAG + json)``
# (Ubisoft reads its own ``PRODloginData`` once a new ticket appears). The
# console's WebSignIn.qml reads the console; WebKitGTK cannot, so the desktop
# runs it with a ``console`` whose tagged lines go to a script message handler.
CAPTURE_TAG = "\u0001mudos-capture\u0001"
CAPTURE_HANDLER = "mudosCapture"


def capture_script_source(script: str) -> str:
    """``script`` with its tagged ``console.log`` lines posted to the
    ``CAPTURE_HANDLER`` message handler instead (other lines still logged)."""
    tag = json.dumps(CAPTURE_TAG)
    return (
        "(function(console){" + script + "\n})((function(real){return {"
        "log:function(m){try{if(typeof m==='string'&&m.indexOf(" + tag + ")===0){"
        "window.webkit.messageHandlers." + CAPTURE_HANDLER + ".postMessage(m.slice(" + tag + ".length));return;}}"
        "catch(_){}try{real.log.apply(real,arguments);}catch(_){}},"
        "warn:function(){try{real.warn.apply(real,arguments);}catch(_){}},"
        "error:function(){try{real.error.apply(real,arguments);}catch(_){}}};})(window.console));"
    )


# ---- a launcher's browser request (game.openUrl) ----------------------------
BATTLENET_SESSIONS = ("system:battlenet-launcher", "system:battlenet-client", "system:battlenet-install")
BATTLENET_PAGE = re.compile(r"^https://(?:[a-z0-9-]+\.)*(?:battle\.net|blizzard\.com)(?::443)?(?:[/?#]|$)", re.IGNORECASE)
BATTLENET_LOOPBACK = re.compile(
    r"^https?://(?:127\.0\.0\.1|localhost|\[::1\]|(?:[a-z0-9-]+\.)*localbattle\.net):\d+(?:/|$|\?)", re.IGNORECASE)


def is_battlenet_session(game_id: str) -> bool:
    return game_id in BATTLENET_SESSIONS or str(game_id or "").startswith("battlenet:")


def link_target(params: Any) -> str:
    """Where a launcher's browser request opens: ``battlenet`` (Mudos's own
    window, which trusts the runtime's loopback callback certificate) or
    ``browser`` (the user's default browser); "" to drop it."""
    if not isinstance(params, dict):
        return ""
    url = str(params.get("url") or "")
    if uri_scheme(url) not in WEB_SCHEMES:
        return ""
    if is_battlenet_session(str(params.get("gameId") or "")) and BATTLENET_PAGE.match(url):
        return "battlenet"
    return "browser"


def battlenet_cert_host_ok(uri: str, host: str = "localbattle.net") -> bool:
    """A TLS error the Battle.net window may accept: only the runtime's own
    loopback listener, by the host its certificate names."""
    match = re.match(r"^https://([^/:?#]+):\d+(?:[/?#]|$)", uri or "", re.IGNORECASE)
    return bool(match) and match.group(1).lower() == host and bool(BATTLENET_LOOPBACK.match(uri))


# ---- Mudos Desktop's store rows (onboarding and Settings) --------------------
# (provider id, title, what it uses) for the stores signed in through
# open_provider_signin_dialog. EA, Ubisoft and Battle.net are the same
# providers (and dialogs) the USB creator pre-seeds.
DESKTOP_STORES: tuple[tuple[str, str, str], ...] = (
    ("epic", "Epic Games", "Uses Legendary + umu-launcher — no Epic launcher needed"),
    ("gog", "GOG", "DRM-free installs via gogdl + Comet achievements"),
    ("itchio", "itch.io", "DRM-free indie games and butler installs from itch.io"),
    ("amazon", "Amazon Games", "Prime Gaming & Amazon Games library via Nile"),
    ("xodus", "Xbox / Game Pass", "Sign in with your Microsoft account for your Xbox PC and Game Pass library"),
    ("ea", "EA app", "Your EA library through maxima-cli — no EA app needed to sign in"),
    ("ubisoft", "Ubisoft Connect", "Your Ubisoft library through optima-cli"),
    ("battlenet", "Battle.net", "Your Battle.net games, installed and launched through the Battle.net app"),
)
# Stores whose Windows client also signs in once (installs and launches need it).
RUNTIME_STORES: tuple[tuple[str, str], ...] = (
    ("ubisoft", "Ubisoft Connect app"),
    ("battlenet", "Battle.net app"),
)
SOCIAL_NETWORKS: tuple[tuple[str, str, str], ...] = (
    ("discord", "Discord", "See friends online and show what you are playing"),
    ("fluxer", "Fluxer", "Friends and chat on Fluxer"),
)


def store_row_state(provider: dict | None) -> dict[str, Any]:
    """A store row from its ``library.providers`` entry: {subtitle, label,
    sensitive, signed_in} (subtitle is plain text)."""
    p = provider or {}
    if not p:
        return {"subtitle": "Checking…", "label": "Sign In", "sensitive": False, "signed_in": False}
    account = p.get("account") or {}
    if not p.get("available", True):
        return {"subtitle": str(p.get("reason") or "Unavailable"), "label": "Sign In", "sensitive": False,
                "signed_in": False}
    if account:
        name = account.get("name") if isinstance(account, dict) else ""
        return {"subtitle": f"Signed in as {name or 'you'} ✓", "label": "Reconnect", "sensitive": True,
                "signed_in": True}
    return {"subtitle": "Not signed in", "label": "Sign In", "sensitive": True, "signed_in": False}


def runtime_row_state(provider: dict | None, busy: dict | None = None) -> dict[str, Any]:
    """A launcher runtime's row: its client signs in once the store has.

    ``busy`` is the daemon's launcher state (its last ``game.state``): while a
    runtime signs in (its first one installs the Windows client silently,
    minutes), its row shows the stage, and every other runtime waits, since
    the daemon opens one launcher at a time (P10, UAT 2026-12-22)."""
    p = provider or {}
    client = p.get("client") or {}
    if isinstance(busy, dict) and busy.get("gameId"):
        if busy.get("gameId") == f"system:{p.get('id')}-client":
            stage = str(busy.get("stage") or "Signing in…")
            detail = str(busy.get("detail") or "")
            return {"subtitle": f"{stage} {detail}" if detail else stage, "label": "Signing In…",
                    "sensitive": False, "signed_in": False}
        if not (isinstance(client, dict) and client.get("signedIn")):
            title = str(busy.get("title") or "the other launcher")
            return {"subtitle": f"Waiting for {title} to finish…", "label": "Sign In",
                    "sensitive": False, "signed_in": False}
    if not p.get("account"):
        return {"subtitle": "Sign in to the store first", "label": "Sign In", "sensitive": False,
                "signed_in": False}
    if isinstance(client, dict) and client.get("signedIn"):
        return {"subtitle": "Signed in ✓", "label": "Signed In", "sensitive": False, "signed_in": True}
    return {"subtitle": "Not signed in. Installs its Windows client first (about 1 GB)", "label": "Sign In",
            "sensitive": True, "signed_in": False}


def social_row_state(overview: Any, network: str) -> dict[str, Any]:
    """A Discord / Fluxer row: {visible, subtitle, label, sensitive, signed_in}."""
    if not network_offered(overview, network):
        return {"visible": False, "subtitle": "", "label": "Sign In", "sensitive": False, "signed_in": False}
    if network_signed_in(overview, network):
        sign_out = network == "fluxer"      # Discord signs out on its own page
        return {"visible": True, "subtitle": "Connected ✓", "label": "Sign Out" if sign_out else "Connected",
                "sensitive": sign_out, "signed_in": True}
    state = next((n.get("state") for n in overview.get("networks") or []
                  if isinstance(n, dict) and n.get("id") == network), "")
    if state == "setup":
        return {"visible": True, "subtitle": "Needs its one-time setup on this PC", "label": "Sign In",
                "sensitive": False, "signed_in": False}
    return {"visible": True, "subtitle": "Connecting…" if state == "checking" and network == "discord"
            else "Not signed in", "label": "Sign In", "sensitive": True, "signed_in": False}
