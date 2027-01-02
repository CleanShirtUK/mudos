"""Opt-in itch.io library. Butler owns the credentials and installation records."""

import asyncio
import base64
import hashlib
import os
import re
import secrets
import shutil
import tempfile
import time
import urllib.parse
import zipfile
from contextlib import suppress
from pathlib import Path

from .. import procutil
from . import windows
from .base import NEVER, LaunchSession, LaunchSpec, Provider, ProviderError, SignIn
from .butlerd import Butler, RpcError

CLIENT_ID = "280210ca48b7e3c1aae4abc8f95b37ca"
REDIRECT = "mudos://itchio/oauth"
NOT_CONFIGURED = "itch.io sign-in is not set up yet."

BUTLER_CHANNEL = "linux-amd64-head"
BUTLER_VERSION = "14520a9ce53420f46d9f79860c166aefe7f7b47a"
BUTLER_URL = f"https://broth.itch.zone/butler/{BUTLER_CHANNEL}/{BUTLER_VERSION}/archive/default"
BUTLER_SHA256 = "847dca3f2723541fb44e30664026d8ab7c0a0589f7e1d15b0f021abc09277c1f"
_MAX_BUTLER_BYTES = 64 * 1024 * 1024
_ADULT_TAGS = frozenset({"nsfw", "adult", "18+", "eroge", "hentai", "porn"})


def _safe_extract_zip(archive: Path, dest: Path) -> None:
    resolved_dest = dest.resolve()
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            mode = info.external_attr >> 16
            if (mode & 0o170000) == 0o120000:
                raise ProviderError("The Butler archive contains an unsafe symlink.")
            if not info.filename or info.filename.startswith(("/", "\\")) or "\x00" in info.filename:
                raise ProviderError("The Butler archive contains an unsafe path.")
            target = (resolved_dest / info.filename).resolve()
            if not target.is_relative_to(resolved_dest):
                raise ProviderError("The Butler archive contains a path outside its folder.")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)


def _is_adult(game: dict) -> bool:
    if game.get("hasAdultContent") or game.get("adult"):
        return True
    tags = game.get("tags") or game.get("traits") or []
    for tag in tags:
        val = (tag.get("name") or tag.get("slug") or "") if isinstance(tag, dict) else str(tag)
        if val.strip().lower() in _ADULT_TAGS:
            return True
    return False


def platform(item):
    tags = item.get("platforms") or {}
    scanned = item.get("scannedPlatforms") or []
    for system in ("linux", "windows"):
        if tags.get(system) or any(p.startswith(system + "-") for p in scanned):
            return system
    return ""


def preferred(uploads):
    for system in ("linux", "windows"):
        for upload in uploads:
            if (platform(upload) == system and upload.get("type") == "default"
                    and not upload.get("demo") and not upload.get("preorder")):
                return upload
    raise ProviderError("No Linux or Windows download is available.")


