"""Xbox PC / Game Pass provider powered by Xodus (xodus-gaming/xodus).

Supports modern GDK / MSIXVC titles natively on Linux using ``xodus-cli``
(device/user SISU auth, MSIXVC streaming download & decryption),
``xodus-service`` (``xodus.sock`` IPC for ``xgameruntime.dll``), and
``Proton-XO`` (or user-selected Proton). Legacy pre-GDK UWP packages are
clearly labeled as unsupported by upstream Xodus.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import secrets
import shlex
import shutil
import socket
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import netretry, procutil
from ..redact import redact
from ..seed_accounts import write_private
from . import windows
from .base import LaunchSpec, Provider, ProviderError, SignIn, remove_partial, resumes
from .managed_launchers import BATTLE_NET, CLIENTS, EA, UBISOFT, partner_title

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger("mudosd.xodus")

GAMEPASS_PC_SIGL = (
    "https://catalog.gamepass.com/sigls/v2"
    "?id=609d944c-d395-4c0a-9ea4-e9f39b52c1ad&language=en-us&market={market}"
)
GAMEPASS_PC_FALLBACK_SIGL = (
    "https://catalog.gamepass.com/sigls/v2"
    "?id=fdd9e2a7-0fee-49f6-ad69-4354098401ff&language=en-us&market={market}"
)
DISPLAY_CATALOG = (
    "https://displaycatalog.mp.microsoft.com/v7.0/products"
    "?bigIds={ids}&market={market}&languages=en-us&MS-CV=DGU1mcuYo0WMMp+F.1"
)
# Essential and Premium have their own, smaller PC lists: the ones xbox.com's
# Game Pass games page reads (sigls v3, PC context, the plan as subscription
# context; its xgpcatPopulate script, 2026-12-23).
GAMEPASS_TIER_SIGL = (
    "https://catalog.gamepass.com/sigls/v3"
    "?id={sigl}&language=en-us&market={{market}}&platformContext=pc&subscriptionContext={bigid}"
)
GAMEPASS_PREMIUM_PC_SIGL = GAMEPASS_TIER_SIGL.format(sigl="09a72c0d-c466-426a-9580-b78955d8173a", bigid="cfq7ttc0p85b")
GAMEPASS_ESSENTIAL_PC_SIGL = GAMEPASS_TIER_SIGL.format(sigl="34031711-5a70-4196-bab7-45757dc2294e", bigid="cfq7ttc0k5dj")
# OBS-10: Game Pass memberships, by the Microsoft Store subscription product
# ids (as xbox.com names them: Essential, once Live Gold then Core, is
# CFQ7TTC0K5DJ; the old Game Pass for Console CFQ7TTC0K6L8), and what each
# reaches in the PC catalogue: (its Game Pass lists, EA Play titles,
# Ubisoft+ Classics).
GAMEPASS_MEMBERSHIPS = {
    "CFQ7TTC0KHS0": "ultimate",
    "CFQ7TTC0KGQ8": "pc",
    "CFQ7TTC0P85B": "premium",
    "CFQ7TTC0K5DJ": "essential",
    "CFQ7TTC0K6L8": "console",
}
TIER_RANK = {"none": 0, "console": 1, "essential": 2, "premium": 3, "pc": 4, "ultimate": 5}
TIER_ACCESS = {
    "ultimate": (True, True, True),
    "pc": (True, True, False),
    "premium": (True, False, False),
    "essential": (True, False, False),
    "console": (False, False, False),
    "none": (False, False, False),
}
TIER_SIGLS = {
    "premium": (GAMEPASS_PREMIUM_PC_SIGL,),
    "essential": (GAMEPASS_ESSENTIAL_PC_SIGL,),
}
MEMBERSHIP_TTL = 6 * 3600          # checked again after this
MEMBERSHIP_STALE = 7 * 86400       # a failed check falls back to the last answer this young
MARKER = ".mudos-xodus.json"       # in a game's folder once it is whole: installed
STORE_ID = re.compile(r"9[0-9A-Z]{11}")
# Microsoft Store subscription products (Game Pass tiers, EA Play
# CFQ7TTBZT8LN, others): an entitlement one of these satisfies is a title the
# subscription grants, not one the account bought.
SUBSCRIPTION_ID = re.compile(r"CFQ7[0-9A-Z]{8}")
_ENDED = {"expired", "revoked", "cancelled", "canceled", "suspended", "inactive", "refunded", "disabled", "none"}
CATALOG_BATCH = 20
CATALOG_CONCURRENCY = 8
PROGRESS_RE = re.compile(r"(\d+(?:\.\d+)?)%")


# Microsoft's Windows sign-in page only offers its token-broker flow to this
# host (the same identity xodus-cli's own window presents).
SIGN_IN_USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; MSAppHost/3.0) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/70.0.3538.102 Safari/537.36 Edge/18.26100")
SIGN_IN_FRAME = b"NEXUS_AUTH_V1 "
SIGN_IN_LIMIT = 128 * 1024


def _default_market() -> str:
    """The store country from the console's locale (en_GB.UTF-8 -> GB), else US."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        m = re.match(r"[a-z]{2,3}_([A-Z]{2})", os.environ.get(var, ""))
        if m:
            return m.group(1)
    return "US"


