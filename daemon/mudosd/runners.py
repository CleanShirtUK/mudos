"""Proton / Wine runner discovery, GitHub release downloader, and per-game launch options.

Discovers installed Proton builds (GE-Proton, Proton-CachyOS, Proton-XO, Valve
Proton, custom compatibility tools), downloads new releases with checksum
verification, and applies per-game Proton overrides, custom launch arguments
(including Steam-style ``%command%`` wrappers), and environment variables across
all providers (Steam, Epic, GOG, Xodus, Flatpak, Emulators, Ports, PS5).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import stat
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .rpc import RpcError
from .seed_accounts import write_private

if TYPE_CHECKING:
    from .context import Context
    from .jobs import Job
    from .providers.base import LaunchSpec

log = logging.getLogger("mudosd.runners")

GITHUB_FAMILIES: dict[str, dict[str, str]] = {
    "ge-proton": {
        "name": "GE-Proton",
        "repo": "GloriousEggroll/proton-ge-custom",
        "desc": "Community Proton with full media codecs and rapid game fixes",
    },
    "proton-cachyos": {
        "name": "Proton-CachyOS",
        "repo": "CachyOS/proton-cachyos",
        "desc": "CachyOS-tuned Proton with NTSYNC, Wayland, and AMD optimizations",
    },
    "proton-xo": {
        "name": "Proton-XO (Xodus / Nexus Runtime)",
        "repo": "domsvoboda/nexus-runtime",
        "desc": "Xodus-patched Proton with WINE_DLL_FILE_MAP and xgameruntime.dll for Xbox PC / Game Pass",
    },
}

ENV_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
RELEASES_TTL = 3600.0


def _classify_runner(name: str, path: Path) -> str:
    low = name.lower()
    if "proton-xo" in low or "proton_xo" in low or "nexus-runtime" in low or "xodus" in low:
        return "proton-xo"
    if "cachyos" in low:
        return "proton-cachyos"
    if "ge-proton" in low or "proton-ge" in low:
        return "ge-proton"
    if "steamapps/common" in str(path) or low.startswith("proton "):
        return "valve"
    return "custom"


_ARCH_SUFFIX_RE = re.compile(r"-(?:x86_64|amd64)$", re.IGNORECASE)


def _release_installed(rel: dict[str, Any], installed_ids: set[str]) -> bool:
    """Return True if a GitHub release is already installed under its tag or arch-suffixed folder."""
    tag = str(rel.get("tag") or "")
    if tag and tag in installed_ids:
        return True
    asset_name = str(rel.get("assetName") or "")
    stem = re.sub(r"\.tar\.(?:gz|xz|zst)$", "", asset_name)
    if stem and stem in installed_ids:
        return True
    if tag:
        tag_norm = _ARCH_SUFFIX_RE.sub("", tag).casefold()
        for rid in installed_ids:
            if _ARCH_SUFFIX_RE.sub("", rid).casefold() == tag_norm:
                return True
    return False


def _is_runner_dir(d: Path) -> bool:
    if not d.is_dir():
        return False
    return any((d / f).exists() for f in ("proton", "compatibilitytool.vdf", "files/bin/wine", "bin/wine"))


class RunnerManager:
    """Manages Proton/Wine compatibility tools and per-game launch options."""

    def __init__(self, ctx: "Context") -> None:
        self.ctx = ctx
        self._releases_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    @property
    def user_compat_dir(self) -> Path:
        return self.ctx.paths.home / ".local/share/Steam/compatibilitytools.d"

    @property
    def mudos_runners_dir(self) -> Path:
        return self.ctx.paths.data / "runners"

    def _cfg(self) -> dict[str, Any]:
        raw = self.ctx.db.setting("runners", {}) or {}
        return {
            "defaultProton": str(raw.get("defaultProton") or ""),
            "games": dict(raw.get("games") or {}),
        }

    def _save_cfg(self, cfg: dict[str, Any]) -> None:
        self.ctx.db.set_setting("runners", cfg)

    # ---- discovery ---------------------------------------------------------
    def discover(self) -> list[dict[str, Any]]:
        """Scan standard Steam, system, and Mudos directories for Proton/Wine builds."""
        cfg = self._cfg()
        default_id = cfg["defaultProton"]
        home = self.ctx.paths.home
        scan_roots: list[tuple[Path, bool]] = [
            (self.user_compat_dir, True),
            (self.mudos_runners_dir, True),
            (Path("/usr/share/steam/compatibilitytools.d"), False),
            (home / ".local/share/Steam/steamapps/common", False),
            (home / ".steam/root/steamapps/common", False),
        ]
        found: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        seen_ids: set[str] = set()

        for root, removable in scan_roots:
            if not root.is_dir():
                continue
            try:
                children = sorted(root.iterdir(), key=lambda p: p.name, reverse=True)
            except OSError:
                continue
            for child in children:
                if not _is_runner_dir(child):
                    continue
                if root.name == "common" and "proton" not in child.name.lower():
                    continue
                try:
                    resolved = str(child.resolve())
                except OSError:
                    resolved = str(child)
                if resolved in seen_paths or child.name in seen_ids:
                    continue
                seen_paths.add(resolved)
                seen_ids.add(child.name)
                found.append({
                    "id": child.name,
                    "name": child.name,
                    "path": str(child),
                    "source": _classify_runner(child.name, child),
                    "removable": removable,
                    "default": False,
                })

        # Sort: GE-Proton & Proton-CachyOS newest first, then Proton-XO, then Valve, then custom
        order = {"ge-proton": 0, "proton-cachyos": 1, "proton-xo": 2, "valve": 3, "custom": 4}
        found.sort(key=lambda r: (order.get(r["source"], 9), r["name"]), reverse=False)
        # Keep newest tags first within each family (proton-xo uses git hashes,
        # which are not monotonic, so order those by install mtime descending).
        grouped: list[dict[str, Any]] = []
        for fam in ("ge-proton", "proton-cachyos", "proton-xo", "valve", "custom"):
            items = [r for r in found if r["source"] == fam]
            if fam == "proton-xo":
                def _xo_key(r: dict[str, Any]) -> tuple[float, str]:
                    try:
                        return (Path(r["path"]).stat().st_mtime, r["name"])
                    except OSError:
                        return (0.0, r["name"])
                items.sort(key=_xo_key, reverse=True)
            else:
                items.sort(key=lambda r: r["name"], reverse=True)
            grouped.extend(items)

        effective_default = default_id if any(r["id"] == default_id for r in grouped) else (grouped[0]["id"] if grouped else "")
        for r in grouped:
            r["default"] = bool(effective_default and r["id"] == effective_default)
        return grouped

    def find_runner(self, runner_id: str) -> dict[str, Any] | None:
        if not runner_id:
            return None
        for r in self.discover():
            if r["id"] == runner_id or r["path"] == runner_id:
                return r
        return None

    def default_runner(self) -> dict[str, Any] | None:
        runners = self.discover()
        return next((r for r in runners if r.get("default")), runners[0] if runners else None)

    def game_options(self, game_id: str) -> dict[str, Any]:
        cfg = self._cfg()
        raw = dict(cfg["games"].get(game_id) or {})
        proton = str(raw.get("proton") or "")
        launch_args = str(raw.get("launchArgs") or "")
        env = {str(k): str(v) for k, v in (raw.get("env") or {}).items() if str(k).strip()}
        toggles = dict(raw.get("toggles") or {})
        installed = self.discover()
        effective = self.find_runner(proton) if proton else self.default_runner()
        return {
            "gameId": game_id,
            "proton": proton,
            "effectiveProton": effective,
            "defaultProton": (self.default_runner() or {}).get("id", ""),
            "launchArgs": launch_args,
            "env": env,
            "toggles": toggles,
            # What a switch nobody has set does. GameMode holds the processor at
            # full speed: on by itself, except where that costs battery.
            "toggleDefaults": {"gamemode": getattr(self.ctx, "profile", "pc") != "handheld"},
            "installed": installed,
        }

    # ---- apply to LaunchSpec (ALL games) -----------------------------------
    def apply_to_spec(self, game: dict, spec: "LaunchSpec", extra_env: dict[str, str] | None = None) -> None:
        """Apply per-game Proton override, env vars, and custom launch arguments."""
        opts = self.game_options(game["id"])
        runner = self.find_runner(opts["proton"]) if opts["proton"] else self.default_runner()

        # 1. Proton version selection (umu-run + Aurelia)
        # For Aurelia `--steam` launches, only inject `--proton` when the user
        # explicitly set a per-game Proton override or explicit global default
        # (overriding Aurelia's own Steam-DRM default breaks Steam-API titles).
        explicit_default = self._cfg()["defaultProton"]   # set by rpc_set_default
        if runner:
            if "PROTONPATH" in spec.env and not (game.get("provider") == "xodus" and not opts["proton"]):
                spec.env["PROTONPATH"] = runner["path"]
                if "OPTIMA_PROTON" in spec.env:
                    spec.env["OPTIMA_PROTON"] = runner["path"]
                    spec.env["OPTIMA_CONNECT_PROTON"] = runner["path"]
            elif spec.argv and Path(spec.argv[0]).name == "aurelia" and "play" in spec.argv:
                if (
                    (opts["proton"] or explicit_default)
                    and "--proton" not in spec.argv
                    and "-p" not in spec.argv
                    and game.get("platform") != "linux"
                ):
                    idx = spec.argv.index("play") + 1
                    spec.argv[idx:idx] = ["--proton", runner["id"]]

        # 2. Extra tuning env (F3) + user-defined per-game env vars (user wins)
        if extra_env:
            spec.env.update(extra_env)
        if opts["env"]:
            spec.env.update(opts["env"])

        # 3. Custom launch arguments (supports plain flags AND `%command%` wrappers)
        raw_args = (opts["launchArgs"] or "").strip()
        if not raw_args:
            return
        try:
            tokens = shlex.split(raw_args)
        except ValueError as err:
            log.warning("ignoring the launch arguments of %s: %s", game["id"], err)
            return
        if not tokens:
            return

        if "%command%" in tokens:
            pos = tokens.index("%command%")
            prefix = tokens[:pos]
            suffix = tokens[pos + 1:]
            wrapper_cmd: list[str] = []
            for tok in prefix:
                if not wrapper_cmd and (m := ENV_ASSIGN_RE.match(tok)):
                    spec.env[m.group(1)] = m.group(2)
                else:
                    wrapper_cmd.append(tok)
            if suffix:
                self._append_game_args(game, spec, suffix)
            if wrapper_cmd:
                spec.argv = [*wrapper_cmd, *spec.argv]
        else:
            # Separate leading VAR=VAL tokens even without %command%
            arg_tokens: list[str] = []
            for tok in tokens:
                if not arg_tokens and (m := ENV_ASSIGN_RE.match(tok)):
                    spec.env[m.group(1)] = m.group(2)
                else:
                    arg_tokens.append(tok)
            if arg_tokens:
                self._append_game_args(game, spec, arg_tokens)

    def _append_game_args(self, game: dict, spec: "LaunchSpec", args: list[str]) -> None:
        if not spec.argv:
            return
        exe = Path(spec.argv[0]).name
        # Aurelia accepts -x <wrapper_script> which receives the resolved game command as "$@"
        if exe == "aurelia" and "play" in spec.argv:
            script = self._write_aurelia_arg_script(game["id"], args)
            idx = spec.argv.index("play") + 1
            spec.argv[idx:idx] = ["--script", str(script)]
            return
        # legendary launch / gogdl launch pass game arguments after `--`
        if exe in ("legendary", "gogdl") or any(Path(a).name in ("legendary", "gogdl") for a in spec.argv[:3]):
            if "--" not in spec.argv:
                spec.argv.append("--")
            spec.argv.extend(args)
            return
        # Desktop Steam handoff: steam steam://rungameid/<id> -> steam -applaunch <id> <args>
        if spec.detached and exe == "steam" and len(spec.argv) >= 2 and spec.argv[1].startswith("steam://rungameid/"):
            app_id = spec.argv[1].removeprefix("steam://rungameid/")
            spec.argv = [spec.argv[0], "-applaunch", app_id, *args]
            return
        # Emulators, Flatpak, PC Ports, PS5/Kyty, native executables: append directly
        spec.argv.extend(args)

    def _write_aurelia_arg_script(self, game_id: str, args: list[str]) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", game_id)
        scripts_dir = self.ctx.paths.runtime / "mudos" / "launch-scripts"
        path = scripts_dir / f"{safe}.sh"
        quoted = " ".join(shlex.quote(a) for a in args)
        # The player's arguments can hold a password: for the console's user only.
        write_private(path, f"#!/bin/sh\nexec \"$@\" {quoted}\n".encode(), 0o700)
        return path

    # ---- GitHub release catalogue & downloader -----------------------------
    async def _fetch_family(self, family: str) -> list[dict[str, Any]]:
        now = time.monotonic()
        cached = self._releases_cache.get(family)
        if cached and now - cached[0] < RELEASES_TTL:
            return cached[1]
        info = GITHUB_FAMILIES.get(family)
        if not info:
            return []
        url = f"https://api.github.com/repos/{info['repo']}/releases?per_page=8"

        def fetch() -> list[dict[str, Any]]:
            req = urllib.request.Request(url, headers={
                "User-Agent": "mudos",
                "Accept": "application/vnd.github+json",
            })
            with urllib.request.urlopen(req, timeout=15) as resp:
                releases = json.load(resp)
            out: list[dict[str, Any]] = []
            for rel in releases if isinstance(releases, list) else []:
                if rel.get("draft") or rel.get("prerelease"):
                    continue
                tag = str(rel.get("tag_name") or "").strip()
                rel_name = str(rel.get("name") or tag)
                rel_low = f"{tag} {rel_name}".lower()
                if "do not use" in rel_low or "bugged" in rel_low or "broken" in rel_low:
                    continue
                assets = rel.get("assets") or []
                tars = [
                    a for a in assets
                    if str(a.get("name") or "").endswith((".tar.gz", ".tar.xz", ".tar.zst"))
                    and "debug" not in str(a.get("name") or "").lower()
                    and "source" not in str(a.get("name") or "").lower()
                    and "aarch64" not in str(a.get("name") or "").lower()
                    and "arm64" not in str(a.get("name") or "").lower()
                ]
                # Prefer explicit x86_64 builds when both arch-tagged and untagged exist.
                tar_asset = next(
                    (a for a in tars if "x86_64" in str(a.get("name") or "").lower() or "amd64" in str(a.get("name") or "").lower()),
                    tars[0] if tars else None,
                )
                if not tag or not tar_asset:
                    continue
                tar_name = str(tar_asset.get("name") or "")
                tar_stem = re.sub(r"\.tar\.(gz|xz|zst)$", "", tar_name)
                shas = [a for a in assets if str(a.get("name") or "").endswith((".sha512sum", ".sha256sum", ".sha256"))]
                sha_asset = next(
                    (a for a in shas if str(a.get("name") or "").startswith((tar_stem + ".", tar_name + "."))),
                    next((a for a in shas if "aarch64" not in str(a.get("name") or "").lower() and "arm64" not in str(a.get("name") or "").lower()), None),
                )
                out.append({
                    "tag": tag,
                    "family": family,
                    "familyName": info["name"],
                    "name": rel_name,
                    "assetName": tar_name,
                    "url": str(tar_asset.get("browser_download_url") or ""),
                    "shaUrl": str(sha_asset.get("browser_download_url") or "") if sha_asset else "",
                    "size": int(tar_asset.get("size") or 0),
                    "publishedAt": str(rel.get("published_at") or ""),
                })
            return out

        try:
            items = await asyncio.to_thread(fetch)
        except Exception as err:  # noqa: BLE001
            log.info("runner release lookup for %s failed: %s", family, err)
            return cached[1] if cached else []
        self._releases_cache[family] = (now, items)
        return items

    # ---- RPC surface -------------------------------------------------------
    def rpc_list(self) -> dict[str, Any]:
        installed = self.discover()
        default_id = next((r["id"] for r in installed if r.get("default")), "")
        return {
            "installed": installed,
            "defaultProton": default_id,
            "families": [{"id": k, **v} for k, v in GITHUB_FAMILIES.items()],
        }

    async def rpc_available(self, family: str = "") -> list[dict[str, Any]]:
        families = [family] if family in GITHUB_FAMILIES else list(GITHUB_FAMILIES)
        results = await asyncio.gather(*(self._fetch_family(f) for f in families))
        installed_ids = {r["id"] for r in self.discover()}
        items: list[dict[str, Any]] = []
        for batch in results:
            for item in batch:
                items.append({**item, "installed": _release_installed(item, installed_ids)})
        return items

    def rpc_set_default(self, runner_id: str) -> dict[str, Any]:
        if runner_id and not self.find_runner(runner_id):
            raise RpcError(f"Proton build not found: {runner_id}", code=404)
        cfg = self._cfg()
        cfg["defaultProton"] = runner_id
        self._save_cfg(cfg)
        out = self.rpc_list()
        self.ctx.rpc.notify("runners.changed", out)
        return out

    def _download_folder(self) -> Path:
        """A folder of its own for one download: the same Proton can be asked
        for twice at once, and what was checked must be what is unpacked."""
        root = self.ctx.paths.data / "tmp-runners"
        root.mkdir(parents=True, exist_ok=True)
        for left in root.iterdir():         # by a power cut, a day ago or more
            with contextlib.suppress(OSError):
                if time.time() - left.stat().st_mtime > 86400:
                    shutil.rmtree(left) if left.is_dir() else left.unlink()
        return Path(tempfile.mkdtemp(dir=root))

    async def ensure_family(self, family: str, job: "Job | None" = None) -> dict[str, Any] | None:
        """Return an installed runner for ``family``, downloading the latest release if absent."""
        existing = next((r for r in self.discover() if r["source"] == family), None)
        if existing:
            return existing
        releases = await self._fetch_family(family)
        if not releases:
            return None
        rel = releases[0]
        dest_root = self.user_compat_dir
        dest_root.mkdir(parents=True, exist_ok=True)
        archive = self._download_folder() / rel["assetName"]
        if job:
            job.update(stage=f"Downloading {rel['familyName']} ({rel['tag']})", progress=0.0, total=rel["size"], force=True)
        try:
            if not rel["shaUrl"]:
                raise _unchecked(rel["assetName"], "no checksum is published for it")
            await asyncio.to_thread(_download_file, rel["url"], archive, job)
            if job:
                job.update(stage=f"Verifying {rel['familyName']}", progress=-1, force=True)
            await asyncio.to_thread(_verify_checksum, archive, rel["shaUrl"])
            if job:
                job.update(stage=f"Extracting {rel['familyName']}", progress=-1, force=True)
            await asyncio.to_thread(_extract_archive, archive, dest_root)
        finally:
            shutil.rmtree(archive.parent, ignore_errors=True)
        self.ctx.rpc.notify("runners.changed", self.rpc_list())
        return next((r for r in self.discover() if r["source"] == family), None)

    async def rpc_install(self, tag: str, family: str = "ge-proton") -> dict[str, Any]:
        if family not in GITHUB_FAMILIES:
            raise RpcError(f"Unknown runner family: {family}")
        releases = await self._fetch_family(family)
        rel = next((r for r in releases if r["tag"] == tag), None)
        if not rel:
            if not tag and releases:
                rel = releases[0]
            else:
                raise RpcError(f"Release {tag} not found for {family}", code=404)

        async def work(job: "Job") -> None:
            installed_ids = {r["id"] for r in self.discover()}
            if _release_installed(rel, installed_ids):
                job.update(stage="Already installed", progress=1.0, force=True)
                self.ctx.rpc.notify("runners.changed", self.rpc_list())
                return
            dest_root = self.user_compat_dir
            dest_root.mkdir(parents=True, exist_ok=True)
            archive = self._download_folder() / rel["assetName"]
            job.update(stage=f"Downloading {rel['tag']}", progress=0.0, total=rel["size"], force=True)
            try:
                if not rel["shaUrl"]:
                    raise _unchecked(rel["assetName"], "no checksum is published for it")
                await asyncio.to_thread(_download_file, rel["url"], archive, job)
                job.update(stage="Verifying checksum", progress=-1, force=True)
                await asyncio.to_thread(_verify_checksum, archive, rel["shaUrl"])
                job.update(stage="Extracting Proton", progress=-1, force=True)
                await asyncio.to_thread(_extract_archive, archive, dest_root)
            finally:
                shutil.rmtree(archive.parent, ignore_errors=True)
            self.ctx.rpc.notify("runners.changed", self.rpc_list())

        return self.ctx.jobs.submit(f"runner:{family}:{rel['tag']}", rel["tag"], "runner", work).public()

    def rpc_remove(self, runner_id: str) -> dict[str, Any]:
        runner = self.find_runner(runner_id)
        if not runner:
            raise RpcError(f"Proton build not found: {runner_id}", code=404)
        if not runner.get("removable"):
            raise RpcError("System-managed Proton builds cannot be removed here.")
        shutil.rmtree(runner["path"], ignore_errors=False)
        cfg = self._cfg()
        if cfg["defaultProton"] == runner_id:
            cfg["defaultProton"] = ""
            self._save_cfg(cfg)
        out = self.rpc_list()
        self.ctx.rpc.notify("runners.changed", out)
        return out

    def rpc_game(self, game_id: str) -> dict[str, Any]:
        self.ctx.library.game(game_id)
        return self.game_options(game_id)

    def rpc_set_game(self, game_id: str, proton: str | None = None,
                     launch_args: str | None = None, env: dict[str, str] | None = None,
                     toggles: dict[str, Any] | None = None) -> dict[str, Any]:
        self.ctx.library.game(game_id)
        cfg = self._cfg()
        entry = dict(cfg["games"].get(game_id) or {})
        if proton is not None:
            if proton and not self.find_runner(proton):
                raise RpcError(f"Proton build not installed: {proton}", code=404)
            entry["proton"] = proton
        if launch_args is not None:
            entry["launchArgs"] = str(launch_args).strip()
        if env is not None:
            clean_env: dict[str, str] = {}
            for k, v in env.items():
                ks = str(k).strip()
                if ks and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", ks):
                    clean_env[ks] = str(v)
            entry["env"] = clean_env
        if toggles is not None:
            entry["toggles"] = dict(toggles)
        cfg["games"][game_id] = entry
        self._save_cfg(cfg)
        out = self.game_options(game_id)
        self.ctx.rpc.notify("runners.gameChanged", out)
        return out


def _download_file(url: str, dest: Path, job: "Job") -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "mudos"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or job.total or 0)
        done = 0
        with open(dest, "wb") as fout:
            while chunk := resp.read(1 << 20):
                fout.write(chunk)
                done += len(chunk)
                job.update(downloaded=done, total=total, progress=done / total if total else -1)


def _unchecked(name: str, why: str) -> RpcError:
    return RpcError(f"{name} could not be checked, so it was not installed: {why}. Try another version.")


def _expected_digest(text: str, name: str) -> str:
    """The digest a checksum file gives for ``name``: its own line, or a file
    that is one bare digest. "" when there is none."""
    rows = [line.split() for line in text.splitlines() if line.strip()]
    for parts in rows:
        # "digest  name", or "digest *name" for a file read as binary.
        if len(parts) == 2 and parts[1].removeprefix("*").rsplit("/", 1)[-1] == name:
            return parts[0].lower()
    return rows[0][0].lower() if len(rows) == 1 and len(rows[0]) == 1 else ""


def _verify_checksum(archive: Path, sha_url: str) -> None:
    """Every source Mudos offers publishes a SHA-512 beside each download
    (checked 24 Dec 2026), so one that is missing or unknown stops here."""
    req = urllib.request.Request(sha_url, headers={"User-Agent": "mudos"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        text = resp.read(1 << 20).decode(errors="replace")
    expected = _expected_digest(text, archive.name)
    if not expected:
        raise _unchecked(archive.name, "its checksum file does not name it")
    algo = {128: "sha512", 64: "sha256"}.get(len(expected), "")
    if not algo or not re.fullmatch(r"[0-9a-f]+", expected):
        raise _unchecked(archive.name, "its checksum is of a kind Mudos does not know")
    h = hashlib.new(algo)
    with open(archive, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != expected:
        raise RpcError(f"Checksum mismatch for {archive.name} (expected {expected[:12]}…, got {actual[:12]}…)")


def _extract_archive(archive: Path, dest_root: Path) -> None:
    dest_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".extract-", dir=dest_root))
    try:
        if archive.name.endswith(".tar.zst"):
            import subprocess
            subprocess.run(["tar", "--zstd", "-xf", str(archive), "-C", str(staging)], check=True)
        else:
            with tarfile.open(archive, "r:*") as tf:
                # Guard against path traversal
                root_resolved = staging.resolve()
                for member in tf.getmembers():
                    target = (staging / member.name).resolve()
                    if not (target == root_resolved or str(target).startswith(str(root_resolved) + os.sep)):
                        raise RpcError(f"Unsafe path in runner archive: {member.name}")
                # Explicitly: older Pythons default to no filter (P2-8).
                tf.extractall(staging, filter="data")
        # Ensure extracted proton script is executable
        for p in staging.glob("*/proton"):
            try:
                p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            except OSError:
                pass
        for entry in staging.iterdir():
            target = dest_root / entry.name
            if target.exists():
                log.info("skipping extraction for already-installed runner directory: %s", target.name)
                continue
            try:
                entry.replace(target)
            except OSError:
                if not target.is_dir():
                    raise       # else another install put it there just now
            else:
                # Stamp install time so newly extracted proton-xo builds sort
                # ahead of older installs regardless of archive mtimes.
                try:
                    os.utime(target, None)
                except OSError:
                    pass
    finally:
        shutil.rmtree(staging, ignore_errors=True)
