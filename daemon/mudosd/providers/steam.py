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
import re
import shlex
import shutil
import socket
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import procutil, steam_art, steam_qr
from ..redact import redact
from ..seed_accounts import write_private
from . import windows
from .base import NEVER, LaunchSpec, Provider, ProviderError, SignIn

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger("mudosd.steam")

CDN = "https://shared.steamstatic.com/store_item_assets/steam/apps/{}/{}"
DAEMON_UNIT = "mudos-aurelia.service"
# Steam turning a logon away. Trying again on our own only makes it worse:
# each try is more logons, and enough of them get the account rate-limited
# (which Aurelia also reports as "invalid credentials").
# Only Steam's own answer to a logon counts, as Aurelia words it: after "login
# failed", its LoginError or a refusing EResult. Words alone do not: "expired"
# is also a certificate's, or a QR code nobody approved in time; "access
# denied" also a file's; "rate limit" also GitHub's (Proton's releases).
REJECTED = re.compile(r"login failed: (?:invalid credentials|rate limited|unknown error (?:AccessDenied|Expired|Revoked)\b)",
                      re.IGNORECASE)
# The saved token's own end date, which Aurelia checks by this console's clock
# without asking Steam: believed only while the clock is known to be right.
RAN_OUT = re.compile(r"refresh token is expired", re.IGNORECASE)
CLOCK_SYNCED = Path("/run/systemd/timesync/synchronized")
CLIENT_UNIT = "mudos-steam-client"   # Valve's client, started early at boot
ACCOUNT_TTL = 30.0



def _refused(message: str) -> bool:
    """Whether an Aurelia error means the saved sign-in is no good any more."""
    return bool(REJECTED.search(message) or (RAN_OUT.search(message) and CLOCK_SYNCED.exists()))


def _redact(text: str) -> str:
    """Blank JWTs and other long opaque strings (tokens, challenge URLs)."""
    text = re.sub(r"eyJ[\w-]+\.[\w-]+\.[\w-]+", "<token>", text)
    return re.sub(r"[A-Za-z0-9_\-+/=%]{32,}", "<redacted>", text)


