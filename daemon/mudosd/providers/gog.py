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
import os
import shlex
import shutil
import time
import urllib.error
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
REDIST_TIMEOUT = 600.0   # one redistributable's installer, at most
REDIST_MARKER = ".mudos-gog-redist.json"   # in a prefix: what has been installed there


UNREACHABLE = "Can't reach GOG. Check the internet connection, then try again. You are still signed in."
UNCHECKED = "GOG's sign-in could not be checked. Try again in a moment."
# GOG's sign-in service, asked with nothing: it answers 400.
TOKEN_SERVICE = "https://auth.gog.com/token"


def _has_token(creds: Any) -> bool:
    return isinstance(creds, dict) and not creds.get("error") and bool(creds.get("access_token"))


def _gog_answers() -> bool:
    """Whether the service that renews sign-ins is up and in reach."""
    try:
        with urllib.request.urlopen(urllib.request.Request(TOKEN_SERVICE, headers={"User-Agent": "mudos"}), timeout=8):
            return True
    except urllib.error.HTTPError as err:
        return err.code < 500 and err.code != 429
    except (OSError, ValueError):       # no network, no name, a bad certificate
        return False


class GogProvider(Provider):
    id = "gog"
    name = "GOG"
    kind = "store"
    needs_account = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._exe_override: str | None = None
        self._account: tuple[float, dict | None] = (NEVER, None)
        self._refused = ""      # what GOG's last refusal to renew the sign-in says

    def refused(self) -> str:
        return self._refused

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
        """A valid access token (gogdl refreshes it when expired).

        Single-flight (v1 review P1-14): the library refresh, the shell's
        providers call and Social's friends list all asked at a cold boot,
        and each `gogdl auth` refreshed the same auth.json at once. One call
        runs; the others wait for it, and its token is kept until shortly
        before it expires (or until auth.json changes: a new sign-in)."""
        try:
            mtime = self.auth_file.stat().st_mtime_ns
        except OSError:
            mtime = 0
        cached = getattr(self, "_token_cache", None)
        if cached and cached[2] == mtime and time.monotonic() < cached[0]:
            return cached[1]
        task = getattr(self, "_token_task", None)
        if task is None or task.done():
            task = self._token_task = asyncio.ensure_future(self._fetch_token())
        return await asyncio.shield(task)

    async def fresh_token(self) -> str:
        """GOG turned the kept token away: ask gogdl again."""
        self._token_cache = None
        return await self._token()

    async def _fetch_token(self) -> str:
        try:
            out = await procutil.run(self._cli("auth"), timeout=60)
            creds = json.loads(out)
        except (procutil.CommandError, ValueError) as err:
            # gogdl itself failed (it crashed, or took too long): no answer from GOG.
            log.warning("gogdl auth failed (%s)", f"exit {err.code}" if isinstance(err, procutil.CommandError)
                        else type(err).__name__)      # its answer is the sign-in itself
            raise ProviderError(UNCHECKED if await asyncio.to_thread(_gog_answers) else UNREACHABLE) from err
        if not _has_token(creds):
            # No token: GOG refused to renew it, or could not be asked. gogdl
            # prints null for both. Only a second no, with GOG answering
            # before and after it, is a refusal.
            self._refused = ""
            if not await asyncio.to_thread(_gog_answers):
                raise ProviderError(UNREACHABLE)
            try:
                creds = json.loads(await procutil.run(self._cli("auth"), timeout=60))
            except (procutil.CommandError, ValueError) as err:
                raise ProviderError(UNCHECKED) from err
            if not _has_token(creds):
                if not await asyncio.to_thread(_gog_answers):
                    raise ProviderError(UNREACHABLE)
                self._refused = "GOG sign-in has expired; sign in again."
                raise ProviderError(self._refused)
        self._refused = ""
        token = str(creds["access_token"])
        try:
            life = float(creds.get("expires_in") or 0)
            if creds.get("loginTime"):      # expires_in counts from there, not from now
                life += float(creds["loginTime"]) - time.time()
        except (TypeError, ValueError):
            life = 0.0
        try:
            mtime = self.auth_file.stat().st_mtime_ns     # after gogdl wrote any refresh
        except OSError:
            mtime = 0
        if life > 120:
            self._token_cache = (time.monotonic() + min(life - 60, 1800), token, mtime)
        return token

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
        self._refused = ""

    async def sign_out(self) -> None:
        self.auth_file.unlink(missing_ok=True)
        self._refused = ""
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
                "extra": {"gogId": gid, "platform": platform,
                          "builds": [b for b, key in (("linux", "Linux"), ("windows", "Windows")) if works.get(key)]},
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

    def _manifest_path(self, gid: str) -> Path:
        cfg = os.environ.get("GOGDL_CONFIG_PATH")
        base = Path(cfg) / "heroic_gogdl" if cfg else Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "heroic_gogdl"
        return base / "manifests" / str(gid)

    # ---- lifecycle ---------------------------------------------------------
    async def builds(self, game: dict) -> list[str]:
        """What GOG has it for, of what Mudos can run; Linux first."""
        return list(game["extra"].get("builds") or [])

    async def install(self, game: dict, job: "Job", install_root=None) -> None:
        gid = game["extra"]["gogId"]
        picked = (self.ctx.db.setting("install_platform", {}) or {}).get(f"{self.id}:{gid}")
        platform = picked if picked in ("linux", "windows") else game["extra"].get("platform", "windows")
        target = install_root or self.root
        target.mkdir(parents=True, exist_ok=True)
        # An interrupted GOG download starts again from nothing (the partial
        # folder is wiped, see _clean_partial): the queue must not promise
        # "keeps what arrived", nor pause it to let another download go first
        # (v1 review P1-12).
        if hasattr(job, "resumable"):
            job.resumable = False
        await asyncio.to_thread(self._clean_partial, target, gid)
        if not any(target.glob(f"*/goggame-{gid}.info")) and not any(target.glob(f"*/game/goggame-{gid}.info")):
            self._manifest_path(gid).unlink(missing_ok=True)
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
            # Off the event loop: tens of thousands of files froze every RPC.
            def wipe_new() -> None:
                for p in list(target.iterdir()):
                    if p not in before and p.is_dir():
                        # Whole, or another game that came here meanwhile.
                        if not any(p.glob("goggame-*.info")) and not any(p.glob("game/goggame-*.info")) \
                                and not (p / ".mudos.json").exists():
                            shutil.rmtree(p, ignore_errors=True)
            await asyncio.shield(asyncio.to_thread(wipe_new))
            raise
        # Remember the platform we installed for, next to the game.
        path = self._installed().get(gid, {}).get("path")
        if not path:
            raise ProviderError(f"{game['title']} did not finish installing.")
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
        # The Wine prefix (saves are in it) is the saves' to clear: see
        # CloudSaves.after_uninstall.
        if inst and inst["path"] and Path(inst["path"]).exists():
            await procutil.run(["rm", "-rf", "--", inst["path"]], timeout=900)
        self._manifest_path(gid).unlink(missing_ok=True)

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
        await self._install_redists(gid, game["title"], Path(inst["path"]), prefix, env)
        return LaunchSpec(argv=[*args, "--wine", windows.umu_run(), "--wine-prefix", str(prefix)],
                          env={**env, **comet})


    # ---- redistributables ----------------------------------------------------
    @property
    def redist_dir(self) -> Path:
        """GOG's shared redistributables (__redist/<id>/…), as gogdl downloads them."""
        return self.ctx.paths.data / "gog-redist"

    def _manifest(self, gid: str) -> dict:
        base = Path(os.environ.get("GOGDL_CONFIG_PATH") or self.ctx.paths.home / ".config")
        try:
            return json.loads((base / "heroic_gogdl" / "manifests" / gid).read_text())
        except (OSError, ValueError):
            return {}

    async def _install_redists(self, gid: str, title: str, game_dir: Path, prefix: Path,
                               env: dict[str, str]) -> None:
        """What the game's GOG manifest says it needs (PhysX, Visual C++,
        DirectX, ...), installed in its prefix once, as GOG Galaxy does on a
        game's first start. Without them some games exit at once (O2)."""
        needed = game_dependencies(self._manifest(gid))
        marker = prefix / REDIST_MARKER
        try:
            done = set(json.loads(marker.read_text()))
        except (OSError, ValueError):
            done = set()
        todo = [d for d in needed if d not in done]
        if not todo or not windows.umu_run():
            return
        stage = self.ctx.launcher.set_stage
        stage(f"Installing what {title} needs…", "Downloading from GOG")
        repo_file = self.redist_dir / ".gogdl-redist-manifest"
        try:
            have = set(json.loads(repo_file.read_text()).get("HGLInstalled") or [])
        except (OSError, ValueError):
            have = set()
        self.redist_dir.mkdir(parents=True, exist_ok=True)
        try:
            # Every id kept so far as well: gogdl keeps only those it is given.
            await procutil.run(self._cli("redist", "--ids", ",".join(sorted(have | set(todo))),
                                         "--path", str(self.redist_dir)), timeout=1800)
            repo = json.loads(repo_file.read_text())
        except (procutil.CommandError, asyncio.TimeoutError, OSError, ValueError) as err:
            log.warning("%s: could not download GOG redistributables %s: %s", title, todo, err)
            return
        depots = {d.get("dependencyId"): d for d in repo.get("depots") or []}
        for dep in todo:
            depot = depots.get(dep) or {}
            exe = (depot.get("executable") or {})
            rel = str(exe.get("path") or "")
            if rel:
                # Shared ones under __redist; a game's own beside the game.
                path = (self.redist_dir if rel.startswith("__redist") else game_dir) / rel
                if not path.is_file():
                    log.warning("%s: %s's installer is missing (%s)", title, dep, path)
                    continue
                stage(f"Installing {depot.get('readableName') or dep}…", f"For {title}, once")
                ok = await _run_in_prefix(path, str(exe.get("arguments") or ""), prefix, env)
                log.info("%s: %s installed in its prefix%s", title, dep, "" if ok else " (installer did not finish)")
            done.add(dep)
            marker.write_text(json.dumps(sorted(done)))


def game_dependencies(manifest: dict) -> list[str]:
    """A GOG game's redistributables, from its saved gogdl manifest: v2
    lists them; v1 marks the depots that are one."""
    deps = manifest.get("dependencies")
    if isinstance(deps, list):
        return [str(d) for d in deps if d]
    depots = (manifest.get("product") or {}).get("depots") or []
    return [str(d["redist"]) for d in depots if isinstance(d, dict) and d.get("redist")]


async def _run_in_prefix(exe: Path, arguments: str, prefix: Path, env: dict[str, str]) -> bool:
    """One installer, silently, in the game's prefix; True when it finished."""
    proc = await asyncio.create_subprocess_exec(
        windows.umu_run(), str(exe), *shlex.split(arguments),
        env={**os.environ, **env, "WINEPREFIX": str(prefix), "PROTON_VERB": "run"},
        cwd=str(exe.parent), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(proc.wait(), REDIST_TIMEOUT)
        return True
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return False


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
