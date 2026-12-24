"""Native PS5 emulation provider for ASRock BC-250 via MastaG/KytyPS5-Native (F5).

Exclusive to ``profile == "bc250"`` (AMD Oberon / gfx1013 APU). Discovers PS5
title folders across internal and external storage (``Games/PS5``), parses
``sce_sys/param.json`` + embedded artwork, downloads SHA-256 verified
``MastaG/KytyPS5-Native`` builds on demand, and applies BC-250 native GPU,
VRAM/GTT, audio-sync, and cooling fixes automatically on launch.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import subprocess
import stat
import sys
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import emulator_settings, procutil
from ..gamescope import app_id_for
from ..recipes import recipe_dirs
from ..rpc import RpcError
from .base import LaunchSpec, Provider, ProviderError

if TYPE_CHECKING:
    from ..context import Context
    from ..jobs import Job

log = logging.getLogger("mudosd.kyty_ps5")

KYTY_RELEASES_API = "https://api.github.com/repos/MastaG/KytyPS5-Native/releases?per_page=5"
MODPROBE_CONF = Path("/etc/modprobe.d/bc250-kyty.conf")
TITLE_ID_RE = re.compile(r"^(PPSA\d{5}|CUSA\d{5})", re.IGNORECASE)
# Re-packing a .zar as LZ4 (to_lz4): room for the new copy beside the old
# (LZ4 runs larger than zstd).
LZ4_ROOM = 1.6
LZ4_PROGRESS = re.compile(r"\s*([\d.]+)%\s+in ")
# Kyty's load errors (it logs one and exits), as the player is told them.
KYTY_FAILURES = (
    (r"elf is not valid", "its game files are not a decrypted PS5 dump (eboot.bin can't be read). "
                          "Dump the game again from the console."),
    (r"(?:not found|No such file|can't open|cannot open)[: ]+(\S+)",
     "a file it needs is missing ({0}). Its files may be incomplete: reinstalling it may help."),
)
# Anywhere in a file name ("Grand Theft Auto VI (PPSA38500).zar").
TITLE_ID_ANYWHERE = re.compile(r"(?<![A-Za-z0-9])(PPSA\d{5}|CUSA\d{5})(?![0-9])", re.IGNORECASE)


def _pads_without_guide() -> str:
    """The connected pads' SDL mappings, Guide left out (sdl_pads.py, run in
    a process of its own); empty when SDL3 or the pads cannot say."""
    helper = Path(__file__).resolve().parent.parent / "sdl_pads.py"
    try:
        done = subprocess.run([sys.executable, str(helper)], capture_output=True,
                              text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return "\n".join(line for line in done.stdout.splitlines() if line.count(",") >= 2)


class KytyPs5Provider(Provider):
    id = "kyty_ps5"
    name = "PS5 (Native)"
    kind = "system"
    needs_account = False

    def __init__(self, ctx: "Context") -> None:
        super().__init__(ctx)
        self._exe_override: str | None = None
        self._prior_fan_preset: str = ""

    @property
    def install_dir(self) -> Path:
        return self.ctx.paths.data / "kyty"

    @property
    def appimage_path(self) -> Path:
        return self.install_dir / "KytyPS5-Native-x86_64.AppImage"

    @property
    def unpacked_dir(self) -> Path:
        """The AppImage's contents, unpacked: what games are started from."""
        return self.ctx.paths.home / ".local/share/KytyPS5-Native/appimage"

    def _installed_tag(self) -> str:
        try:
            return str(json.loads(self.version_file.read_text()).get("tag") or "")
        except (OSError, ValueError):
            return ""

    def _unpacked_version(self) -> str:
        try:
            return (self.unpacked_dir / "VERSION").read_text().strip()
        except OSError:
            return ""

    def _unpack(self) -> None:
        """Unpack the installed AppImage over the unpacked copy (swapped in
        whole, so a failed unpack leaves the old one working)."""
        parent = self.unpacked_dir.parent
        parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".unpack-", dir=parent))
        try:
            subprocess.run([str(self.appimage_path), "--appimage-extract"], cwd=work, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=600)
            root = work / "squashfs-root"
            # Newer nightlies keep the emulator under program/ (AppRun copies
            # that folder out); older ones at the top.
            fresh = next((d for d in (root / "program", root) if (d / "kyty_emulator").is_file()), None)
            if fresh is None:
                raise ProviderError("The KytyPS5-Native update has no kyty_emulator inside.")
            if not (fresh / "VERSION").is_file():
                # Kept beside program/ in newer nightlies: what _launch compares.
                top = root / "VERSION"
                (fresh / "VERSION").write_text(top.read_text() if top.is_file()
                                               else self._installed_tag() + "\n")
            old = parent / ".appimage-old"
            shutil.rmtree(old, ignore_errors=True)
            if self.unpacked_dir.exists():
                self.unpacked_dir.rename(old)
            fresh.rename(self.unpacked_dir)
            shutil.rmtree(old, ignore_errors=True)
            log.info("KytyPS5-Native unpacked: %s", self._unpacked_version())
        except (OSError, subprocess.SubprocessError) as err:
            log.warning("could not unpack KytyPS5-Native: %s", err)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    @property
    def version_file(self) -> Path:
        return self.install_dir / "version.json"

    @property
    def exe(self) -> str:
        if self._exe_override is not None:
            return self._exe_override
        for candidate in (
            self.appimage_path,
            self.install_dir / "kyty_emulator",
            Path("/opt/kyty-ps5/kyty_emulator"),
            self.ctx.paths.libexec / "bin" / "kyty_emulator",
        ):
            if candidate.is_file():
                return str(candidate)
        return shutil.which("kyty_emulator") or ""

    @exe.setter
    def exe(self, value: str) -> None:
        self._exe_override = value

    def ps5_roots(self) -> list[Path]:
        """All mounted PS5 title directories across internal + external drives."""
        roots: list[Path] = []
        seen: set[str] = set()
        internal = self.ctx.paths.games / "PS5"
        internal.mkdir(parents=True, exist_ok=True)
        roots.append(internal)
        seen.add(str(internal))
        storage = getattr(self.ctx, "storage", None)
        if storage:
            for d in storage.drives():
                if not d.get("mounted") or not d.get("gamesRoot"):
                    continue
                for sub in ("PS5", "ps5"):
                    p = Path(d["gamesRoot"]) / sub
                    if p.is_dir() and str(p) not in seen:
                        seen.add(str(p))
                        roots.append(p)
        return roots

    # ---- status & preflight ------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if self.ctx.profile != "bc250":
            return False, "Native PS5 emulation requires an ASRock BC-250 console"
        if not self.exe:
            return False, "Install the PS5 emulator in System › Advanced › BC-250 hardware"
        return True, ""

    def preflight(self) -> dict[str, Any]:
        """Inspect BC-250 kernel/memory prerequisites for KytyPS5-Native."""
        cmdline = ""
        try:
            cmdline = Path("/proc/cmdline").read_text(errors="replace")
        except OSError:
            pass
        gtt_gb = 0
        if m := re.search(r"ttm\.pages_limit=(\d+)", cmdline):
            gtt_gb = round(int(m.group(1)) / 262144)
        modprobe_ok = False
        if MODPROBE_CONF.is_file():
            txt = MODPROBE_CONF.read_text(errors="replace")
            modprobe_ok = "sched_policy=2" in txt and "cwsr_enable=0" in txt and "vm_update_mode=0" in txt
        version = ""
        if self.version_file.is_file():
            try:
                version = str(json.loads(self.version_file.read_text()).get("tag") or "")
            except (OSError, ValueError):
                pass
        warnings: list[str] = []
        if gtt_gb and gtt_gb < 14:
            warnings.append(f"GTT is {gtt_gb} GiB (14 GiB recommended for large PS5 games)")
        if not modprobe_ok:
            warnings.append("BC-250 amdgpu tuning (sched_policy=2, cwsr_enable=0) not yet applied")
        return {
            "installed": bool(self.exe),
            "exe": self.exe,
            "version": version,
            "gttGb": gtt_gb,
            "gttOk": gtt_gb >= 14 or gtt_gb == 0,
            "modprobeOk": modprobe_ok,
            "gamesDir": str(self.ctx.paths.games / "PS5"),
            "gamesCount": self._count_titles(),
            "warnings": warnings,
        }

    def _count_titles(self) -> int:
        """Installed PS5 games: the library's (RomM downloads, which are not
        in Games/PS5) and any loose folders in Games/PS5 it has not listed
        yet. Fast: one query and a directory listing (safe for event-loop RPCs)."""
        listed: set[str] = set()
        conn = getattr(getattr(self.ctx, "db", None), "conn", None)
        if conn is not None:
            for (path,) in conn.execute("SELECT install_path FROM games WHERE platform = 'ps5' AND installed = 1"):
                listed.add(str(path))
        count = len(listed)
        for root in self.ps5_roots():
            if not root.is_dir():
                continue
            try:
                for folder in root.iterdir():
                    if folder.is_dir() and _is_ps5_game_dir(folder) and str(folder) not in listed:
                        count += 1
            except OSError:
                continue
        return count

    # ---- catalogue ---------------------------------------------------------
    def _scan_titles(self, roots: list[Path] | None = None) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for root in (roots if roots is not None else self.ps5_roots()):
            if not root.is_dir():
                continue
            try:
                children = sorted(root.iterdir())
            except OSError:
                continue
            for folder in children:
                if not folder.is_dir():
                    continue
                if not _is_ps5_game_dir(folder):
                    continue
                meta = _read_param_json(folder)
                title_id = meta.get("titleId") or _guess_title_id(folder.name)
                key = title_id or re.sub(r"[^A-Za-z0-9_.-]", "_", folder.name)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                art = _local_ps5_art(folder)
                entries.append({
                    "key": key,
                    "title": meta.get("title") or folder.name,
                    "platform": "ps5",
                    "installed": True,
                    "install_path": str(folder),
                    "install_size": _folder_bytes(folder),
                    "download_size": 0,
                    "art": art,
                    "extra": {
                        "titleId": title_id,
                        "contentVersion": meta.get("version", ""),
                        "source": "PS5 (Native)",
                        "designation": "BC-250 Native",
                        "subheading": title_id or "KytyPS5-Native",
                    },
                })
        return entries

    async def catalogue(self) -> list[dict]:
        if self.ctx.profile != "bc250":
            return []
        roots = self.ps5_roots()  # resolve storage/db paths on the event-loop thread
        return await asyncio.to_thread(self._scan_titles, roots)

    async def uninstall(self, game: dict) -> None:
        path = Path(game.get("install_path") or "")
        if path.is_dir():
            await asyncio.to_thread(shutil.rmtree, path, True)

    async def launch(self, game: dict) -> LaunchSpec:
        if self.ctx.profile != "bc250":
            raise ProviderError("Native PS5 emulation is exclusive to the ASRock BC-250.")
        if not self.exe:
            raise ProviderError("The PS5 emulator is not installed. Install it in System › Advanced › BC-250 hardware.")
        game_dir = Path(game.get("install_path") or "")
        if not game_dir.is_dir():
            raise ProviderError(f"PS5 title folder missing: {game_dir}")
        return await self._launch(game_dir, str((game.get("extra") or {}).get("titleId") or game["key"]), game["id"])

    async def launch_file(self, archive: Path, game_id: str = "") -> LaunchSpec:
        """A game packed as one ZArchive (.zar, e.g. from RomM): Kyty reads
        it as it is. Saves go by the title id in its name."""
        if self.ctx.profile != "bc250":
            raise ProviderError("Native PS5 emulation is exclusive to the ASRock BC-250.")
        if not self.exe:
            raise ProviderError("The PS5 emulator is not installed. Install it in System › Advanced › BC-250 hardware.")
        if not archive.is_file():
            raise ProviderError(f"PS5 game missing: {archive}")
        found = TITLE_ID_ANYWHERE.search(archive.stem)
        return await self._launch(archive, found.group(1).upper() if found else archive.stem, game_id)

    async def _launch(self, game_path: Path, title_id: str, game_id: str = "") -> LaunchSpec:
        game_dir = game_path
        save_dir = self.ctx.paths.games / "saves" / "kyty_ps5" / title_id
        save_dir.mkdir(parents=True, exist_ok=True)

        # Boost BC-250 cooling curve to performance during heavy PS5 native execution
        await self._boost_cooling()
        await asyncio.to_thread(self._seed_choices, title_id)
        await self._ps5_session(True)

        env = {
            "KYTY_NATIVE_GPU": "1",
            "KYTY_SAVE_DIR": str(save_dir),
            "RADV_PERFTEST": "gpl",
            "PULSE_LATENCY_MSEC": "60",
            "APPIMAGE_EXTRACT_AND_RUN": "1",
        }
        output = ""
        values = {}
        if game_id:
            values = emulator_settings.choice_values(emulator_settings.settings(self.ctx.paths, "ps5", game_id))
            settings = emulator_settings.sections_for_values("ps5", values)
            output = settings.get("Environment", {}).get("KYTYPS5_SCREEN", "")
            if output:
                env["KYTYPS5_SCREEN"] = output
            # kytyps5-run.sh tags Kyty's windows with SteamAppId (0 without
            # it), over the console's own tag: gamescope then kept the console
            # in front ("Waiting for game window") while the game ran unseen.
            # Its id is the one the console shows (it is no Steam id).
            env["SteamAppId"] = str(app_id_for(game_id))
        # Guide is the console's menu: Kyty gets the pads' mappings without
        # it (its own menu: Share+Options). See sdl_pads.py.
        if pads := await asyncio.to_thread(_pads_without_guide):
            env["SDL_GAMECONTROLLERCONFIG"] = pads
        # Prefer extracted kyty_emulator / kytyps5-run.sh --keep-steam so games
        # launch directly instead of opening the mouse-only Qt kyty_launcher GUI.
        extracted = self.unpacked_dir
        if self.appimage_path.is_file() and self._unpacked_version() != self._installed_tag():
            await asyncio.to_thread(self._unpack)       # an update not unpacked yet
        run_sh = extracted / "kytyps5-run.sh"
        emu_bin = extracted / "kyty_emulator"
        if run_sh.is_file() and os.access(run_sh, os.X_OK) and emu_bin.is_file():
            # Kyty's own way to play a game: it applies the game's title
            # defaults (GTA VI's streaming and memory settings…), the env file
            # (~/.config/KytyPS5-Native/env/<id>), the in-game menu's last
            # choices, its patch file, present mode and refresh rate. Started
            # bare, the emulator got none of them. --keep-steam: it stays in
            # Mudos's scope (no detached unit, Steam left alone). A load error
            # still ends it, never the mouse-only launcher window.
            argv = [str(run_sh), str(game_dir), "--keep-steam"]
        elif emu_bin.is_file() and os.access(emu_bin, os.X_OK):
            # Folder or .zar alike ("--game <dir|elf|zar>"); a load error ends
            # it (exit 65, the reason in its log), never Kyty's mouse-only window.
            argv = [str(emu_bin), "--game", str(game_dir)]
        elif game_dir.is_file():
            # A .zar without the extracted emulator: the AppImage takes
            # "<game folder or .zar>" (--help); a bare kyty_emulator, --game.
            argv = [self.exe, str(game_dir)] if self.exe.endswith(".AppImage") \
                else [self.exe, "--game", str(game_dir)]
        else:
            argv = [self.exe, "--game", str(game_dir)]

        if output and "--game" in argv:
            width, height = output.split("x")
            argv += ["--screen-width", width, "--screen-height", height]

        return LaunchSpec(
            argv=argv,
            env=env,
            cwd=str(game_dir if game_dir.is_dir() else game_dir.parent),
            failure_reasons=KYTY_FAILURES,
            failure_log=str(self.ctx.paths.home / ".local/share/KytyPS5-Native/logs" / f"{title_id}.log"),
            after_exit=self.restore_after_exit,
            option_system="ps5",
            option_values=values,
        )

    def _seed_choices(self, title_id: str) -> None:
        """Mudos's starting choices for a game (recipes/kyty/<id>/: env, menu,
        present mode, refresh rate, patches on), copied into Kyty's config
        unless the player has their own: a copy left as Mudos wrote it follows
        later versions, an edited one stays (as Kyty does with its patches)."""
        src = next((d / "kyty" / title_id for d in recipe_dirs() if (d / "kyty" / title_id).is_dir()), None)
        if src is None:
            return
        config = self.ctx.paths.home / ".config/KytyPS5-Native"
        stamps = config / ".mudos-seeded"
        for item in src.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(src)
            mine, stamp = config / rel, stamps / (str(rel).replace("/", "__") + ".sha256")
            new = item.read_bytes()
            try:
                if mine.exists() and not (stamp.is_file() and
                                          hashlib.sha256(mine.read_bytes()).hexdigest() == stamp.read_text().strip()):
                    continue                    # the player's own
                if mine.exists() and mine.read_bytes() == new:
                    continue
                mine.parent.mkdir(parents=True, exist_ok=True)
                stamps.mkdir(parents=True, exist_ok=True)
                mine.write_bytes(new)
                stamp.write_text(hashlib.sha256(new).hexdigest() + "\n")
                log.info("%s: Mudos's %s set", title_id, rel)
            except OSError as err:
                log.warning("%s: could not set %s: %s", title_id, rel, err)

    async def to_lz4(self, archive: Path, job: "Job") -> bool:
        """Re-pack a zstd .zar as LZ4-HC (Kyty's KYL4, kyl4conv): bigger, but
        far cheaper to decompress while a game streams from it. Same name, so
        nothing else changes; every block is checked to round-trip. Skipped
        (the zstd copy stays playable) for one already LZ4, without the tool,
        or without room for both copies."""
        tool = self.unpacked_dir / "kyl4conv"
        if not tool.is_file():
            log.info("no kyl4conv: %s stays zstd", archive.name)
            return False
        size = archive.stat().st_size
        free = shutil.disk_usage(archive.parent).free
        if free < size * LZ4_ROOM:
            log.warning("%s stays zstd: %.0f GB free, LZ4 needs about %.0f GB more",
                        archive.name, free / 1e9, size * LZ4_ROOM / 1e9)
            return False
        tmp = archive.with_name(archive.name + ".lz4.part")
        job.update(stage="Making it faster to load", progress=0.0, force=True)
        said: list[str] = []

        def on_line(line: str) -> None:
            said.append(line)
            if m := LZ4_PROGRESS.match(line):
                job.update(progress=min(float(m.group(1)) / 100, 0.999))
        try:
            # Its own level and thread count (all CPUs), at low priority.
            await procutil.stream(["nice", "-n", "10", str(tool), str(archive), str(tmp)], on_line)
        except procutil.CommandError as err:
            tmp.unlink(missing_ok=True)
            if "not a zstd ZArchive" in "\n".join(said) + err.output:
                return False                      # already LZ4 (or not zstd): as it is
            log.warning("kyl4conv failed on %s (%s): it stays zstd", archive.name, err)
            return False
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        os.replace(tmp, archive)
        log.info("%s re-packed as LZ4: %s", archive.name, next((l for l in said if l.startswith("done:")), ""))
        return True

    async def _boost_cooling(self) -> None:
        bc250 = getattr(self.ctx, "bc250", None)
        if bc250 is None:
            return
        try:
            cur = bc250.current_fan_preset()
            if cur != "performance":
                self._prior_fan_preset = cur
                await bc250.rpc_set_fan_preset("performance")
        except Exception as err:  # noqa: BLE001
            log.warning("could not boost BC-250 fan for PS5 launch: %s", err)

    async def _ps5_session(self, on: bool) -> None:
        """The BC-250's PS5 session settings (mudos-helper bc250-ps5:on|off:
        zswap, VM, NVMe, CPU scheduler, GPU clock), only while a PS5 game runs."""
        try:
            out = await procutil.run_helper("bc250-ps5:on" if on else "bc250-ps5:off", timeout=30)
            log.info("PS5 session %s %s", "on" if on else "off", out.strip())
        except (procutil.CommandError, OSError) as err:
            log.warning("PS5 session %s: %s", "on" if on else "off", err)

    async def restore_after_exit(self) -> None:
        await self._ps5_session(False)
        bc250 = getattr(self.ctx, "bc250", None)
        if bc250 is not None and self._prior_fan_preset:
            prior = self._prior_fan_preset
            self._prior_fan_preset = ""
            try:
                await bc250.rpc_set_fan_preset(prior)
            except Exception as err:  # noqa: BLE001
                log.warning("could not restore BC-250 fan preset %s: %s", prior, err)

    # ---- RPC surface (registered as `kyty.*` on bc250) ---------------------
    def rpc_status(self) -> dict[str, Any]:
        return self.preflight()

    async def rpc_install(self) -> dict[str, Any]:
        """Download latest SHA-256 verified MastaG/KytyPS5-Native AppImage."""
        def fetch_latest() -> dict[str, str]:
            req = urllib.request.Request(KYTY_RELEASES_API, headers={
                "User-Agent": "mudos", "Accept": "application/vnd.github+json",
            })
            with urllib.request.urlopen(req, timeout=15) as resp:
                releases = json.load(resp)
            for rel in releases if isinstance(releases, list) else []:
                assets = rel.get("assets") or []
                app = next((a for a in assets if str(a.get("name") or "").endswith(".AppImage")), None)
                if not app:
                    continue
                sha = next((a for a in assets if str(a.get("name") or "").endswith(".sha256")), None)
                return {
                    "tag": str(rel.get("tag_name") or "latest"),
                    "url": str(app.get("browser_download_url") or ""),
                    "shaUrl": str(sha.get("browser_download_url") or "") if sha else "",
                    "size": str(int(app.get("size") or 0)),
                }
            raise RpcError("No KytyPS5-Native AppImage release found on GitHub.")

        rel = await asyncio.to_thread(fetch_latest)

        async def work(job: "Job") -> None:
            self.install_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.appimage_path.with_suffix(".AppImage.part")
            total = int(rel["size"] or 0)
            job.update(stage=f"Downloading KytyPS5-Native ({rel['tag']})", progress=0.0, total=total, force=True)
            try:
                await asyncio.to_thread(_download, rel["url"], tmp, job)
                if not rel["shaUrl"]:
                    raise RpcError("Release is missing a .sha256 checksum asset; refusing unverified install.")
                job.update(stage="Verifying SHA-256", progress=-1, force=True)
                await asyncio.to_thread(_verify_sha256, tmp, rel["shaUrl"])
                tmp.chmod(tmp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                tmp.replace(self.appimage_path)
                self.version_file.write_text(json.dumps({"tag": rel["tag"]}, indent=2) + "\n")
                # Games start from the unpacked emulator (see _launch): that
                # copy is what has to be new (per-title defaults, patches).
                job.update(stage="Unpacking", progress=-1, force=True)
                await asyncio.to_thread(self._unpack)
            finally:
                tmp.unlink(missing_ok=True)
            self.ctx.library.refresh(self.id)
            self.ctx.rpc.notify("kyty.changed", self.preflight())

        return self.ctx.jobs.submit("kyty:install", f"KytyPS5-Native ({rel['tag']})", "install", work).public()

    async def rpc_apply_fixes(self) -> dict[str, Any]:
        """Apply recommended BC-250 amdgpu & 14 GiB GTT fixes via allow-listed mudos-helper."""
        try:
            await procutil.run_helper("bc250_kyty_setup", timeout=60)
        except procutil.CommandError as err:
            raise RpcError(f"Could not apply BC-250 PS5 kernel fixes: {err.output.strip() or err}") from err
        out = self.preflight()
        out["rebootRequired"] = True
        self.ctx.rpc.notify("kyty.changed", out)
        return out


def _is_ps5_game_dir(folder: Path) -> bool:
    return any((folder / marker).is_file() for marker in (
        "eboot.bin", "sce_sys/param.json", "param.json", "eboot.elf",
    ))


def _guess_title_id(name: str) -> str:
    if m := TITLE_ID_RE.search(name):
        return m.group(1).upper()
    return ""


def _read_param_json(folder: Path) -> dict[str, str]:
    for cand in (folder / "sce_sys" / "param.json", folder / "param.json"):
        if not cand.is_file():
            continue
        try:
            data = json.loads(cand.read_text(errors="replace"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        title = ""
        lp = data.get("localizedParameters") or {}
        if isinstance(lp, dict):
            default_lang = str(lp.get("defaultLanguage") or "en-US")
            for lang in (default_lang, "en-US", "en-GB"):
                block = lp.get(lang)
                if isinstance(block, dict) and block.get("titleName"):
                    title = str(block["titleName"]).strip()
                    break
            if not title:
                for block in lp.values():
                    if isinstance(block, dict) and block.get("titleName"):
                        title = str(block["titleName"]).strip()
                        break
        title_id = str(data.get("titleId") or "").strip().upper()
        version = str(data.get("contentVersion") or data.get("masterVersion") or "").strip()
        return {"title": title, "titleId": title_id, "version": version}
    return {}


def _local_ps5_art(folder: Path) -> dict[str, str]:
    art: dict[str, str] = {}
    sce = folder / "sce_sys"
    for key, names in (
        ("cover", ("icon0.png", "icon0.jpg")),
        ("hero", ("pic1.png", "pic0.png", "pic1.jpg")),
        ("landscape", ("pic0.png", "pic1.png")),
    ):
        for n in names:
            p = sce / n
            if p.is_file():
                art[key] = p.as_uri()
                break
    return art


def _folder_bytes(folder: Path) -> int:
    total = 0
    for root, _, files in os.walk(folder):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def _download(url: str, dest: Path, job: "Job") -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "mudos"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or job.total or 0)
        done = 0
        with open(dest, "wb") as fout:
            while chunk := resp.read(1 << 20):
                fout.write(chunk)
                done += len(chunk)
                job.update(downloaded=done, total=total, progress=done / total if total else -1)


def _verify_sha256(path: Path, sha_url: str) -> None:
    req = urllib.request.Request(sha_url, headers={"User-Agent": "mudos"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        text = resp.read().decode(errors="replace").strip()
    expected = text.split()[0].lower() if text else ""
    if len(expected) != 64 or not all(c in "0123456789abcdef" for c in expected):
        raise RpcError("Malformed SHA-256 checksum for KytyPS5-Native AppImage")
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    if h.hexdigest().lower() != expected:
        raise RpcError("SHA-256 verification failed for KytyPS5-Native AppImage")
