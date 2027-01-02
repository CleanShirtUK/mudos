"""Games the player brings themselves: uploaded from a phone or computer
(Companion › Add game), copied from a USB drive or a folder on the
console, or installed from a Windows installer.

Each game is a folder of its own, ``<install_root>/local/<slug>/``, with a
``.mudos-local.json`` manifest:

  {"id", "title", "platform": "linux"|"windows", "exe", "exeRoot": "game"|"prefix",
   "args": [...], "working_dir", "env": {...}, "dll_overrides", "proton_opts": {...},
   "source": "upload"|"folder"|"usb"|"installer"|"lutris", "created",
   "pendingInstaller": {"file", "args"}  (until the installer has run)}

Linux programs (ELF, AppImage, scripts) run as they are. Windows ones run
through umu-run in the game's own Proton prefix (``prefixes/local-<slug>``,
as every store's games do), so frame generation, controls, metadata and
Home Saves treat them like any other game. A Windows installer runs first,
on screen with the controller as a mouse; then the prefix's drive_c is
searched for the program it installed.
"""

from __future__ import annotations

import asyncio
import configparser
import contextlib
import json
import logging
import os
import re
import shlex
import shutil
import time
import urllib.request
from pathlib import Path
from typing import Any

from .. import local_import, lutris_recipe
from ..lutris_recipe import RecipeError
from ..rpc import RpcError
from ..seed_accounts import write_private
from . import windows
from .base import LaunchSpec, Provider, ProviderError

log = logging.getLogger("mudosd.local")

MANIFEST = ".mudos-local.json"
KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ENV_NAME = lutris_recipe.ENV_NAME
ENV_DENY = lutris_recipe.ENV_DENY
PROTON_OPT = re.compile(r"^(PROTON|DXVK|VKD3D|WINE|MESA|RADV|__GL|SDL|UMU)_[A-Z0-9_]{1,60}$")
DLL_OVERRIDES = re.compile(r"^[A-Za-z0-9_.*,=;-]{0,400}$")
STAGING_TTL = 24 * 3600
_SYSTEM_APPS_DIR = Path("/usr/share/applications")
_FIELD_CODES = frozenset({"%f", "%F", "%u", "%U", "%i", "%c", "%k", "%d", "%D", "%n", "%N", "%v", "%m"})