class _HostedLogin:
    """One ``xodus-cli --external-webview-stdio login`` and its stdio channel."""

    def __init__(self) -> None:
        self.proc: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task | None = None
        self.result: int | None = None
        self._stderr: list[str] = []
        self._stderr_task: asyncio.Task | None = None

    async def start(self, exe: str) -> dict[str, Any]:
        """Start the sign-in and return its first page: {session, url, headers}."""
        try:
            self.proc = await asyncio.create_subprocess_exec(
                exe, "--external-webview-stdio", "login",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, limit=SIGN_IN_LIMIT + 1024,
                start_new_session=True)
        except OSError as err:
            raise ProviderError(f"Xbox sign-in could not start: {err}") from err
        self._stderr_task = asyncio.create_task(self._drain_stderr())
        try:
            ready = await asyncio.wait_for(self.next_frame(), 60)
            if not ready or ready.get("type") != "ready" or ready.get("version") != 1:
                await self.wait()
                raise ProviderError(self.failure())
            await self.send({"type": "hello", "version": 1})
            first = await asyncio.wait_for(self.next_frame(), 60)
        except TimeoutError as err:
            raise ProviderError("Xbox sign-in did not start. Try again.") from err
        if not first or first.get("type") != "open" or not isinstance(first.get("session"), int):
            await self.wait()
            raise ProviderError(self.failure())
        url = str(first.get("url") or "")
        if not url.startswith("https://"):
            raise ProviderError("Xbox sign-in asked for an unexpected page.")
        headers = first.get("headers") if isinstance(first.get("headers"), dict) else {}
        return {"session": first["session"], "url": url,
                "headers": {str(k): str(v) for k, v in headers.items()}}

    async def next_frame(self) -> dict[str, Any] | None:
        """The next protocol frame, skipping other output; None at the end."""
        assert self.proc and self.proc.stdout
        while True:
            try:
                line = await self.proc.stdout.readline()
            except (ValueError, asyncio.LimitOverrunError):
                return None                       # an oversized frame: the protocol is broken
            if not line:
                return None
            if not line.startswith(SIGN_IN_FRAME):
                continue
            try:
                frame = json.loads(line[len(SIGN_IN_FRAME):])
            except ValueError:
                continue
            if isinstance(frame, dict):
                return frame

    async def send(self, frame: dict[str, Any]) -> None:
        data = json.dumps(frame, separators=(",", ":")).encode() + b"\n"
        if len(data) > SIGN_IN_LIMIT:
            raise ProviderError("Sign-in message too large.")
        if not self.proc or not self.proc.stdin or self.proc.stdin.is_closing():
            raise ProviderError("The Xbox sign-in has ended. Start it again.")
        try:
            self.proc.stdin.write(data)
            await self.proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as err:
            raise ProviderError("The Xbox sign-in has ended. Start it again.") from err

    async def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        while line := await self.proc.stderr.readline():
            text = line.decode(errors="replace").strip()
            if text:
                self._stderr = (self._stderr + [text])[-20:]

    async def wait(self) -> int:
        assert self.proc
        code = await self.proc.wait()
        if self._stderr_task:
            await asyncio.gather(self._stderr_task, return_exceptions=True)
        return code

    def failure(self) -> str:
        """Why the sign-in failed, in words for the player."""
        text = "\n".join(self._stderr)
        if "keyring" in text.lower() or "NEXUS_CREDENTIAL_ERROR" in text:
            return ("Xbox sign-in needs the console's keyring, which isn't available. "
                    "Restart the console and try again.")
        if "fault without inline auth" in text or "did not complete" in text.lower():
            return "Xbox sign-in was cancelled or did not complete."
        last = redact(self._stderr[-1]) if self._stderr else ""
        return f"Xbox sign-in failed: {last}" if last else "Xbox sign-in failed. Try again."

    async def stop(self) -> None:
        proc = self.proc
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), 5)
            except ProcessLookupError:
                pass
            except TimeoutError:
                proc.kill()
                await proc.wait()
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self._stderr_task:
            self._stderr_task.cancel()
            await asyncio.gather(self._stderr_task, return_exceptions=True)


def _iso_time(value: Any) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip()).timestamp()
    except ValueError:
        return None


def _entitlement_active(node: dict[str, Any], now: float) -> bool:
    status = str(node.get("status") or node.get("state") or "").strip().casefold()
    if status in _ENDED or node.get("active") is False:
        return False
    for key in ("endDate", "expiresAt", "expirationDate", "expiryDate"):
        end = _iso_time(node.get(key))
        if end is not None and end < now:
            return False
    return True


def parse_membership(out: str, now: float | None = None) -> dict[str, Any] | None:
    """What ``xodus-cli library --json`` says the account has: its best Game
    Pass membership (``tier``, None when it could not be verified) and the
    Store products it owns. None when the output is not that report at all.

    Read defensively: active subscription product ids in a ``productIds``
    list (the nexus-subscription block) or as entitlement ``productId``s,
    each skipped when its status says it ended or its end date is past.

    A real report (schema 1, a BC-250's, 2026-12-20) names no subscription
    as a ``productId`` at all: each Game Pass title is an entitlement whose
    ``satisfiedByProductId`` is the narrowest pass that grants it (Essential,
    PC, Console, EA Play, Ultimate...), so the membership is read from those,
    and only entitlements no subscription satisfies count as owned (2 of
    840 there, where reading every 9... id as owned made 802)."""
    now = time.time() if now is None else now
    text = (out or "").strip()
    data: Any = None
    for candidate in (text, *reversed(text.splitlines())):
        try:
            data = json.loads(candidate)
            break
        except ValueError:
            continue
    if not isinstance(data, (dict, list)):
        return None
    memberships: set[str] = set()
    owned: set[str] = set()
    read_entitlements = False
    said_inactive = False
    stack: list[Any] = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
        if isinstance(node.get("entitlements"), list) and not node.get("partial"):
            read_entitlements = True
        ids: list[str] = []
        if node.get("productId") or node.get("ProductId"):
            ids = [str(node.get("productId") or node.get("ProductId"))]
        elif isinstance(node.get("productIds"), list):
            ids = [str(x) for x in node["productIds"]]
            if str(node.get("status") or "").casefold() in _ENDED:
                said_inactive = True
        else:
            continue
        if not _entitlement_active(node, now):
            continue
        granted_by = str(node.get("satisfiedByProductId") or node.get("SatisfiedByProductId") or "").strip().upper()
        if granted_by in GAMEPASS_MEMBERSHIPS:
            memberships.add(GAMEPASS_MEMBERSHIPS[granted_by])
        by_subscription = bool(SUBSCRIPTION_ID.fullmatch(granted_by))
        for pid in (i.strip().upper() for i in ids):
            if pid in GAMEPASS_MEMBERSHIPS:
                memberships.add(GAMEPASS_MEMBERSHIPS[pid])
            elif STORE_ID.fullmatch(pid) and not by_subscription:
                owned.add(pid)
    if memberships:
        tier: str | None = max(memberships, key=TIER_RANK.__getitem__)
    elif said_inactive or read_entitlements:
        tier = "none"
    else:
        tier = None
    if tier is None and not owned:
        return None
    return {"tier": tier, "owned": sorted(owned)}


