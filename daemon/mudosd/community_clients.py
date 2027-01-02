"""Community clients and private-server wrappers for PC games, declared as
recipes (``recipes/community-clients/*.toml``), in the spirit of
``recipes/ports``: each says which games it is for, where its releases are,
how it is laid out on disk, and how it changes the game's start.

A community client is how some games stay playable when their own client no
longer can: skate. under EA Javelin (which refuses Linux) plays offline and on
community servers through ReSkate; Titanfall 2's multiplayer lives on through
Northstar. The library keeps such a game installable when its anti-cheat would
otherwise rule it out, and its page offers the client beside Play.

Recipe::

    id = "reskate"                     # file name too
    name = "ReSkate"
    summary = "Offline play, community servers and mods"
    homepage = "https://github.com/Dingo-Shenanigans/ReSkate"
    kind = "community-client"          # or "private-server"
    replaces_vanilla = true            # the game's own client cannot run here

    [source]                           # GitHub releases only; every file is
    repo = "owner/name"                # checked against the sha256 GitHub
    assets = ["^Name\\.exe$"]          # publishes for the asset ("digest"):
    prerelease = false                 # one asset per pattern, else refused

    [install]
    layout = "separate"                # its own folder (never the game's), or
                                       # "overlay": into the game's folder; the
                                       # game's files it replaces are kept and
                                       # put back when it is removed

    [launch]                           # applied to the game's start, whoever
    replace_exe = "Game.exe"           # starts it (Steam through Aurelia's
    exe = "Client.exe"                 # --script wrapper, or the store directly):
    append_after = "Game.exe"          # an exe swapped for the client's, and/or
    args = ["-flag"]                   # arguments after the game's exe
    env = { WINEDLLOVERRIDES = "x=n,b" }
    pointer = true                     # its launcher is mouse-driven

    [[games]]                          # which library games it is for
    provider = "steam"
    app_id = "1237970"                 # or slug = "..." (the store's key),
    title = "Titanfall 2"              # or only a title (matched loosely)

State (which clients are installed for which game, the files they put where,
whether Play uses them) is ``<data>/community-clients.json``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import shutil
import tempfile
import time
import tomllib
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from .anticheat import title_key
from .recipes import recipe_dirs
from .rpc import RpcError

if TYPE_CHECKING:
    from .context import Context
    from .jobs import Job
    from .providers.base import LaunchSpec

log = logging.getLogger("mudosd.clients")

API = "https://api.github.com/repos/{repo}/releases"
USER_AGENT = "mudos-community-clients"
LAYOUTS = ("separate", "overlay")
KINDS = ("community-client", "private-server")
MAX_DOWNLOAD = 2 << 30
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
_EXE = re.compile(r"^[^/\\\x00]{1,120}$")
_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")
BACKUP_DIR = ".mudos-community-clients"


@dataclass
class ClientRecipe:
    id: str
    name: str
    summary: str
    homepage: str
    kind: str
    replaces_vanilla: bool
    repo: str
    assets: list[str]
    prerelease: bool
    layout: str
    replace_exe: str
    exe: str
    append_after: str
    args: list[str]
    env: dict[str, str]
    pointer: bool
    notes: str
    games: list[dict[str, str]] = field(default_factory=list)
    path: Path | None = None

    def matches(self, game: dict) -> bool:
        extra = game.get("extra") or {}
        key = str(game.get("id", "")).split(":", 1)[-1]
        for want in self.games:
            if want.get("provider") != game.get("provider"):
                continue
            if want.get("app_id"):
                if str(extra.get("appId") or key) == want["app_id"]:
                    return True
                continue
            if want.get("slug"):
                if key == want["slug"]:
                    return True
                continue
            if want.get("title") and title_key(want["title"]) == title_key(str(game.get("title") or "")):
                return True
        return False

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "summary": self.summary, "homepage": self.homepage,
                "kind": self.kind, "replacesVanilla": self.replaces_vanilla, "notes": self.notes,
                "layout": self.layout}


def parse_recipe(data: dict, path: Path | None = None) -> ClientRecipe:
    """A recipe, checked: anything a recipe could get wrong is refused here,
    not found out halfway through an install."""
    rid = str(data.get("id") or "")
    if not _ID.match(rid):
        raise ValueError(f"bad id: {rid!r}")
    source, install, launch = data.get("source") or {}, data.get("install") or {}, data.get("launch") or {}
    repo = str(source.get("repo") or "")
    if not _REPO.match(repo):
        raise ValueError(f"source.repo must be owner/name, not {repo!r}")
    assets = [str(a) for a in source.get("assets") or []]
    if not assets:
        raise ValueError("source.assets names no files")
    for pattern in assets:
        re.compile(pattern)
    layout = str(install.get("layout") or "")
    if layout not in LAYOUTS:
        raise ValueError(f"install.layout must be one of {LAYOUTS}")
    kind = str(data.get("kind") or "community-client")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    exe, replace_exe, append_after = (str(launch.get(k) or "") for k in ("exe", "replace_exe", "append_after"))
    for name in (exe, replace_exe, append_after):
        if name and not _EXE.match(name):
            raise ValueError(f"launch names a path, not a file: {name!r}")
    if bool(replace_exe) != bool(exe):
        raise ValueError("launch.replace_exe and launch.exe go together")
    if not (replace_exe or append_after):
        raise ValueError("launch changes nothing: give replace_exe/exe or append_after")
    if layout == "separate" and not exe:
        raise ValueError("a separate client needs launch.exe: the game's start cannot find it otherwise")
    games = []
    for g in data.get("games") or []:
        entry = {k: str(g[k]) for k in ("provider", "app_id", "slug", "title") if g.get(k)}
        if not entry.get("provider") or not (entry.keys() & {"app_id", "slug", "title"}):
            raise ValueError("each [[games]] needs a provider and an app_id, slug or title")
        games.append(entry)
    if not games:
        raise ValueError("no [[games]]")
    env = {str(k): str(v) for k, v in (launch.get("env") or {}).items()}
    return ClientRecipe(
        id=rid, name=str(data.get("name") or rid), summary=str(data.get("summary") or ""),
        homepage=str(data.get("homepage") or f"https://github.com/{repo}"), kind=kind,
        replaces_vanilla=bool(data.get("replaces_vanilla")), repo=repo, assets=assets,
        prerelease=bool(source.get("prerelease")), layout=layout, replace_exe=replace_exe, exe=exe,
        append_after=append_after, args=[str(a) for a in launch.get("args") or []], env=env,
        pointer=bool(launch.get("pointer")), notes=str(data.get("notes") or ""), games=games, path=path)


def load_recipes(dirs: list[Path] | None = None) -> dict[str, ClientRecipe]:
    found: dict[str, ClientRecipe] = {}
    for base in dirs if dirs is not None else recipe_dirs():
        for path in sorted((base / "community-clients").glob("*.toml")):
            try:
                recipe = parse_recipe(tomllib.loads(path.read_text()), path)
            except (OSError, ValueError, TypeError, re.error, tomllib.TOMLDecodeError) as err:
                log.error("ignoring bad community client recipe %s: %s", path, err)
                continue
            found.setdefault(recipe.id, recipe)   # earlier dirs override later ones
    return found


# ---- the game's start ------------------------------------------------------------------------
def _base(arg: str) -> str:
    return re.split(r"[/\\]", arg)[-1].casefold()


def rewrite_command(argv: list[str], rewrite: dict) -> list[str]:
    """The game's command with a client's changes: an exe swapped for the
    client's (``replace``: {exe name: path}) and arguments after the game's
    exe (``append``: {exe name: [args]}, not added twice). Kept identical to
    mudos-game-wrapper's, which applies it to a launcher's %command%."""
    replace = {k.casefold(): v for k, v in (rewrite.get("replace") or {}).items()}
    append = {k.casefold(): list(v) for k, v in (rewrite.get("append") or {}).items()}
    out: list[str] = []
    for arg in argv:
        base = _base(arg)
        out.append(replace.get(base, arg))
        if base in append:
            out += [a for a in append[base] if a not in argv]
    return out


# ---- files -----------------------------------------------------------------------------------
def _safe_rel(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (path.is_absolute() or not path.parts or ".." in path.parts
            or any(c in name for c in ("\\", ":", "\x00"))):
        raise ValueError(f"the release has a file outside its folder: {name!r}")
    return path


def _unzip(archive: Path, dest: Path) -> list[str]:
    """Regular files only, inside dest; the relative paths written."""
    written = []
    with zipfile.ZipFile(archive) as zf:
        items = zf.infolist()
        if sum(i.file_size for i in items) > 4 * MAX_DOWNLOAD:
            raise ValueError("the release unpacks to more than 8 GiB")
        for item in items:
            rel = _safe_rel(item.filename.rstrip("/") if item.is_dir() else item.filename)
            kind = (item.external_attr >> 16) & 0o170000
            if kind not in (0, 0o100000, 0o040000) or item.flag_bits & 1:
                raise ValueError("the release has a link, device or encrypted file")
            target = dest.joinpath(*rel.parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(item) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            written.append(rel.as_posix())
    return written


def _http_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def pick_release(releases: list[dict], recipe: ClientRecipe) -> tuple[str, list[dict]]:
    """The newest release the recipe takes, and its assets, one per pattern,
    each with GitHub's sha256: (tag, [{name, url, sha256, size}])."""
    for rel in releases:
        if rel.get("draft") or (rel.get("prerelease") and not recipe.prerelease):
            continue
        assets = rel.get("assets") or []
        picked = []
        for pattern in recipe.assets:
            hits = [a for a in assets if re.search(pattern, str(a.get("name") or ""))]
            if len(hits) != 1:
                break
            asset = hits[0]
            digest = _DIGEST.match(str(asset.get("digest") or "").lower())
            if not digest:
                raise ValueError(f"{asset.get('name')} has no published checksum to verify it against")
            if int(asset.get("size") or 0) > MAX_DOWNLOAD:
                raise ValueError(f"{asset.get('name')} is larger than 2 GiB")
            picked.append({"name": asset["name"], "url": asset["browser_download_url"],
                           "sha256": digest.group(1), "size": int(asset.get("size") or 0)})
        else:
            return str(rel.get("tag_name") or ""), picked
    raise ValueError(f"No release of {recipe.repo} has the files {recipe.name} needs")


