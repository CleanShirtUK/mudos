"""GOG, through gogdl (Heroic's GOG downloader). Games run directly, DRM-free.

Sign-in happens once in the controller web view: GOG's login ends on
``embed.gog.com/on_login_success?code=…``; gogdl exchanges the code and keeps
(and refreshes) the token in its auth file. The owned-games list comes from
GOG's account API using that token; cover art from GOG's games database.
"""

from __future__ import annotations

import asyncio
import json
import logging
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

log = logging.getLogger("mudosd.gog")

CLIENT_ID = "46899977096215655"  # GOG Galaxy's public client id, as used by gogdl
LOGIN_URL = ("https://auth.gog.com/auth?client_id=" + CLIENT_ID +
             "&redirect_uri=https%3A%2F%2Fembed.gog.com%2Fon_login_success%3Forigin%3Dclient"
             "&response_type=code&layout=galaxy")
CAPTURE = r"embed\.gog\.com/on_login_success"
PRODUCTS = "https://embed.gog.com/account/getFilteredProducts?mediaType=1&sortBy=title&page={}"
USER = "https://embed.gog.com/userData.json"
GAMESDB = "https://gamesdb.gog.com/platforms/gog/external_releases/{}"
ACCOUNT_TTL = 120.0
COMET = Path("/usr/lib/mudos/mudos-with-comet")
FAILED_TTL = 10.0