def _http_json(url: str, timeout: float = 15.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "mudos"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


class XodusProvider(Provider):
    id = "xodus"
    name = "Xbox / Game Pass"
    kind = "store"
    needs_account = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._exe_override: str | None = None
        self._service_proc: asyncio.subprocess.Process | None = None
        self._bridge_server: asyncio.AbstractServer | None = None
        self._bridge_port: int = 0
        self._bridge_key: str = ""
        self._supports_materialize: bool | None = None
        self._login: _HostedLogin | None = None

    @property
    def exe(self) -> str:
        if self._exe_override is not None:
            return self._exe_override
        for candidate in (
            self.ctx.paths.libexec / "bin" / "xodus-cli",
            self.ctx.paths.home / ".local/bin/xodus-cli",
        ):
            if candidate.is_file():
                return str(candidate)
        return shutil.which("xodus-cli") or ""

    @exe.setter
    def exe(self, value: str) -> None:
        self._exe_override = value

    @property
    def service_exe(self) -> str:
        for candidate in (
            self.ctx.paths.libexec / "bin" / "xodus-service",
            self.ctx.paths.home / ".local/bin/xodus-service",
        ):
            if candidate.is_file():
                return str(candidate)
        return shutil.which("xodus-service") or ""

    @property
    def auth_file(self) -> Path:
        d = self.ctx.paths.provider_config(self.id)
        d.mkdir(parents=True, exist_ok=True)
        return d / "auth.json"

    def _auth(self) -> dict[str, Any]:
        try:
            return json.loads(self.auth_file.read_text()) if self.auth_file.is_file() else {}
        except (OSError, ValueError):
            return {}

    def _save_auth(self, data: dict[str, Any]) -> None:
        write_private(self.auth_file, (json.dumps(data, indent=2) + "\n").encode())

    # ---- status ------------------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not self.exe:
            return False, "Not available on this console yet (it needs the Xodus add-on)"
        return True, ""

    async def account(self) -> dict[str, Any] | None:
        data = self._auth()
        if not data or not data.get("signedIn"):
            return None
        return {"name": str(data.get("gamertag") or "Xbox Account")}

    def has_credentials(self) -> bool:
        return bool(self._auth().get("signedIn"))

    # ---- sign in -----------------------------------------------------------
    # xodus-cli has no window of its own: it signs in through Microsoft's
    # Windows sign-in page, hosted by whoever runs it (Nexus protocol 1 on
    # stdio: "NEXUS_AUTH_V1 {json}" lines out, bare JSON lines in). The shell's
    # controller-driven web view hosts the page; this relays between the two.
    # Tokens are exchanged and stored by xodus-cli in the system keyring; only
    # the page's own messages pass through here, and they are never logged.
    async def sign_in_start(self) -> SignIn:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        await self.sign_in_cancel()
        login = _HostedLogin()
        self._login = login
        try:
            first = await login.start(self.exe)
        except ProviderError:
            await login.stop()
            if self._login is login:
                self._login = None
            raise
        login.task = asyncio.create_task(self._relay_login(login))
        return SignIn(method="webview", url=first["url"], session=str(first["session"]),
                      host={"protocol": "nexus-auth-v1", "userAgent": SIGN_IN_USER_AGENT},
                      headers=first["headers"])

    async def sign_in_message(self, message: dict) -> None:
        login = self._login
        if login is None or login.proc is None or login.proc.returncode is not None:
            raise ProviderError("The Xbox sign-in has ended. Start it again.")
        kind = message.get("type") if isinstance(message, dict) else None
        session = message.get("session") if isinstance(message, dict) else None
        if kind not in ("ipc", "closed") or not isinstance(session, int) or isinstance(session, bool):
            raise ProviderError("Unexpected sign-in message.")
        frame: dict[str, Any] = {"type": kind, "session": session}
        if kind == "ipc":
            payload = message.get("payload")
            if not isinstance(payload, str):
                raise ProviderError("Unexpected sign-in message.")
            frame["payload"] = payload
        await login.send(frame)

    async def _relay_login(self, login: _HostedLogin) -> None:
        """Pass xodus-cli's page requests to the shell until it ends."""
        notify = self.ctx.rpc.notify
        while (frame := await login.next_frame()) is not None:
            if self._login is not login:
                return
            kind = frame.get("type")
            log.info("sign-in page: %s (session %s)", kind, frame.get("session"))   # never the contents
            if kind == "open":
                notify("signin.update", {"provider": self.id, "url": str(frame.get("url") or ""),
                                         "session": frame.get("session"),
                                         "headers": frame.get("headers") or {}})
            elif kind == "context":
                notify("signin.host", {"provider": self.id, "op": "context",
                                       "session": frame.get("session"),
                                       "context": str(frame.get("context") or "")})
            elif kind == "close":
                notify("signin.host", {"provider": self.id, "op": "close",
                                       "session": frame.get("session")})
        code = await login.wait()
        if self._login is not login:
            return
        login.result = code
        if code == 0:
            notify("signin.host", {"provider": self.id, "op": "done"})
        else:
            notify("signin.failed", {"provider": self.id, "message": login.failure()})

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        login = self._login
        if login is None:
            raise ProviderError("The Xbox sign-in has ended. Start it again.")
        try:
            code = await asyncio.wait_for(login.wait(), 120)
        except TimeoutError as err:
            raise ProviderError("Xbox sign-in is taking too long. Try again.") from err
        finally:
            if login.task:
                await asyncio.gather(login.task, return_exceptions=True)
        self._login = None
        if code != 0:
            raise ProviderError(login.failure())
        auth = self._auth()
        gamertag = await self._gamertag() or str(auth.get("gamertag") or "") or "Xbox Player"
        self._save_auth({
            "signedIn": True,
            "gamertag": gamertag,
            "market": str(auth.get("market") or _default_market()),
            "productIds": list(auth.get("productIds") or []),
        })

    async def sign_in_cancel(self) -> None:
        login, self._login = self._login, None
        if login is not None:
            await login.stop()

    async def _gamertag(self) -> str:
        """The signed-in account's gamertag, or "" if Xbox can't say right now."""
        try:
            out = await procutil.run([self.exe, "profile", "--json", "--license"], timeout=30)
            return str(json.loads(out.strip().splitlines()[-1]).get("gamertag") or "")
        except (TimeoutError, procutil.CommandError, ValueError, IndexError, AttributeError):
            return ""

    async def sign_out(self) -> None:
        await self.sign_in_cancel()
        if self.exe:
            try:
                await procutil.run([self.exe, "logout"], timeout=30)
            except procutil.CommandError:
                pass
        self.auth_file.unlink(missing_ok=True)

    # ---- catalogue ---------------------------------------------------------
    def _roots(self) -> list[Path]:
        storage = getattr(self.ctx, "storage", None)
        return storage.provider_roots(self.id) if storage else [self.ctx.paths.install_root(self.id)]

    def _installed(self) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for root in self._roots():
            if not root.is_dir():
                continue
            for marker in root.glob(f"*/{MARKER}"):
                if marker.parent.name.startswith("."):
                    continue
                try:
                    info = json.loads(marker.read_text())
                    pid = str(info.get("productId") or marker.parent.name).upper()
                    found[pid] = {
                        "path": str(marker.parent),
                        "entitlement": info.get("entitlement", ""),
                        "title": str(info.get("title") or pid),
                        "exe": str(info.get("exe") or ""),
                        "size": int(info.get("size") or 0),
                    }
                except (OSError, ValueError):
                    pass
        return found

    async def membership(self, market: str) -> dict[str, Any]:
        """The account's Game Pass membership and owned products (OBS-10),
        read with ``xodus-cli library --json`` (read only: it never starts a
        sign-in) at most every MEMBERSHIP_TTL. A failed read (offline, an
        older xodus-cli) uses the last answer while it is under a week old,
        else says the tier is unknown ({"tier": None}), which keeps the full
        PC Game Pass list as before rather than hiding games."""
        auth = self._auth()
        cached = auth.get("membership") if isinstance(auth.get("membership"), dict) else {}
        now = time.time()
        age = now - float(cached.get("checkedAt") or 0)
        if cached and cached.get("market") == market and age < MEMBERSHIP_TTL:
            return cached
        report = None
        if self.exe:
            try:
                out = await procutil.run([self.exe, "library", "--json", "--market", market], timeout=45)
                report = parse_membership(out, now)
            except (TimeoutError, procutil.CommandError, OSError) as err:
                log.info("Game Pass membership check failed: %s", err)
        recent = bool(cached) and cached.get("market") == market and age < MEMBERSHIP_STALE
        if report is None:
            return cached if recent else {"tier": None, "owned": []}
        tier = report["tier"]
        if tier is None and recent:
            tier = cached.get("tier")      # owned games read, membership not: keep the last known
        fresh = {"tier": tier, "owned": report["owned"], "market": market, "checkedAt": now}
        auth = self._auth()
        if auth.get("signedIn"):
            auth["membership"] = fresh
            self._save_auth(auth)
        return fresh

    async def catalogue(self) -> list[dict]:
        auth = self._auth()
        if not auth.get("signedIn"):
            return []
        market = str(auth.get("market") or "US")
        installed = self._installed()
        extra_ids = [str(x).upper() for x in (auth.get("productIds") or [])]
        member = await self.membership(market)
        tier = member.get("tier")
        # Unknown: as before, the whole PC Game Pass + EA Play list.
        gamepass, ea_play, ubisoft_plus = TIER_ACCESS.get(tier, (True, True, True)) if tier else (True, True, True)
        owned = [pid for pid in member.get("owned") or [] if pid not in installed and pid not in extra_ids]

        product_ids = list(dict.fromkeys([*installed.keys(), *extra_ids, *owned]))
        owned_only = set(owned)
        quoted_market = urllib.parse.quote(market)
        sigl_ids: list[str] = []
        sigl_tries = sigl_errors = 0
        lists = TIER_SIGLS.get(tier or "", (GAMEPASS_PC_SIGL, GAMEPASS_PC_FALLBACK_SIGL))
        for sigl_tpl in (lists if gamepass else ()):
            sigl_tries += 1
            try:
                sigl = await asyncio.to_thread(_http_json, sigl_tpl.format(market=quoted_market), 12.0)
                if isinstance(sigl, list):
                    sigl_ids = [
                        str(item["id"]).upper()
                        for item in sigl
                        if isinstance(item, dict) and item.get("id")
                    ]
                    if sigl_ids:
                        break
            except Exception as err:  # noqa: BLE001
                sigl_errors += 1
                log.info("Game Pass PC catalog fetch failed (%s): %s", sigl_tpl, err)
        if gamepass and not sigl_ids and sigl_tries and sigl_errors == sigl_tries:
            # Offline (a boot before Wi-Fi is up): an error keeps the last
            # catalogue and its play times, and the refresh is retried. An
            # installed-only list used to delete every other row (P1-13).
            raise ProviderError("Could not reach the Microsoft Store.")
        if not sigl_ids and gamepass:
            log.info("Game Pass PC catalog unavailable; showing installed/custom titles only")
        elif not gamepass:
            log.info("Game Pass membership %s has no PC games list; showing owned/installed titles", tier)
        pass_ids = set(sigl_ids)
        owned_only.difference_update(pass_ids)
        for pid in sigl_ids:
            if pid not in product_ids:
                product_ids.append(pid)

        batches = [product_ids[i:i + CATALOG_BATCH] for i in range(0, len(product_ids), CATALOG_BATCH)]
        sem = asyncio.Semaphore(CATALOG_CONCURRENCY)

        async def _fetch_batch(batch: list[str]) -> Any:
            async with sem:
                try:
                    return await asyncio.to_thread(
                        _http_json,
                        DISPLAY_CATALOG.format(
                            ids=urllib.parse.quote(",".join(batch)),
                            market=quoted_market,
                        ),
                        15.0,
                    )
                except Exception as err:  # noqa: BLE001
                    log.debug("Microsoft displaycatalog batch failed: %s", err)
                    return None

        batch_results = await asyncio.gather(*(_fetch_batch(b) for b in batches)) if batches else []
        if batches and all(r is None for r in batch_results):
            raise ProviderError("Could not reach the Microsoft Store.")

        entries: list[dict] = []
        seen: set[str] = set()
        show_unsupported = bool(auth.get("showUnsupported"))
        for data in batch_results:
            for prod in (data or {}).get("Products") or []:
                entry = _parse_ms_product(prod, installed, market)
                if not entry or entry["key"] in seen:
                    continue
                if not show_unsupported and not entry["installed"] and (entry.get("extra") or {}).get("unsupported"):
                    continue
                # Owned (not Game Pass) products: games only, not their add-ons.
                if entry["key"] in owned_only and str(prod.get("ProductType") or "Game") != "Game":
                    continue
                # A Game Pass title outside the membership: EA Play titles need
                # EA Play (Ultimate, PC Game Pass), Ubisoft+ Classics Ultimate.
                partner = (entry.get("extra") or {}).get("partnerLauncher")
                if not entry["installed"] and entry["key"] not in owned_only and entry["key"] not in extra_ids and (
                        partner == EA and not ea_play or partner == UBISOFT and not ubisoft_plus):
                    continue
                pid = entry["key"]
                if pid in member.get("owned", []):
                    entry.setdefault("extra", {})["owned"] = True
                elif pid in pass_ids or installed.get(pid, {}).get("entitlement") == "gamepass":
                    entry["extra"]["entitlement"] = "gamepass"
                seen.add(entry["key"])
                entries.append(entry)

        # Ensure any locally installed Xodus games still appear even offline
        for pid, inst in installed.items():
            if pid not in seen:
                entries.append({
                    "key": pid,
                    "title": inst["title"],
                    "platform": "windows",
                    "installed": True,
                    "install_path": inst["path"],
                    "install_size": inst["size"],
                    "download_size": inst["size"],
                    "art": {},
                    "extra": {
                        "productId": pid,
                        "market": market,
                        "exe": inst.get("exe", ""),
                        "entitlement": inst.get("entitlement", ""),
                        "designation": "GDK / MSIXVC",
                        "source": "Xbox / Game Pass",
                    },
                })
        return _dedupe_entries(entries)

    # ---- lifecycle ---------------------------------------------------------
    async def install(self, game: dict, job: Job, install_root=None) -> None:
        if not self.exe:
            raise ProviderError("xodus-cli is not installed")
        extra = game.get("extra") or {}
        if extra.get("unsupported"):
            raise ProviderError(extra["unsupported"])
        if partner := extra.get("partnerLauncher"):
            raise ProviderError(f"Install this game through {CLIENTS[partner][0]} from Accounts.")
        pid = str(extra.get("productId") or game["key"])
        market = str(extra.get("market") or self._auth().get("market") or "US")
        source_id = str(extra.get("contentId") or "").strip()
        if not source_id:
            source_id = await asyncio.to_thread(
                _resolve_pc_content_id,
                pid,
                list(extra.get("bundledIds") or []),
                market,
            ) or ""
        if not source_id:
            raise ProviderError(
                f"{game['title']} does not have a downloadable Windows PC (MSIXVC) package — "
                "it may require Battle.net, EA App, or Ubisoft Connect."
            )
        base = Path(install_root) if install_root else self.ctx.paths.install_root(self.id)
        target = base / pid
        # One that is installed (marker) is never taken away by a failed reinstall.
        installed = (target / MARKER).exists()
        try:
            await self._download(game, job, target, source_id, pid, market, extra)
        except BaseException as err:
            # Paused, moved aside or the console stopping: what arrived stays,
            # as the job is still in Downloads. Failed or cancelled: it goes.
            if not installed and not resumes(err, job):
                await asyncio.to_thread(remove_partial, base, target)
            raise

    async def _download(self, game: dict, job: Job, target: Path, source_id: str, pid: str, market: str,
                        extra: dict) -> None:
        target.mkdir(parents=True, exist_ok=True)
        # Ensure Proton-XO (Nexus Runtime) is installed once before streaming the first Xbox game
        if hasattr(self.ctx, "runners") and not any(r["source"] == "proton-xo" for r in self.ctx.runners.discover()):
            try:
                await self.ctx.runners.ensure_family("proton-xo", job)
            except Exception as err:  # noqa: BLE001
                log.warning("Auto-download of Proton-XO failed (can install manually in Settings): %s", err)
        job.update(stage="Streaming & decrypting MSIXVC", progress=-1, force=True)

        tail: list[str] = []

        def on_line(line: str) -> None:
            tail.append(line)
            if len(tail) > 12:
                del tail[:-12]
            if fields := _parse_nexus_progress(line):
                job.update(**fields)
            elif m := PROGRESS_RE.search(line):
                pct = min(1.0, float(m.group(1)) / 100.0)
                job.update(stage="Downloading & decrypting", progress=pct)

        for n in range(len(netretry.PAUSES) + 1):
            try:
                await procutil.stream(
                    [self.exe, "streaming", source_id, str(target), "--parallel", "4", "--market", market,
                     "--progress-json"],
                    on_line,
                )
                break
            except procutil.CommandError as err:
                # P18: a timed-out Xbox request (xbox-user-timeout) on a
                # lossy connection usually succeeds a little later.
                if n == len(netretry.PAUSES) or not netretry.transient(err.output or str(err)):
                    raise
                pause = netretry.PAUSES[n]
                log.info("xodus %s: network fault, trying again in %ss: %s", pid, int(pause), str(err)[-200:])
                job.update(stage=netretry.retry_stage(n + 1, pause), progress=-1, force=True)
                await asyncio.sleep(pause)
        # xodus-cli streaming returns exit code 0 even when license/space checks abort early;
        # only a completed download renames .xodus-streaming-tmp.msixvc -> .xodus-streaming.msixvc.
        if not (target / ".xodus-streaming.msixvc").is_file():
            detail = " ".join(tail[-3:]).strip()
            raise ProviderError(
                f"Xodus download did not complete ({detail})" if detail
                else "Xodus could not obtain a license or download this title. Check your Xbox sign-in and Game Pass region."
            )
        # Detect primary game executable inside extracted GDK package
        # Both walk the whole game (50-150 GB, maybe on a card): off the loop (P2-32).
        exe_rel = await asyncio.to_thread(_find_gdk_exe, target)
        size_bytes = await asyncio.to_thread(_dir_bytes, target)
        marker = target / MARKER
        marker.write_text(json.dumps({
            "productId": pid,
            "entitlement": extra.get("entitlement", ""),
            "title": game["title"],
            "market": market,
            "exe": exe_rel,
            "size": size_bytes,
        }, indent=2) + "\n")
        # Persist install_path & exe immediately so instant Play/Uninstall after Install never
        # races the background Microsoft DisplayCatalog refresh (which takes several seconds).
        updated_extra = dict(extra)
        if exe_rel:
            updated_extra["exe"] = exe_rel
        self.ctx.db.conn.execute(
            "UPDATE games SET installed=1, install_path=?, install_size=?, extra=? WHERE id=?",
            (str(target), size_bytes, json.dumps(updated_extra), game["id"]),
        )
        self.ctx.db.conn.commit()

    async def discard_partial(self, game: dict) -> None:
        pid = str((game.get("extra") or {}).get("productId") or game["key"])
        for root in self._roots():
            if not (root / pid / MARKER).exists():
                await asyncio.to_thread(remove_partial, root, root / pid)

    async def uninstall(self, game: dict) -> None:
        raw_path = str(game.get("install_path") or "").strip()
        if not raw_path:
            pid = str((game.get("extra") or {}).get("productId") or game["key"]).upper()
            raw_path = str((self._installed().get(pid) or {}).get("path") or "").strip()
        if raw_path and Path(raw_path).is_dir():
            await asyncio.to_thread(shutil.rmtree, raw_path, True)

    async def _ensure_bridge(self, sock_path: Path) -> tuple[int, str]:
        """Start an authenticated loopback TCP → Unix-socket bridge for xgameruntime.dll."""
        if self._bridge_server and self._bridge_server.is_serving() and self._bridge_port:
            return self._bridge_port, self._bridge_key

        key = secrets.token_hex(32)
        expected = key.encode("ascii")

        async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            up_writer: asyncio.StreamWriter | None = None
            try:
                supplied = await asyncio.wait_for(reader.readexactly(len(expected)), timeout=10.0)
                if not hmac.compare_digest(supplied, expected):
                    return
                up_reader, up_writer = await asyncio.open_unix_connection(str(sock_path))

                async def pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
                    try:
                        while chunk := await src.read(65536):
                            dst.write(chunk)
                            await dst.drain()
                    except (OSError, asyncio.CancelledError):
                        pass
                    finally:
                        try:
                            dst.write_eof()
                        except (OSError, RuntimeError):
                            pass

                await asyncio.gather(pump(reader, up_writer), pump(up_reader, writer))
            except (TimeoutError, OSError, asyncio.IncompleteReadError, asyncio.CancelledError):
                pass
            finally:
                for w in (up_writer, writer):
                    if w is not None:
                        try:
                            w.close()
                            await w.wait_closed()
                        except OSError:
                            pass

        srv = await asyncio.start_server(handle_client, "127.0.0.1", 0)
        sock = srv.sockets[0]
        self._bridge_server = srv
        self._bridge_port = int(sock.getsockname()[1])
        self._bridge_key = key
        return self._bridge_port, self._bridge_key

    async def _ensure_service(self) -> tuple[Path, int, str]:
        sock_path = self.ctx.paths.runtime / "xodus.sock"
        if not self.service_exe:
            return sock_path, 0, ""
        already_live = False
        if self._service_proc and self._service_proc.returncode is None and sock_path.exists():
            already_live = True
        elif sock_path.exists():
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.5)
                    probe.connect(str(sock_path))
                already_live = True
            except OSError:
                sock_path.unlink(missing_ok=True)
        if not already_live:
            try:
                self._service_proc = await asyncio.create_subprocess_exec(
                    self.service_exe,
                    env={**os.environ, "XDG_RUNTIME_DIR": str(self.ctx.paths.runtime)},
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                for _ in range(30):
                    if sock_path.exists():
                        try:
                            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                                probe.settimeout(0.2)
                                probe.connect(str(sock_path))
                            break
                        except OSError:
                            pass
                    await asyncio.sleep(0.1)
            except OSError as err:
                log.warning("could not start xodus-service: %s", err)
                return sock_path, 0, ""
        try:
            port, key = await self._ensure_bridge(sock_path)
            return sock_path, port, key
        except OSError as err:
            log.warning("could not start xodus TCP bridge: %s", err)
            return sock_path, 0, ""

    async def _has_materialize_chain(self) -> bool:
        if self._supports_materialize is not None:
            return self._supports_materialize
        try:
            out = await procutil.run([self.exe, "run", "--help"], timeout=5)
            self._supports_materialize = "--materialize-chain" in out
        except (OSError, procutil.CommandError):
            self._supports_materialize = False
        return self._supports_materialize

    async def launch(self, game: dict) -> LaunchSpec:
        if not self.exe:
            raise ProviderError("xodus-cli is not installed")
        pid_key = str((game.get("extra") or {}).get("productId") or game["key"]).upper()
        raw_path = str(game.get("install_path") or "").strip()
        if not raw_path:
            raw_path = str((self._installed().get(pid_key) or {}).get("path") or "").strip()
        if not raw_path or not Path(raw_path).is_dir():
            raise ProviderError(f"{game['title']} is not installed")
        install_path = Path(raw_path)
        acct = await self.account()
        if not acct:
            raise ProviderError(
                "Xbox / Game Pass is not signed in (or your desktop keyring is locked). "
                "Sign in to Xbox / Game Pass in Settings › Accounts and try again."
            )
        extra = game.get("extra") or {}
        market = str(extra.get("market") or self._auth().get("market") or "US")
        gamepass = (game.get("entitlement") or extra.get("entitlement")) == "gamepass" and not extra.get("owned")
        if gamepass:
            member = await self.membership(market)
            if pid_key in member.get("owned", []):
                gamepass = False
            elif member.get("tier") in ("none", "console"):
                raise ProviderError("Your PC Game Pass subscription appears inactive or expired. "
                                    "Check your Xbox account and renew Game Pass or buy the game.")
        sock_path, bridge_port, bridge_key = await self._ensure_service()

        # Prefer Proton-XO (Nexus Runtime) when installed, else user's chosen/default Proton
        proton_path = ""
        if hasattr(self.ctx, "runners"):
            opts = self.ctx.runners.game_options(game["id"])
            if opts.get("proton"):
                r = self.ctx.runners.find_runner(opts["proton"])
                if r:
                    proton_path = r["path"]
            if not proton_path:
                xo = next((r for r in self.ctx.runners.discover() if r["source"] == "proton-xo"), None)
                if xo:
                    proton_path = xo["path"]
                elif eff := self.ctx.runners.default_runner():
                    proton_path = eff["path"]
        if not proton_path:
            proton_path = windows.proton_path(self.ctx.paths.home)

        pid = str((game.get("extra") or {}).get("productId") or game["key"])
        explicit_exe = str((game.get("extra") or {}).get("xodusExe") or "")
        detected_exe = await asyncio.to_thread(_find_gdk_exe, install_path) or str((game.get("extra") or {}).get("exe") or "")
        prefix = windows.prefix_for(self.ctx.paths.games, self.id, pid)
        env = await windows.umu_env("xbox", pid, prefix)
        env["PROTONPATH"] = proton_path
        env["XODUS_SOCKET"] = str(sock_path)
        env["XODUS_SAVE_SYNC"] = "1"
        if bridge_port and bridge_key:
            env["XODUS_BRIDGE_PORT"] = str(bridge_port)
            env["XODUS_BRIDGE_KEY"] = bridge_key

        # Use Proton's own session script when present (initializes DXVK, VKD3D,
        # xgameruntime.dll, and waits for wineserver before xodus-cli tears down
        # the decrypted launch view); fall back to raw wine binary otherwise.
        proton_script = Path(proton_path) / "proton" if proton_path else Path()
        if proton_path and proton_script.is_file():
            wine_runner = str(_write_proton_wrapper(self.ctx.paths.runtime, self.ctx.paths.home, pid, Path(proton_path), prefix))
            # Proton session manages its own DLL overrides (DXVK, VKD3D, xgameruntime)
            env.pop("WINEDLLOVERRIDES", None)
        else:
            wine_runner = _resolve_wine_bin(proton_path)
            if not wine_runner:
                raise ProviderError(
                    "No Wine / Proton binary found for Xodus. Install Proton-XO (Nexus Runtime) in Settings → Proton & Compatibility Tools."
                )
            env["WINEDLLOVERRIDES"] = "xgameruntime=n,b"

        argv = [self.exe, "run", str(install_path), wine_runner, "--market", market]
        has_mat = await self._has_materialize_chain()
        if has_mat:
            argv.append("--materialize-chain")
        chosen_exe = explicit_exe or (detected_exe if has_mat else "")
        if chosen_exe:
            argv += ["--exe", chosen_exe.replace("/", "\\")]
        # Quit (B9): the game asked to close as Windows would (taskkill
        # without /F: WM_CLOSE), so xgameruntime drains its cloud save
        # uploads at exit; xodus-cli is left to finish after it.
        close = None
        exe_name = Path((explicit_exe or detected_exe).replace("\\", "/")).name
        wine = Path(proton_path) / "files" / "bin" / "wine" if proton_path else None
        if exe_name and wine and wine.is_file():
            close = {"argv": [str(wine), "taskkill", "/IM", exe_name], "env": {"WINEPREFIX": str(prefix / "pfx")}}
        access = ("Check that Game Pass is active and still includes this game on PC. "
                  "Renew Game Pass or buy the game if needed." if gamepass else
                  "Check that you own this game or have an active Game Pass subscription that includes it.")
        reasons = (
            (r"(?i)no valid offline licen[cs]e|could not connect to microsoft",
             "Connect to the internet so Xbox can check the game license."),
            (r"(?i)(?:token|ticket).*(?:expired|invalid|failed)|(?:failed|invalid|expired).*(?:token|ticket)"
             r"|unauthori[zs]ed|\b401\b", "Sign in to Xbox again in Accounts. " + access),
            (r"(?i)not entitled|entitlement|subscription|did not grant a licen[cs]e|no (?:valid )?licen[cs]e"
             r"|licen[cs]e.*(?:failed|expired|denied|missing)|failed.*licen[cs]e|0x803f8001|0x803f900a", access),
        )
        if gamepass:
            reasons += ((r"(?i)(?:exit (?:code|status)[:= ]+|status=)1\b", access),)

        async def explain_failure(lines: list[str]) -> str:
            # The launcher passes the journal but no exit status. A silent
            # xodus-cli license refusal exits 1 before starting Proton.
            proc = getattr(getattr(self.ctx, "launcher", None), "_proc", None)
            if not lines and getattr(proc, "returncode", None) == 1:
                if not await self.account():
                    return ("Xbox / Game Pass is not signed in (or your desktop keyring is locked). "
                            "Sign in to Xbox / Game Pass in Settings › Accounts and try again.")
                return ("Xbox refused to launch this game (exit code 1). "
                        "Check that your Game Pass subscription is active or that your account owns this title on PC.")
            return ""

        return LaunchSpec(argv=argv, env=env, cwd=str(install_path), quit_keeps=(Path(self.exe).name[:15],),
                          close_request=close, pointer_windows=POINTER_WINDOWS, failure_reasons=reasons,
                          explain_failure=explain_failure)


# Nexus Runtime's cloud save conflict modal blocks the game and cannot be
# navigated with a gamepad alone.
POINTER_WINDOWS = (r"^Nexus - Cloud saves$",)


def _merge_entry_metadata(keep: dict[str, Any], drop: dict[str, Any]) -> None:
    """Fill missing art and preserve owned=True when collapsing duplicate SKUs."""
    k_art = keep.setdefault("art", {})
    d_art = drop.get("art") or {}
    for field in ("cover", "hero", "landscape"):
        if not k_art.get(field) and d_art.get(field):
            k_art[field] = d_art[field]
    if (drop.get("extra") or {}).get("owned"):
        keep.setdefault("extra", {})["owned"] = True


def _dedupe_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicate Xodus GDK Bundle / SKU entries for the same title."""
    by_key = {e["key"]: e for e in entries}
    dropped: set[str] = set()

    # Pass 1: drop uninstalled GDK Bundles whose bundled child is present under the same title.
    for entry in entries:
        if entry["installed"]:
            continue
        extra = entry.get("extra") or {}
        if extra.get("designation") != "GDK Bundle":
            continue
        title_key = partner_title(entry.get("title") or "")
        for bid in extra.get("bundledIds") or []:
            child = by_key.get(str(bid).upper())
            if child and child["key"] != entry["key"] and partner_title(child.get("title") or "") == title_key:
                _merge_entry_metadata(child, entry)
                dropped.add(entry["key"])
                break

    remaining = [e for e in entries if e["key"] not in dropped]

    # Pass 2: collapse remaining same-title SKU duplicates (never drop an installed copy).
    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in remaining:
        title_key = partner_title(entry.get("title") or "")
        if title_key:
            groups.setdefault(title_key, []).append(entry)

    def rank(e: dict[str, Any]) -> tuple[bool, bool, bool, bool]:
        ex = e.get("extra") or {}
        return (
            bool(e.get("installed")),
            bool(ex.get("partnerLauncher")),
            bool(ex.get("contentId")),
            bool((e.get("art") or {}).get("cover")),
        )

    final_dropped: set[str] = set()
    for group in groups.values():
        if len(group) <= 1 or sum(1 for e in group if e.get("installed")) > 1:
            continue
        best = max(group, key=rank)
        for other in group:
            if other["key"] == best["key"]:
                continue
            _merge_entry_metadata(best, other)
            final_dropped.add(other["key"])

    return [e for e in remaining if e["key"] not in final_dropped]


def _partner_launcher(prod: dict, loc: dict) -> str:
    """Identify a publisher client for a PC catalogue entry without a package."""
    publisher = str(loc.get("PublisherName") or (prod.get("Properties") or {}).get("PublisherName") or "").strip().casefold()
    if re.match(r"^(electronic arts|ea\b)", publisher):
        return EA
    if publisher.startswith("ubisoft"):
        return UBISOFT
    if publisher.startswith(("activision", "blizzard")):
        return BATTLE_NET
    # Some listings name their PC launcher in localized requirements/copy,
    # even when the publisher field is empty or says Xbox Game Studios.
    text = " ".join(str(loc.get(key) or "") for key in
                    ("ShortDescription", "ProductDescription", "AdditionalInformation")).casefold()
    launchers = [key for key, pattern in ((EA, r"\bea (?:app|play)\b"), (UBISOFT, r"\bubisoft connect\b|\bubisoft\+"),
                                         (BATTLE_NET, r"\bbattle\.net\b")) if re.search(pattern, text)]
    return launchers[0] if len(launchers) == 1 else ""


def _parse_ms_product(prod: dict[str, Any], installed: dict[str, dict], market: str) -> dict[str, Any] | None:
    if not isinstance(prod, dict):
        return None
    pid = str(prod.get("ProductId") or "").upper()
    if not pid:
        return None
    loc = (prod.get("LocalizedProperties") or [{}])[0] or {}
    title = str(loc.get("ProductTitle") or "").strip()
    if not title:
        return None
    desc = str(loc.get("ShortDescription") or loc.get("ProductDescription") or "").strip()

    # Check package family / GDK vs legacy UWP vs external launcher / bundle
    skus = prod.get("DisplaySkuAvailabilities") or []
    pc_pkg_formats: list[str] = []
    pc_msixvc_cid = ""
    pc_msixvc_size = 0
    any_size = 0
    bundled_ids: list[str] = []
    for sku_wrap in skus:
        sku = (sku_wrap or {}).get("Sku") or {}
        props = sku.get("Properties") or {}
        for b in props.get("BundledSkus") or []:
            bid = str((b or {}).get("BigId") or "").upper()
            if bid and bid not in bundled_ids:
                bundled_ids.append(bid)
        for pkg in props.get("Packages") or []:
            fmt = str(pkg.get("PackageFormat") or "").upper()
            sz = int(pkg.get("MaxDownloadSizeInBytes") or 0)
            any_size = max(any_size, sz)
            plats = [str((pd or {}).get("PlatformName") or "") for pd in pkg.get("PlatformDependencies") or []]
            is_pc = "Windows.Desktop" in plats or (not plats and ("MSIXVC" in fmt or "XVC" not in fmt))
            if is_pc and fmt:
                pc_pkg_formats.append(fmt)
            if is_pc and ("MSIXVC" in fmt or "XVC" in fmt):
                cid = str(pkg.get("ContentId") or "").strip()
                if cid and not pc_msixvc_cid:
                    pc_msixvc_cid = cid
                pc_msixvc_size = max(pc_msixvc_size, sz)
    has_msixvc = bool(pc_msixvc_cid) or any("XVC" in f for f in pc_pkg_formats)
    legacy_uwp = bool(pc_pkg_formats) and not has_msixvc
    external_launcher = not pc_pkg_formats and not bundled_ids and pid not in installed
    size_bytes = pc_msixvc_size or any_size

    art: dict[str, str] = {}
    for img in loc.get("Images") or []:
        purpose = str((img or {}).get("ImagePurpose") or "")
        uri = str((img or {}).get("Uri") or "")
        if not uri:
            continue
        if uri.startswith("//"):
            uri = "https:" + uri
        if purpose in ("Poster", "BoxArt") and "cover" not in art:
            art["cover"] = uri
        elif purpose in ("SuperHeroArt", "TitledHeroArt", "BrandedKeyArt") and "hero" not in art:
            art["hero"] = uri
            art.setdefault("landscape", uri)

    inst = installed.get(pid)
    if external_launcher:
        designation = "External Launcher"
    elif legacy_uwp:
        designation = "Legacy UWP"
    elif bundled_ids and not has_msixvc:
        designation = "GDK Bundle"
    else:
        designation = "GDK / MSIXVC"

    extra: dict[str, Any] = {
        "productId": pid,
        "market": market,
        "description": desc,
        "source": "Xbox / Game Pass",
        "designation": designation,
    }
    if pc_msixvc_cid:
        extra["contentId"] = pc_msixvc_cid
    if bundled_ids:
        extra["bundledIds"] = bundled_ids
    if inst and inst.get("exe"):
        extra["exe"] = inst["exe"]
    if legacy_uwp:
        extra["unsupported"] = "Legacy pre-GDK UWP title — upstream Xodus currently supports modern GDK / MSIXVC packages only."
    elif external_launcher and not inst:
        if partner := _partner_launcher(prod, loc):
            extra["partnerLauncher"] = partner
            extra["designation"] = CLIENTS[partner][0]
        else:
            extra["unsupported"] = (
                "Check the Game Pass listing for this game's PC launcher. "
                "Open Battle.net, EA app or Ubisoft Connect from Accounts to check access and install it."
            )

    return {
        "key": pid,
        "title": title,
        "platform": "windows",
        "installed": inst is not None,
        "install_path": inst["path"] if inst else "",
        "install_size": inst["size"] if inst else 0,
        "download_size": size_bytes,
        "art": art,
        "extra": extra,
    }


def _parse_nexus_progress(line: str) -> dict[str, Any] | None:
    """Parse ``NEXUS_PROGRESS <json>`` (or raw JSON) progress lines from xodus-cli."""
    text = line.strip()
    if text.startswith("NEXUS_PROGRESS "):
        text = text[len("NEXUS_PROGRESS "):].strip()
    if not text.startswith("{"):
        return None
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None

    def _num(*keys: str) -> float | None:
        for k in keys:
            v = obj.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return float(v)
        return None

    downloaded = _num("downloaded", "downloadedBytes", "downloaded_bytes", "completedBytes", "writtenBytes", "bytes")
    if downloaded is None and (obj.get("networkBytes") is not None or obj.get("reusedBytes") is not None):
        net = obj.get("networkBytes")
        reused = obj.get("reusedBytes")
        downloaded = float((net if isinstance(net, (int, float)) and not isinstance(net, bool) else 0)
                           + (reused if isinstance(reused, (int, float)) and not isinstance(reused, bool) else 0))
    total = _num("total", "totalBytes", "total_bytes")
    rate = _num("rate", "bytesPerSec", "bytesPerSecond", "bytes_per_sec", "bytes_per_second")
    pct = _num("percent")
    raw_stage = str(obj.get("stage") or obj.get("phase") or "").strip().lower()
    if downloaded is None and total is None and rate is None and pct is None and not raw_stage:
        return None

    stage_map = {
        "initializing": "Preparing",
        "downloading": "Downloading & decrypting",
        "finalizing": "Finalizing",
    }
    fields: dict[str, Any] = {"stage": stage_map.get(raw_stage, "Downloading & decrypting")}
    if downloaded is not None and downloaded >= 0:
        fields["downloaded"] = int(downloaded)
    if total is not None and total > 0:
        fields["total"] = int(total)
    if rate is not None and rate >= 0:
        fields["rate"] = rate
    if pct is not None:
        fields["progress"] = min(1.0, max(0.0, pct / 100.0))
    elif total is not None and total > 0 and downloaded is not None and downloaded >= 0:
        fields["progress"] = min(1.0, downloaded / total)
    return fields


def _find_gdk_exe(folder: Path) -> str:
    """Read the primary PC executable from MicrosoftGame.config (case-insensitive)."""
    cfg: Path | None = None
    try:
        for child in folder.iterdir():
            if child.is_file() and child.name.lower() == "microsoftgame.config":
                cfg = child
                break
    except OSError:
        cfg = None
    if cfg and cfg.is_file():
        try:
            text = cfg.read_text(errors="replace")
            # Strip XML comments so commented-out example <Executable> tags are ignored
            text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
            if m := re.search(r'<Executable\b[^>]*\bName="([^"]+\.exe)"', text, re.IGNORECASE):
                return m.group(1)
        except OSError:
            pass
    for exe in sorted(folder.rglob("*.exe")):
        low = exe.name.lower()
        if any(skip in low for skip in ("unins", "crash", "redist", "vc_redist", "directx", "helper")):
            continue
        return str(exe.relative_to(folder))
    return ""


def _resolve_pc_content_id(pid: str, bundled_ids: list[str], market: str) -> str:
    """Resolve a Microsoft Store BigId (or bundle's child BigIds) to a Windows.Desktop MSIXVC ContentId UUID."""
    to_check = list(dict.fromkeys([pid, *bundled_ids]))
    visited: set[str] = set()
    for depth in range(2):
        batch = [x for x in to_check if x and x not in visited]
        if not batch:
            break
        visited.update(batch)
        next_ids: list[str] = []
        try:
            data = _http_json(
                DISPLAY_CATALOG.format(
                    ids=urllib.parse.quote(",".join(batch[:CATALOG_BATCH])),
                    market=urllib.parse.quote(market),
                ),
                15.0,
            )
        except Exception as err:  # noqa: BLE001
            log.warning("DisplayCatalog ContentId lookup failed for %s: %s", batch, err)
            break
        for prod in (data or {}).get("Products") or []:
            for sa in prod.get("DisplaySkuAvailabilities") or []:
                props = ((sa or {}).get("Sku") or {}).get("Properties") or {}
                for pkg in props.get("Packages") or []:
                    fmt = str(pkg.get("PackageFormat") or "").upper()
                    plats = [str((pd or {}).get("PlatformName") or "") for pd in pkg.get("PlatformDependencies") or []]
                    if ("Windows.Desktop" in plats) and ("MSIXVC" in fmt or "XVC" in fmt):
                        cid = str(pkg.get("ContentId") or "").strip()
                        if cid:
                            return cid
                for b in props.get("BundledSkus") or []:
                    bid = str((b or {}).get("BigId") or "").upper()
                    if bid and bid not in visited:
                        next_ids.append(bid)
        to_check = next_ids
    return ""


def _write_proton_wrapper(runtime_dir: Path, home: Path, pid: str, proton_dir: Path, prefix: Path) -> Path:
    """Create a Proton session launch wrapper for ``xodus-cli run <source> <wrapper>``.

    Runs the game through ``<proton_dir>/proton run`` so DXVK, VKD3D-Proton, and
    ``xgameruntime.dll`` initialize properly inside the managed prefix, then waits
    on ``wineserver -w`` so ``xodus-cli`` keeps the decrypted launch view alive.
    """
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", pid)
    scripts = runtime_dir / "mudos" / "xodus-launchers"
    scripts.mkdir(parents=True, exist_ok=True)
    wrapper = scripts / f"{safe}.sh"
    proton_py = proton_dir / "proton"
    wineserver = proton_dir / "files" / "bin" / "wineserver"
    steam_root = home / ".local" / "share" / "Steam"
    body = "\n".join([
        "#!/bin/sh",
        "unset WINEPREFIX",
        f"export STEAM_COMPAT_DATA_PATH={shlex.quote(str(prefix))}",
        f"export STEAM_COMPAT_CLIENT_INSTALL_PATH={shlex.quote(str(steam_root))}",
        "export UMU_ID='xodus-nexus'",
        "export UMU_USE_STEAM='0'",
        "export PYTHONDONTWRITEBYTECODE='1'",
        'case "${1:-}" in',
        '  /*)',
        '    mudos_xodus_cmd="Z:$1"',
        '    shift',
        '    set -- "$mudos_xodus_cmd" "$@"',
        '    ;;',
        'esac',
        f"if [ ! -x {shlex.quote(str(wineserver))} ]; then",
        f"  exec {shlex.quote(str(proton_py))} run \"$@\"",
        "fi",
        "launch_status=0",
        f"{shlex.quote(str(proton_py))} run \"$@\" || launch_status=$?",
        f"WINEPREFIX={shlex.quote(str(prefix / 'pfx'))} {shlex.quote(str(wineserver))} -w || true",
        'exit "$launch_status"',
        "",
    ])
    wrapper.write_text(body)
    wrapper.chmod(0o700)
    return wrapper


def _resolve_wine_bin(proton_path: str) -> str:
    """Resolve an executable ``wine`` binary for ``xodus-cli run <source> <wine>``."""
    if proton_path:
        p = Path(proton_path)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        if p.is_dir():
            for rel in ("files/bin/wine", "files/bin/wine64", "dist/bin/wine", "dist/bin/wine64"):
                cand = p / rel
                if cand.is_file() and os.access(cand, os.X_OK):
                    return str(cand)
    return shutil.which("wine") or shutil.which("wine64") or ""


def _dir_bytes(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total
