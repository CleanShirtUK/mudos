"""Epic Games Store, through legendary. Games run directly (no Epic launcher).

Sign-in happens once in the controller web view: Epic's login page ends on an
API redirect whose body holds an authorization code, which legendary exchanges
for a refresh token kept in its own config directory.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import procutil
from . import windows
from .base import NEVER, LaunchSpec, Provider, ProviderError, SignIn

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger("mudosd.epic")

CLIENT_ID = "34a02cf8f4414e29b15921876da36f9a"  # legendary's (the launcher's) public client id
LOGIN_URL = ("https://www.epicgames.com/id/login?redirectUrl="
             "https%3A%2F%2Fwww.epicgames.com%2Fid%2Fapi%2Fredirect%3FclientId%3D"
             + CLIENT_ID + "%26responseType%3Dcode")
CAPTURE = r"epicgames\.com/id/api/redirect"
CODE = re.compile(r'"authorizationCode"\s*:\s*"([^"]+)"')
ACCOUNT_TTL = 60.0
EXCHANGE_API = "https://account-public-service-prod03.ol.epicgames.com/account/api/oauth/exchange"
WEB_EXCHANGE = "https://www.epicgames.com/id/exchange?exchangeCode={code}&redirectUrl={url}"


EXPIRED = "Epic sign-in has expired; sign in again."
UNREACHABLE = "Can't reach Epic Games. Check the internet connection, then try again. You are still signed in."
UNCHECKED = "Epic's sign-in could not be checked. Try again in a moment."


def login_problem(output: str) -> str:
    """Why legendary could not sign in, "" if that was not it. Its last line
    ("Login failed, cannot continue!") is the same for a network that is down
    and an account Epic refused; the line before says which. Only the refusal
    is final: legendary deletes its saved sign-in then, so it cannot be asked
    twice, as gogdl can."""
    if "Stored credentials are no longer valid" in output:
        return EXPIRED
    if "HTTP request for login failed" in output:
        return UNREACHABLE
    return UNCHECKED if re.search(r"\bERROR: Log ?in failed!?", output) else ""


class EpicProvider(Provider):
    id = "epic"
    name = "Epic Games"
    kind = "store"
    needs_account = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._exe_override: str | None = None
        self._account: tuple[float, dict | None] = (NEVER, None)

    @property
    def exe(self) -> str:
        if self._exe_override is not None:
            return self._exe_override
        bundled = self.ctx.paths.libexec / "bin" / "legendary"
        if bundled.exists():
            return str(bundled)
        return shutil.which("legendary") or ""

    @exe.setter
    def exe(self, value: str) -> None:
        self._exe_override = value

    def _env(self) -> dict[str, str]:
        config = self.ctx.paths.provider_config(self.id)
        config.mkdir(parents=True, exist_ok=True)
        return {"LEGENDARY_CONFIG_PATH": str(config)}

    async def _run(self, *args: str, timeout: float = 300, input: bytes | None = None,
                   env: dict[str, str] | None = None, said: list[str] | None = None) -> str:
        try:
            return await procutil.run([self.exe, *args], env={**self._env(), **(env or {})},
                                      input=input, timeout=timeout, said=said)
        except procutil.CommandError as err:
            problem = login_problem(err.output) if args[0] != "auth" else ""
            raise ProviderError(problem or _last_error(err.output) or str(err)) from err

    async def _stream(self, *args: str, on_line) -> None:
        """An install or update, its progress line by line."""
        try:
            await procutil.stream([self.exe, *args], on_line, env=self._env())
        except procutil.CommandError as err:
            if problem := login_problem(err.output):
                raise ProviderError(problem) from err
            raise

    async def _json(self, *args: str, timeout: float = 300) -> Any:
        out = await self._run(*args, timeout=timeout)
        try:
            return json.loads(out)
        except ValueError as err:
            raise ProviderError(f"legendary returned something unexpected for {args[0]}") from err

    # ---- status ------------------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not self.exe:
            return False, "legendary is not installed"
        return True, ""

    async def account(self) -> dict | None:
        stamp, cached = self._account
        if time.monotonic() - stamp < ACCOUNT_TTL:
            return cached
        try:
            status = await self._json("status", "--offline", "--json", timeout=60)
        except ProviderError as err:
            log.warning("status failed: %s", err)
            return cached
        name = status.get("account") if isinstance(status, dict) else None
        account = {"name": name} if name and name != "<not logged in>" else None
        self._account = (time.monotonic(), account)
        return account

    def has_credentials(self) -> bool:
        # legendary deletes it when Epic refuses the sign-in in it, never offline.
        return (self.ctx.paths.provider_config(self.id) / "user.json").is_file()

    # ---- sign in -----------------------------------------------------------
    async def sign_in_start(self) -> SignIn:
        return SignIn(method="webview", url=LOGIN_URL, capture=CAPTURE)

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        match = CODE.search(captured)
        if match:
            code = match.group(1)
        else:
            raw = captured.strip().strip('"').strip("'")
            if re.fullmatch(r"[0-9a-fA-F]{16,64}", raw):
                code = raw
            else:
                raise ProviderError("Epic did not return a sign-in code. Please try again.")
        # The code goes to legendary's own prompt on stdin, never on its
        # command line (/proc/*/cmdline, ps, diagnostics; P2-7). BROWSER=true
        # keeps that prompt from opening a browser window.
        await self._run("auth", "--disable-webview", input=(code + "\n").encode(), env={"BROWSER": "true"},
                        timeout=120)
        self._account = (NEVER, None)
        if not await self.account():
            raise ProviderError("Epic sign-in did not complete. Please try again.")

    async def sign_out(self) -> None:
        await self._run("auth", "--delete", timeout=60)
        self._account = (NEVER, None)

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        owned = await self._json("list", "--json", timeout=600)
        installed = {g.get("app_name"): g for g in await self._json("list-installed", "--json")
                     if isinstance(g, dict)}
        entries = []
        for game in owned if isinstance(owned, list) else []:
            if not isinstance(game, dict) or not game.get("app_name"):
                continue
            meta = game.get("metadata") or {}
            attrs = meta.get("customAttributes") or {}
            if "ThirdPartyManagedApp" in attrs or "ThirdPartyManagedProvider" in attrs:
                continue  # needs the EA app / Ubisoft Connect: not launchable directly
            app = game["app_name"]
            inst = installed.get(app)
            images = {img.get("type"): img.get("url") for img in meta.get("keyImages") or []
                      if isinstance(img, dict)}
            entries.append({
                "key": app,
                "title": game.get("app_title") or meta.get("title") or app,
                "platform": (inst or {}).get("platform", "Windows").lower(),
                "installed": inst is not None,
                "install_path": (inst or {}).get("install_path"),
                "install_size": int((inst or {}).get("install_size") or 0),
                "art": {k: v for k, v in {
                    "cover": images.get("DieselGameBoxTall"),
                    "hero": images.get("DieselGameBox"),
                    "landscape": images.get("DieselGameBox"),
                    "logo": images.get("DieselGameBoxLogo"),
                }.items() if v},
                "extra": {"appName": app, "namespace": meta.get("namespace", ""),
                          "description": meta.get("description", "")},
            })
        return entries

    # ---- lifecycle ---------------------------------------------------------
    async def install(self, game: dict, job: "Job", install_root=None) -> None:
        app = game["extra"]["appName"]
        base = install_root or self.ctx.paths.install_root(self.id)
        base.mkdir(parents=True, exist_ok=True)
        job.update(stage="Preparing", progress=-1, force=True)

        def on_line(line: str) -> None:
            if fields := windows.parse_progress(line):
                job.update(**fields)

        await self._stream("-y", "install", app, "--base-path", str(base),
                           "--platform", "Windows", "--skip-sdl", on_line=on_line)

    async def uninstall(self, game: dict) -> None:
        # The Wine prefix (saves are in it) is the saves' to clear: see
        # CloudSaves.after_uninstall.
        await self._run("-y", "uninstall", game["extra"]["appName"], timeout=900)
        # Legendary removes only the files it installed; what the game wrote
        # into its own folder (logs, crash reports) stays behind. The folder
        # is the console's (<install root>/epic/<game>), so it goes, whole.
        if (path := game.get("install_path")) and Path(path).is_dir():
            folder = Path(path).resolve()
            if folder.parent.name == self.id and folder.name not in ("", self.id):
                await asyncio.to_thread(shutil.rmtree, folder, True)   # off the loop (P2-33)

    # ---- updates -------------------------------------------------------------
    async def updates(self) -> list[str]:
        """Legendary's own test: the store's build version for the installed
        platform differs from the installed one."""
        if not self.has_credentials():
            return []
        installed = [g for g in await self._json("list-installed", "--json") if isinstance(g, dict)]
        if not installed:
            return []
        owned = {g.get("app_name"): g for g in await self._json("list", "--json", timeout=600) if isinstance(g, dict)}
        return [g["app_name"] for g in installed if g.get("app_name") and g.get("version")
                and (latest := epic_build(owned.get(g["app_name"]), g.get("platform") or "Windows"))
                and latest != g["version"]]

    async def update(self, game: dict, job: "Job") -> None:
        job.update(stage="Preparing", progress=-1, force=True)

        def on_line(line: str) -> None:
            if fields := windows.parse_progress(line):
                job.update(**fields)

        await self._stream("-y", "update", game["extra"]["appName"], "--skip-sdl", on_line=on_line)

    async def launch(self, game: dict) -> LaunchSpec:
        if not windows.umu_run():
            raise ProviderError("Install umu-launcher to play Windows games from Epic Games.")
        app = game["extra"]["appName"]
        prefix = windows.prefix_for(self.ctx.paths.games, self.id, app)
        env = {**self._env(), **await windows.umu_env("egs", app, prefix)}
        await windows.prepare_prefix(self.ctx.paths.home, prefix, env)
        return LaunchSpec(argv=[self.exe, "launch", app, "--wine", windows.umu_run(),
                                "--wine-prefix", str(prefix)], env=env,
                          explain_failure=self._explain_launch)

    async def _explain_launch(self, log_tail: list[str]) -> str:
        return login_problem("\n".join(log_tail))

    # ---- links a running game opens -----------------------------------------
    async def web_url(self, url: str) -> str | None:
        """Epic pages open signed in: games using Epic's account portal (the
        sign-in Epic's launcher answers on Windows) open epicgames.com/activate
        with a code; signed in, approving it is one button."""
        host = urllib.parse.urlsplit(url).hostname or ""
        if not (host == "epicgames.com" or host.endswith(".epicgames.com")):
            return None
        try:
            code = await self._exchange_code()
        except Exception as err:  # noqa: BLE001 - fall back to the plain page
            log.warning("no Epic web session: %s", err)
            return None
        return WEB_EXCHANGE.format(code=urllib.parse.quote(code), url=urllib.parse.quote(url, safe=""))

    async def session(self) -> dict:
        """legendary's session ({access_token, account_id, ...}), refreshed
        when close to expiry. Empty when not signed in."""
        user = self.ctx.paths.provider_config(self.id) / "user.json"
        token = json.loads(user.read_text()) if user.exists() else {}
        if token and time.time() > _epoch(token.get("expires_at", "")) - 120:
            # One refresh at a time (v1 review P1-14): callers that find the
            # session stale together wait for the same `legendary status`.
            task = getattr(self, "_session_refresh", None)
            if task is None or task.done():
                task = self._session_refresh = asyncio.ensure_future(self._run("status", timeout=120))
            await asyncio.shield(task)     # legendary refreshes its session
            token = json.loads(user.read_text())
        return token

    async def _exchange_code(self) -> str:
        token = await self.session()

        def fetch() -> str:
            req = urllib.request.Request(EXCHANGE_API, headers={
                "Authorization": f"bearer {token['access_token']}", "User-Agent": "mudos"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.load(resp)["code"]
        return await asyncio.to_thread(fetch)


def _epoch(stamp: str) -> float:
    """legendary's "2026-12-06T05:00:00.000Z" as a Unix time (0 if unreadable)."""
    from datetime import datetime
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _last_error(output: str) -> str:
    for line in reversed(output.strip().splitlines()):
        if "ERROR" in line or "CRITICAL" in line:
            return line.split(":", 2)[-1].strip()
    return ""


def epic_build(game: dict | None, platform: str) -> str:
    """The store's current build version of a `legendary list --json` entry."""
    assets = (game or {}).get("asset_infos") or {}
    asset = assets.get(platform) or assets.get(platform.capitalize()) or {}
    return str(asset.get("build_version") or "") if isinstance(asset, dict) else ""