class SteamProvider(Provider):
    id = "steam"
    name = "Steam"
    kind = "store"
    needs_account = True
    # Class defaults too: tests build providers without __init__.
    _client_qr_task: asyncio.Task | None = None
    _bootstrap_task: asyncio.Task | None = None
    _client_started = float("-inf")     # when _start_client last began (loop time)
    _restoring = False                  # restore_client is at work
    _watching = False                   # _settle_client is at work
    _configured_proton = ""

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.exe = shutil.which("aurelia") or ""
        self._account: tuple[float, dict | None] = (NEVER, None)
        self._account_gen: int = 0
        self._login: asyncio.subprocess.Process | None = None
        self._login_task: asyncio.Task | None = None
        self._configured = False
        self._configured_proton: str = ""
        self._restart_pending = False
        self._client_qr_task: asyncio.Task | None = None
        self._bootstrap_task: asyncio.Task | None = None
        self._art: steam_art.SteamArt | None = None
        self._art_task: asyncio.Task | None = None

    # ---- plumbing ----------------------------------------------------------
    @property
    def library(self) -> Path:
        return self.ctx.paths.install_root("steam")

    def _env(self) -> dict[str, str]:
        env = {"AURELIA_NO_SPAWN": "1"}
        if sock := _aurelia_socket():
            env["AURELIA_DAEMON_SOCKET"] = str(sock)
        return env

    async def _ensure_ready(self) -> None:
        """Pin Aurelia's library to ours (keeping its other settings) and make
        sure its daemon runs. Restarts the daemon if the config had to change."""
        if not self.exe:
            return
        if self._configured:
            return
        # One at a time: the catalogue, account and art reads arrive together
        # at start-up, and each used to pass the check above before any had
        # finished, so Aurelia was configured and restarted five times in a
        # second (under the catalogue read it was meant for: P5, P6).
        lock = self.__dict__.setdefault("_ready_lock", asyncio.Lock())
        async with lock:
            if not self._configured:
                await self._configure()

    async def _configure(self) -> None:
        self.library.mkdir(parents=True, exist_ok=True)
        config_dir = _aurelia_config_dir()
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
        # Valve's native client, never the Windows one in Wine.
        wanted: dict[str, Any] = {"steam_library_path": str(self.library), "umu_enabled": False,
                                  "steam_wine_policy": "Disabled",
                                  # Online, as Steam's own client is: logged on as
                                  # invisible, Steam sends no presence for friends,
                                  # and Friends would show everyone offline.
                                  "chat_presence": "online"}
        # Windows games use the same GE-Proton build as Epic and GOG, run
        # through Aurelia's own Proton pipeline (which provides the Steam API
        # emulation DRM checks need). Use only what is already installed here:
        # missing Proton is fetched by prefetch or on a Windows launch.
        proton = windows.proton_dir(self.ctx.paths.home)
        proton_name = proton.name if proton else ""
        if proton:
            wanted["proton_version"] = proton_name
        config_ok = isinstance(config, dict)
        changed = False
        if config_ok and any(config.get(k) != v for k, v in wanted.items()):
            config.update(wanted)
            write_private(path, (json.dumps(config, indent=2) + "\n").encode())
            changed = True
            self._restart_pending = True
            log.info("Aurelia configured: %s", wanted)
        sock = _aurelia_socket()
        legacy_sock = sock.parent / f"aurelia-{os.getuid()}.sock" if sock is not None else None
        migrating_socket = bool(
            sock is not None
            and legacy_sock is not None
            and sock != legacy_sock
            and not sock.exists()
            and legacy_sock.exists()
        )
        if migrating_socket:
            log.info("Aurelia daemon still on legacy socket %s; restarting for %s", legacy_sock, sock)
        verb = "restart" if changed or getattr(self, "_restart_pending", False) or migrating_socket else "start"
        try:
            await procutil.run(["systemctl", "--user", verb, DAEMON_UNIT], timeout=30)
        except procutil.CommandError as err:
            log.warning("could not %s %s: %s", verb, DAEMON_UNIT, err)
            return
        if migrating_socket and sock is not None:
            deadline = asyncio.get_running_loop().time() + 3.0
            while not sock.exists() and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.05)
        self._restart_pending = False
        if config_ok:
            self._configured_proton = proton_name
            self._configured = True

    async def _json(self, *args: str, timeout: float = 120, player: bool = False) -> Any:
        """Run an Aurelia command. Once Steam has turned this console's logon
        away, nothing runs unless the player asked (signing in): every command
        makes Aurelia's daemon log on again."""
        if not player and (rejected := self.rejected()):
            raise ProviderError(f"Steam turned the console's sign-in away ({rejected['reason']}). Sign in again.")
        await self._ensure_ready()
        try:
            out = await procutil.run([self.exe, "--json", *args], env=self._env(), timeout=timeout)
        except procutil.CommandError as err:
            message = _aurelia_error(err.output) or str(err)
            if _refused(message):
                await self._reject(message)
            raise ProviderError(message) from err
        try:
            value = json.loads(out) if out.strip() else None
        except ValueError as err:
            raise ProviderError(f"Aurelia returned something unexpected for {args[0]}") from err
        # Some commands report a refused logon in their output, not their exit code.
        if isinstance(value, dict) and value.get("error"):
            message = f"{value.get('type', '')} {value['error']}"
            if _refused(message):
                await self._reject(message)
                raise ProviderError(str(value["error"]))
        return value

    # ---- status ------------------------------------------------------------
    async def workshop(self, *args: str, timeout: float = 30):
        """Use the console's signed-in Steam session for Workshop operations.
        Aurelia reports a failed Workshop call as {"error": ...} on stdout
        (Steam refusing a query, say), not always by its exit code: raised
        here, so a browse names Steam's reason and an install that failed is
        never taken for one that worked."""
        value = await self._json("workshop", *args, timeout=timeout)
        if isinstance(value, dict) and value.get("error"):
            raise ProviderError(str(value["error"]))
        return value

    async def workshop_browse(self, app_id: str, query: str, cursor: str, category: str = "") -> tuple[list[dict], str]:
        args = ["browse", app_id, "--count", "30"]
        if query:
            args.extend([f"--search={query}", "--sort", "text"])
        if category:
            args.append(f"--tag={category}")
        if cursor:
            args.append(f"--cursor={cursor}")
        response = await self.workshop(*args)
        if (not isinstance(response, dict) or not isinstance(response.get("items"), list)
                or any(not isinstance(item, dict) for item in response["items"])
                or str(response.get("app_id", app_id)) != app_id):
            raise ProviderError("Steam Workshop returned an unexpected response.")
        next_cursor = response.get("next_cursor")
        if next_cursor is None:
            next_cursor = ""
        if not isinstance(next_cursor, str) or len(next_cursor) > 2048 or "\0" in next_cursor:
            raise ProviderError("Steam Workshop returned an invalid page cursor.")
        return response["items"], "" if next_cursor in (cursor, "*") else next_cursor

    async def workshop_layouts(self, app_id: str) -> list[dict]:
        """The Steam Community's controller layouts for a game, best rated
        first: Workshop file type 15 of Steam's controller-configuration app,
        tagged with the game (Mudos's Aurelia build: builds/common/aurelia)."""
        if not app_id.isdecimal():
            return []
        response = await self.workshop("browse", "241100", "--count", "30", "--sort", "popular",
                                       "--filetype", "15", f"--kv=app={app_id}")
        if not isinstance(response, dict) or not isinstance(response.get("items"), list):
            raise ProviderError("Steam Workshop returned an unexpected response.")
        return [item for item in response["items"] if isinstance(item, dict)]

    async def available(self) -> tuple[bool, str]:
        if not self.exe:
            return False, "Aurelia is not installed"
        return True, ""

    async def account(self) -> dict | None:
        if self.rejected():
            return None
        stamp, cached = self._account
        gen = getattr(self, "_account_gen", 0)
        if time.monotonic() - stamp < ACCOUNT_TTL:
            return cached
        try:
            health = await self._json("login", "--health", timeout=30)
        except ProviderError as err:
            log.warning("session health check failed: %s", err)
            return None if self.rejected() or getattr(self, "_account_gen", 0) != gen else self._account[1]
        if self.rejected() or getattr(self, "_account_gen", 0) != gen or self._account != (stamp, cached):
            return None if self.rejected() or getattr(self, "_account_gen", 0) != gen else self._account[1]
        if not isinstance(health, dict):
            log.warning("session health check returned an unexpected response")
            return self._account[1]
        if health.get("logged_in"):
            account = {"name": str(health.get("account") or health.get("steam_id") or "Steam")}
            self._account = (time.monotonic(), account)
            return account
        if health.get("error"):
            log.warning("session health check failed: %s", _redact(str(health["error"])))
            return self._account[1]
        # Aurelia can exit 0 with logged_in: false when offline after a dropped
        # session (e.g. eresult=34 before Wi-Fi dropped): keep the last answer
        # instead of caching None for ACCOUNT_TTL.
        if self.has_credentials():
            reachable = await asyncio.to_thread(_steam_reachable)
            if self.rejected() or getattr(self, "_account_gen", 0) != gen or self._account != (stamp, cached):
                return None if self.rejected() or getattr(self, "_account_gen", 0) != gen else self._account[1]
            if not reachable:
                log.info("Steam is out of reach; keeping last account answer")
                return self._account[1]
        self._account = (time.monotonic(), None)
        return None

    def _forget_account(self) -> None:
        self._account = (NEVER, None)
        self._account_gen = getattr(self, "_account_gen", 0) + 1

    # ---- Steam said no -------------------------------------------------------
    # Kept on disk, so a restart or reboot does not try again either. Only the
    # player signing in (sign_in_start) clears it.
    @property
    def _rejected_path(self) -> Path:
        return self.ctx.paths.data / "steam-rejected.json"

    def rejected(self) -> dict | None:
        try:
            return json.loads(self._rejected_path.read_text())
        except (OSError, ValueError):
            return None

    async def _reject(self, message: str) -> None:
        if self.rejected():
            return
        reason = "rate-limited" if re.search(r"rate ?limit", message, re.IGNORECASE) else "the sign-in is no longer accepted"
        log.warning("Steam turned the logon away (%s): no more automatic logons until the player "
                    "signs in again", _redact(message))
        self._rejected_path.parent.mkdir(parents=True, exist_ok=True)
        self._rejected_path.write_text(json.dumps({"reason": reason, "at": time.time()}))
        self._forget_account()
        # Its daemon would log on again for any command, and on its own restarts.
        try:
            await procutil.run(["systemctl", "--user", "stop", DAEMON_UNIT], timeout=30)
        except procutil.CommandError as err:
            log.warning("could not stop %s: %s", DAEMON_UNIT, err)
        self._configured = False

    def _accepted(self) -> None:
        self._rejected_path.unlink(missing_ok=True)

    def has_credentials(self) -> bool:
        # Turned away by Steam: signed out until the player signs in again
        # (rather than "unverified", which retries).
        if self.rejected():
            return False
        # Aurelia's saved session ("logout" clears it, perhaps leaving the file).
        try:
            return bool(json.loads((_aurelia_config_dir() / "session.json").read_text()))
        except (OSError, ValueError):
            return False

    # ---- sign in (QR, approved in the Steam mobile app) --------------------
    async def sign_in_start(self) -> SignIn:
        # The player is signing in: the one thing that tries Steam again.
        self._accepted()
        await self._ensure_ready()
        await self._cancel_login()
        # A saved session Steam no longer accepts (revoked, expired) makes the
        # login try it first and stop at "invalid credentials": clear it, as
        # the player is signing in afresh anyway.
        if self.has_credentials():
            self._forget_account()
            try:
                health = await self._json("login", "--health", timeout=30)
            except ProviderError as err:    # no answer says nothing about the session: it stays
                log.warning("session health check failed: %s", err)
                health = None
            if isinstance(health, dict) and not health.get("logged_in"):
                log.info("clearing a Steam session Steam no longer accepts before signing in")
                await self._json("logout", timeout=30, player=True)
        self._login = await asyncio.create_subprocess_exec(
            self.exe, "--json", "login", "--qr", env={**os.environ, **self._env()},
            # Aurelia writes its events to stderr; read everything as one stream.
            # Its --json login gives up when stdin closes, so stdin stays an
            # open pipe until the login ends or is cancelled.
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT)
        assert self._login.stdout is not None
        try:
            url = await asyncio.wait_for(self._next_challenge(self._login), 30)
        except (TimeoutError, ProviderError):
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
            self._accepted()
            log.info("Steam sign-in complete")
            await self.ctx.library.push_provider(self)
            self.ctx.library.refresh(self.id)
        else:
            message = str(last.get("message") or last.get("error") or _aurelia_error("\n".join(text))
                          or "Steam sign-in was not completed.")
            # Why, for the journal: Aurelia's last words, anything token-like blanked.
            log.warning("Steam sign-in failed (exit %s): %s | %s", code, _redact(message),
                        _redact(" / ".join(text)))
            if _refused(message):
                await self._reject(message)
                message += (". Steam may be limiting sign-ins after too many attempts: "
                            "wait an hour before trying again.")
            self.ctx.rpc.notify("signin.failed", {"provider": self.id, "message": redact(message)})

    async def _cancel_login(self) -> None:
        proc, self._login = self._login, None
        if proc and proc.stdin:
            proc.stdin.close()
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.kill()

    async def sign_in_cancel(self) -> None:
        await self._cancel_login()

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        # QR sign-in finishes on its own (see _watch_login); nothing to hand over.
        return None

    async def sign_out(self) -> None:
        await self._cancel_login()
        await self._json("logout", timeout=30, player=True)
        self._forget_account()

    # ---- catalogue ---------------------------------------------------------
    async def owns(self, app_id: str) -> bool | None:
        """Whether the signed-in account owns the app, asked of Steam (the
        library database is empty while first setup holds the library back).
        None when nobody is signed in or Steam can't be asked."""
        if not await self.account():
            return None
        try:
            rows = await self._json("list", timeout=60)
        except ProviderError as err:
            log.info("could not check ownership of %s: %s", app_id, err)
            return None
        if not isinstance(rows, list):
            return None
        return any(isinstance(r, dict) and str(r.get("app_id")) == app_id and r.get("is_owned") is not False
                   for r in rows)

    async def catalogue(self) -> list[dict]:
        rows = await self._json("list", timeout=300)
        if not isinstance(rows, list):
            # At start-up its session may be restarting under us: one more try.
            await asyncio.sleep(5)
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
            branch = str(row.get("active_branch") or "").strip()
            extra = {"appId": app_id}
            if branch and branch.lower() != "public":
                extra["branch"] = branch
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
                "extra": extra,
            })
        self._place_art(entries)
        return entries

    def _place_art(self, entries: list[dict]) -> None:
        """Newer games' pictures are where only Steam can say (steam_art):
        what is known goes in now, the rest is asked for behind the
        catalogue, which is then read once more."""
        if self._art is None:
            self._art = steam_art.SteamArt(self.ctx.paths.data / "steam-art.json")
        for e in entries:
            real = self._art.of(e["key"])
            e["art"].update({ours: real[theirs] for ours, theirs in (("cover", "cover"), ("hero", "hero"), ("landscape", "wide"))
                             if theirs in real})
        unknown = self._art.unknown(e["key"] for e in entries)
        if unknown and (self._art_task is None or self._art_task.done()):
            self._art_task = asyncio.create_task(self._learn_art(unknown))

    async def _learn_art(self, apps: list[str]) -> None:
        from ..metadata import Http
        try:
            new = await asyncio.to_thread(self._art.learn, Http(0.35), apps)
        except Exception as err:  # noqa: BLE001 - offline, say: the next catalogue asks again
            log.info("steam artwork addresses: %s", err)
            return
        if new:
            self.ctx.library.refresh(self.id)

    # ---- lifecycle ---------------------------------------------------------
    async def install(self, game: dict, job: Job, install_root=None) -> None:
        app_id = game["extra"]["appId"]
        await self._ensure_ready()
        target_lib = Path(install_root) if install_root is not None else self.library
        lib_opts: list[str] = []
        if install_root is not None:
            lib = target_lib
            (lib / "steamapps").mkdir(parents=True, exist_ok=True)
            if lib.resolve() != self.library.resolve():
                lib_opts = ["--library", str(lib)]
        before_common = await asyncio.to_thread(_snapshot_common_dirs, target_lib)
        # Which build: as Steam does, the native one when the game has one.
        # Aurelia's own automatic choice is Windows for every game (Portal,
        # FEZ, Stardew Valley…), which put native games through Proton.
        platform, firm = await self._choose_platform(app_id)
        if platform:
            log.info("steam %s: installing the %s build", app_id, platform.capitalize())
        tried: set[str | None] = {platform}
        current = platform
        while True:
            try:
                await self._install(app_id, job, *(["--platform", current] if current else []), *lib_opts)
                return
            except ProviderError as err:
                if current == "linux" and _no_linux_build(err) and "windows" not in tried:
                    # The store lists Linux but Steam has no Linux depots for it
                    # (Battle Ram): the Windows build, through Proton.
                    log.info("steam %s: no Linux build after all; installing the Windows one", app_id)
                    current = "windows"
                    tried.add(current)
                    continue
                want = _swap_platform(err, current)
                if want and want != current and firm and current == platform:
                    # Steam, open, would put its own choice of build over it.
                    # Closed, it is told about this one and leaves it alone.
                    firm = False
                    if self.ctx.launcher.current:
                        raise ProviderError("Steam has to restart for this version of the game. Quit the game that is running, "
                                            "then install it again.") from err
                    log.info("steam %s: closing Steam to keep the %s build", app_id, current)
                    job.update(stage="Restarting Steam…", progress=-1, force=True)
                    await self.client_close()
                    continue
                if want and want not in tried:
                    log.info("steam %s: Steam expects the %s build; installing that", app_id, want)
                    current = want
                    tried.add(current)
                    continue
                await asyncio.to_thread(_cleanup_failed_install, target_lib, app_id, before_common)
                raise
            except asyncio.CancelledError:
                if getattr(job, "cancelled_by_player", False):
                    await asyncio.to_thread(_cleanup_failed_install, target_lib, app_id, before_common)
                raise

    async def builds(self, game: dict) -> list[str]:
        """The builds of the game Steam can send: "linux" and/or "windows",
        the one Mudos suggests first. That is the Linux one, unless the store
        no longer lists it: such a build is often still there but abandoned
        (Rocket League), and a listed one may not be there (Battle Ram)."""
        app_id = game["extra"]["appId"]

        async def there(platform: str) -> bool | None:
            try:
                size = await self._json("install", app_id, "--dry-run", "--platform", platform, timeout=60)
            except ProviderError as err:
                return False if _no_linux_build(err) else None
            return bool((size or {}).get("download_size"))

        listed, linux, windows = await asyncio.gather(self._listed(app_id), there("linux"), there("windows"))
        found = {"linux": linux, "windows": windows}
        order = ("linux", "windows") if listed is None or "linux" in listed else ("windows", "linux")
        return [p for p in order if (found[p] if found[p] is not None else p in (listed or ()))]

    async def _listed(self, app_id: str) -> set[str] | None:
        """What the store says the game runs on; None: it did not say."""
        try:
            info = await self._json("info", app_id, timeout=60)
        except ProviderError as err:
            log.info("steam %s: store info unavailable: %s", app_id, err)
            return None
        return {str(p).lower() for p in (info or {}).get("platforms") or []} or None

    async def _choose_platform(self, app_id: str) -> tuple[str | None, bool]:
        """The build to install, and whether it is that or nothing (the
        player picked it, or the store lists no other). The one the player picked on the install
        screen; otherwise Linux when the game has a Linux version, unless
        Aurelia explicitly chose Windows for it: a per-game platform, or
        a Proton version pinned to it (a game Proton is forced for). Aurelia's
        *automatic* choice is not explicit (it says Windows for every game).
        With nothing known of it, None: Aurelia picks the build."""
        picked = (self.ctx.db.setting("install_platform", {}) or {}).get(f"steam:{app_id}")
        if picked in ("linux", "windows"):
            return picked, True
        try:
            cfg = await self._json("config", "game", app_id, timeout=60) or {}
            chosen = str(cfg.get("platform_preference") or "").lower()
            if chosen in ("linux", "windows"):
                return chosen, False
            if cfg.get("forced_proton_version"):
                return "windows", False
        except ProviderError as err:
            log.info("steam %s: no per-game settings: %s", app_id, err)
        listed = await self._listed(app_id)
        if not listed:
            return None, False
        return ("linux", False) if "linux" in listed else ("windows", True)

    async def move_game(self, game: dict, target_library: Path, job: Job) -> Path:
        app_id = str(game["extra"]["appId"])
        await self._ensure_ready()
        (target_library / "steamapps").mkdir(parents=True, exist_ok=True)
        resolved_target = str(target_library.resolve())
        listed: set[str] = set()
        try:
            libs = await self._json("libraries", timeout=30)
            items = libs.get("libraries", libs) if isinstance(libs, dict) else libs
            for item in items if isinstance(items, list) else []:
                if isinstance(item, dict) and item.get("path"):
                    try:
                        listed.add(str(Path(item["path"]).resolve()))
                    except OSError:
                        listed.add(str(item["path"]))
        except ProviderError as err:
            log.info("steam %s: could not list libraries before move: %s", app_id, err)
        if resolved_target not in listed:
            client_vdf = self.client_root / "steamapps" / "libraryfolders.vdf"
            vdf_path = client_vdf if client_vdf.is_file() else self.library / "steamapps" / "libraryfolders.vdf"
            await asyncio.to_thread(_register_library_folder, vdf_path, target_library.resolve())
        job.update(stage="Moving Steam game", progress=-1, force=True)
        proc = await asyncio.create_subprocess_exec(
            self.exe, "--json", "move", "--restart-steam", app_id, str(target_library),
            env={**os.environ, **self._env()},
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert proc.stdout is not None and proc.stderr is not None
        tail: list[str] = []

        async def read_progress() -> None:
            assert proc.stderr is not None
            while line := await proc.stderr.readline():
                event = _parse(line)
                if event.get("event") != "progress":
                    if text := line.decode(errors="replace").strip():
                        tail[:] = (tail + [text])[-10:]
                    continue
                percent = event.get("percent")
                job.update(
                    stage=_stage(event.get("phase") or event.get("state") or "Moving Steam game"),
                    progress=min(1.0, float(percent) / 100) if isinstance(percent, (int, float)) else -1,
                    downloaded=_int(event.get("bytes_downloaded") or event.get("downloaded_bytes") or event.get("bytes_moved")),
                    total=_int(event.get("total_bytes")),
                    rate=float(event.get("speed_bps") or 0),
                )

        reader = asyncio.create_task(read_progress())
        try:
            out, _ = await asyncio.wait_for(asyncio.gather(proc.stdout.read(), proc.wait()), timeout=3600)
            await reader
        except asyncio.CancelledError:
            reader.cancel()
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 10)
                except TimeoutError:
                    proc.kill()
            raise
        except TimeoutError as err:
            reader.cancel()
            if proc.returncode is None:
                proc.kill()
            raise ProviderError(f"Timed out moving {game['title']}.") from err
        stdout_text = out.decode(errors="replace")
        if proc.returncode != 0:
            raise ProviderError(
                _aurelia_error(stdout_text + "\n" + "\n".join(tail)) or f"Could not move {game['title']}"
            )
        parsed = _parse(stdout_text.strip().encode()) if stdout_text.strip() else {}
        for key in ("install_path", "destination"):
            val = str(parsed.get(key) or "").strip()
            if val:
                return Path(val)
        manifest = target_library / "steamapps" / f"appmanifest_{app_id}.acf"
        if installdir := await asyncio.to_thread(_read_manifest_installdir, manifest):
            return target_library / "steamapps" / "common" / installdir
        raw_old = str(game.get("install_path") or "").strip()
        if raw_old:
            return target_library / "steamapps" / "common" / Path(raw_old).name
        return target_library / "steamapps" / "common"

    # ---- updates -------------------------------------------------------------
    async def updates(self) -> list[str]:
        if not self.has_credentials() or self.rejected():
            return []
        listing = await self._json("list", "--installed", "--check-updates", timeout=900)
        items = listing.get("games", listing) if isinstance(listing, dict) else listing
        keys = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and item.get("update_available"):
                # Steam's manifest server denies beta-branch manifest requests
                # (AccessDenied -> CDN 401 Unauthorized) from Aurelia; Valve's
                # Steam client updates beta-branch installs itself.
                branch = str(item.get("active_branch") or "").strip().lower()
                if branch and branch != "public":
                    continue
                app = item.get("app_id", item.get("appid", item.get("id")))
                if app is not None:
                    keys.append(str(app))
        return keys

    async def update(self, game: dict, job: Job) -> None:
        extra = game.get("extra") or {}
        app_id = extra["appId"]
        branch = str(extra.get("branch") or "").strip()
        if branch and branch.lower() != "public":
            install_path = game.get("install_path")
            if not install_path:
                raise ProviderError(
                    f"This app is on the '{branch}' beta branch and updates through Valve's Steam client."
                )
            await self.fetch_branch(app_id, branch, Path(install_path).name)
            return
        await self._ensure_ready()
        await self._install(app_id, job, verb="update")

    async def _install(self, app_id: str, job: Job, *options: str, verb: str = "install") -> None:
        try:
            await self._install_once(app_id, job, *options, verb=verb)
        except ProviderError as err:
            if not _is_transient_cdn_401(str(err)):
                raise
            log.warning("steam %s: depot 401 during %s (%s); reconnecting and retrying once", app_id, verb, err)
            job.update(stage="Reconnecting to Steam", progress=-1, force=True)
            try:
                raw = await procutil.run([self.exe, "--json", "login", "--reconnect"],
                                         env=self._env(), timeout=60)
            except procutil.CommandError as rec_err:
                rec_msg = _aurelia_error(rec_err.output) or str(rec_err)
                if _refused(rec_msg):
                    await self._reject(rec_msg)
                raise err from rec_err
            parsed = _parse(raw.encode())
            if parsed.get("logged_in") is False:
                rec_msg = str(parsed.get("error") or parsed.get("message") or "")
                if rec_msg and _refused(rec_msg):
                    await self._reject(rec_msg)
                raise
            await self._install_once(app_id, job, *options, verb=verb)

    async def _install_once(self, app_id: str, job: Job, *options: str, verb: str = "install") -> None:
        job.update(stage="Preparing", progress=-1, force=True)
        proc = await asyncio.create_subprocess_exec(
            self.exe, "--json", verb, *options, app_id, env={**os.environ, **self._env()},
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
                except TimeoutError:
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
        app = game["extra"]["appId"]
        # Aurelia also sees Valve's client library and may act on the copy
        # there (it removed the frame-generation build that way): never ask it
        # to uninstall an app the client holds too.
        if (self.client_root / "steamapps" / f"appmanifest_{app}.acf").exists():
            raise ProviderError("This game is also installed in the Steam client's own library, "
                                "so it cannot be uninstalled from here.")
        raw_path = str(game.get("install_path") or "").strip()
        # Without --delete-prefix: the game's saves are usually in its prefix.
        await self._json("uninstall", app, timeout=600)
        if raw_path:
            await asyncio.to_thread(_cleanup_leftover_uninstall, Path(raw_path), str(app))

    # ---- Valve's Steam client (DRM, Steamworks) ---------------------------------
    # Some games refuse to start without Valve's own client. The native Linux
    # client runs out of sight for them: Aurelia starts it silently when such a
    # game launches (Proton's steam bridge talks to it, as on a Steam Deck) and
    # it keeps its own login, so this is the one provider that asks for a
    # second sign-in. It never shows its library, store or Big Picture.
    @property
    def client_root(self) -> Path:
        return self.ctx.paths.home / ".local/share/Steam"

    def _client_signed_in(self) -> bool:
        """A remembered login in the client's own files (its JWT lives in
        local.vdf; loginusers.vdf says whose and whether it is kept)."""
        try:
            users = (self.client_root / "config/loginusers.vdf").read_text(errors="replace")
        except OSError:
            return False
        # After a sign-in it can no longer use, the client keeps the account
        # but turns automatic sign-in off; started then, it asks "Who's
        # playing?" in its own big-screen interface. That is not signed in.
        if re.search(r'"(?:Allow)?AutoLogin"\s+"0"', users, re.IGNORECASE):
            return False
        return bool(re.search(r'"RememberPassword"\s+"1"', users))

    def _client_logged_on(self) -> bool:
        """Whether the running client is signed in now, from the last
        connection state in its log (see _logged_on_in)."""
        return _logged_on_in(self._connection_log())

    def _connection_log(self) -> str:
        try:
            with open(self.client_root / "logs/connection_log.txt", "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 65536))
                return f.read().decode(errors="replace")
        except OSError:
            return ""

    async def _watch_client_sign_in(self, wait: float = 45) -> None:
        """A client started for a game that does not sign in by itself would
        sit on its own sign-in screen: close it and say what to do."""
        await asyncio.sleep(wait)
        if self._watching:
            return      # one watch is enough (at boot, then a launch)
        self._watching = True
        try:
            await self._settle_client()
        except Exception as err:  # noqa: BLE001 - best effort
            log.info("Steam client sign-in watch: %s", err)
        finally:
            self._watching = False

    async def _settle_client(self) -> None:
        """See the client signed in, or say why not. Not signed in is no
        sign-out: without a network it keeps trying by itself (up to about a
        minute apart), so it is left running, or started again if it quit,
        and nothing is said. "Signed out" needs Steam's own refusal."""
        loop = asyncio.get_running_loop()
        offline = restarted = False
        since = None        # Steam has been in reach since
        while True:
            running = await asyncio.to_thread(_steam_running)
            if running and await asyncio.to_thread(self._client_logged_on):
                if offline:
                    log.info("Valve's Steam client signed in once Steam was in reach")
                return
            if running and await asyncio.to_thread(self._client_refused):
                log.warning("Steam refused the Steam client's sign-in; closing it")
                await self.client_close()
                self.ctx.rpc.notify("notice", {
                    "title": "Valve's Steam client is signed out",
                    "text": "Some Steam games need it running. Sign in to it once in System › Accounts."})
                return
            if not running and not offline:
                return      # closed, by the player or for a sign-in
            if not await asyncio.to_thread(_steam_reachable):
                if not offline:
                    log.info("Steam is out of reach; its client signs in when it is back")
                offline, since = True, None
            elif not running:       # it quit while Steam was out of reach
                if self._bootstrap_task or not await asyncio.to_thread(self._client_signed_in):
                    return
                await self._start_client()
                since = loop.time()
            elif since is None:
                since = loop.time()
            elif loop.time() - since >= CLIENT_ONLINE_GRACE and not self.ctx.launcher.current:
                if not restarted:
                    log.info("Valve's Steam client did not sign in; starting it again")
                    await self.client_close()
                    await self._start_client(replace=True)
                    restarted, since = True, loop.time()
                else:
                    log.warning("Valve's Steam client did not sign in, and Steam did not refuse it; closing it")
                    await self.client_close()
                    self.ctx.rpc.notify("notice", {
                        "title": "Valve's Steam client did not sign in",
                        "text": "Some Steam games need it. It is started again with the next one."})
                    return
            await asyncio.sleep(CLIENT_WATCH_POLL)

    def _client_refused(self) -> bool:
        """Steam turned the client's saved sign-in away: it said so in its
        log, or turned automatic sign-in off (see _client_signed_in)."""
        return not self._client_signed_in() or _refused_in(self._connection_log())

    async def client(self) -> dict | None:
        # Match Library.signed_in(): saved credentials stay signed in while
        # offline/unverified, so a transient None from account() must not hide
        # Valve's client (or flip client.signedIn to False).
        if not shutil.which("steam") or not (self.has_credentials() or await self.account()):
            return None
        return {"name": "Steam client",
                "why": "Some Steam games only start with Valve's own Steam client running. "
                       "The console keeps one out of sight for them; it needs its own sign-in, once.",
                "signedIn": await asyncio.to_thread(self._client_signed_in),
                # Its sign-in can be a code in the console's own interface
                # (client_qr_start) rather than the client's window.
                "qr": True,
                "settingUp": bool(self._bootstrap_task and not self._bootstrap_task.done())}

    # ---- Valve's client, signed in by a code in the console's interface ---------
    # The console asks Steam for the client's token itself (steam_qr), so the
    # code shows at once, with nothing to wait for: not the client's ~200 MB
    # first update, nor its web helper's window. Approved, the token is written
    # where the client keeps its login and the client starts out of sight, in
    # the background, and signs in by itself.
    async def client_qr_start(self) -> SignIn:
        if not shutil.which("steam"):
            raise ProviderError("Valve's Steam client is not installed on this console.")
        if self.rejected():
            raise ProviderError("Steam turned the console's sign-in away. Sign in to Steam again first.")
        await self.client_qr_cancel()
        try:
            session = await asyncio.to_thread(steam_qr.begin)
        except steam_qr.SteamAuthError as err:
            raise ProviderError(f"Steam did not offer a sign-in code: {err}") from err
        self._client_qr_task = asyncio.get_running_loop().create_task(self._poll_client_qr(session))
        return SignIn(method="qr", url=session.url,
                      message="Scan this second code with the Steam app too: it signs in Valve's "
                              "Steam client, which DRM games check.")

    async def client_qr_cancel(self) -> None:
        task, self._client_qr_task = self._client_qr_task, None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception) as err:  # noqa: BLE001 - it is going anyway
                log.debug("Steam client sign-in cancelled: %s", type(err).__name__)

    async def _poll_client_qr(self, session: steam_qr.QrSession) -> None:
        """Until the phone approves (codes rotate; an expired session is
        replaced by a new one), or CLIENT_QR_TIMEOUT passes."""
        notify = self.ctx.rpc.notify
        loop = asyncio.get_running_loop()
        end = loop.time() + CLIENT_QR_TIMEOUT
        failures = 0
        try:
            while loop.time() < end:
                await asyncio.sleep(session.interval)
                url = session.url
                try:
                    approved = await asyncio.to_thread(steam_qr.poll, session)
                    failures = 0
                except steam_qr.SteamAuthError as err:
                    if err.eresult == 0 and failures < 5:   # the network, for a moment
                        failures += 1
                        continue
                    if err.eresult in (0, 2, 5, 15, 84):    # Fail, InvalidPassword, AccessDenied, RateLimit
                        log.warning("Steam client sign-in refused: %s", err)
                        notify("signin.failed", {"provider": self.id, "part": "client",
                                                 "message": f"Steam refused the second sign-in: {err}"})
                        return
                    # Expired (or Steam forgot the session): a fresh code.
                    log.info("Steam client sign-in code expired (%s); a new one", err.eresult)
                    session = await asyncio.to_thread(steam_qr.begin)
                    notify("signin.update", {"provider": self.id, "part": "client", "url": session.url})
                    continue
                if approved is None:
                    if session.url != url:
                        notify("signin.update", {"provider": self.id, "part": "client", "url": session.url})
                    continue
                await self._client_approved(approved)
                return
            notify("signin.failed", {"provider": self.id, "part": "client",
                                     "message": "The code expired. Try again."})
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 - reported to the player
            log.warning("Steam client sign-in failed: %s", _redact(str(err)))
            notify("signin.failed", {"provider": self.id, "part": "client",
                                     "message": "Steam's second sign-in could not finish. Try again."})

    async def _client_approved(self, approved: steam_qr.Approved) -> None:
        # The client rewrites its login files on the way out: never while it runs.
        if await asyncio.to_thread(_steam_running):
            await self.client_close()
            if await asyncio.to_thread(_steam_running):
                await self._stop_wedged_client()
        registry = self.ctx.paths.home / ".steam/registry.vdf"
        await asyncio.to_thread(steam_qr.write_client_login, self.client_root, approved, registry)
        log.info("Steam client sign-in approved; starting it in the background")
        self.ctx.rpc.notify("signin.client", {"provider": self.id, "account": approved.account_name})
        await self.ctx.library.push_provider(self)
        self._bootstrap_task = asyncio.get_running_loop().create_task(self._bootstrap_client())

    async def _bootstrap_client(self) -> None:
        """Start the client out of sight and let it finish: a first start
        downloads its runtime (minutes), then signs in with the token."""
        try:
            await self.warm_client(watch=False)
            loop = asyncio.get_running_loop()
            end = loop.time() + CLIENT_BOOTSTRAP_WAIT
            while loop.time() < end:
                await asyncio.sleep(5)
                if await asyncio.to_thread(self._client_logged_on):
                    log.info("Valve's Steam client signed in by itself")
                    break
                # Turned away (it clears the token and turns automatic sign-in
                # off): it would wait on its own sign-in screen. Close it.
                if not await asyncio.to_thread(self._client_signed_in):
                    log.warning("Valve's Steam client refused the sign-in; closing it")
                    await self.client_close()
                    self.ctx.rpc.notify("notice", {
                        "title": "Valve's Steam client did not sign in",
                        "text": "Steam games with DRM need it. Sign it in again in System › Accounts."})
                    break
                if not await asyncio.to_thread(_steam_running):
                    # Its first update restarts it once; give that a moment.
                    await asyncio.sleep(10)
                    if not await asyncio.to_thread(_steam_running):
                        log.warning("Valve's Steam client stopped before signing in")
                        break
            else:
                log.warning("Valve's Steam client did not sign in within %d s", CLIENT_BOOTSTRAP_WAIT)
        except Exception as err:  # noqa: BLE001 - a game starts it later anyway
            log.warning("Steam client background start: %s", err)
        finally:
            self._bootstrap_task = None
            await self.ctx.library.push_provider(self)

    async def client_sign_in(self) -> LaunchSpec:
        await self._ensure_ready()
        if not shutil.which("steam"):
            raise ProviderError("Valve's Steam client is not installed on this console.")
        # Not signed in, -silent still shows Steam's sign-in window (with its
        # QR code) and nothing else; the first run also fetches its runtime.
        return LaunchSpec(argv=["steam", "-silent", "-nofriendsui", "-nochatui"], env={})

    async def client_close(self) -> None:
        """Ask Steam to exit cleanly (it saves its login and settings on the
        way out), then keep it from taking over controllers or games."""
        try:
            await procutil.run(["steam", "-shutdown"], timeout=30)
        except procutil.CommandError as err:
            log.info("steam -shutdown: %s", err)
        for _ in range(20):
            if not await asyncio.to_thread(_steam_running):
                break
            await asyncio.sleep(1)
        await asyncio.to_thread(_quiet_client, self.client_root)

    async def _stop_wedged_client(self) -> None:
        """A client that never came up (see _client_state) answers neither
        games nor `steam -shutdown`: stop its unit and whatever is left of it,
        so it can be started again cleanly."""
        log.warning("Valve's Steam client is running without steamwebhelper; restarting it")
        await self._stop_client()

    async def _stop_client(self) -> None:
        for argv in (["systemctl", "--user", "stop", CLIENT_UNIT],
                     ["pkill", "-u", str(os.getuid()), "-x", "steam"]):
            try:
                await procutil.run(argv, timeout=30)
            except procutil.CommandError as err:
                log.info("%s: %s", " ".join(argv), err)
        for _ in range(15):
            if not await asyncio.to_thread(_steam_running):
                break
            await asyncio.sleep(1)

    async def session_changed(self) -> None:
        """Aurelia's daemon starts the hidden Steam client, which needs the
        console's display: a daemon started before the shell said where that
        is would start a Steam that quits at once. Restart it, unless a game
        is running through it."""
        current = self.ctx.launcher.current
        if current and current["gameId"].startswith(self.id + ":"):
            return
        if self.rejected():
            return   # a restarted daemon would log on again
        if await self._daemon_has_display():
            # Already started with the console's display (the user manager had
            # it). Restarting anyway logs on twice in two seconds, after which
            # Steam sends the new session no presence for friends.
            log.info("%s already has the console's display", DAEMON_UNIT)
            return
        try:
            await procutil.run(["systemctl", "--user", "try-restart", DAEMON_UNIT], timeout=30)
            log.info("restarted %s for the console's display", DAEMON_UNIT)
        except procutil.CommandError as err:
            log.warning("could not restart %s: %s", DAEMON_UNIT, err)
            return
        asyncio.get_running_loop().create_task(self._refresh_when_ready())

    async def _daemon_has_display(self) -> bool:
        want = self.ctx.launcher.session_env.get("DISPLAY")
        if not want:
            return False
        try:
            pid = (await procutil.run(["systemctl", "--user", "show", DAEMON_UNIT, "-p", "MainPID", "--value"],
                                      timeout=10)).strip()
            env = Path(f"/proc/{int(pid)}/environ").read_bytes().split(b"\0") if pid and pid != "0" else []
        except (procutil.CommandError, ValueError, OSError):
            return False
        return f"DISPLAY={want}".encode() in env

    async def _refresh_when_ready(self) -> None:
        """The library's first check ran against the old session: once the new
        one is signed in, check again rather than wait for the next retry."""
        for _ in range(45):   # up to 90 s: signing the session in takes a while
            await asyncio.sleep(2)
            try:
                health = await self._json("login", "--health", timeout=10)
                if isinstance(health, dict) and health.get("logged_in"):
                    break
            except ProviderError:
                continue
        self.recheck_account()
        self.ctx.library.refresh(self.id)


    # ---- a game's own installers (DirectX, Visual C++) -------------------------
    # Steam runs the "Run Process" steps of a game's installscript.vdf before
    # its first start (Braid crashes without Microsoft's D3DX9 from them).
    # The same here, once per game, in the game's own Proton prefix.
    async def _first_run(self, game: dict) -> None:
        root = Path(game.get("install_path") or "")
        scripts = sorted(root.glob("*nstallscript*.vdf")) if root.is_dir() else []
        if not scripts:
            return
        compat = self.library / "steamapps/compatdata" / str(game["extra"]["appId"])
        marker = compat / "mudos-first-run"
        if marker.exists() or not (proton := windows.proton_dir(self.ctx.paths.home)):
            return
        steps = []
        for script in scripts:
            try:
                tree = _vdf_parse(script.read_text(errors="replace"))
            except ValueError as err:
                log.info("%s: %s", script, err)
                continue
            for step in _ci(_ci(tree, "InstallScript"), "Run Process").values():
                if isinstance(step, dict):
                    steps += _run_steps(step, root)
        compat.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "WINEDEBUG": "-all", "WINEDLLOVERRIDES": "mscoree,mshtml=",
               "STEAM_COMPAT_DATA_PATH": str(compat),
               "STEAM_COMPAT_CLIENT_INSTALL_PATH": str(self.client_root), "SteamAppId": "0"}
        if steps and not (compat / "pfx").is_dir():
            # Proton makes its prefix the way the game will find it.
            await _quiet_run([sys.executable, str(proton / "proton"), "run", "wineboot", "-u"], env, 300)
        wine = str(proton / "files/bin/wine")
        env["WINEPREFIX"] = str(compat / "pfx")
        for exe, args in steps:
            log.info("%s: running %s %s", game["id"], exe.name, " ".join(args))
            await _quiet_run([wine, str(exe), *args], env, 600, cwd=str(exe.parent))
        # Microsoft's DLLs those installers put in place are used over Wine's.
        overrides = await asyncio.to_thread(_native_redist_dlls, compat / "pfx")
        for dll in overrides:
            await _quiet_run([wine, "reg", "add", r"HKCU\Software\Wine\DllOverrides", "/v", dll,
                              "/d", "native,builtin", "/f"], env, 60)
        await _quiet_run([str(proton / "files/bin/wineserver"), "-w"], env, 120)
        marker.write_text("\n".join(overrides))
        if steps:
            log.info("%s: first-run installers done (%s)", game["id"], ", ".join(overrides) or "no DLLs")

    async def launch(self, game: dict) -> LaunchSpec:
        self.ctx.launcher.set_stage("Preparing Steam runtime…", "Checking Proton and Aurelia session")
        if game.get("platform") == "windows":
            proton = windows.proton_dir(self.ctx.paths.home)
            if proton and proton.name != self._configured_proton:
                self._configured = False
        await self._ensure_ready()
        env = self._env()
        if game.get("platform") == "windows":
            await self._fix_case(game)
            self.ctx.launcher.set_stage("Checking first-run prerequisites…", "Proton prefix & redistributables")
            await self._first_run(game)
            # Aurelia owns the prefix here: its master prefix carries the Steam
            # API emulation that DRM checks need, so leave WINEPREFIX/GAMEID alone.
        app_id = game["extra"]["appId"]
        argv = [self.exe, "play", app_id, "--no-update", "--script", str(self.ctx.paths.game_wrapper)]
        # With Valve's client signed in, every game gets it (DRM and
        # Steamworks, Windows or native).
        unsure = False
        if await asyncio.to_thread(self._client_signed_in):
            argv.append("--steam")
            # Not while its first start downloads its runtime (no web helper for minutes).
            if await asyncio.to_thread(_client_state) == "wedged" and not self._bootstrap_task:
                self.ctx.launcher.set_stage("Restarting Steam client…", "It stopped responding")
                await self._stop_wedged_client()
            if not await asyncio.to_thread(_steam_running):
                self.ctx.launcher.set_stage("Starting Steam client…", "Waiting for Steamworks & shader cache")
                await self._start_client()
                asyncio.get_running_loop().create_task(self._watch_client_sign_in())
            # The game starts only once the client has *signed in*. Started
            # together, or while the client was still logging on, a game's
            # DRM check asked too early and failed ("Application load error
            # 6:0000065432"; Braid: "run Braid from Steam!").
            if not await self._client_usable():
                self.ctx.launcher.set_stage("Signing in to Steam…", "Steam games check you own them through it")
                unsure = not await self._wait_client()
        # Gave up waiting: a game that ends at once is started again, once,
        # after waiting for the client once more.
        return LaunchSpec(argv=argv, env=env, retry_quick_exit=unsure,
                          prepare_retry=self._wait_client if unsure else None)

    async def _wait_client(self) -> bool:
        """For a launch: long enough to sign in, but not for a sign-in that
        cannot come (no network): the game may still start without it."""
        reachable = await asyncio.to_thread(_steam_reachable)
        return await self.wait_client_signed_in(CLIENT_SIGN_IN_WAIT if reachable else CLIENT_OFFLINE_WAIT)

    async def _client_usable(self) -> bool:
        return (await asyncio.to_thread(_client_state) == "ready"
                and await asyncio.to_thread(self._client_logged_on))

    async def wait_client_signed_in(self, timeout: float) -> bool:
        """Until Valve's running client has signed in (its web helper up and
        its connection log at Logged On). False if it stops or time runs out.

        A client that is starting has no "steam" process for moments at a time
        (steam.sh, then again inside its runtime's container), so only one
        missing for CLIENT_GONE_GRACE has stopped. Taking the first miss for
        an answer gave up 24 ms after starting it."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        seen = loop.time()
        while True:
            if await self._client_usable():
                return True
            now = loop.time()
            if await asyncio.to_thread(_steam_running):
                seen = now
            if now - seen >= CLIENT_GONE_GRACE or now >= end:
                return False
            await asyncio.sleep(CLIENT_POLL)

    async def _start_client(self, *, replace: bool = False) -> None:
        """Valve's client, out of sight, in its own unit. Its per-user settings
        appear only after the first sign-in; they are made quiet each time.

        Once at a time: a game and restore_client can both find it missing,
        and it has no "steam" process for moments as it starts."""
        now = asyncio.get_running_loop().time()
        if not replace and now - self._client_started < CLIENT_GONE_GRACE:
            return
        self._client_started = now
        try:
            await self._clear_client_unit(force=replace)
            await asyncio.to_thread(_quiet_client, self.client_root)
            # Aurelia runs games in their own scope. Only Valve's background
            # unit and its web helpers should lose access to the audio server.
            await procutil.run(["systemd-run", "--user", "--collect", "--quiet", "--unit", CLIENT_UNIT,
                                "--setenv=SDL_AUDIODRIVER=dummy", "--setenv=PULSE_SERVER=/dev/null",
                                "--setenv=PIPEWIRE_REMOTE=mudos-disabled-steam-audio",
                                "--setenv=ALSA_CONFIG_PATH=/dev/null",
                                "steam", "-silent"], timeout=30)
        except BaseException:
            self._client_started = float("-inf")
            raise

    async def _clear_client_unit(self, *, force: bool = False) -> None:
        """A client unit left loaded (its helpers outlived `steam -shutdown`,
        or the client took longer than its wait to exit) makes systemd-run
        refuse the next one: "Unit mudos-steam-client.service was already
        loaded" (B30, Steam Deck UAT 2026-12-22: frame generation set up
        right after the Steam step). A running client is only stopped when
        the caller is replacing it (force)."""
        if not force and await asyncio.to_thread(_steam_running):
            return
        for argv in (["systemctl", "--user", "stop", CLIENT_UNIT],
                     ["systemctl", "--user", "reset-failed", CLIENT_UNIT]):
            try:
                await procutil.run(argv, timeout=30)
            except procutil.CommandError:
                pass    # not loaded: nothing to clear

    async def restore_client(self) -> None:
        """A new session: the client went with the old one's display and
        nothing started it again, so the next Steam game waited for it. Start
        it once the old one has gone completely: two of them would share one
        login and one set of files."""
        if self._restoring or self._bootstrap_task:
            return
        self._restoring = True
        try:
            if await asyncio.to_thread(_client_outlived_session):
                if not await self._client_gone(CLIENT_EXIT_WAIT):
                    log.info("Valve's Steam client outlived its session; stopping it")
                    await self._stop_client()
                    if not await self._client_gone(CLIENT_EXIT_WAIT):
                        log.warning("Valve's old Steam client is still there; not starting another")
                        return
            elif await asyncio.to_thread(_steam_running):
                return      # only the shell restarted: the client belongs to this session
            elif not await self._client_gone(CLIENT_EXIT_WAIT):
                return      # a game started one meanwhile
            await self.warm_client()
        except Exception as err:  # noqa: BLE001 - a game will start it later anyway
            log.warning("could not restore the Steam client: %s", err)
        finally:
            self._restoring = False

    async def _client_gone(self, timeout: float) -> bool:
        """Until nothing is left of the client: no process of its own, and its
        unit no longer loaded or ending. Twice in a row, because a client that
        is starting has no "steam" process for moments."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        clear = 0
        while True:
            clear = 0 if await asyncio.to_thread(_client_left) else clear + 1
            if clear >= 2:
                return True
            if loop.time() >= end:
                return False
            await asyncio.sleep(CLIENT_POLL)

    async def warm_client(self, watch: bool = True) -> None:
        """Start Valve's client, out of sight, when the console starts, so it
        has signed in before the first game that needs it."""
        try:
            if self.rejected():
                return   # while Steam is turning logons away, not one more
            if not await asyncio.to_thread(self._client_signed_in):
                return
            state = await asyncio.to_thread(_client_state)
            if state == "wedged":
                await self._stop_wedged_client()
            elif state != "down":
                return
            # Aurelia leaves presence to any running Valve client and then never
            # announces the console online, so friends' statuses and incoming
            # chat never arrive. Let it announce first (it holds for its session).
            try:
                await self._json("friends", "list", timeout=60)
            except ProviderError as err:
                log.info("Steam: friends not primed before the client starts: %s", err)
            await self._start_client()
            log.info("started Valve's Steam client in the background")
            if watch:
                asyncio.get_running_loop().create_task(self._watch_client_sign_in(90))
        except Exception as err:  # noqa: BLE001 - a game will start it later anyway
            log.warning("could not start the Steam client early: %s", err)

    async def fetch_branch(self, app: str, branch: str, folder: str) -> Path:
        """Have Valve's client, out of sight, download a beta branch of an app
        into its own library, and return where it goes. Aurelia cannot: the
        manifest server refuses it a branch's manifests. The client takes an
        install record asking for the branch (written while it is stopped)
        and downloads it when it starts; a Windows app also needs Proton set
        for it, or the client looks for Linux files that do not exist."""
        await self._ensure_ready()
        if not await asyncio.to_thread(self._client_signed_in):
            raise ProviderError("This comes through Valve's Steam client. Sign in to it once in Accounts, "
                                "then try again.")
        if await asyncio.to_thread(_steam_running):
            await self.client_close()
        await asyncio.to_thread(_want_branch, self.client_root, app, branch, folder)
        # The client was asked to exit above: whatever is left of its unit goes.
        await self._start_client(replace=True)
        log.info("Steam client: fetching app %s, branch %s", app, branch)
        return self.client_root / "steamapps/common" / folder


