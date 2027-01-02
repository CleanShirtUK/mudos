"""Amazon Games store provider backed by pinned ``imLinguin/nile`` CLI.

Uses a private ``NILE_CONFIG_PATH`` inside Mudos's provider config directory,
runs Nile's non-interactive PKCE/OAuth flow inside the console web view, and
launches Windows titles through ``umu-launcher`` (Proton) inside Mudos's game
scope using ``fuel.json`` and Amazon SDK environment variables.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import signal
import tempfile
import time
import urllib.parse
from contextlib import suppress
from pathlib import Path
from typing import Any

from .. import procutil
from . import windows
from .base import NEVER, LaunchSpec, Provider, ProviderError, SignIn

log = logging.getLogger("mudosd.amazon")

NILE_VERSION = "1.2.0"
NILE_URL = f"https://github.com/imLinguin/nile/releases/download/v{NILE_VERSION}/nile_linux_x86_64"
NILE_SHA256 = "d73519514df9d52c50c6feec629373cc3a0d9504e087b6c7372a8ca8a95e7bfe"
_MAX_NILE_BYTES = 32 * 1024 * 1024
_REDIRECT_PREFIX = "https://www.amazon.com/ap/maplanding"
_PROGRESS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def nile_binary(paths) -> Path:
    override = os.environ.get("MUDOS_NILE_BIN", "").strip()
    if override:
        return Path(override)
    libexec = getattr(paths, "libexec", None)
    if isinstance(libexec, (str, os.PathLike)):
        bundled = Path(libexec) / "bin" / "nile"
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return bundled
    return paths.data / "tools" / "nile" / NILE_SHA256 / "nile"


def _verify_nile(path: Path, expected_sha256: str) -> None:
    with path.open("rb") as fh:
        digest = hashlib.file_digest(fh, "sha256").hexdigest()
    if digest != expected_sha256:
        raise ProviderError("The Amazon Games client (Nile) failed its checksum.")
    with path.open("rb") as fh:
        magic = fh.read(4)
    if magic != b"\x7fELF":
        raise ProviderError("The Amazon Games client (Nile) download is not a Linux executable.")


def _parse_json5_like(text: str) -> dict[str, Any]:
    """Parse ``fuel.json`` tolerating single-line comments and trailing commas."""
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r"//[^\n]*", "", text)
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    parsed = json.loads(cleaned)
    return parsed if isinstance(parsed, dict) else {}


class AmazonProvider(Provider):
    id = "amazon"
    name = "Amazon Games"
    kind = "store"
    needs_account = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._login: dict[str, Any] | None = None
        self._account: tuple[float, dict | None] = (NEVER, None)
        self._nile_lock = asyncio.Lock()

    @property
    def config_dir(self) -> Path:
        return self.ctx.paths.provider_config(self.id)

    def _env(self) -> dict[str, str]:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        with suppress(OSError):
            self.config_dir.chmod(0o700)
        return {**os.environ, "NILE_CONFIG_PATH": str(self.config_dir)}

    async def available(self) -> tuple[bool, str]:
        return True, ""

    async def ensure_nile(self, job=None) -> Path:
        override = os.environ.get("MUDOS_NILE_BIN", "").strip()
        if override:
            target = Path(override)
            if not target.is_file():
                raise ProviderError("The configured Amazon Games client (Nile) could not be found.")
            return target
        target = nile_binary(self.ctx.paths)
        if target.is_file():
            return target
        async with self._nile_lock:
            if target.is_file():
                return target
            if job is not None:
                job.update(stage="Downloading Amazon Games client", progress=-1, force=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as work:
                downloaded = Path(work) / "nile"
                try:
                    await procutil.run(
                        [
                            "curl", "--user-agent", "mudos", "--fail", "--silent", "--show-error",
                            "--location", "--proto", "=https", "--proto-redir", "=https",
                            "--connect-timeout", "30", "--speed-limit", "1000", "--speed-time", "60",
                            "--max-filesize", str(_MAX_NILE_BYTES),
                            "--output", str(downloaded), NILE_URL,
                        ],
                        timeout=300,
                    )
                    await asyncio.to_thread(_verify_nile, downloaded, NILE_SHA256)
                    downloaded.chmod(0o700)
                    downloaded.replace(target)
                except ProviderError:
                    raise
                except (procutil.CommandError, OSError) as err:
                    raise ProviderError("Could not download the Amazon Games client.") from err
            return target

    async def _run(self, *args: str, timeout: int = 60, check: bool = True) -> tuple[int, str, str]:
        exe = await self.ensure_nile()
        proc = await asyncio.create_subprocess_exec(
            str(exe), *args,
            env=self._env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except BaseException:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGTERM)
                try:
                    await asyncio.wait_for(proc.wait(), 5)
                except TimeoutError:
                    with suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
            raise
        out = stdout_b.decode("utf-8", "replace")
        err = stderr_b.decode("utf-8", "replace")
        rc = proc.returncode or 0
        if check and rc != 0:
            raise ProviderError(err.strip() or out.strip() or f"Nile failed (exit {rc}).")
        return rc, out, err

    async def _run_streaming(self, *args: str, job=None, stage: str = "Downloading") -> None:
        exe = await self.ensure_nile()
        token = job.run_token() if job is not None and hasattr(job, "run_token") else None
        proc = await asyncio.create_subprocess_exec(
            str(exe), *args,
            env=self._env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        tail: list[str] = []
        try:
            assert proc.stdout is not None
            while True:
                if token is not None:
                    job.check_stop(token)
                try:
                    raw = await asyncio.wait_for(proc.stdout.readline(), 0.5)
                except TimeoutError:
                    if proc.returncode is not None:
                        break
                    continue
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    tail.append(line)
                    if len(tail) > 10:
                        tail.pop(0)
                    if job is not None and (m := _PROGRESS_RE.search(line)):
                        pct = min(1.0, max(0.0, float(m.group(1)) / 100.0))
                        job.update(stage=stage, progress=pct)
            rc = await proc.wait()
        except BaseException:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGTERM)
                try:
                    await asyncio.wait_for(proc.wait(), 5)
                except TimeoutError:
                    with suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
            raise
        if rc != 0:
            raise ProviderError(tail[-1] if tail else f"Nile failed (exit {rc}).")

    def has_credentials(self) -> bool:
        nile_dir = self.config_dir / "nile"
        return any((nile_dir / name).is_file() for name in ("current_user.json", "user.json"))

    def _fallback_account(self) -> dict | None:
        path = self.config_dir / "nile" / "current_user.json"
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return None
        if isinstance(raw, dict) and raw.get("name"):
            return {"name": str(raw["name"])}
        return None

    async def account(self) -> dict | None:
        stamp, cached = self._account
        if time.monotonic() - stamp < 300:
            return cached
        if not self.has_credentials():
            self._account = (time.monotonic(), None)
            return None
        try:
            _, out, _ = await self._run("auth", "--status", timeout=20)
            data = json.loads(out)
        except (ProviderError, json.JSONDecodeError, ValueError):
            return self._fallback_account()
        if isinstance(data, dict) and data.get("LoggedIn"):
            info = {"name": str(data.get("Username") or self.name)}
            self._account = (time.monotonic(), info)
            return info
        self._account = (time.monotonic(), None)
        return None

    async def sign_in_start(self) -> SignIn:
        await self.ensure_nile()
        _, out, _ = await self._run("auth", "--login", "--non-interactive", timeout=30)
        try:
            data = json.loads(out)
        except json.JSONDecodeError as err:
            raise ProviderError("Amazon Games sign-in could not be started.") from err
        url = str(data.get("url") or "")
        if not url or not data.get("client_id") or not data.get("code_verifier") or not data.get("serial"):
            raise ProviderError("Amazon Games sign-in returned incomplete details.")
        self._login = {
            "client_id": str(data["client_id"]),
            "code_verifier": str(data["code_verifier"]),
            "serial": str(data["serial"]),
            "started": time.monotonic(),
        }
        return SignIn(
            method="webview",
            url=url,
            capture=r"^https://www\.amazon\.com/ap/maplanding\?",
            message="Sign in with your Amazon account.",
        )

    async def sign_in_cancel(self) -> None:
        self._login = None

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        pending, self._login = self._login, None
        if not pending or time.monotonic() - pending["started"] > 600:
            raise ProviderError("Amazon Games sign-in expired. Try again.")
        raw = (captured or "").partition("\n")[0].strip()
        code = ""
        if "://" in raw:
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(raw).query)
            code = (qs.get("openid.oa2.authorization_code") or qs.get("code") or [""])[0]
        elif raw and " " not in raw:
            code = raw
        if not code:
            raise ProviderError("Amazon Games sign-in did not return an authorization code.")
        await self._run(
            "register",
            "--code", code,
            "--client-id", pending["client_id"],
            "--code-verifier", pending["code_verifier"],
            "--serial", pending["serial"],
            timeout=30,
        )
        self._account = (NEVER, None)
        self.recheck_account()

    async def sign_out(self) -> None:
        await self.sign_in_cancel()
        if self.has_credentials():
            with suppress(ProviderError):
                await self._run("auth", "--logout", timeout=20, check=False)
        nile_dir = self.config_dir / "nile"
        for name in ("current_user.json", "user.json"):
            (nile_dir / name).unlink(missing_ok=True)
        if nile_dir.is_dir():
            for enc in nile_dir.glob("*.enc"):
                with suppress(OSError):
                    enc.unlink(missing_ok=True)
        self._account = (NEVER, None)
        self.recheck_account()
        if web := getattr(self.ctx, "web", None):
            web.forget(self.id)

    def _installed_map(self) -> dict[str, dict]:
        inst_file = self.config_dir / "nile" / "installed.json"
        if not inst_file.is_file():
            return {}
        try:
            rows = json.loads(inst_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        out: dict[str, dict] = {}
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and row.get("id"):
                    out[str(row["id"])] = row
        return out

    async def catalogue(self) -> list[dict]:
        if not self.has_credentials():
            return []
        with suppress(ProviderError):
            await self._run("library", "sync", timeout=90, check=False)
        _, out, _ = await self._run("library", "list", "--json", timeout=30)
        try:
            games = json.loads(out)
        except json.JSONDecodeError as err:
            raise ProviderError("Could not read the Amazon Games library.") from err
        if not isinstance(games, list):
            return []
        installed = self._installed_map()
        entries: list[dict] = []
        for item in games:
            if not isinstance(item, dict):
                continue
            product = item.get("product") if isinstance(item.get("product"), dict) else {}
            gid = str(product.get("id") or item.get("id") or "")
            if not gid:
                continue
            title = str(product.get("title") or gid)
            detail = product.get("productDetail") if isinstance(product.get("productDetail"), dict) else {}
            icon = str(detail.get("iconUrl") or "")
            hero = str(detail.get("backgroundUrl1") or "")
            logo = str(detail.get("logoUrl") or "")
            art: dict[str, str] = {}
            if icon:
                art["cover"] = icon
            if hero:
                art["hero"] = hero
            if logo:
                art["logo"] = logo
            inst = installed.get(gid) or {}
            inst_path = str(inst.get("path") or "")
            entries.append({
                "key": gid,
                "title": title,
                "platform": "windows",
                "installed": bool(inst_path and Path(inst_path).exists()),
                "install_path": inst_path or None,
                "install_size": int(inst.get("size") or 0),
                "art": art,
                "extra": {
                    "entitlement_id": str(item.get("id") or gid),
                    "sku": str(product.get("sku") or ""),
                    "version": str(inst.get("version") or ""),
                },
            })
        return entries

    async def install(self, game: dict, job, install_root=None) -> None:
        base_path = Path(install_root or self.ctx.paths.install_root(self.id))
        base_path.mkdir(parents=True, exist_ok=True)
        await self.ensure_nile(job=job)
        job.update(stage="Downloading", progress=0.0, force=True)
        await self._run_streaming("install", str(game["key"]), "--base-path", str(base_path), job=job)

    async def updates(self) -> list[str]:
        if not self.has_credentials():
            return []
        try:
            _, out, _ = await self._run("list-updates", "--json", timeout=60)
            data = json.loads(out)
        except (ProviderError, json.JSONDecodeError):
            return []
        if isinstance(data, list):
            return [str(x["id"] if isinstance(x, dict) else x) for x in data if x]
        return []

    async def update(self, game: dict, job) -> None:
        await self.ensure_nile(job=job)
        job.update(stage="Updating", progress=0.0, force=True)
        await self._run_streaming("update", str(game["key"]), job=job, stage="Updating")

    async def uninstall(self, game: dict) -> None:
        await self._run("uninstall", str(game["key"]), timeout=300)
        inst_path = game.get("install_path")
        if inst_path:
            p = Path(inst_path)
            if p.is_dir():
                with suppress(OSError):
                    p.rmdir()

    async def launch(self, game: dict) -> LaunchSpec:
        inst_path = Path(game.get("install_path") or "")
        if not inst_path.is_dir():
            inst_path = Path((self._installed_map().get(str(game["key"])) or {}).get("path") or "")
        if not inst_path.is_dir():
            raise ProviderError(f"{game['title']} is not installed.")
        fuel_path = inst_path / "fuel.json"
        if not fuel_path.is_file():
            raise ProviderError(f"{game['title']}: missing fuel.json launch instructions.")
        try:
            data = _parse_json5_like(fuel_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError) as err:
            raise ProviderError(f"{game['title']}: could not read fuel.json.") from err
        main = data.get("Main") if isinstance(data.get("Main"), dict) else {}
        cmd_rel = str(main.get("Command") or "").replace("\\", os.sep)
        if not cmd_rel:
            raise ProviderError(f"{game['title']}: fuel.json has no launch command.")
        exe = inst_path / cmd_rel
        args = [str(a) for a in (main.get("Args") or [])]
        cwd = inst_path
        if override := str(main.get("WorkingSubdirOverride") or "").replace("\\", os.sep):
            cwd = inst_path / override

        runner = windows.umu_run()
        if not runner:
            raise ProviderError("Install umu-launcher to play Windows games from Amazon Games.")
        prefix = windows.prefix_for(self.ctx.paths.games, self.id, str(game["key"]))
        env = await windows.umu_env(self.id, str(game["key"]), prefix)
        await windows.prepare_prefix(self.ctx.paths.home, prefix, env)
        acct = await self.account() or {}
        sdk_path = self.config_dir / "nile" / "SDK" / "Amazon Games Services"
        extra = game.get("extra") or {}
        env.update({
            "FUEL_DIR": str(sdk_path / "Legacy"),
            "AMAZON_GAMES_SDK_PATH": str(sdk_path / "AmazonGamesSDK"),
            "AMAZON_GAMES_FUEL_ENTITLEMENT_ID": str(extra.get("entitlement_id") or game["key"]),
            "AMAZON_GAMES_FUEL_PRODUCT_SKU": str(extra.get("sku") or ""),
            "AMAZON_GAMES_FUEL_DISPLAY_NAME": str(acct.get("name") or ""),
        })
        return LaunchSpec(argv=[runner, str(exe), *args], env=env, cwd=str(cwd))