class CommunityClients:
    def __init__(self, ctx: Context, recipes: dict[str, ClientRecipe] | None = None) -> None:
        self.ctx = ctx
        self.recipes = recipes if recipes is not None else load_recipes()
        self.state_file = ctx.paths.data / "community-clients.json"
        self.root = ctx.paths.games / "community-clients"

    # ---- state ----------------------------------------------------------------------------
    def _state(self) -> dict[str, dict[str, dict]]:
        try:
            data = json.loads(self.state_file.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, state: dict) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1))
        tmp.replace(self.state_file)

    def installed(self, game_id: str) -> dict[str, dict]:
        return {cid: rec for cid, rec in self._state().get(game_id, {}).items() if cid in self.recipes}

    def for_game(self, game: dict) -> list[ClientRecipe]:
        return [r for r in self.recipes.values() if r.matches(game)]

    def active(self, game: dict) -> ClientRecipe | None:
        """The installed client Play uses for this game, if any."""
        installed = self.installed(game["id"])
        for recipe in self.for_game(game):
            if installed.get(recipe.id, {}).get("enabled"):
                return recipe
        return None

    def info(self, game: dict) -> list[dict[str, Any]]:
        """For the game's page and card: each client it can use, and its state."""
        installed = self.installed(game["id"])
        out = []
        for recipe in self.for_game(game):
            rec = installed.get(recipe.id) or {}
            out.append({**recipe.public(), "installed": bool(rec), "enabled": bool(rec.get("enabled")),
                        "version": rec.get("version", "")})
        return out

    def rescues(self, game: dict) -> bool:
        """A client exists that plays it when its own client cannot (Javelin)."""
        return any(r.replaces_vanilla for r in self.for_game(game))

    # ---- the start ------------------------------------------------------------------------
    def rewrite_for(self, game: dict) -> dict:
        recipe = self.active(game)
        if not recipe:
            return {}
        rec = self.installed(game["id"])[recipe.id]
        rewrite: dict[str, Any] = {"client": recipe.id, "env": dict(recipe.env)}
        if recipe.replace_exe:
            exe = Path(rec["dir"]) / recipe.exe
            rewrite["replace"] = {recipe.replace_exe: str(exe)}
        if recipe.append_after and recipe.args:
            rewrite["append"] = {recipe.append_after: list(recipe.args)}
        return rewrite

    def apply(self, game: dict, spec: LaunchSpec) -> None:
        """Start the game with its enabled client: the store's own command is
        changed here when it names the game's exe, and the same change is
        handed to mudos-game-wrapper for launchers that start it themselves."""
        rewrite = self.rewrite_for(game)
        if not rewrite:
            return
        recipe = self.recipes[rewrite["client"]]
        spec.argv = rewrite_command(spec.argv, rewrite)
        for key, value in rewrite["env"].items():
            # WINEDLLOVERRIDES and the like add to what is there.
            spec.env[key] = f"{spec.env[key]};{value}" if key == "WINEDLLOVERRIDES" and spec.env.get(key) else value
        spec.command_rewrite = {k: v for k, v in rewrite.items() if k in ("replace", "append")}
        spec.pointer = spec.pointer or recipe.pointer
        log.info("%s starts with %s", game["id"], recipe.name)

    # ---- RPC --------------------------------------------------------------------------------
    def _game(self, game_id: str) -> dict:
        return self.ctx.library.game(game_id)

    def _recipe(self, game: dict, client: str) -> ClientRecipe:
        recipe = self.recipes.get(client)
        if not recipe or not recipe.matches(game):
            raise RpcError(f"No community client {client!r} for {game['title']}", code=404)
        return recipe

    def rpc_for_game(self, game_id: str) -> list[dict]:
        return self.info(self._game(game_id))

    def rpc_set_enabled(self, game_id: str, client: str, enabled: bool) -> list[dict]:
        game = self._game(game_id)
        self._recipe(game, client)
        state = self._state()
        recs = state.get(game_id, {})
        if client not in recs:
            raise RpcError("Install it first", code=412)
        for cid in recs:        # one client at a time plays it
            recs[cid]["enabled"] = bool(enabled) and cid == client
        self._save(state)
        self._changed(game_id)
        return self.info(game)

    def rpc_install(self, game_id: str, client: str) -> dict:
        game = self._game(game_id)
        recipe = self._recipe(game, client)
        if recipe.layout == "overlay" and (not game["installed"] or not self._game_dir(game)):
            raise RpcError(f"Install {game['title']} first: {recipe.name} goes into its folder.", code=412)

        async def work(job: Job) -> None:
            await asyncio.to_thread(self._install, game, recipe, job)
            self._changed(game_id)
        job = self.ctx.jobs.submit(f"client:{client}:{game_id}", f"{recipe.name} for {game['title']}",
                                   "install", work)
        return job.public()

    def rpc_remove(self, game_id: str, client: str) -> dict:
        game = self._game(game_id)
        recipe = self._recipe(game, client)
        if client not in self.installed(game_id):
            raise RpcError(f"{recipe.name} is not installed", code=412)

        job = self.ctx.jobs.submit(f"client:{client}:{game_id}", f"{recipe.name} for {game['title']}",
                                   "uninstall", self.removal(game, client))
        return job.public()

    def removal(self, game: dict, client: str):
        """The work of removing one, for a job."""
        recipe = self._recipe(game, client)

        async def work(job: Job) -> None:
            job.update(stage=f"Removing {recipe.name}", progress=-1, force=True)
            await asyncio.to_thread(self._remove, game, recipe)
            self._changed(game["id"])
        return work

    def _changed(self, game_id: str) -> None:
        lib = getattr(self.ctx, "library", None)
        if lib is not None and hasattr(lib, "touch"):
            lib.touch(game_id)

    # ---- install / remove (in a thread) ------------------------------------------------------
    def _game_dir(self, game: dict) -> Path | None:
        raw = str(game.get("install_path") or "")
        if not raw:
            return None
        path = Path(raw)
        return path if path.is_dir() and not path.is_symlink() else None

    def _client_dir(self, game: dict, recipe: ClientRecipe) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", game["id"])
        return self.root / recipe.id / safe

    def _download(self, asset: dict, dest: Path, job: Job, done_before: int, total: int) -> int:
        token = job.run_token() if hasattr(job, "run_token") else None
        digest = hashlib.sha256()
        got = 0
        req = urllib.request.Request(asset["url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out:
            while chunk := resp.read(1 << 20):
                if token is not None:
                    job.check_stop(token)
                got += len(chunk)
                if got > MAX_DOWNLOAD:
                    raise RpcError(f"{asset['name']} is larger than it said")
                out.write(chunk)
                digest.update(chunk)
                job.update(downloaded=done_before + got, total=total,
                           progress=(done_before + got) / total if total else -1)
        if digest.hexdigest() != asset["sha256"]:
            dest.unlink(missing_ok=True)
            raise RpcError(f"{asset['name']} is not the file its release published (checksum differs)")
        return got

    def _install(self, game: dict, recipe: ClientRecipe, job: Job) -> None:
        job.update(stage=f"Finding {recipe.name}'s latest release", progress=-1, force=True)
        try:
            releases = _http_json(API.format(repo=recipe.repo) + "?per_page=10")
            tag, assets = pick_release(releases if isinstance(releases, list) else [], recipe)
        except (OSError, ValueError) as err:
            raise RpcError(f"Could not get {recipe.name}: {err}") from err
        total = sum(a["size"] for a in assets)
        self.ctx.paths.games.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f"mudos-{recipe.id}-", dir=self.ctx.paths.games) as td:
            stage = Path(td) / "files"
            stage.mkdir()
            done = 0
            for asset in assets:
                job.update(stage=f"Downloading {asset['name']}", force=True)
                target = Path(td) / asset["name"]
                done += self._download(asset, target, job, done, total)
                if target.suffix.lower() == ".zip":
                    try:
                        _unzip(target, stage)
                    except (zipfile.BadZipFile, ValueError) as err:
                        raise RpcError(f"{asset['name']} cannot be unpacked: {err}") from err
                    target.unlink()
                else:
                    target.rename(stage / _safe_rel(asset["name"]).name)
            job.update(stage=f"Installing {recipe.name}", progress=-1, force=True)
            files = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
            if recipe.layout == "separate" and recipe.exe not in files:
                raise RpcError(f"{recipe.name} {tag} does not have {recipe.exe}")
            if recipe.layout == "separate":
                dest = self._client_dir(game, recipe)
                if dest.exists():
                    shutil.rmtree(dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(stage), dest)
                record = {"dir": str(dest), "files": files, "backups": []}
            else:
                record = self._overlay(game, recipe, stage, files)
        state = self._state()
        recs = state.setdefault(game["id"], {})
        for other in recs.values():
            other["enabled"] = False
        recs[recipe.id] = {**record, "version": tag, "installedAt": time.time(), "enabled": True}
        self._save(state)
        job.update(stage="Done", progress=1.0, force=True)

    def _overlay(self, game: dict, recipe: ClientRecipe, stage: Path, files: list[str]) -> dict:
        """Into the game's folder; a game file it replaces is kept aside."""
        game_dir = self._game_dir(game)
        if not game_dir:
            raise RpcError(f"{game['title']}'s folder is missing")
        backup = game_dir / BACKUP_DIR / recipe.id
        previous = self.installed(game["id"]).get(recipe.id) or {}
        backups = set(previous.get("backups") or [])
        mine = set(previous.get("files") or [])
        for rel in files:
            target = game_dir / rel
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise RpcError(f"{rel} in the game's folder is not a plain file")
            if target.exists() and rel not in mine and rel not in backups:
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup / rel)
                backups.add(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stage / rel), target)
        return {"dir": str(game_dir), "files": sorted(mine | set(files)), "backups": sorted(backups)}

    def _remove(self, game: dict, recipe: ClientRecipe) -> None:
        state = self._state()
        rec = state.get(game["id"], {}).get(recipe.id)
        if not rec:
            return
        if recipe.layout == "separate":
            dest = Path(rec["dir"])
            if dest.resolve().is_relative_to(self.root.resolve()) and dest.is_dir():
                shutil.rmtree(dest)
        else:
            game_dir = Path(rec["dir"])
            backup = game_dir / BACKUP_DIR / recipe.id
            parents: set[Path] = set()
            for rel in rec.get("files") or []:
                target = game_dir / _safe_rel(rel)
                if target.is_file() and not target.is_symlink():
                    target.unlink()
                parents.update(p for p in target.parents if p != game_dir and p.is_relative_to(game_dir))
            for rel in rec.get("backups") or []:     # the game as it was
                kept = backup / _safe_rel(rel)
                if kept.is_file():
                    (game_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(kept), game_dir / rel)
            for folder in sorted(parents, key=lambda p: len(p.parts), reverse=True):
                try:
                    folder.rmdir()              # only the empty ones it made
                except OSError:
                    pass
            shutil.rmtree(backup, ignore_errors=True)
            try:
                (game_dir / BACKUP_DIR).rmdir()
            except OSError:
                pass
        state[game["id"]].pop(recipe.id, None)
        if not state[game["id"]]:
            state.pop(game["id"])
        self._save(state)