async def _quiet_run(argv: list[str], env: dict, timeout: float, cwd: str | None = None) -> None:
    proc = await asyncio.create_subprocess_exec(*argv, env=env, cwd=cwd, stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(proc.wait(), timeout)
    except TimeoutError:
        proc.kill()
        log.warning("%s took too long; stopped", Path(argv[1] if len(argv) > 1 else argv[0]).name)


def _vdf_parse(text: str) -> dict:
    """Valve KeyValues text: quoted (or bare) keys, string values and
    {} blocks. Comments (//) are skipped."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|(//[^\n]*)|([{}])|([^\s{}"]+)', text)
    stack: list[dict] = [{}]
    key: str | None = None
    for quoted, comment, brace, bare in tokens:
        if comment:
            continue
        if brace == "{":
            block: dict = {}
            stack[-1][key or ""] = block
            stack.append(block)
            key = None
        elif brace == "}":
            if len(stack) == 1:
                raise ValueError("unbalanced }")
            stack.pop()
        else:
            word = quoted if quoted or not bare else bare
            if key is None:
                key = word
            else:
                stack[-1][key] = word
                key = None
    return stack[0]


def _ci(tree: object, name: str) -> dict:
    """A block by name, ignoring case (scripts spell keys freely)."""
    if isinstance(tree, dict):
        for key, value in tree.items():
            if key.lower() == name.lower() and isinstance(value, dict):
                return value
    return {}


def _run_steps(step: dict, root: Path) -> list[tuple[Path, list[str]]]:
    """'process N' / 'command N' pairs that point inside the game's folder."""
    out = []
    lower = {k.lower(): v for k, v in step.items() if isinstance(v, str)}
    for n in range(1, 10):
        process = lower.get(f"process {n}")
        if not process:
            break
        rel = re.sub(r"(?i)^%INSTALLDIR%[\\/]*", "", process).replace("\\", "/")
        if rel == process.replace("\\", "/"):
            continue          # outside the game (Steam's own redist folders)
        exe = _case_path(root, rel)
        if exe and exe.is_file():
            out.append((exe, shlex.split(lower.get(f"command {n}", ""))))
    return out


def _case_path(root: Path, rel: str) -> Path | None:
    path = root
    for part in [p for p in rel.split("/") if p]:
        match = next((c for c in path.iterdir() if c.name.lower() == part.lower()), None) \
            if path.is_dir() else None
        if match is None:
            return None
        path = match
    return path


# Redistributable DLLs Wine also provides, where Microsoft's are better.
# Not XAudio/XInput: Wine's (FAudio, SDL) are the ones that work.
_REDIST_DLL = re.compile(r"^(d3dx9_\d+|d3dx10(_\d+)?|d3dx11_\d+|d3dcompiler_(3\d|4[0-3]))\.dll$", re.IGNORECASE)


def _native_redist_dlls(pfx: Path) -> list[str]:
    names = set()
    for folder in ("system32", "syswow64"):
        base = pfx / "drive_c/windows" / folder
        for dll in base.glob("*.dll") if base.is_dir() else []:
            if not _REDIST_DLL.match(dll.name):
                continue
            with dll.open("rb") as fh:
                head = fh.read(256)
            if b"Wine builtin DLL" not in head and b"Wine placeholder DLL" not in head:
                names.add(dll.stem.lower())
    return sorted(names)


def _steam_running() -> bool:
    import subprocess
    return subprocess.run(["pgrep", "-u", str(os.getuid()), "-x", "steam"],
                          stdout=subprocess.DEVNULL, check=False).returncode == 0


def _no_linux_build(err: Exception) -> bool:
    return "no native linux depots" in str(err).lower()


def _swap_platform(err: Exception, current: str | None) -> str | None:
    low = str(err).lower()
    if "would swap" not in low:
        return None
    if "for its windows build" in low:
        return "windows"
    if "for its linux build" in low:
        return "linux"
    if current is None:
        return "linux"
    return None


CLIENT_START_GRACE = 120   # seconds a starting client may go without its web helper
CLIENT_SIGN_IN_WAIT = 90   # seconds a launch waits for the client to sign in
CLIENT_OFFLINE_WAIT = 15   # the same with Steam out of reach
CLIENT_WATCH_POLL = 10.0   # between looks at a client that has not signed in
CLIENT_ONLINE_GRACE = 90   # seconds a client may take to sign in once Steam is in reach
CLIENT_GONE_GRACE = 8      # seconds without a "steam" process before the client counts as stopped
CLIENT_EXIT_WAIT = 30      # seconds the last session's client may take to exit
CLIENT_POLL = 1.0
CLIENT_QR_TIMEOUT = 600        # seconds a client sign-in code is kept fresh for
CLIENT_BOOTSTRAP_WAIT = 1200   # seconds a first client start may take (its runtime download)

# A connection-log state: "[Logged On, 4, 7]", "[Logging On, 4, 7]", ...
_CONN_STATE = re.compile(r"\[([A-Za-z][A-Za-z ]*?), \d+, \d+\]")


def _logged_on_in(log_tail: str) -> bool:
    """From the end of the client's connection_log.txt: signed in now. The
    account id is written long before sign-in completes ("[Logged Off, 4, 0]
    [U:1:…] LogOn() called", ~20 s earlier), so the test is the last
    connection state, which must be Logged On. Each start begins Logged Off,
    so an earlier session's Logged On never counts. ("Client version:" is no
    session marker: the client also writes it mid-session.)"""
    states = _CONN_STATE.findall(log_tail)
    return bool(states) and states[-1] == "Logged On"


# Steam's answers to a logon that refuse the sign-in itself. Not "No Connection",
# "Try another CM", "Service Unavailable" or "Rate Limit Exceeded": those pass.
_LOGON_ANSWER = re.compile(r"RecvMsgClientLogOnResponse\(\) : (?:\[[^\]]*\] )?'([^']+)'")
_LOGON_REFUSED = {"invalidpassword", "accessdenied", "expired", "revoked", "accountdisabled", "invalidloginauthcode"}


def _refused_in(log_tail: str) -> bool:
    """Whether Steam's last answer in this client session was a refusal."""
    answers = _LOGON_ANSWER.findall(log_tail.rsplit("Log session ended", 1)[-1])
    return bool(answers) and re.sub(r"[^a-z]", "", answers[-1].lower()) in _LOGON_REFUSED


def _steam_reachable() -> bool:
    """Something answers at Steam's address. No more than that is needed: a
    network that only pretends (a hotel's login page) makes nothing say
    "signed out", as that takes Steam's own refusal."""
    try:
        with socket.create_connection(("api.steampowered.com", 443), timeout=4):
            return True
    except OSError:
        return False


def _client_state() -> str:
    """Valve's client: "down", "starting", "ready", or "wedged".

    A "steam" process alone does not mean games can use it. Seen on the
    BC-250: started out of sight, the client stopped in its D3D12 driver query
    and never brought up steamwebhelper. Games then got "Failed to connect to
    Steam" from lsteamclient, so Steam DRM titles quit at once (Braid: "run
    Braid from Steam!") while mudosd thought the client was running. A
    signed-in client always runs steamwebhelper, so a client older than the
    grace period without one is wedged."""
    import subprocess
    uid = str(os.getuid())
    pids = subprocess.run(["pgrep", "-u", uid, "-x", "steam"], capture_output=True, text=True, check=False).stdout.split()
    if not pids:
        return "down"
    if subprocess.run(["pgrep", "-u", uid, "-f", "steamwebhelper"],
                      stdout=subprocess.DEVNULL, check=False).returncode == 0:
        return "ready"
    age = _process_age(pids[0])
    return "starting" if age is None or age < CLIENT_START_GRACE else "wedged"


def _client_left() -> bool:
    """Anything of Valve's client still there: its processes, or its unit."""
    import subprocess
    uid = str(os.getuid())
    for match in (["-x", "steam"], ["-f", "steamwebhelper"]):
        if subprocess.run(["pgrep", "-u", uid, *match], stdout=subprocess.DEVNULL, check=False).returncode == 0:
            return True
    state = subprocess.run(["systemctl", "--user", "show", CLIENT_UNIT, "-p", "ActiveState", "--value"],
                           capture_output=True, text=True, check=False).stdout.strip()
    return state not in ("inactive", "failed", "")


def _client_outlived_session() -> bool:
    """Valve's client is older than the compositor: it belongs to the session
    before this one, and is on its way out with that one's display."""
    import subprocess
    uid = str(os.getuid())

    def age(name: str) -> float | None:
        pids = subprocess.run(["pgrep", "-u", uid, "-o", "-x", name],
                              capture_output=True, text=True, check=False).stdout.split()
        return _process_age(pids[0]) if pids else None
    client, screen = age("steam"), age("gamescope-wl")
    return client is not None and screen is not None and client > screen


def _process_age(pid: str) -> float | None:
    try:
        start_ticks = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        uptime = float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return uptime - start_ticks / os.sysconf("SC_CLK_TCK")


# Steam's settings that would fight the console: Steam Input taking over
# controllers (and the Guide button), its overlay over games, and its own
# windows when it starts. Set while it is not running (it rewrites on exit).
_QUIET_CONFIG = {
    "SteamController_XBoxSupport": "0", "SteamController_PSSupport": "0",
    "SteamController_SwitchProSupport": "0", "SteamController_GenericGamepadSupport": "0",
}
_QUIET_USER = {"EnableGameOverlay": "0", "StartupMode": "0", "DisableAllToasts": "1",
               "DisableToastsInGame": "1", "PlaySoundOnToast": "0"}
_QUIET_FRIENDS = {
    "Notifications_ShowInGame": "0", "Sounds_PlayInGame": "0",
    "Notifications_ShowOnline": "0", "Sounds_PlayOnline": "0",
    "Notifications_ShowMessage": "0", "Sounds_PlayMessage": "0",
    "Notifications_ShowChatRoomNotification": "0", "Sounds_PlayChatRoomNotification": "0",
    "Notifications_EventsAndAnnouncements": "0", "Sounds_EventsAndAnnouncements": "0",
}


def _quiet_client(root: Path) -> None:
    _vdf_set(root / "config/config.vdf", "Steam", _QUIET_CONFIG)
    for local in (root / "userdata").glob("*/config/localconfig.vdf"):
        _vdf_set(local, "system", _QUIET_USER, create=True)
        _vdf_set(local, "friends", _QUIET_FRIENDS, create=True)


def _want_branch(root: Path, app: str, branch: str, folder: str) -> None:
    """An install record (StateFlags 1026: update required) asking the
    client for `branch` of `app`, and a Proton for it in the client's
    settings. An existing record on that branch is left to the client."""
    manifest = root / "steamapps" / f"appmanifest_{app}.acf"
    try:
        current = manifest.read_text(errors="replace")
    except OSError:
        current = ""
    if not re.search(rf'"BetaKey"\s+"{re.escape(branch)}"', current):
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"{app}"\n\t"Universe"\t\t"1"\n\t"StateFlags"\t\t"1026"\n'
            f'\t"installdir"\t\t"{folder}"\n\t"AutoUpdateBehavior"\t\t"0"\n'
            f'\t"UserConfig"\n\t{{\n\t\t"BetaKey"\t\t"{branch}"\n\t}}\n'
            f'\t"MountedConfig"\n\t{{\n\t\t"BetaKey"\t\t"{branch}"\n\t}}\n}}\n')
    config = root / "config/config.vdf"
    try:
        text = config.read_text(errors="replace")
    except OSError:
        return
    mapping = re.search(r'"CompatToolMapping"\s*\{', text, re.IGNORECASE)
    if mapping and re.search(rf'"{app}"\s*\{{', text[mapping.end():mapping.end() + 4000]):
        return   # already has one (a player's own choice stays)
    tools = sorted((root / "compatibilitytools.d").glob("GE-Proton*"), reverse=True)
    tool = tools[0].name if tools else "proton_experimental"
    entry = f'\n"{app}"\n{{\n"name"\t\t"{tool}"\n"config"\t\t""\n"priority"\t\t"250"\n}}'
    if mapping:
        text = text[:mapping.end()] + entry + text[mapping.end():]
    else:
        steam = re.search(r'"Steam"\s*\{', text, re.IGNORECASE)
        if not steam:
            return
        text = text[:steam.end()] + '\n"CompatToolMapping"\n{' + entry + "\n}" + text[steam.end():]
    tmp = config.with_suffix(".mudos-tmp")
    tmp.write_text(text)
    tmp.replace(config)