class GogProvider(Provider):
    id = "gog"
    name = "GOG"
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
        bundled = self.ctx.paths.libexec / "bin" / "gogdl"
        if bundled.exists():
            return str(bundled)
        return shutil.which("gogdl") or ""

    @exe.setter
    def exe(self, value: str) -> None:
        self._exe_override = value

    @property
    def auth_file(self) -> Path:
        path = self.ctx.paths.provider_config(self.id)
        path.mkdir(parents=True, exist_ok=True)
        return path / "auth.json"

    @property
    def root(self) -> Path:
        return self.ctx.paths.install_root(self.id)

    def _cli(self, *args: str) -> list[str]:
        return [self.exe, "--auth-config-path", str(self.auth_file), *args]

    async def _token(self) -> str:
        """A valid access token (gogdl refreshes it when expired)."""
        try:
            out = await procutil.run(self._cli("auth"), timeout=60)
            creds = json.loads(out)
        except (procutil.CommandError, ValueError) as err:
            log.warning("gogdl auth failed: %s", str(err)[:300])
            raise ProviderError("GOG sign-in has expired; sign in again.") from err
        if not isinstance(creds, dict) or creds.get("error") or not creds.get("access_token"):
            raise ProviderError("GOG sign-in has expired; sign in again.")
        return str(creds["access_token"])

    def user_id(self) -> str:
        """The signed-in account's GOG user id, from gogdl's auth file."""
        try:
            data = json.loads(self.auth_file.read_text())
        except (OSError, ValueError):
            return ""
        creds = next(iter(data.values()), {}) if data and all(isinstance(v, dict) for v in data.values()) else data
        return str(creds.get("user_id") or "")

    async def _get(self, url: str, token: str | None = None) -> Any:
        def fetch() -> Any:
            headers = {"User-Agent": "mudos"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
                return json.load(r)
        return await asyncio.to_thread(fetch)

    # ---- status ------------------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not self.exe:
            return False, "gogdl is not installed"
        return True, ""

    async def account(self) -> dict | None:
        stamp, cached = self._account
        if time.monotonic() - stamp < ACCOUNT_TTL:
            return cached
        account = None
        if self.auth_file.exists():
            try:
                user = await self._get(USER, await self._token())
                if isinstance(user, dict) and user.get("isLoggedIn", True):
                    account = {"name": str(user.get("username") or "GOG")}
            except ProviderError:
                # No answer is often no network yet (boot): ask again soon, not
                # after the full TTL, so the library's retry gets a fresh answer.
                self._account = (time.monotonic() - ACCOUNT_TTL + FAILED_TTL, None)
                return None
            except Exception as err:  # noqa: BLE001 - offline: keep the last answer
                log.info("GOG account check failed: %s", err)
                return cached
        self._account = (time.monotonic(), account)
        return account

    def has_credentials(self) -> bool:
        return self.auth_file.is_file()

    # ---- sign in -----------------------------------------------------------
    async def sign_in_start(self) -> SignIn:
        return SignIn(method="webview", url=LOGIN_URL, capture=CAPTURE)

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        url = captured.split("\n", 1)[0].strip()
        code = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("code", [""])[0]
        if not code and url and "://" not in url and " " not in url and "=" not in url:
            code = url
        if not code:
            raise ProviderError("GOG did not return a sign-in code. Please try again.")
        try:
            out = await procutil.run(self._cli("auth", "--code", code), timeout=60)
            result = json.loads(out)
        except (procutil.CommandError, ValueError) as err:
            raise ProviderError("GOG sign-in failed. Please try again.") from err
        if not isinstance(result, dict) or result.get("error"):
            raise ProviderError("GOG sign-in failed. Please try again.")
        self._account = (NEVER, None)

    async def sign_out(self) -> None:
        self.auth_file.unlink(missing_ok=True)
        self._account = (NEVER, None)

    # ---- catalogue ---------------------------------------------------------
    async def catalogue(self) -> list[dict]:
        token = await self._token()
        products, page, pages = [], 1, 1
        while page <= pages:
            data = await self._get(PRODUCTS.format(page), token)
            pages = int(data.get("totalPages") or 1)
            products += [p for p in data.get("products") or [] if isinstance(p, dict)]
            page += 1
        installed = self._installed()
        covers = await self._covers([str(p["id"]) for p in products if "id" in p])
        entries = []
        for p in products:
            gid = str(p.get("id", ""))
            if not gid or p.get("isGame") is False:
                continue
            works = p.get("worksOn") or {}
            platform = "linux" if works.get("Linux") else "windows"
            inst = installed.get(gid)
            image = p.get("image") or ""
            landscape = f"https:{image}.jpg" if image.startswith("//") else ""
            art = {k: v for k, v in {"cover": covers.get(gid), "hero": landscape,
                                     "landscape": landscape}.items() if v}
            entries.append({
                "key": gid, "title": p.get("title") or gid,
                "platform": inst["platform"] if inst else platform,
                "installed": inst is not None,
                "install_path": inst["path"] if inst else None,
                "art": art,
                "extra": {"gogId": gid, "platform": platform},
            })
        return entries

    def _roots(self) -> list[Path]:
        storage = getattr(self.ctx, "storage", None)
        return storage.provider_roots(self.id) if storage else [self.root]

    def _installed(self) -> dict[str, dict]:
        """Installed games across all mounted storage drives, found by goggame-<id>.info."""
        found: dict[str, dict] = {}
        for root in self._roots():
            if not root.exists():
                continue
            for info in root.glob("*/goggame-*.info"):
                gid = info.stem.removeprefix("goggame-")
                marker = info.parent / ".mudos.json"
                platform = "windows"
                try:
                    platform = json.loads(marker.read_text()).get("platform", platform)
                except (OSError, ValueError):
                    pass
                found[gid] = {"path": str(info.parent), "platform": platform}
            # Linux builds keep the info file one level down (game/goggame-*.info).
            for info in root.glob("*/game/goggame-*.info"):
                gid = info.stem.removeprefix("goggame-")
                found.setdefault(gid, {"path": str(info.parent.parent), "platform": "linux"})
        return found

    async def _covers(self, ids: list[str]) -> dict[str, str]:
        """Vertical covers from GOG's games database; cached in the library."""
        covers: dict[str, str] = {}
        todo = []
        for gid in ids:
            known = self.ctx.db.game(f"{self.id}:{gid}")
            if known and known["art"].get("cover"):
                covers[gid] = known["art"]["cover"]
            else:
                todo.append(gid)
        sem = asyncio.Semaphore(8)

        async def one(gid: str) -> None:
            async with sem:
                try:
                    data = await self._get(GAMESDB.format(gid))
                    fmt = (data.get("game") or {}).get("vertical_cover", {}).get("url_format", "")
                    if fmt:
                        covers[gid] = fmt.replace("{formatter}", "").replace("{ext}", "jpg")
                except Exception:  # noqa: BLE001 - not every game is in gamesdb
                    pass

        await asyncio.gather(*(one(g) for g in todo))
        return covers

    def _clean_partial(self, target: Path, gid: str) -> None:
        """Remove an incomplete install directory left by an interrupted gogdl run.

        gogdl 1.4.1 can spin at 100% CPU forever when resuming over a truncated
        partial file (old_file_handle.read() returns b"" at EOF without breaking).
        Any directory containing this game's icon/partial marker without a
        completed ``goggame-<gid>.info`` is safe to wipe before starting fresh.
        """
        if not target.is_dir():
            return
        for entry in list(target.iterdir()):
            if not entry.is_dir():
                continue
            if (entry / f"goggame-{gid}.info").exists() or (entry / "game" / f"goggame-{gid}.info").exists():
                continue
            if (entry / f"goggame-{gid}.ico").exists() or (entry / f".mudos-partial-{gid}").exists():
                log.warning("removing incomplete GOG directory before retry: %s", entry)
                shutil.rmtree(entry, ignore_errors=True)

    # ---- lifecycle ---------------------------------------------------------
    async def install(self, game: dict, job: "Job", install_root=None) -> None:
        gid = game["extra"]["gogId"]
        platform = game["extra"].get("platform", "windows")
        target = install_root or self.root
        target.mkdir(parents=True, exist_ok=True)
        self._clean_partial(target, gid)
        before = set(target.iterdir())
        job.update(stage="Preparing", progress=-1, force=True)

        def on_line(line: str) -> None:
            if fields := windows.parse_progress(line):
                job.update(**fields)

        try:
            await procutil.stream(self._cli("download", gid, "--platform", platform, "--path",
                                            str(target), "--skip-dlcs", "--lang", "en-US"),
                                  on_line)
        except BaseException:
            # Clean up any newly created incomplete directory so the next retry
            # never hits gogdl's truncated-file resume infinite loop.
            for p in list(target.iterdir()):
                if p not in before and p.is_dir():
                    if not (p / f"goggame-{gid}.info").exists() and not (p / "game" / f"goggame-{gid}.info").exists():
                        shutil.rmtree(p, ignore_errors=True)
            raise
        # Remember the platform we installed for, next to the game.
        path = self._installed().get(gid, {}).get("path")
        if not path:
            new = [p for p in target.iterdir() if p not in before and p.is_dir()]
            path = str(new[0]) if len(new) == 1 else None
        if path:
            (Path(path) / ".mudos.json").write_text(json.dumps({"id": gid, "platform": platform}))

    # ---- updates -------------------------------------------------------------
    async def updates(self) -> list[str]:
        """Installed games whose build differs from GOG's newest for that
        platform (the build id in goggame-<id>.info against `gogdl info`)."""
        if not self.has_credentials():
            return []
        out = []
        for gid, inst in self._installed().items():
            have = installed_build(Path(inst["path"]), gid)
            if not have:
                continue
            try:
                info = json.loads(await procutil.run(self._cli("info", gid, "--platform", inst["platform"]),
                                                     timeout=120))
            except (procutil.CommandError, ValueError) as err:
                log.info("gog %s: update check failed: %s", gid, err)
                continue
            latest = str((info or {}).get("buildId") or "") if isinstance(info, dict) else ""
            if latest and latest != have:
                out.append(gid)
        return out

    async def update(self, game: dict, job: "Job") -> None:
        gid = game["extra"]["gogId"]
        inst = self._installed().get(gid)
        if not inst:
            raise ProviderError(f"{game['title']} is not installed")
        job.update(stage="Preparing", progress=-1, force=True)

        def on_line(line: str) -> None:
            if fields := windows.parse_progress(line):
                job.update(**fields)

        # As Heroic does: update and repair take the game's own folder.
        await procutil.stream(self._cli("update", gid, "--platform", inst["platform"], "--path", inst["path"],
                                        "--skip-dlcs", "--lang", "en-US"), on_line)

    async def uninstall(self, game: dict) -> None:
        gid = game["extra"]["gogId"]
        inst = self._installed().get(gid)
        # The Wine prefix stays: most Windows games keep their saves in it,
        # and a reinstall uses it again.
        if inst and inst["path"] and Path(inst["path"]).exists():
            await procutil.run(["rm", "-rf", "--", inst["path"]], timeout=900)

    async def launch(self, game: dict) -> LaunchSpec:
        gid = game["extra"]["gogId"]
        inst = self._installed().get(gid)
        if not inst:
            raise ProviderError(f"{game['title']} is not installed")
        # Comet beside it: GOG Galaxy's service, for achievements.
        comet = {"MUDOS_COMET_AUTH": str(self.auth_file),
                 "MUDOS_COMET_USER": ((await self.account()) or {}).get("name", "")}
        comet_wrap = self.ctx.paths.libexec / "mudos-with-comet"
        if not comet_wrap.is_file():
            comet_wrap = COMET
        cli_args = self._cli("launch", inst["path"], gid, "--platform", inst["platform"])
        args = [str(comet_wrap), *cli_args] if comet_wrap.is_file() else cli_args
        if (task := skip_launcher(Path(inst["path"]), gid)) is not None:
            args += ["--prefer-task", str(task)]
        if inst["platform"] == "linux":
            return LaunchSpec(argv=[*args, "--no-wine"], env=comet)
        if not windows.umu_run():
            raise ProviderError("umu-launcher is needed to run Windows games")
        prefix = windows.prefix_for(self.ctx.paths.games, self.id, gid)
        env = await windows.umu_env("gog", gid, prefix)
        await windows.prepare_prefix(self.ctx.paths.home, prefix, env)
        await windows.prepare_galaxy(prefix, env)
        return LaunchSpec(argv=[*args, "--wine", windows.umu_run(), "--wine-prefix", str(prefix)],
                          env={**env, **comet})


def skip_launcher(path: Path, gid: str) -> int | None:
    """The play task to start instead of the primary one, when the primary is a
    settings launcher (a mouse-only window: resolution, controls, PLAY) and
    the game's own executable is listed beside it. None: the primary."""
    try:
        info = json.loads((path / f"goggame-{gid}.info").read_text())
    except (OSError, ValueError):
        return None
    tasks = info.get("playTasks") or []
    def is_launcher(task: dict) -> bool:
        return "launcher" in (task.get("path") or "").lower() or "launcher" in (task.get("name") or "").lower()
    primary = next((t for t in tasks if t.get("isPrimary")), None)
    if not primary or not is_launcher(primary):
        return None
    for index, task in enumerate(tasks):
        if (task is not primary and task.get("category", "game") == "game" and task.get("type", "FileTask") == "FileTask"
                and (task.get("path") or "").lower().endswith(".exe") and not is_launcher(task)):
            return index
    return None


def installed_build(folder: Path, gid: str) -> str:
    """The build id GOG wrote beside an installed game, or ""."""
    for info in (folder / f"goggame-{gid}.info", folder / "game" / f"goggame-{gid}.info"):
        try:
            return str(json.loads(info.read_text(encoding="utf-8", errors="replace")).get("buildId") or "")
        except (OSError, ValueError, AttributeError):
            continue
    return ""