class LocalGameProvider(Provider):
    id = "local"
    name = "Manually Installed"
    kind = "store"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._keys_taken: set[str] = set()

    # ---- where things are ------------------------------------------------------
    @property
    def root(self) -> Path:
        return self.ctx.paths.install_root(self.id)

    @property
    def staging(self) -> Path:
        return self.root / ".uploads"

    def _roots(self) -> list[Path]:
        storage = getattr(self.ctx, "storage", None)
        return storage.provider_roots(self.id) if storage else [self.root]

    def game_dir(self, key: str) -> Path:
        """A game's folder: always a direct child of a local root, never a link."""
        if not KEY.fullmatch(key or ""):
            raise ProviderError("That is not one of your games.")
        for r in self._roots():
            root = r.resolve()
            path = r / key
            if path.is_symlink():
                if path.resolve().parent == root:
                    raise ProviderError("That game's folder is not where Mudos keeps your games.")
                continue
            if path.is_dir() and path.resolve().parent == root and path.resolve() != root:
                return path
        root = self.root.resolve()
        path = self.root / key
        if path.is_symlink() or path.resolve().parent != root or path.resolve() == root:
            raise ProviderError("That game's folder is not where Mudos keeps your games.")
        return path

    def prefix(self, key: str) -> Path:
        return windows.prefix_path(self.ctx.paths.games, self.id, key)

    @staticmethod
    def wine_root(prefix: Path) -> Path:
        """Where drive_c is: umu/Proton keep it in pfx/ once a prefix is made."""
        return prefix / "pfx" if (prefix / "pfx").is_dir() else prefix

    def read_manifest(self, key: str) -> dict:
        try:
            data = json.loads((self.game_dir(key) / MANIFEST).read_text())
        except (OSError, ValueError) as err:
            raise ProviderError("That game's settings could not be read.") from err
        return data if isinstance(data, dict) else {}

    def write_manifest(self, folder: Path, data: dict) -> None:
        # Arguments and environment can hold a password.
        write_private(folder / MANIFEST, json.dumps(data, indent=2, sort_keys=True).encode())

    def _games(self) -> list[tuple[str, Path, dict]]:
        out = []
        seen: set[str] = set()
        for root in self._roots():
            if not root.is_dir():
                continue
            for folder in sorted(root.iterdir()):
                if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
                    continue
                if folder.name in seen or not KEY.fullmatch(folder.name):
                    continue
                try:
                    data = json.loads((folder / MANIFEST).read_text())
                    with contextlib.suppress(OSError):      # written by an earlier version
                        if (folder / MANIFEST).stat().st_mode & 0o077:
                            (folder / MANIFEST).chmod(0o600)
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict):
                    seen.add(folder.name)
                    out.append((folder.name, folder, data))
        return out

    def _new_key(self, title: str) -> str:
        base = local_import.slugify(title)
        key, n = base, 2
        roots = self._roots()
        # Not one whose old prefix is still there either (kept for its saves).
        while (any((r / key).exists() or (r / f".import-{key}").exists() for r in roots)
               or key in self._keys_taken or self.prefix(key).exists()):
            key, n = f"{base}-{n}", n + 1
        self._keys_taken.add(key)
        return key

    # ---- catalogue ---------------------------------------------------------------
    def _mod_path(self, key: str, folder: Path, m: dict) -> str:
        if m.get("pendingInstaller") or not m.get("exe"):
            return ""
        if m.get("exeRoot") == "external":
            exe = Path(str(m["exe"]))
            return str(exe.parent) if exe.is_absolute() and exe.is_file() else ""
        if m.get("exeRoot") == "prefix":
            base = self.wine_root(self.prefix(key))
            exe = (base / str(m["exe"])).resolve()
            if base.resolve() in exe.parents and exe.is_file():
                return str(exe.parent)
            return ""
        return str(folder)

    async def catalogue(self) -> list[dict]:
        await asyncio.to_thread(self._sweep_staging)
        entries = []
        for key, folder, m in self._games():
            inst_path = str(folder)
            if m.get("exeRoot") == "external" and m.get("exe"):
                inst_path = str(Path(str(m["exe"])).parent)
            entries.append({
                "key": key, "title": str(m.get("title") or key), "platform": m.get("platform") or "linux",
                "installed": True, "install_path": inst_path,
                "art": {}, "extra": {
                    "localSource": m.get("source") or "",
                    "localExe": m.get("exe") or "",
                    "modPath": self._mod_path(key, folder, m),
                    "needsSetup": bool(m.get("pendingInstaller")) or not m.get("exe"),
                    "pendingInstaller": bool(m.get("pendingInstaller")),
                    "platform": m.get("platform") or "linux",
                },
            })
        return entries

    def _sweep_staging(self) -> None:
        # Half-unpacked games an import cut short by a power cut left: hidden,
        # as big as the game, and nothing carries on from them.
        for d in self.root.glob(".import-*"):
            if d.name.removeprefix(".import-") not in self._keys_taken:
                shutil.rmtree(d, ignore_errors=True)
        if not self.staging.is_dir():
            return
        now = time.time()
        for d in self.staging.iterdir():
            try:
                if now - d.stat().st_mtime > STAGING_TTL:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                continue

    # ---- start ----------------------------------------------------------------------
    def _exe_path(self, key: str, m: dict) -> tuple[Path, Path]:
        """(the program, the folder it must stay inside)."""
        if m.get("exeRoot") == "external":
            raw = str(m.get("exe") or "")
            if not raw:
                raise ProviderError("The program that starts this game is not set.")
            exe = Path(raw)
            if not exe.is_absolute():
                raise ProviderError("External shortcut path must be absolute.")
            exe = exe.resolve()
            if not exe.is_file():
                raise ProviderError(f"{exe} could not be found.")
            return exe, exe.parent
        base = self.wine_root(self.prefix(key)) if m.get("exeRoot") == "prefix" else self.game_dir(key)
        rel = str(m.get("exe") or "")
        exe = (base / rel).resolve()
        if not rel or (base.resolve() not in exe.parents):
            raise ProviderError("The program that starts this game is not set. Choose it in Companion › Add game.")
        if not exe.is_file():
            raise ProviderError(f"{rel} is missing from the game's folder.")
        return exe, base

    def _env(self, m: dict) -> dict[str, str]:
        env = {k: str(v) for k, v in (m.get("env") or {}).items()
               if ENV_NAME.fullmatch(str(k)) and str(k) not in ENV_DENY}
        return env

    async def _wine_env(self, key: str, m: dict) -> tuple[dict[str, str], Path]:
        if not windows.umu_run():
            raise ProviderError("umu-launcher is needed to run Windows games.")
        prefix = windows.prefix_for(self.ctx.paths.games, self.id, key)
        env = {"WINEPREFIX": str(prefix), "GAMEID": "umu-default", "STORE": "none",
               "PROTONPATH": windows.proton_path(self.ctx.paths.home), "PROTON_LOG": "0"}
        if (dll := str(m.get("dll_overrides") or "")) and DLL_OVERRIDES.fullmatch(dll):
            env["WINEDLLOVERRIDES"] = dll
        for k, v in (m.get("proton_opts") or {}).items():
            if PROTON_OPT.fullmatch(str(k)) and str(k) not in ENV_DENY:
                env[str(k)] = str(v)
        return env, prefix

    async def launch(self, game: dict) -> LaunchSpec:
        key = game["key"]
        m = self.read_manifest(key)
        folder = self.game_dir(key)
        if pending := m.get("pendingInstaller"):
            return await self._installer_spec(key, folder, m, pending)
        exe, base = self._exe_path(key, m)
        args = [str(a) for a in (m.get("args") or [])]
        cwd = exe.parent
        if wd := str(m.get("working_dir") or ""):
            cand = (base / wd).resolve()
            if cand.is_dir() and (m.get("exeRoot") == "external" or cand == base.resolve() or base.resolve() in cand.parents):
                cwd = cand
        env = self._env(m)
        if (m.get("platform") or "linux") == "windows":
            wine_env, prefix = await self._wine_env(key, m)
            await windows.prepare_prefix(self.ctx.paths.home, prefix, wine_env)
            return LaunchSpec(argv=[windows.umu_run(), str(exe), *args], env={**wine_env, **env}, cwd=str(cwd))
        kind = local_import.kind_of(exe)
        if kind == "appimage":
            env.setdefault("APPIMAGE_EXTRACT_AND_RUN", "1")    # no FUSE needed
        if not os.access(exe, os.X_OK):
            try:
                exe.chmod(exe.stat().st_mode | 0o755)
            except OSError:
                pass
        argv = [str(exe), *args] if os.access(exe, os.X_OK) else ["sh", str(exe), *args]
        return LaunchSpec(argv=argv, env=env, cwd=str(cwd))

    async def _installer_spec(self, key: str, folder: Path, m: dict, pending: dict) -> LaunchSpec:
        installer = (folder / str(pending.get("file") or "")).resolve()
        if folder.resolve() not in installer.parents or not installer.is_file():
            raise ProviderError("The installer is missing; add the game again.")
        env, prefix = await self._wine_env(key, m)
        await windows.prepare_prefix(self.ctx.paths.home, prefix, env)
        installer_dir = (folder / ".installer").resolve()
        if pending.get("disc") or (installer_dir.is_dir() and installer_dir in installer.parents):
            dosdevices = self.wine_root(prefix) / "dosdevices"
            dosdevices.mkdir(parents=True, exist_ok=True)
            d_link = dosdevices / "d:"
            if d_link.is_symlink():
                try:
                    if folder.resolve() in d_link.resolve().parents or d_link.resolve() == installer_dir:
                        d_link.unlink()
                except OSError:
                    d_link.unlink(missing_ok=True)
            if not d_link.exists() and not d_link.is_symlink():
                d_link.symlink_to(installer_dir)
        args = [str(a) for a in (pending.get("args") or [])]
        argv = [windows.umu_run(), "msiexec", "/i", str(installer), *args] if installer.suffix.lower() == ".msi" \
            else [windows.umu_run(), str(installer), *args]

        async def finished() -> None:
            try:
                await self.after_installer(key)
            except Exception as err:  # noqa: BLE001 - reported, never breaks the launcher's exit
                log.warning("local: after the installer for %s: %s", key, err)
        return LaunchSpec(argv=argv, env=env, cwd=str(installer.parent), pointer=True, after_exit=finished)

    async def after_installer(self, key: str) -> dict:
        """The installer has closed: find what it installed in the prefix."""
        folder = self.game_dir(key)
        m = self.read_manifest(key)
        pending = m.pop("pendingInstaller", None) or {}
        prefix = self.prefix(key)
        root = self.wine_root(prefix)
        after = pending.get("after") or []
        if after:
            recipe_steps = [lutris_recipe.Step(s["op"], s.get("args") or {}) for s in after]
            await self._run_steps(recipe_steps, key, root, folder / ".installer", {})
        chosen = m.get("exe") if m.get("exeRoot") == "prefix" and m.get("exe") else ""
        found = await asyncio.to_thread(local_import.candidates, root / "drive_c", str(m.get("title") or ""),
                                        True)
        if not chosen and found:
            chosen = "drive_c/" + found[0]["path"]
        if chosen and (root / chosen).is_file():
            m.update(exe=chosen, exeRoot="prefix", platform="windows")
            installer_dir = folder / ".installer"
            d_link = root / "dosdevices" / "d:"
            if d_link.is_symlink():
                try:
                    resolved = d_link.resolve()
                    if folder.resolve() in resolved.parents or resolved == installer_dir.resolve():
                        d_link.unlink()
                except OSError:
                    pass
            await asyncio.to_thread(shutil.rmtree, installer_dir, True)
        else:
            m.update(exeRoot="prefix", platform="windows", exe="")
            if not found:
                # Nothing installed (cancelled): run the installer again next time.
                m["pendingInstaller"] = {k: v for k, v in pending.items() if k != "after"} or None
                if not m["pendingInstaller"]:
                    m.pop("pendingInstaller")
        self.write_manifest(folder, m)
        self.ctx.rpc.notify("local.changed", {"gameId": f"local:{key}"})
        self.ctx.library.refresh(self.id)
        return {"exe": m.get("exe") or "", "candidates": [f"drive_c/{c['path']}" for c in found[:12]]}

    # ---- uninstall ---------------------------------------------------------------
    async def uninstall(self, game: dict) -> None:
        key = game["key"]
        folder = self.game_dir(key)
        if not folder.is_dir():
            return
        try:
            m = json.loads((folder / MANIFEST).read_text())
        except (OSError, ValueError):
            m = {}
        if m.get("exeRoot") == "prefix":
            # Installed into its prefix: the prefix is the game. Its user
            # folders (saves) are moved aside first, then it goes too.
            prefix = self.prefix(key)
            if (prefix.is_dir() and hasattr(self.ctx, "saves")
                    and not await asyncio.to_thread(self.ctx.saves.keep_prefix_saves, game["id"], prefix)):
                raise ProviderError("Its saves could not be moved somewhere safe, so it was not uninstalled. "
                                    "Free some space, then try again.")
            await asyncio.to_thread(shutil.rmtree, prefix, True)
        await asyncio.to_thread(shutil.rmtree, folder)

    # ---- importing ---------------------------------------------------------------
    def _check_space(self, src: Path, move: bool = False) -> None:
        need = src.stat().st_size if src.is_file() else sum(
            f.stat().st_size for f in src.rglob("*") if f.is_file() and not f.is_symlink())
        kind = local_import.kind_of(src)
        if kind in ("zip", "tar", "7z", "rar"):
            need *= 2
        elif kind == "iso" and move:
            need = src.stat().st_size
        self.root.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.root).free - (1 << 30) < need:
            raise ProviderError("There is not enough free space on the console for this game.")

    def start_import(self, src: Path, title: str = "", source: str = "folder", move: bool = False,
                     recipe: lutris_recipe.Recipe | None = None, given: dict[str, Path] | None = None,
                     cleanup: Path | None = None) -> dict:
        """Copy, unpack or (for a Windows installer) stage src as a new game,
        in the jobs queue. {"gameId", "job"}."""
        if not src.exists():
            raise ProviderError(f"{src.name} is not there any more.")
        title = (title or (recipe.name if recipe else "") or local_import.title_from_name(src.name)).strip()[:200]
        key = self._new_key(title)
        game_id = f"local:{key}"

        async def work(job) -> None:
            job.resumable = False
            tmp = self.root / f".import-{key}"
            try:
                await self._import(job, src, tmp, key, title, source, move, recipe, given or {})
            except BaseException:
                # The key was new, so a prefix under it is this import's.
                if not (self.root / key).exists():
                    await asyncio.to_thread(shutil.rmtree, self.prefix(key), True)
                raise
            finally:
                self._keys_taken.discard(key)
                await asyncio.to_thread(shutil.rmtree, tmp, True)
                if cleanup is not None:          # the Companion upload it came from
                    await asyncio.to_thread(shutil.rmtree, cleanup, True)
            await self.ctx.library.refresh_now(self.id)
            self.ctx.rpc.notify("local.changed", {"gameId": game_id})

        job = self.ctx.jobs.submit(game_id, title, "install", work)
        return {"gameId": game_id, "job": job.public()}

    async def _import(self, job, src: Path, tmp: Path, key: str, title: str, source: str, move: bool,
                      recipe: lutris_recipe.Recipe | None, given: dict[str, Path]) -> None:
        await asyncio.to_thread(self._check_space, src, move)
        kind = local_import.kind_of(src)
        manifest: dict[str, Any] = {"id": key, "title": title, "source": source, "created": time.time(),
                                    "args": [], "env": {}, "dll_overrides": "", "proton_opts": {},
                                    "working_dir": "", "exeRoot": "game"}
        tmp.mkdir(parents=True, exist_ok=True)
        if recipe is not None:
            job.update(stage="Following the install script…", progress=-1, force=True)
            await self._apply_recipe(job, recipe, key, tmp, manifest, given)
        elif kind == "dir":
            job.update(stage="Copying the game…", progress=-1, force=True)
            if move:
                await asyncio.to_thread(_move_contents, src, tmp)
                await asyncio.to_thread(local_import.check_tree, tmp)
                await asyncio.to_thread(local_import.flatten, tmp)
            else:
                await asyncio.to_thread(local_import.copy_folder, src, tmp)
        elif kind in ("zip", "tar", "7z", "rar"):
            job.update(stage="Unpacking the game…", progress=-1, force=True)
            await asyncio.to_thread(local_import.extract, src, tmp)
            if move:
                src.unlink(missing_ok=True)
        elif kind == "iso":
            job.update(stage="Unpacking the disc image…", progress=-1, force=True)
            await asyncio.to_thread(local_import.extract, src, tmp)
            if move:
                src.unlink(missing_ok=True)
            disc_exe = await asyncio.to_thread(local_import.disc_installer, tmp)
            if disc_exe:
                await asyncio.to_thread(_move_into_subdir, tmp, tmp / ".installer")
                manifest.update(platform="windows", exeRoot="prefix", exe="", source="installer",
                                pendingInstaller={"file": f".installer/{disc_exe}", "args": [], "disc": True})
        elif kind in ("pe", "msi") and local_import.is_installer(src):
            job.update(stage="Getting the installer ready…", progress=-1, force=True)
            placed = await asyncio.to_thread(local_import.place_file, src, tmp / ".installer", move)
            manifest.update(platform="windows", exeRoot="prefix", exe="", source="installer",
                            pendingInstaller={"file": str(placed.relative_to(tmp)), "args": []})
        elif kind in ("pe", "appimage", "elf", "script"):
            job.update(stage="Copying the game…", progress=-1, force=True)
            placed = await asyncio.to_thread(local_import.place_file, src, tmp, move)
            manifest.update(exe=placed.name, platform=local_import.platform_of(kind))
        else:
            raise ProviderError(f"{src.name} is not a game Mudos can add: upload a folder, an archive "
                                "(.zip, .tar.*, .7z), a disc image (.iso), an AppImage, a Linux program or a Windows .exe.")
        if recipe is None and kind in ("dir", "zip", "tar", "7z", "rar") and not manifest.get("pendingInstaller"):
            iso_file = await asyncio.to_thread(local_import.embedded_iso, tmp)
            if iso_file is not None:
                job.update(stage="Unpacking the disc image…", progress=-1, force=True)
                disc_dir = tmp / ".installer"
                await asyncio.to_thread(local_import.extract, iso_file, disc_dir)
                iso_file.unlink(missing_ok=True)
                disc_exe = await asyncio.to_thread(local_import.disc_installer, disc_dir)
                if disc_exe:
                    manifest.update(platform="windows", exeRoot="prefix", exe="", source="installer",
                                    pendingInstaller={"file": f".installer/{disc_exe}", "args": [], "disc": True})
                else:
                    await asyncio.to_thread(_move_contents, disc_dir, tmp)
        if not manifest.get("pendingInstaller") and not manifest.get("exe"):
            found = await asyncio.to_thread(local_import.candidates, tmp, title)
            games = [c for c in found if not local_import.is_installer(tmp / c["path"])]
            installers = [c for c in found if c not in games]
            if games:
                manifest["exe"] = games[0]["path"]
                manifest["platform"] = local_import.platform_of(games[0]["kind"])
            elif installers:
                # A folder with only an installer in it (GOG's offline setup and
                # its .bin parts): it runs first, from where it is.
                manifest.update(platform="windows", exeRoot="prefix", exe="", source="installer",
                                pendingInstaller={"file": installers[0]["path"], "args": []})
            elif manifest["exeRoot"] == "game":
                manifest.setdefault("platform", "linux")
        manifest.setdefault("platform", "windows" if manifest.get("exeRoot") == "prefix" else "linux")
        self.write_manifest(tmp, manifest)
        dest = self.root / key
        if dest.exists():
            raise ProviderError("A game with that name was just added; try again.")
        tmp.rename(dest)
        job.update(stage="Added", progress=1.0, force=True)

    async def import_staged(self, session: str, title: str = "") -> dict:
        """Companion uploads (one file, or a folder's files) as a new game."""
        folder = self.upload_dir(session)
        entries = [p for p in folder.iterdir() if not p.name.startswith(".")] if folder.is_dir() else []
        if not entries:
            raise ProviderError("Nothing was uploaded.")
        src = entries[0] if len(entries) == 1 else folder
        if not title and src is folder:
            title = local_import.title_from_name(entries[0].name)
        return self.start_import(src, title, source="upload", move=True, cleanup=folder)

    def upload_dir(self, session: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{8,32}", session or ""):
            raise ProviderError("That upload is not known.")
        return self.staging / session

    # ---- Lutris scripts ----------------------------------------------------------------
    async def _apply_recipe(self, job, recipe: lutris_recipe.Recipe, key: str, folder: Path, manifest: dict,
                            given: dict[str, Path]) -> None:
        missing = [fid for fid, spec in recipe.files.items() if spec.startswith("ask:") and fid not in given]
        if missing:
            raise ProviderError(f"This script needs the file {missing[0]} "
                                f"({recipe.files[missing[0]][4:] or 'the installer'}). Upload it with the script.")
        cache = folder / ".installer"
        cache.mkdir(parents=True, exist_ok=True)
        files = dict(given)
        for fid, spec in recipe.files.items():
            if spec.startswith("https://"):
                job.update(stage=f"Downloading {fid}…", progress=-1, force=True)
                files[fid] = await asyncio.to_thread(_download, spec, cache / f"{fid}-{Path(spec).name[:60]}")
        # Lutris's $GAMEDIR for a Windows game is its prefix: Mudos's is the
        # game's prefix too, made first, so every path lands inside it.
        env, prefix = await self._wine_env(key, {"dll_overrides": recipe.dll_overrides})
        await self._wineboot(env, recipe.arch)
        gamedir = self.wine_root(prefix)
        before, installer, after = recipe.split()
        await self._run_steps(before, key, gamedir, cache, files)
        manifest.update(platform="windows", exeRoot="prefix", source="lutris", dll_overrides=recipe.dll_overrides,
                        env=recipe.env, args=recipe.args)
        if recipe.exe:
            manifest["exe"] = lutris_recipe.relative_exe(recipe, gamedir)
        if recipe.working_dir:
            manifest["working_dir"] = str(lutris_recipe.expand(recipe.working_dir, gamedir, cache, files)
                                          .relative_to(gamedir.resolve()))
        if installer is not None:
            exe = lutris_recipe.expand(installer.args["exe"], gamedir, cache, files)
            staged = cache / exe.name
            if exe != staged:
                await asyncio.to_thread(shutil.copy2, exe, staged)
            manifest["pendingInstaller"] = {
                "file": str(staged.relative_to(folder)), "args": installer.args.get("args") or [],
                "after": [{"op": s.op, "args": s.args} for s in after]}
        else:
            await self._run_steps(after, key, gamedir, cache, files)

    async def _wineboot(self, env: dict[str, str], arch: str) -> None:
        run_env = {**os.environ, **env, "PROTON_VERB": "run"}
        if arch == "win32":
            run_env["WINEARCH"] = "win32"
        proc = await asyncio.create_subprocess_exec(windows.umu_run(), "wineboot", "-u", env=run_env,
                                                    stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
        try:
            await asyncio.wait_for(proc.wait(), 1800)
        except TimeoutError:
            proc.kill()
            raise ProviderError("Making the game's Windows prefix took too long.") from None

    async def _run_steps(self, steps: list, key: str, gamedir: Path, cache: Path, files: dict[str, Path]) -> None:
        def path(text: str) -> Path:
            return lutris_recipe.expand(text, gamedir, cache, files)
        for step in steps:
            a = step.args
            if step.op == "prefix":
                continue                                    # made before any step
            if step.op == "extract":
                dst = path(a["dst"])
                await asyncio.to_thread(local_import.extract, path(a["file"]), dst)
            elif step.op in ("copy", "move"):
                src, dst = path(a["src"]), path(a["dst"])
                await asyncio.to_thread(_copy_into, src, dst, step.op == "move")
            elif step.op == "mkdir":
                path(a["dst"]).mkdir(parents=True, exist_ok=True)
            elif step.op == "chmodx":
                p = path(a["file"])
                p.chmod(p.stat().st_mode | 0o755)
            elif step.op == "write":
                await asyncio.to_thread(_write_text, path(a["file"]), a["content"], bool(a.get("append")))
            elif step.op in ("winetricks", "regedit", "winekill"):
                env, _prefix = await self._wine_env(key, {})
                run_env = {**os.environ, **env, "PROTON_VERB": "run"}
                if step.op == "winetricks":
                    argv = [windows.umu_run(), "winetricks", "-q", *a["verbs"]]
                elif step.op == "regedit":
                    reg = cache / f"mudos-{abs(hash(a['path'] + a['key'])) % 10**8}.reg"
                    reg.write_text(lutris_recipe.reg_file(step))
                    argv = [windows.umu_run(), "regedit", "Z:" + str(reg).replace("/", "\\")]
                else:
                    argv = [windows.umu_run(), "wineboot", "-k"]
                proc = await asyncio.create_subprocess_exec(*argv, env=run_env, stdout=asyncio.subprocess.DEVNULL,
                                                            stderr=asyncio.subprocess.DEVNULL)
                await asyncio.wait_for(proc.wait(), 3600)
            else:
                raise ProviderError(f"Mudos can't run the step {step.op}.")

    # ---- RPCs (shell and Companion) -----------------------------------------------------
    def _public(self, key: str, folder: Path, m: dict) -> dict:
        return {"id": f"local:{key}", "key": key, "title": m.get("title") or key, "platform": m.get("platform"),
                "exe": m.get("exe") or "", "exeRoot": m.get("exeRoot") or "game",
                "args": shlex.join(str(a) for a in (m.get("args") or [])),
                "workingDir": m.get("working_dir") or "", "env": m.get("env") or {},
                "dllOverrides": m.get("dll_overrides") or "", "protonOpts": m.get("proton_opts") or {},
                "source": m.get("source") or "", "pendingInstaller": bool(m.get("pendingInstaller")),
                "path": str(folder)}

    def rpc_list(self) -> list[dict]:
        return [self._public(key, folder, m) for key, folder, m in self._games()]

    def _key(self, game_id: str) -> str:
        if not str(game_id).startswith("local:"):
            raise RpcError("That is not one of your games.", code=404)
        return str(game_id)[len("local:"):]

    async def rpc_candidates(self, game_id: str) -> list[dict]:
        key = self._key(game_id)
        m = self.read_manifest(key)
        if m.get("exeRoot") == "prefix":
            root = self.wine_root(self.prefix(key))
            found = await asyncio.to_thread(local_import.candidates, root / "drive_c", str(m.get("title") or ""), True)
            return [{**c, "path": "drive_c/" + c["path"]} for c in found]
        return await asyncio.to_thread(local_import.candidates, self.game_dir(key), str(m.get("title") or ""))

    async def rpc_update(self, game_id: str, changes: dict) -> dict:
        """Edit a game: title, exe, args, workingDir, env, dllOverrides, protonOpts."""
        key = self._key(game_id)
        folder = self.game_dir(key)
        m = self.read_manifest(key)
        if not isinstance(changes, dict):
            raise RpcError("Nothing to change.", code=400)
        if "title" in changes:
            title = str(changes["title"] or "").strip()
            if not title or len(title) > 200:
                raise RpcError("A game needs a name (200 letters at most).", code=400)
            m["title"] = title
        base = self.wine_root(self.prefix(key)) if m.get("exeRoot") == "prefix" else folder
        if "exe" in changes:
            rel = str(changes["exe"] or "").strip().lstrip("/")
            target = (base / rel).resolve()
            if not rel or base.resolve() not in target.parents or not target.is_file():
                raise RpcError("Choose a program inside the game's folder.", code=400)
            kind = local_import.kind_of(target)
            if kind not in ("pe", "elf", "appimage", "script"):
                raise RpcError(f"{rel} is not a program.", code=400)
            m["exe"] = str(target.relative_to(base.resolve()))
            if m.get("exeRoot") != "prefix":
                m["platform"] = local_import.platform_of(kind)
        if "args" in changes:
            raw = changes["args"]
            try:
                m["args"] = [str(a) for a in raw] if isinstance(raw, list) else shlex.split(str(raw or ""))
            except ValueError as err:
                raise RpcError(f"The arguments could not be read: {err}", code=400) from err
        if "workingDir" in changes:
            wd = str(changes["workingDir"] or "").strip().lstrip("/")
            if wd:
                target = (base / wd).resolve()
                if not target.is_dir() or (target != base.resolve() and base.resolve() not in target.parents):
                    raise RpcError("The working folder must be inside the game's folder.", code=400)
                wd = str(target.relative_to(base.resolve())) if target != base.resolve() else "."
            m["working_dir"] = wd
        if "env" in changes:
            env = changes["env"] or {}
            if not isinstance(env, dict) or any(not ENV_NAME.fullmatch(str(k)) or str(k) in ENV_DENY for k in env):
                raise RpcError("Environment variables need plain names (not PATH, HOME, LD_PRELOAD…).", code=400)
            m["env"] = {str(k): str(v) for k, v in env.items()}
        if "dllOverrides" in changes:
            dll = str(changes["dllOverrides"] or "").strip()
            if not DLL_OVERRIDES.fullmatch(dll):
                raise RpcError("DLL overrides look like d3d9=n,b;dinput8=n.", code=400)
            m["dll_overrides"] = dll
        if "protonOpts" in changes:
            opts = changes["protonOpts"] or {}
            if not isinstance(opts, dict) or any(not PROTON_OPT.fullmatch(str(k)) for k in opts):
                raise RpcError("Proton options are PROTON_, DXVK_ or VKD3D_ variables.", code=400)
            m["proton_opts"] = {str(k): str(v) for k, v in opts.items()}
        self.write_manifest(folder, m)
        await self.ctx.library.refresh_now(self.id)
        if "title" in changes and hasattr(self.ctx, "metadata"):
            self.ctx.metadata.schedule()
        self.ctx.rpc.notify("local.changed", {"gameId": game_id})
        return self._public(key, folder, m)

    def sources(self) -> dict[str, tuple[str, Path]]:
        """Where a game can be imported from on the console: USB drives and
        the Inbox. {id: (name, path)}."""
        out: dict[str, tuple[str, Path]] = {"inbox": ("Inbox", self.ctx.paths.inbox)}
        if getattr(self.ctx, "mode", "") == "desktop":
            out["home"] = ("Home", self.ctx.paths.home)
        user = os.environ.get("USER") or Path.home().name
        for base in (Path("/run/media") / user, Path("/media") / user, Path("/media")):
            if not base.is_dir():
                continue
            for mnt in sorted(base.iterdir()):
                if mnt.is_dir() and os.path.ismount(mnt):
                    out[f"usb:{mnt.name}"] = (f"USB, {mnt.name}", mnt)
        downloads = Path.home() / "Downloads"
        if downloads.is_dir():
            out["downloads"] = ("Downloads", downloads)
        return out

    def rpc_desktop_apps(self) -> list[dict]:
        """Discover installed desktop applications (.desktop entries), games first."""
        data = self.ctx.paths.home / ".local/share"
        dirs = [data / "applications", _SYSTEM_APPS_DIR]
        if getattr(self.ctx, "mode", "") == "desktop":
            dirs.extend([data / "flatpak/exports/share/applications",
                         Path("/var/lib/flatpak/exports/share/applications"),
                         Path("/usr/local/share/applications")])
        found: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for app_dir in dirs:
            if not app_dir.is_dir():
                continue
            for desktop in sorted(app_dir.glob("*.desktop")):
                if "mudos" in desktop.name.lower():
                    continue
                cfg = configparser.ConfigParser(interpolation=None, strict=False)
                try:
                    cfg.read(desktop, encoding="utf-8")
                except (OSError, UnicodeError, configparser.Error):
                    continue
                if "Desktop Entry" not in cfg:
                    continue
                sec = cfg["Desktop Entry"]
                if sec.get("Type", "").strip() != "Application":
                    continue
                if sec.get("NoDisplay", "").strip().lower() == "true":
                    continue
                if sec.get("Hidden", "").strip().lower() == "true":
                    continue
                if sec.get("Terminal", "").strip().lower() == "true":
                    continue
                name = sec.get("Name", "").strip()
                raw_exec = sec.get("Exec", "").strip()
                if not name or not raw_exec or "mudos" in raw_exec.lower():
                    continue
                try:
                    tokens = shlex.split(raw_exec)
                except ValueError:
                    continue
                tokens = [t for t in tokens if t not in _FIELD_CODES]
                if not tokens:
                    continue
                cmd = tokens[0]
                resolved = cmd if os.path.isabs(cmd) else (shutil.which(cmd) or "")
                if not resolved or not Path(resolved).is_file():
                    continue
                dedupe = (name.casefold(), resolved)
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                cats = {c.strip() for c in sec.get("Categories", "").split(";") if c.strip()}
                found.append({
                    "name": name,
                    "exe": str(Path(resolved).resolve()),
                    "args": tokens[1:],
                    "workingDir": sec.get("Path", "").strip(),
                    "icon": sec.get("Icon", "").strip(),
                    "isGame": "Game" in cats,
                })
        found.sort(key=lambda item: (not item["isGame"], item["name"].casefold()))
        return found

    async def rpc_add_shortcut(
        self,
        title: str,
        exe: str,
        platform: str = "",
        args: list[str] | None = None,
        working_dir: str = "",
        icon: str = "",
    ) -> dict:
        """Add an existing executable as an in-place shortcut (no files copied)."""
        raw_exe = str(exe or "").strip()
        if not raw_exe:
            raise RpcError("Choose an executable file.", code=400)
        exe_path = Path(raw_exe).expanduser().resolve()
        if not exe_path.is_file():
            raise RpcError(f"{exe_path} could not be found.", code=400)
        plat = str(platform or "").strip().lower()
        if not plat:
            if exe_path.suffix.lower() in {".exe", ".msi", ".bat", ".cmd"}:
                plat = "windows"
            else:
                try:
                    with exe_path.open("rb") as fh:
                        plat = "windows" if fh.read(2) == b"MZ" else "linux"
                except OSError:
                    plat = "linux"
        if plat not in ("linux", "windows"):
            raise RpcError("Platform must be linux or windows.", code=400)
        clean_title = " ".join(str(title or exe_path.stem).split())[:120] or exe_path.stem
        key = self._new_key(clean_title)
        folder = self.root / key
        folder.mkdir(parents=True, exist_ok=True)
        wd = str(working_dir or "").strip()
        if wd:
            wd_path = Path(wd).expanduser()
            wd = str(wd_path.resolve()) if wd_path.is_dir() else str(exe_path.parent)
        else:
            wd = str(exe_path.parent)
        manifest: dict[str, Any] = {
            "id": key,
            "title": clean_title,
            "platform": plat,
            "exe": str(exe_path),
            "exeRoot": "external",
            "args": [str(a) for a in (args or [])],
            "working_dir": wd,
            "source": "shortcut",
            "created": int(time.time()),
        }
        if icon:
            manifest["icon"] = str(icon)
        self.write_manifest(folder, manifest)
        await self.ctx.library.refresh_now(self.id)
        return {
            "id": f"{self.id}:{key}",
            "key": key,
            "title": clean_title,
            "platform": plat,
            "exe": str(exe_path),
        }

    def rpc_sources(self) -> list[dict]:
        return [{"id": k, "name": name} for k, (name, _p) in self.sources().items()]

    def _source_path(self, source: str, rel: str) -> Path:
        srcs = self.sources()
        if source not in srcs:
            raise RpcError("That drive is not connected.", code=404)
        root = srcs[source][1].resolve()
        parts = [p for p in str(rel or "").replace("\\", "/").split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            raise RpcError("That is outside the drive.", code=403)
        target = root.joinpath(*parts).resolve()
        if target != root and root not in target.parents:
            raise RpcError("That is outside the drive.", code=403)
        return target

    def rpc_browse(self, source: str, path: str = "") -> dict:
        folder = self._source_path(source, path)
        if not folder.is_dir():
            raise RpcError("That folder is not there.", code=404)
        entries = []
        for p in sorted(folder.iterdir(), key=lambda x: (not x.is_dir(), x.name.casefold())):
            if p.name.startswith("."):
                continue
            try:
                size = 0 if p.is_dir() else p.stat().st_size
            except OSError:
                continue
            entries.append({"name": p.name, "dir": p.is_dir(), "size": size,
                            "kind": "dir" if p.is_dir() else local_import.kind_of(p)})
        return {"source": source, "path": str(path or "").strip("/"), "entries": entries}

    def rpc_import_path(self, source: str, path: str, title: str = "") -> dict:
        src = self._source_path(source, path)
        if src == self._source_path(source, ""):
            raise RpcError("Choose the game's folder or file, not the whole drive.", code=400)
        try:
            return self.start_import(src, title, source="usb" if source.startswith("usb:") else "folder")
        except ProviderError as err:
            raise RpcError(str(err), code=400) from err

    async def rpc_lutris(self, script: str, title: str = "", session: str = "") -> dict:
        """A Lutris install script, with the files it asks for uploaded in
        the same Companion session (matched by file id, or the only file)."""
        try:
            recipe = lutris_recipe.parse(str(script or ""))
        except RecipeError as err:
            raise RpcError(str(err), code=400) from err
        given: dict[str, Path] = {}
        if session:
            folder = self.upload_dir(session)
            uploads = [p for p in folder.iterdir() if p.is_file()] if folder.is_dir() else []
            asked = [fid for fid, spec in recipe.files.items() if spec.startswith("ask:")]
            for fid in asked:
                match = next((p for p in uploads if p.stem == fid or p.name == fid), None)
                if match is None and len(asked) == 1 and len(uploads) == 1:
                    match = uploads[0]
                if match is not None:
                    given[fid] = match
        self.root.mkdir(parents=True, exist_ok=True)
        anchor = self.staging / (session or "lutris")
        anchor.mkdir(parents=True, exist_ok=True)
        try:
            return self.start_import(anchor, title or recipe.name, source="lutris", recipe=recipe, given=given,
                                     cleanup=anchor)
        except ProviderError as err:
            raise RpcError(str(err), code=400) from err


def _write_text(p: Path, content: str, append: bool) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a" if append else "w", encoding="utf-8") as fh:
        fh.write(content)


def _move_contents(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for child in src.iterdir():
        shutil.move(str(child), dest / child.name)
    shutil.rmtree(src, ignore_errors=True)


def _move_into_subdir(src_dir: Path, sub: Path) -> None:
    sub.mkdir(parents=True, exist_ok=True)
    for child in list(src_dir.iterdir()):
        if child == sub:
            continue
        shutil.move(str(child), sub / child.name)


def _copy_into(src: Path, dst: Path, move: bool) -> None:
    if src.is_dir():
        if move and not dst.exists():
            shutil.move(str(src), dst)
        else:
            shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
            if move:
                shutil.rmtree(src, ignore_errors=True)
    else:
        target = dst / src.name if dst.is_dir() else dst
        target.parent.mkdir(parents=True, exist_ok=True)
        (shutil.move if move else shutil.copy2)(str(src), target)
    local_import.check_tree(dst if dst.is_dir() else dst.parent)


def _download(url: str, dest: Path) -> Path:
    if not url.startswith("https://"):
        raise ProviderError("Only https:// downloads are allowed.")
    req = urllib.request.Request(url, headers={"User-Agent": "mudos"})
    got = 0
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        while chunk := resp.read(1 << 20):
            got += len(chunk)
            if got > lutris_recipe.MAX_DOWNLOAD:
                raise ProviderError("The download is larger than Mudos allows for one file.")
            out.write(chunk)
    return dest