def _vdf_set(path: Path, section: str, values: dict[str, str], *, create: bool = False) -> None:
    """Set flat string keys inside the first block named `section` of a
    Valve KeyValues text file, adding any that are missing."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return
    head = re.search(rf'"{re.escape(section)}"\s*\{{', text, re.IGNORECASE)
    if not head and create and (root := re.search(r'"UserLocalConfigStore"\s*\{', text, re.IGNORECASE)):
        text = text[:root.end()] + f'\n\t"{section}"\n\t{{\n\t}}' + text[root.end():]
        head = re.search(rf'"{re.escape(section)}"\s*\{{', text, re.IGNORECASE)
    if not head:
        return
    # The block's end: the brace that closes it.
    depth, i = 1, head.end()
    while i < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    block = text[head.end():i - 1]
    indent = re.search(r"\n(\s*)\"", block)
    pad = indent.group(1) if indent else "\t"
    for key, value in values.items():
        line = re.compile(rf'^(\s*"{re.escape(key)}"\s*)"[^"]*"', re.MULTILINE | re.IGNORECASE)
        if line.search(block):
            block = line.sub(lambda m, value=value: m.group(1) + f'"{value}"', block, count=1)
        else:
            block = f'\n{pad}"{key}"\t\t"{value}"' + block
    tmp = path.with_suffix(".mudos-tmp")
    tmp.write_text(text[:head.end()] + block + text[i - 1:])
    tmp.replace(path)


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


MACHINE_ID_PATHS = (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id"))
_MACHINE_ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
_CDN_401_RE = re.compile(r"\b401\b|unauthorized", re.IGNORECASE)
_CDN_DEPOT_RE = re.compile(r"depot|all available servers|http status|manifest", re.IGNORECASE)


def _machine_id(paths: tuple[Path, ...] | None = None) -> str:
    for path in paths if paths is not None else MACHINE_ID_PATHS:
        try:
            val = path.read_text(encoding="ascii", errors="ignore").strip()
        except OSError:
            continue
        if _MACHINE_ID_RE.fullmatch(val):
            return val
    return ""


def _aurelia_socket() -> Path | None:
    env_sock = os.environ.get("AURELIA_DAEMON_SOCKET", "").strip()
    if env_sock:
        return Path(env_sock)
    mid = _machine_id()
    if not mid:
        return None
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / f"aurelia-{os.getuid()}-{mid}.sock"


def _is_transient_cdn_401(message: str) -> bool:
    return bool(not _refused(message) and _CDN_401_RE.search(message) and _CDN_DEPOT_RE.search(message))


def _aurelia_config_dir() -> Path:
    return Path(os.environ.get("AURELIA_CONFIG_DIR")
                or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "Aurelia")

def _read_manifest_installdir(manifest: Path) -> str:
    try:
        text = manifest.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r'"installdir"\s+"([^"]+)"', text, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _manifest_install_dirs(lib: Path) -> set[str]:
    dirs: set[str] = set()
    steamapps = lib / "steamapps"
    if not steamapps.is_dir():
        return dirs
    for acf in steamapps.glob("appmanifest_*.acf"):
        name = _read_manifest_installdir(acf)
        if name:
            dirs.add(name)
    return dirs


def _snapshot_common_dirs(lib: Path) -> set[str]:
    if not isinstance(lib, Path):
        return set()
    common = lib / "steamapps" / "common"
    if not common.is_dir():
        return set()
    try:
        return {p.name for p in common.iterdir()}
    except OSError:
        return set()


def _cleanup_failed_install(lib: Path, app_id: str, before_common: set[str]) -> None:
    """Remove unmanifested partial folders created by a failed or cancelled install."""
    if not isinstance(lib, Path):
        return
    steamapps = lib / "steamapps"
    if (steamapps / f"appmanifest_{app_id}.acf").exists():
        return
    downloading = steamapps / "downloading" / str(app_id)
    if downloading.exists() and not downloading.is_symlink():
        shutil.rmtree(downloading, ignore_errors=True)
        log.info("steam %s: removed partial downloading dir %s", app_id, downloading)
    common = steamapps / "common"
    if not common.is_dir():
        return
    manifested = {n.casefold() for n in _manifest_install_dirs(lib)}
    before_fold = {n.casefold() for n in before_common}
    for child in list(common.iterdir()):
        if child.is_symlink() or not child.is_dir():
            continue
        if child.name.casefold() in before_fold or child.name.casefold() in manifested:
            continue
        shutil.rmtree(child, ignore_errors=True)
        log.info("steam %s: removed orphaned install dir %s", app_id, child)


def _cleanup_leftover_uninstall(target: Path, app_id: str) -> None:
    """Remove an unmanifested leftover game directory after `aurelia uninstall`."""
    if target.is_symlink() or not target.is_dir():
        return
    if target.parent.name != "common" or target.parent.parent.name != "steamapps":
        return
    steam_root = target.parent.parent.parent
    if (steam_root / "steamapps" / f"appmanifest_{app_id}.acf").exists():
        return
    manifested = {n.casefold() for n in _manifest_install_dirs(steam_root)}
    if target.name.casefold() in manifested:
        return
    shutil.rmtree(target, ignore_errors=True)
    log.info("steam %s: removed leftover uninstall dir %s", app_id, target)


def _register_library_folder(vdf_path: Path, lib_path: Path) -> None:
    """Register `lib_path` in Steam's `libraryfolders.vdf` atomically if absent."""
    target = str(lib_path).rstrip("/")
    vdf_path.parent.mkdir(parents=True, exist_ok=True)
    if not vdf_path.is_file():
        text = (
            '"libraryfolders"\n{\n'
            '\t"0"\n\t{\n'
            f'\t\t"path"\t\t"{target}"\n'
            '\t\t"label"\t\t""\n'
            '\t\t"totalsize"\t\t"0"\n'
            '\t\t"apps"\n\t\t{\n\t\t}\n'
            '\t}\n'
            '}\n'
        )
        tmp = vdf_path.with_suffix(".mudos-tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(vdf_path)
        return
    text = vdf_path.read_text(encoding="utf-8", errors="replace")
    existing_paths = {m.group(1).rstrip("/") for m in re.finditer(r'"path"\s+"([^"]+)"', text, re.IGNORECASE)}
    if target in existing_paths:
        return
    head = re.search(r'"libraryfolders"\s*\{', text, re.IGNORECASE)
    if not head:
        return
    depth, i = 1, head.end()
    while i < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    if depth != 0:
        return
    block = text[head.end():i - 1]
    indices = [int(m.group(1)) for m in re.finditer(r'^\s*"(\d+)"\s*\{', block, re.MULTILINE)]
    next_idx = (max(indices) + 1) if indices else 0
    entry = (
        f'\t"{next_idx}"\n\t{{\n'
        f'\t\t"path"\t\t"{target}"\n'
        '\t\t"label"\t\t""\n'
        '\t\t"totalsize"\t\t"0"\n'
        '\t\t"apps"\n\t\t{\n\t\t}\n'
        '\t}\n'
    )
    updated = text[:i - 1] + entry + text[i - 1:]
    tmp = vdf_path.with_suffix(".mudos-tmp")
    tmp.write_text(updated, encoding="utf-8")
    tmp.replace(vdf_path)


def _aurelia_error(output: str) -> str:
    """Aurelia's --json errors are {"error": "...", "message": "..."}; find the last one."""
    for line in reversed(output.strip().splitlines()):
        value = _parse(line.encode())
        if value.get("message") or value.get("error"):
            return str(value.get("message") or value.get("error"))
    return ""
