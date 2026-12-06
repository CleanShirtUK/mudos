"""Steam, through the Aurelia CLI: no Steam client, no Big Picture.

Aurelia keeps the Steam session (one QR sign-in, then a stored refresh token),
downloads depots straight into ``~/Games/steam`` and runs games standalone
(native, or Windows builds through Proton).

Its background daemon runs as its own user unit (mudos-aurelia.service) so it
never lives inside mudosd's cgroup; our CLI calls set AURELIA_NO_SPAWN so they
never start a stray one. Because the daemon, not our scope, may start the game,
launches go through ``mudos-game-wrapper`` (Aurelia's ``--script`` hook), which
moves the game into its scope and restores the console's display environment.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import procutil
from . import windows
from .base import LaunchSpec, Provider, ProviderError, SignIn

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger("mudosd.steam")

CDN = "https://shared.steamstatic.com/store_item_assets/steam/apps/{}/{}"
DAEMON_UNIT = "mudos-aurelia.service"
ACCOUNT_TTL = 30.0


class SteamProvider(Provider):
    id = "steam"
    name = "Steam"
    kind = "store"
    needs_account = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.exe = shutil.which("aurelia") or ""
        self._account: tuple[float, dict | None] = (0.0, None)
        self._login: asyncio.subprocess.Process | None = None
        self._login_task: asyncio.Task | None = None
        self._configured = False

    # ---- plumbing ----------------------------------------------------------
    @property
    def library(self) -> Path:
        return self.ctx.paths.install_root("steam")

    def _env(self) -> dict[str, str]:
        return {"AURELIA_NO_SPAWN": "1"}

    async def _ensure_ready(self) -> None:
        """Pin Aurelia's library to ours (keeping its other settings) and make
        sure its daemon runs. Restarts the daemon if the config had to change."""
        if self._configured:
            return
        self.library.mkdir(parents=True, exist_ok=True)
        config_dir = Path(os.environ.get("AURELIA_CONFIG_DIR")
                          or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "Aurelia")
        path = config_dir / "config.json"
        try:
            if path.exists():
                config = json.loads(path.read_text())
            else:
                # Aurelia wants a complete file: start from its own defaults.
                config = json.loads(await procutil.run(
                    [self.exe, "--json", "config", "show"],
                    env={"AURELIA_NO_DAEMON": "1", "AURELIA_NO_SPAWN": "1"}, timeout=30))
        except (OSError, ValueError, procutil.CommandError) as err:
            log.warning("cannot read Aurelia's config (%s); leaving it alone", err)
            config = None
        # Our library location.
        wanted: dict[str, Any] = {"steam_library_path": str(self.library), "umu_enabled": False}
        # Windows games use the same GE-Proton build as Epic and GOG, run
        # through Aurelia's own Proton pipeline (which provides the Steam API
        # emulation DRM checks need).
        if proton := await windows.ensure_proton(self.ctx.paths.home, self.ctx.paths.games):
            wanted["proton_version"] = proton.name
        changed = False
        if isinstance(config, dict) and any(config.get(k) != v for k, v in wanted.items()):
            config.update(wanted)
            config_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(config, indent=2) + "\n")
            tmp.chmod(0o600)
            tmp.replace(path)
            changed = True
            log.info("Aurelia configured: %s", wanted)
        verb = "restart" if changed else "start"
        try:
            await procutil.run(["systemctl", "--user", verb, DAEMON_UNIT], timeout=30)
        except procutil.CommandError as err:
            log.warning("could not %s %s: %s", verb, DAEMON_UNIT, err)
        self._configured = True

    async def _json(self, *args: str, timeout: float = 120) -> Any:
        await self._ensure_ready()
        try:
            out = await procutil.run([self.exe, "--json", *args], env=self._env(), timeout=timeout)
        except procutil.CommandError as err:
            raise ProviderError(_aurelia_error(err.output) or str(err)) from err
        try:
            return json.loads(out) if out.strip() else None
        except ValueError as err:
            raise ProviderError(f"Aurelia returned something unexpected for {args[0]}") from err

    # ---- status ------------------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not self.exe:
            return False, "Aurelia is not installed"
        return True, ""

    async def account(self) -> dict | None:
        stamp, cached = self._account
        if time.monotonic() - stamp < ACCOUNT_TTL:
            return cached
        try:
            health = await self._json("login", "--health", timeout=30)
        except ProviderError as err:
            log.warning("session health check failed: %s", err)
            return cached
        account = None
        if isinstance(health, dict) and health.get("logged_in"):
            account = {"name": str(health.get("account") or health.get("steam_id") or "Steam")}
        self._account = (time.monotonic(), account)
        return account

    def _forget_account(self) -> None:
        self._account = (0.0, None)

    # ---- sign in (QR, approved in the Steam mobile app) --------------------
    async def sign_in_start(self) -> SignIn:
        await self._ensure_ready()
        await self._cancel_login()
        self._login = await asyncio.create_subprocess_exec(
            self.exe, "--json", "login", "--qr", env={**os.environ, **self._env()},
            # Aurelia writes its events to stderr; read everything as one stream.
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT)
        assert self._login.stdout is not None
        try:
            url = await asyncio.wait_for(self._next_challenge(self._login), 30)
        except (asyncio.TimeoutError, ProviderError):
            await self._cancel_login()
            raise ProviderError("Steam did not offer a sign-in code. Check the network and try again.")
        self._login_task = asyncio.create_task(self._watch_login(self._login))
        return SignIn(method="qr", url=url,
                      message="Open the Steam app on your phone, tap the shield (Steam Guard) "
                              "and scan this code.")

    async def _next_challenge(self, proc: asyncio.subprocess.Process) -> str:
        assert proc.stdout is not None
        while line := await proc.stdout.readline():
            event = _parse(line)
            if event.get("event") == "qr_challenge" and event.get("url"):
                return str(event["url"])
        raise ProviderError("sign-in ended")

    async def _watch_login(self, proc: asyncio.subprocess.Process) -> None:
        """Follow the login until the phone approves it; codes rotate meanwhile."""
        assert proc.stdout is not None
        last: dict = {}
        text: list[str] = []
        while line := await proc.stdout.readline():
            event = _parse(line)
            last = event or last
            if not event and (plain := line.decode(errors="replace").strip()):
                text = (text + [plain])[-5:]
            if event.get("event") == "qr_challenge" and event.get("url"):
                self.ctx.rpc.notify("signin.update", {"provider": self.id, "url": event["url"]})
        code = await proc.wait()
        if proc is not self._login:
            return  # superseded by a newer attempt
        self._login = None
        self._forget_account()
        if code == 0:
            log.info("Steam sign-in complete")
            await self.ctx.library.push_provider(self)
            self.ctx.library.refresh(self.id)
        else:
            message = str(last.get("message") or last.get("error") or _aurelia_error("\n".join(text))
                          or "Steam sign-in was not completed.")
            self.ctx.rpc.notify("signin.failed", {"provider": self.id, "message": message})

    async def _cancel_login(self) -> None:
        proc, self._login = self._login, None
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except asyncio.TimeoutError:
                proc.kill()

    async def sign_in_cancel(self) -> None:
        await self._cancel_login()

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        # QR sign-in finishes on its own (see _watch_login); nothing to hand over.
        return None

    async def sign_out(self) -> None:
        await self._cancel_login()
        await self._json("logout", timeout=30)
        self._forget_account()

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        rows = await self._json("list", timeout=300)
        if not isinstance(rows, list):
            raise ProviderError("Aurelia returned an unreadable library")
        entries = []
        for row in rows:
            if not isinstance(row, dict) or row.get("is_owned") is False:
                continue
            app_id = str(row.get("app_id", ""))
            if not app_id.isdecimal():
                continue
            installed = row.get("is_installed") is True
            entries.append({
                "key": app_id,
                "title": str(row.get("name") or f"App {app_id}"),
                "platform": "windows" if row.get("platform") == "windows" else "linux",
                "installed": installed,
                "install_path": row.get("install_path") if installed else None,
                "install_size": _int(row.get("size_on_disk") or row.get("install_size")),
                "download_size": _int(row.get("download_size")),
                "art": {
                    "cover": CDN.format(app_id, "library_600x900_2x.jpg"),
                    "hero": CDN.format(app_id, "library_hero.jpg"),
                    "logo": CDN.format(app_id, "logo.png"),
                    "landscape": CDN.format(app_id, "header.jpg"),
                },
                "extra": {"appId": app_id},
            })
        return entries

    # ---- lifecycle ---------------------------------------------------------
    async def install(self, game: dict, job: "Job") -> None:
        app_id = game["extra"]["appId"]
        await self._ensure_ready()
        job.update(stage="Preparing", progress=-1, force=True)
        proc = await asyncio.create_subprocess_exec(
            self.exe, "--json", "install", app_id, env={**os.environ, **self._env()},
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        assert proc.stdout is not None and proc.stderr is not None
        tail: list[str] = []

        async def read_progress() -> None:
            # Progress events arrive as JSON lines on stderr; anything else is log.
            assert proc.stderr is not None
            while line := await proc.stderr.readline():
                event = _parse(line)
                if event.get("event") != "progress":
                    if text := line.decode(errors="replace").strip():
                        tail[:] = (tail + [text])[-10:]
                    continue
                percent = event.get("percent")
                job.update(
                    stage=_stage(event.get("phase") or event.get("state")),
                    progress=min(1.0, float(percent) / 100) if isinstance(percent, (int, float)) else -1,
                    downloaded=_int(event.get("bytes_downloaded") or event.get("downloaded_bytes")),
                    total=_int(event.get("total_bytes")),
                    rate=float(event.get("speed_bps") or 0))

        reader = asyncio.create_task(read_progress())
        try:
            out = await proc.stdout.read()
            code = await proc.wait()
            await reader
        except asyncio.CancelledError:
            # Ask Aurelia to stop cleanly (it keeps partial depots for resuming).
            reader.cancel()
            try:
                await procutil.run([self.exe, "--json", "install", "stop", app_id],
                                   env=self._env(), timeout=30)
            except procutil.CommandError as err:
                log.warning("install stop %s: %s", app_id, err)
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), 20)
                except asyncio.TimeoutError:
                    proc.kill()
            raise
        if code != 0:
            raise ProviderError(_aurelia_error(out.decode(errors="replace") + "\n" + "\n".join(tail))
                                or f"Steam download failed ({code})")

    async def _fix_case(self, game: dict) -> None:
        """Windows ignores filename case; Steam's launch entries often don't match
        the files on disk (Braid.exe vs braid.exe). Add correctly cased links."""
        root = game.get("install_path")
        if not root or not Path(root).is_dir():
            return
        try:
            info = await self._json("launch-options", game["extra"]["appId"], timeout=60)
        except ProviderError as err:
            log.info("launch options for %s: %s", game["id"], err)
            return
        for option in (info or {}).get("launch_options", []):
            exe = str(option.get("executable") or "").replace("\\", "/").strip("/")
            if exe and "windows" in str(option.get("oslist") or "windows"):
                await asyncio.to_thread(_link_case_insensitive, Path(root), exe)

    async def uninstall(self, game: dict) -> None:
        await self._json("uninstall", game["extra"]["appId"], "--delete-prefix", timeout=600)

    # ---- the Steam client inside Wine (DRM) -----------------------------------
    # Some games refuse to start without Valve's own client. Aurelia runs the
    # Windows Steam client hidden in its own prefix for those; it keeps its own
    # login, so this is the one provider that asks for a second sign-in.
    async def _client_status(self) -> dict:
        try:
            status = json.loads(await procutil.run([self.exe, "--json", "steam-wine", "status"],
                                                   env=self._env(), timeout=30))
        except (procutil.CommandError, ValueError) as err:
            log.info("steam-wine status: %s", err)
            return {}
        return status if isinstance(status, dict) else {}

    async def _client_ready(self) -> bool:
        """The client is installed (installing it on first use) with a runner."""
        status = await self._client_status()
        if not status.get("steam_wine_runner_configured"):
            # Plain Wine: Steam's own client spins forever under Proton's bundled Wine.
            runner = shutil.which("wine")
            if not runner and (proton := await windows.ensure_proton(self.ctx.paths.home, self.ctx.paths.games)):
                runner = str(proton)
            if runner:
                await procutil.run([self.exe, "config", "steam-wine-runner", runner],
                                   env=self._env(), timeout=30)
                status = await self._client_status()
        if status.get("steam_wine_runner_configured") and not status.get("steam_exe_present"):
            await procutil.run([self.exe, "steam-wine", "install"], env=self._env(), timeout=1800)
            await procutil.run([self.exe, "steam-wine", "stop"], env=self._env(), timeout=60)
            status = await self._client_status()
        return bool(status.get("steam_exe_present"))

    async def client(self) -> dict | None:
        if not await self.account():
            return None
        status = await self._client_status()
        return {"name": "Steam client",
                "why": "Some Steam games only start with Valve's own Steam client running. "
                       "The console keeps one out of sight for them; it needs its own sign-in, once.",
                "signedIn": bool(status.get("saved_login") or status.get("logged_in"))}

    async def session_changed(self) -> None:
        """Aurelia's daemon starts the hidden Steam client, which needs the
        console's display: a daemon started before the shell said where that
        is would start a Steam that quits at once. Restart it, unless a game
        is running through it."""
        current = self.ctx.launcher.current
        if current and current["gameId"].startswith(self.id + ":"):
            return
        try:
            await procutil.run(["systemctl", "--user", "try-restart", DAEMON_UNIT], timeout=30)
            log.info("restarted %s for the console's display", DAEMON_UNIT)
        except procutil.CommandError as err:
            log.warning("could not restart %s: %s", DAEMON_UNIT, err)

    async def client_sign_in(self) -> LaunchSpec:
        await self._ensure_ready()
        if not await self._client_ready():
            raise ProviderError("The Steam client could not be set up. Check the network and try again.")
        return LaunchSpec(argv=[self.exe, "steam-wine", "login"], env=self._env())

    async def launch(self, game: dict) -> LaunchSpec:
        await self._ensure_ready()
        env = self._env()
        if game.get("platform") == "windows":
            await self._fix_case(game)
            # Aurelia owns the prefix here: its master prefix carries the Steam
            # API emulation that DRM checks need, so leave WINEPREFIX/GAMEID alone.
        app_id = game["extra"]["appId"]
        argv = [self.exe, "play", app_id, "--no-update", "--script", str(self.ctx.paths.game_wrapper)]
        # With the Steam client signed in, every Windows game gets it (DRM and
        # Steamworks); Aurelia starts it hidden and stops it afterwards.
        if game.get("platform") == "windows" and (await self.client() or {}).get("signedIn"):
            argv.append("--steam")
        return LaunchSpec(argv=argv, env=env)


def _link_case_insensitive(root: Path, relative: str) -> None:
    target = root / relative
    if target.exists():
        return
    current = root
    for part in Path(relative).parts:
        exact = current / part
        if exact.exists():
            current = exact
            continue
        matches = [c for c in current.iterdir() if c.name.lower() == part.lower()] \
            if current.is_dir() else []
        if not matches:
            return
        if part == Path(relative).name:
            exact.symlink_to(matches[0].name)
            log.info("linked %s -> %s", exact, matches[0].name)
            return
        current = matches[0]


def _parse(line: bytes) -> dict:
    try:
        value = json.loads(line)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _int(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and value > 0 else 0


def _stage(phase: Any) -> str:
    phase = str(phase or "").replace("_", " ").strip()
    return phase[:1].upper() + phase[1:] if phase else "Downloading"


def _aurelia_error(output: str) -> str:
    """Aurelia's --json errors are {"error": "...", "message": "..."}; find the last one."""
    for line in reversed(output.strip().splitlines()):
        value = _parse(line.encode())
        if value.get("message") or value.get("error"):
            return str(value.get("message") or value.get("error"))
    return ""