class ItchioProvider(Provider):
    id = "itchio"
    name = "itch.io"
    kind = "store"
    needs_account = True

    def __init__(self, ctx):
        super().__init__(ctx)
        libexec = getattr(ctx.paths, "libexec", None)
        bundled_butler = Path(libexec) / "butler" / "butler" if isinstance(libexec, (str, os.PathLike)) else None
        butler_exe = (
            bundled_butler
            if bundled_butler is not None and bundled_butler.is_file() and os.access(bundled_butler, os.X_OK)
            else ctx.paths.data / "tools/butler/butler"
        )
        self.butler = Butler(
            butler_exe,
            ctx.paths.provider_config(self.id) / "butler.db",
            ctx.profile == "handheld",
        )
        self._locations = asyncio.Lock()
        self._butler_lock = asyncio.Lock()
        self._launches = set()
        self._login = None
        self._account = (NEVER, None)

    async def available(self):
        if not CLIENT_ID:
            return False, NOT_CONFIGURED
        return True, ""

    async def ensure_butler(self):
        exe = self.butler.exe
        stamp = exe.parent / ".version"
        if exe.is_file() and os.access(exe, os.X_OK) and (not stamp.is_file() or stamp.read_text().strip() == BUTLER_VERSION):
            return exe
        async with self._butler_lock:
            if exe.is_file() and os.access(exe, os.X_OK) and (not stamp.is_file() or stamp.read_text().strip() == BUTLER_VERSION):
                return exe
            dest_dir = exe.parent
            dest_dir.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest_dir.parent) as work:
                work_p = Path(work)
                archive = work_p / "butler.zip"
                await procutil.run(
                    [
                        "curl", "--user-agent", "mudos", "--fail", "--silent", "--show-error",
                        "--location", "--proto", "=https", "--proto-redir", "=https",
                        "--connect-timeout", "30", "--speed-limit", "1000", "--speed-time", "60",
                        "--max-filesize", str(_MAX_BUTLER_BYTES),
                        "--output", str(archive), BUTLER_URL,
                    ],
                    timeout=300,
                )
                digest = await asyncio.to_thread(
                    lambda: hashlib.file_digest(archive.open("rb"), "sha256").hexdigest()
                )
                if digest != BUTLER_SHA256:
                    raise ProviderError("The Butler download failed its checksum.")
                stage = work_p / "stage"
                stage.mkdir()
                await asyncio.to_thread(_safe_extract_zip, archive, stage)
                staged_exe = stage / "butler"
                if not staged_exe.is_file():
                    raise ProviderError("The Butler archive did not contain the butler binary.")
                staged_exe.chmod(0o755)
                (stage / ".version").write_text(BUTLER_VERSION + "\n")
                backup = None
                if dest_dir.exists():
                    backup = dest_dir.parent / f".{dest_dir.name}.old"
                    shutil.rmtree(backup, ignore_errors=True)
                    dest_dir.rename(backup)
                try:
                    stage.rename(dest_dir)
                except OSError:
                    if backup is not None and backup.exists() and not dest_dir.exists():
                        backup.rename(dest_dir)
                    raise
                if backup is not None:
                    shutil.rmtree(backup, ignore_errors=True)
            return exe

    @property
    def profile(self):
        return self.ctx.db.setting("itchio.profile", 0)

    def has_credentials(self):
        return bool(self.profile)

    def _remember(self, profile):
        self.ctx.db.set_setting("itchio.profile", profile["id"])
        user = profile.get("user") or {}
        self._account = (time.monotonic(), {"name": user.get("username") or self.name})

    async def account(self):
        profile = self.profile
        if not profile:
            return None
        stamp, cached = self._account
        if time.monotonic() - stamp < 300:
            return cached
        try:
            saved = await self.butler.call("Profile.List")
            if not any(p["id"] == profile for p in saved.get("profiles") or []):
                if self.profile == profile:
                    self.ctx.db.set_setting("itchio.profile", 0)
                return None
            result = await self.butler.call("Profile.UseSavedLogin", {"profileId": profile}, timeout=5)
        except ProviderError:
            return None
        if self.profile == profile and result["profile"]["id"] == profile:
            self._remember(result["profile"])
            return self._account[1]

    async def sign_in_start(self):
        if not CLIENT_ID:
            raise ProviderError(NOT_CONFIGURED)
        await self.ensure_butler()
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self._login = (state, verifier, time.monotonic())
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        query = urllib.parse.urlencode({
            "client_id": CLIENT_ID, "redirect_uri": REDIRECT, "scope": "profile:me profile:owned game:view:uploads",
            "response_type": "code", "state": state, "code_challenge_method": "S256",
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii"),
        })
        return SignIn(method="webview", url="https://itch.io/user/oauth?" + query,
                      capture="^" + re.escape(REDIRECT) + r"\?", session=state)

    async def sign_in_cancel(self):
        self._login = None

    async def sign_in_complete(self, captured, session=""):
        await self.ensure_butler()
        attempt, self._login = self._login, None
        callback = captured.partition("\n")[0]
        uri, _, query = callback.partition("?")
        fields = urllib.parse.parse_qs(query, keep_blank_values=True)
        codes = fields.get("code", [])
        if (not attempt or not CLIENT_ID or time.monotonic() - attempt[2] > 600
                or uri != REDIRECT or "#" in callback or "error" in fields
                or fields.get("state") != [attempt[0]] or session != attempt[0]
                or len(codes) != 1 or not codes[0]):
            raise ProviderError("itch.io sign-in failed. Try again.")
        result = await self.butler.call("Profile.LoginWithOAuthCode", {
            "clientId": CLIENT_ID, "redirectUri": REDIRECT, "codeVerifier": attempt[1], "code": codes[0]})
        self._remember(result["profile"])

    async def sign_out(self):
        await self.sign_in_cancel()
        if self.profile:
            with suppress(ProviderError):
                await self.butler.call("Profile.Forget", {"profileId": self.profile})
        self.ctx.db.set_setting("itchio.profile", 0)
        self.recheck_account()
        if web := getattr(self.ctx, "web", None):
            web.forget(self.id)

    async def _pages(self, method, **params):
        while True:
            result = await self.butler.call(method, params)
            if result.get("stale"):
                raise ProviderError("Could not refresh the itch.io library.")
            for item in result.get("items") or []:
                yield item
            cursor = result.get("nextCursor")
            if not cursor:
                break
            if cursor == params.get("cursor"):
                raise ProviderError("Could not read the itch.io library.")
            params["cursor"] = cursor

    async def _owned(self, profile):
        games = {}
        async for item in self._pages("Fetch.ProfileOwnedKeys", profileId=profile, fresh=True):
            gid = item.get("gameId") or (item.get("game") or {}).get("id")
            if not gid:
                continue
            game = item.get("game")
            if not game:
                result = await self.butler.call("Fetch.Game", {"gameId": gid, "fresh": True})
                game = result.get("game")
            if game and game["id"] == gid:
                games[str(gid)] = game
        return games

    async def _caves(self, **filters):
        return [cave async for cave in self._pages("Fetch.Caves", filters=filters)
                if (cave.get("stats") or {}).get("installedAt")]

    async def _cave(self, game):
        caves = await self._caves(gameId=int(game["key"]))
        for cave in caves:
            if str(cave["game"]["id"]) == game["key"]:
                if (expected := (game.get("extra") or {}).get("caveId")) and cave["id"] != expected:
                    continue
                return cave
        raise ProviderError("This game is not installed.")

    async def catalogue(self):
        profile = self.profile
        if not profile:
            return []
        await self.ensure_butler()
        games = await self._owned(profile)
        entries = {key: self._entry(game) for key, game in games.items()}
        for cave in await self._caves():
            game = cave["game"]
            key = str(game["id"])
            if key not in entries or not entries[key]["installed"]:
                entries[key] = self._entry(games.get(key, game), cave)
        if self.profile != profile:
            raise ProviderError("The itch.io account changed. Try again.")
        return list(entries.values())

    def _entry(self, game, cave=None):
        cave = cave or {}
        info = cave.get("installInfo") or {}
        system = platform(cave.get("upload") or {}) or platform(game)
        cover = game.get("stillCoverUrl") or game.get("coverUrl")
        extra = {"caveId": cave["id"]} if cave else {}
        if _is_adult(game):
            extra["adult"] = True
        if not cave and not system:
            if game.get("type") in ("html", "flash", "unity") or game.get("embed"):
                extra["unsupported"] = "This game only runs in a browser."
            elif game.get("platforms"):
                extra["unsupported"] = "This game has no Linux or Windows download."
        return {
            "key": str(game["id"]), "title": game["title"], "platform": system,
            "installed": bool(cave), "install_path": info.get("installFolder"),
            "install_size": info.get("installedSize", 0),
            "art": {"cover": cover} if cover else {},
            "extra": extra,
        }

    async def _location(self, root):
        async with self._locations:
            locations = await self.butler.call("Install.Locations.List")
            for item in locations.get("installLocations") or []:
                if item["path"] == str(root):
                    return item["id"]
            added = await self.butler.call("Install.Locations.Add", {"path": str(root)})
            return added["installLocation"]["id"]

    async def _require_key(self, game_id, profile):
        if not profile:
            raise ProviderError("Sign in to itch.io first.")
        # Queue can silently claim a bundle entitlement. Require a materialized
        # download key on this profile, even for a game we already have on disk.
        access = await self.butler.call("Fetch.GameOwnership", {"gameId": game_id, "profileId": profile})
        if (profile != self.profile or not access.get("owned") or not access.get("downloadKeyId")
                or access.get("stale")):
            raise ProviderError("This account needs a download key for this game.")

    async def install(self, game, job, install_root=None):
        if reason := (game.get("extra") or {}).get("unsupported"):
            raise ProviderError(reason)
        await self.ensure_butler()
        profile = self.profile
        key = game["key"]
        if not profile:
            raise ProviderError("Sign in to itch.io first.")
        owned = (await self._owned(profile)).get(key)
        if not owned:
            raise ProviderError("You need to own this game to install it.")
        await self._require_key(int(key), profile)
        uploads = await self.butler.call("Fetch.GameUploads", {"gameId": int(key), "fresh": True})
        upload = preferred(uploads.get("uploads") or [])
        root = install_root or self.ctx.paths.install_root(self.id)
        await self._download(job, {"reason": "install", "game": owned, "upload": upload,
                                   "profileId": profile, "installLocationId": await self._location(root)})

    async def _download(self, job, params):
        def progress(method, data):
            if method == "Progress":
                job.update(stage="Downloading", progress=data["progress"], rate=data.get("bps", 0))

        async def answer(method, data):
            if method == "PickUpload":
                uploads = data["uploads"]
                return {"index": uploads.index(preferred(uploads))}

        profile = params["profileId"]
        if self.profile != profile:
            raise ProviderError("Sign in to itch.io again.")
        # Downloads owns scheduling. Reuse the exact staging folder on resume.
        pending = getattr(job, "_itchio_pending", None)
        job._itchio_pending = None
        if pending and pending[0] == profile:
            queued = pending[1]
        else:
            queued = await self.butler.call("Install.Queue", params, request=answer)
        perform = {"id": queued["id"], "stagingFolder": queued["stagingFolder"]}
        worker = asyncio.create_task(self.butler.call(
            "Install.Perform", perform, notify=progress, request=answer, timeout=None))
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            with suppress(ProviderError):
                await self.butler.call("Install.Cancel", {"id": perform["id"]}, timeout=5)
            # Let Butler close the staging files before Downloads reuses them.
            with suppress(ProviderError, asyncio.TimeoutError):
                await asyncio.wait_for(worker, 5)
            if job._stop:
                job._itchio_pending = (profile, perform)
            raise

    async def uninstall(self, game):
        cave = await self._cave(game)
        await self.butler.call("Uninstall.Perform", {"caveId": cave["id"]}, timeout=900)

    async def _updates(self):
        if not self.profile:
            return {}
        result = await self.butler.call("CheckUpdate", timeout=300)
        return {item["caveId"]: item["choices"][0] for item in result.get("updates") or []
                if item.get("direct") and item.get("choices")}

    async def updates(self):
        changes = await self._updates()
        return [str(cave["game"]["id"]) for cave in await self._caves() if cave["id"] in changes]

    async def update(self, game, job):
        cave = await self._cave(game)
        choice = (await self._updates()).get(cave["id"])
        if not choice:
            raise ProviderError("No update is available.")
        profile = self.profile
        await self._require_key(cave["game"]["id"], profile)
        await self._download(job, {"reason": "update", "caveId": cave["id"], "profileId": profile,
                                   "upload": choice["upload"], "build": choice.get("build")})

    async def launch(self, game):
        await self.ensure_butler()
        cave = await self._cave(game)
        params = {"caveId": cave["id"], "profileId": self.profile}
        try:
            info = await self.butler.call("Launch.Inspect", {"caveId": cave["id"]})
            params["target"] = _selector(info)
            return await self._external(game, params)
        except RpcError as err:
            if err.code != -32601:
                raise
        # Only method-not-found permits a second launch request.
        params.pop("target", None)
        return LaunchSpec(argv=[], handoff=lambda: self._handoff(params))

    async def _external(self, game, params):
        loop = asyncio.get_running_loop()
        ready, started, crashed = loop.create_future(), loop.create_future(), loop.create_future()

        async def answer(method, data):
            if method == "ExternalLaunch" and not ready.done():
                ready.set_result(data)
                return {"started": await started}
            if method == "ExternalLaunch.Wait" and started.done():
                return {"crashed": await crashed}

        task = asyncio.create_task(self.butler.call("Launch.External", params, request=answer, timeout=None))
        session = LaunchSession(started, crashed, task)
        try:
            await _until_ready(ready, task)
            data = ready.result()
            target = data["target"]
            if target["relativePath"] != params["target"]["relativePath"]:
                raise ProviderError("Butler picked a different game file.")
            argv = [target["fullTargetPath"], *(data.get("args") or [])]
            env = {}
            if params["target"]["flavor"] == "windows":
                runner = windows.umu_run()
                if not runner:
                    raise ProviderError("Install umu-launcher to play Windows games.")
                prefix = windows.prefix_for(self.ctx.paths.games, self.id, game["key"])
                env = await windows.umu_env(self.id, game["key"], prefix)
                argv.insert(0, runner)
            session.private_env = data.get("env") or {}
            return LaunchSpec(argv=argv, env=env, session=session,
                              cwd=data.get("workingDirectory") or data["installFolder"])
        except BaseException:
            await session.abort()
            raise

    async def _handoff(self, params):
        # Older releases own the process. Wait for confirmation after save sync.
        running = asyncio.get_running_loop().create_future()

        def notify(method, data):
            if method == "LaunchRunning" and not running.done():
                running.set_result(True)

        async def answer(method, data):
            if method == "PickManifestAction":
                actions = data["actions"]
                index = next((i for i, a in enumerate(actions) if a["name"] == "play"), -1)
                return {"index": index}

        task = asyncio.create_task(self.butler.call(
            "Launch", {**params, "allowedStrategies": ["native"],
                       "prereqsDir": str(self.butler.database.parent / "prereqs")},
            notify=notify, request=answer, timeout=None))
        try:
            await _until_ready(running, task)
        except ProviderError:
            raise ProviderError("Butler could not start this game.") from None
        self._launches.add(task)
        task.add_done_callback(self._ended)

    def _ended(self, task):
        self._launches.discard(task)
        if not task.cancelled():
            task.exception()


async def _until_ready(ready, task):
    try:
        done, _ = await asyncio.wait([ready, task], timeout=90, return_when=asyncio.FIRST_COMPLETED)
        if task in done:
            await task
        if ready not in done:
            raise ProviderError("Butler could not start this game.")
    finally:
        if not ready.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _selector(info):
    actions = info.get("actions") or []
    choices = []
    for action in actions:
        entry = action["action"]
        if entry["name"] == "play" or len(actions) == 1:
            for match in action.get("matches") or []:
                candidate = match.get("candidate") or {}
                choices.append({"actionName": entry["name"], "actionPath": entry["path"],
                                "relativePath": match["relativePath"], "flavor": candidate.get("flavor")})
    if not actions:
        choices = [{"relativePath": c["path"], "flavor": c["flavor"]} for c in info.get("candidates") or []]
    for flavors in (("linux", "script"), ("windows",)):
        matches = [c for c in choices if c["flavor"] in flavors]
        if len(matches) == 1:
            return matches[0]
        if matches:
            break
    raise ProviderError("Could not pick a game file to start.")
