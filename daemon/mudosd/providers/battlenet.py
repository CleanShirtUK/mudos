"""Battle.net store provider owned by Mudos.

Sign-in happens once in Mudos's controller web view (``account.battle.net``),
which also reads BattleTag and verifies whether an Xbox account is connected
for Game Pass entitlements. Installs, updates, and uninstalls run headlessly
through Blizzard's local ``Agent.exe`` HTTP API inside Mudos's own Downloads
queue — never requiring the Battle.net desktop GUI to browse or download games.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .base import LaunchSpec, ProviderError, SignIn
from .battlenet_agent import (
    _loopback_listening_ports,
    resolve_battle_product,
    to_windows_path,
)
from .managed_launchers import BATTLE_NET, XBOX_LINK_URLS, ManagedLauncher
from .windows import prepare_prefix, proton_path, umu_run

if TYPE_CHECKING:
    from ..jobs import Job

log = logging.getLogger("mudosd.battlenet")

CONNECTIONS_URL = XBOX_LINK_URLS[BATTLE_NET]
CAPTURE_PATTERN = r"^https://(?:[a-z0-9-]+\.)*account\.battle\.net/(?:connections|overview)(?:[/?#]|$)"
BATTLETAG_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9]{1,23}#\d{3,8})\b")
LOG_XBOX_RE = re.compile(r"hasActiveXboxConnection=(true|false)", re.IGNORECASE)
LOG_GAMEPASS_RE = re.compile(
    r"Feature changed:\s*external_license_game_pass(?:_pc|_standard|_core)?=true",
    re.IGNORECASE,
)

# Runs inside the authenticated account.battle.net page on capture (never reads
# passwords or cookies; only queries Blizzard's own same-origin account summary
# and connections status).
CAPTURE_SCRIPT = (
    "(function(){"
    "var done=false;"
    "function emit(payload){if(done)return;done=true;"
    "console.log('\\u0001mudos-capture\\u0001'+JSON.stringify(payload));}"
    "setTimeout(function(){emit({url:location.href,text:(document.body?document.body.innerText:'').slice(0,12000)});},3500);"
    "Promise.all(["
    "fetch('/api/overview',{credentials:'include'}).then(function(r){return r.ok?r.json():null;}).catch(function(){return null;}),"
    "fetch('/api/connections',{credentials:'include'}).then(function(r){return r.ok?r.json():null;}).catch(function(){return null;})"
    "]).then(function(res){"
    "setTimeout(function(){"
    "emit({url:location.href,overview:res[0],connections:res[1],text:(document.body?document.body.innerText:'').slice(0,12000)});"
    "},400);"
    "});"
    "})();"
)


def _walk_values(obj: Any):
    if isinstance(obj, dict):
        yield obj
        for val in obj.values():
            yield from _walk_values(val)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk_values(item)


def _extract_battletag(payload: dict[str, Any], text: str) -> str:
    for source in (payload.get("overview"), payload.get("connections")):
        for node in _walk_values(source):
            for key in ("battleTag", "battletag", "fullBattleTag"):
                val = node.get(key)
                if isinstance(val, str) and "#" in val:
                    return val.strip()
            bt = node.get("battleTag")
            if isinstance(bt, dict):
                name = str(bt.get("name") or "").strip()
                code = str(bt.get("code") or "").strip()
                if name and code:
                    return f"{name}#{code}"
    if m := BATTLETAG_RE.search(text or ""):
        return m.group(1)
    return ""


_UI_GAMERTAG_NOISE = re.compile(
    r"\b(connect|disconnect|unlink|xbox|learn more|manage|check|status|game pass|account|blizzard|connected|refresh)\b",
    re.IGNORECASE,
)


def _clean_gamertag(raw: str) -> str:
    cand = (raw or "").strip()
    if not cand or len(cand) > 20 or len(cand.split()) > 2:
        return ""
    if _UI_GAMERTAG_NOISE.search(cand):
        return ""
    return cand


def _extract_xbox_connection(payload: dict[str, Any], text: str) -> tuple[bool | None, str]:
    """Return (xbox_linked_or_None_if_unknown, xbox_gamertag)."""
    connections = payload.get("connections")
    if connections is not None:
        saw_xbox_entry = False
        for node in _walk_values(connections):
            # Look for a connection entry describing Xbox / Xbox Live / XBL.
            ident = " ".join(
                str(node.get(k) or "")
                for k in ("platform", "provider", "type", "name", "id", "network", "accountType", "externalAccountType")
            ).casefold()
            if not any(tok in ident for tok in ("xbox", "xbl", "microsoft")):
                continue
            saw_xbox_entry = True
            gamertag = ""
            for gkey in ("accountName", "displayName", "gamertag", "nameOnPlatform", "username", "externalAccountName"):
                val = node.get(gkey)
                if isinstance(val, str) and val.strip() and val.strip().casefold() not in ("xbox", "xbox network", "xbox live"):
                    gamertag = val.strip()
                    break
            for bkey in ("connected", "isConnected", "linked", "isLinked", "active"):
                if isinstance(node.get(bkey), bool):
                    return bool(node[bkey]), gamertag if node[bkey] else ""
            status = str(node.get("status") or node.get("state") or "").casefold()
            if status in ("connected", "linked", "active"):
                return True, gamertag
            if status in ("disconnected", "unlinked", "not_connected", "none"):
                return False, ""
            if gamertag or node.get("externalAccountId") or node.get("accountId"):
                return True, gamertag
        if saw_xbox_entry:
            return False, ""

    # Fallback: parse visible text on account.battle.net/connections.
    if text:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for idx, line in enumerate(lines):
            if re.search(r"\bxbox(?:\s+network|\s+live)?\b", line, re.IGNORECASE):
                window = lines[idx:idx + 6]
                joined = " ".join(window)
                if re.search(r"\bdisconnect\b|\bunlink\b|\bconnected\b", joined, re.IGNORECASE):
                    gamertag = ""
                    for cand in window[1:4]:
                        if clean := _clean_gamertag(cand):
                            gamertag = clean
                            break
                    return True, gamertag
                if re.search(r"\+\s*connect\b|\bconnect\b", joined, re.IGNORECASE):
                    return False, ""
    return None, ""


def parse_battlenet_capture(captured: str) -> dict[str, Any]:
    """Extract BattleTag and Xbox-link state from WebSignIn capture text/JSON."""
    raw = (captured or "").strip()
    payload: dict[str, Any] = {}
    text = raw
    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
                text = str(parsed.get("text") or "")
        except ValueError:
            pass
    elif "\n" in raw:
        _, _, rest = raw.partition("\n")
        rest = rest.strip()
        if rest.startswith("{"):
            try:
                parsed = json.loads(rest)
                if isinstance(parsed, dict):
                    payload = parsed
                    text = str(parsed.get("text") or "")
            except ValueError:
                text = rest
        else:
            text = rest
    battle_tag = _extract_battletag(payload, text)
    xbox_linked, xbox_gamertag = _extract_xbox_connection(payload, text)
    return {
        "battleTag": battle_tag,
        "xboxLinked": xbox_linked,
        "xboxGamertag": xbox_gamertag,
    }


class BattleNetProvider(ManagedLauncher):
    """First-class Mudos Battle.net provider with Xbox-link verification & guided installs."""

    id = BATTLE_NET
    name = "Battle.net"
    kind = "store"
    needs_account = True
    managed_launcher = False
    supports_native_install = False
    supports_guided_install = True

    def __init__(self, ctx) -> None:
        super().__init__(ctx, BATTLE_NET)
        self._trusted_cert_sha256: str = ""

    def sync_local_callback_cert(self) -> bool:
        """Trust Battle.net's loopback ``localbattle.net`` peer cert in NSS (``P,,`` only).

        Battle.net's external OAuth callback posts to ``https://localbattle.net:<port>``
        using a per-prefix self-signed cert stored in Wine's registry. QtWebEngine reads
        the user's NSS database (``~/.pki/nssdb``), so without trusting that exact peer
        certificate, subresource fetch/XHR callbacks fail with ``ERR_CERT_AUTHORITY_INVALID``.
        """
        certutil = shutil.which("certutil")
        openssl = shutil.which("openssl")
        if not certutil or not openssl:
            return False
        ports = _loopback_listening_ports(os.getuid())
        der_cert = b""
        for port in ports:
            if port in (22, 8090):
                continue
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                with socket.create_connection(("127.0.0.1", port), timeout=0.4) as raw, ctx.wrap_socket(
                    raw, server_hostname="localbattle.net"
                ) as tls:
                    candidate = tls.getpeercert(binary_form=True)
            except OSError:
                continue
            if not candidate:
                continue
            try:
                check = subprocess.run(
                    [openssl, "x509", "-inform", "DER", "-noout", "-subject", "-ext", "subjectAltName"],
                    input=candidate,
                    capture_output=True,
                    timeout=3,
                    check=False,
                )
            except OSError:
                continue
            info = check.stdout.decode("utf-8", errors="replace")
            sans = {
                tok.strip()
                for line in info.splitlines()
                if "DNS:" in line
                for tok in line.split(",")
                if tok.strip()
            }
            if (
                check.returncode == 0
                and "Blizzard Battle.net Local Cert" in info
                and sans == {"DNS:localbattle.net"}
            ):
                der_cert = candidate
                break
        if not der_cert:
            return False
        digest = hashlib.sha256(der_cert).hexdigest()
        if digest == self._trusted_cert_sha256:
            return True
        nssdb = self.ctx.paths.home / ".pki/nssdb"
        nssdb.mkdir(parents=True, exist_ok=True)
        db_spec = f"sql:{nssdb}"
        if not (nssdb / "cert9.db").is_file():
            subprocess.run([certutil, "-N", "--empty-password", "-d", db_spec],
                           capture_output=True, timeout=5, check=False)
        nickname = "Mudos Battle.net Local Cert"
        subprocess.run([certutil, "-D", "-d", db_spec, "-n", nickname],
                       capture_output=True, timeout=5, check=False)
        with tempfile.NamedTemporaryFile(suffix=".der", delete=False) as tmp:
            tmp.write(der_cert)
            tmp_path = tmp.name
        try:
            res = subprocess.run(
                [certutil, "-A", "-d", db_spec, "-n", nickname, "-t", "P,,", "-i", tmp_path],
                capture_output=True,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                self._trusted_cert_sha256 = digest
                log.info("trusted Battle.net localbattle.net loopback peer certificate in NSS")
                return True
            log.warning("could not trust Battle.net local cert in NSS: %s",
                        res.stderr.decode("utf-8", errors="replace").strip())
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        return False

    @property
    def exe(self) -> Path:
        base = super().exe
        direct = base.with_name("Battle.net.exe")
        return direct if direct.is_file() else base

    @property
    def auth_file(self) -> Path:
        d = self.ctx.paths.provider_config(self.id)
        d.mkdir(parents=True, exist_ok=True)
        return d / "auth.json"

    def _auth(self) -> dict[str, Any]:
        try:
            return json.loads(self.auth_file.read_text(encoding="utf-8")) if self.auth_file.is_file() else {}
        except (OSError, ValueError):
            return {}

    def _save_auth(self, data: dict[str, Any]) -> None:
        self.auth_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.auth_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(self.auth_file)

    def _saved_client_account_name(self) -> str:
        users_dir = self.wine_root / "drive_c/users"
        if not users_dir.is_dir():
            return ""
        for cfg in users_dir.glob("*/AppData/Roaming/Battle.net/Battle.net.config"):
            try:
                data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            saved = str(((data.get("Client") or {}).get("SavedAccountNames")) or "").strip()
            if saved:
                return saved.split(",")[0].strip()
        return ""

    def _log_xbox_connection(self) -> tuple[bool | None, float]:
        """Read the newest Battle.net log for active Xbox / Game Pass entitlement."""
        logs = self.auth_log_files()
        if not logs:
            return None, 0.0
        latest = max(logs, key=lambda p: p.stat().st_mtime if p.is_file() else 0.0)
        try:
            mtime = latest.stat().st_mtime
            with latest.open("rb") as fh:
                size = fh.seek(0, 2)
                fh.seek(max(0, size - (512 << 10)))
                tail = fh.read().decode("utf-8", errors="replace")
        except OSError:
            return None, 0.0
        if LOG_GAMEPASS_RE.search(tail):
            return True, mtime
        matches = LOG_XBOX_RE.findall(tail)
        if not matches:
            return None, mtime
        return matches[-1].lower() == "true", mtime

    # ---- status & account --------------------------------------------------
    async def available(self) -> tuple[bool, str]:
        if not umu_run():
            return False, "Windows game support (umu-run) is required."
        return True, ""

    async def account(self) -> dict[str, Any] | None:
        data = self._auth()
        if data.get("signedIn"):
            name = str(data.get("battleTag") or "").strip() or self._saved_client_account_name() or "Battle.net Account"
            return {"name": name}
        return None

    def has_credentials(self) -> bool:
        return bool(self._auth().get("signedIn"))

    async def xbox_link_status(self) -> dict[str, Any] | None:
        data = self._auth()
        if not data.get("signedIn"):
            return None
        linked = data.get("xboxLinked")
        checked_at = float(data.get("checkedAt") or 0.0)
        log_linked, log_mtime = await asyncio.to_thread(self._log_xbox_connection)
        if log_linked is True and (linked is not True or log_mtime > checked_at):
            linked = True
            data["xboxLinked"] = True
            data["checkedAt"] = max(checked_at, log_mtime)
            self._save_auth(data)
        elif log_linked is False and linked is None:
            linked = False
            data["xboxLinked"] = False
            data["checkedAt"] = max(checked_at, log_mtime)
            self._save_auth(data)
        return {
            "linked": bool(linked) if linked is not None else False,
            "known": linked is not None,
            "gamertag": _clean_gamertag(str(data.get("xboxGamertag") or "")),
            "linkUrl": CONNECTIONS_URL,
            "probeScript": CAPTURE_SCRIPT,
            "instructions": (
                "On Battle.net Connections, scroll to Xbox Network and click Connect. "
                "When Xbox shows as connected, press B to return."
            ),
        }

    # ---- sign in & Xbox linking --------------------------------------------
    async def sign_in_start(self) -> SignIn:
        ok, reason = await self.available()
        if not ok:
            raise ProviderError(reason)
        return SignIn(
            method="webview",
            url=CONNECTIONS_URL,
            capture=CAPTURE_PATTERN,
            capture_script=CAPTURE_SCRIPT,
            message="Sign in to your Battle.net account.",
        )

    async def sign_in_complete(self, captured: str, session: str = "") -> None:
        parsed = parse_battlenet_capture(captured)
        existing = self._auth()
        battle_tag = (
            parsed["battleTag"]
            or str(existing.get("battleTag") or "").strip()
            or self._saved_client_account_name()
            or "Battle.net Account"
        )
        xbox_linked = parsed["xboxLinked"]
        if xbox_linked is None:
            log_linked, _ = await asyncio.to_thread(self._log_xbox_connection)
            xbox_linked = log_linked if log_linked is not None else existing.get("xboxLinked")
        self._save_auth({
            "signedIn": True,
            "battleTag": battle_tag,
            "xboxLinked": xbox_linked,
            "xboxGamertag": parsed["xboxGamertag"] or (str(existing.get("xboxGamertag") or "") if xbox_linked else ""),
            "checkedAt": time.time(),
        })

    async def complete_xbox_link(self, captured: str) -> dict[str, Any]:
        parsed = parse_battlenet_capture(captured)
        data = self._auth()
        if not data.get("signedIn"):
            data["signedIn"] = True
        if parsed["battleTag"]:
            data["battleTag"] = parsed["battleTag"]
        elif not data.get("battleTag"):
            data["battleTag"] = self._saved_client_account_name() or "Battle.net Account"
        if parsed["xboxLinked"] is not None:
            data["xboxLinked"] = parsed["xboxLinked"]
        if parsed["xboxGamertag"]:
            data["xboxGamertag"] = parsed["xboxGamertag"]
        elif data.get("xboxLinked") is False:
            data["xboxGamertag"] = ""
        data["checkedAt"] = time.time()
        self._save_auth(data)
        return await self.xbox_link_status() or {"linked": False, "known": False, "gamertag": "", "linkUrl": CONNECTIONS_URL}

    async def sign_out(self) -> None:
        self.auth_file.unlink(missing_ok=True)

    # ---- one-time Battle.net runtime sign-in (matches Steam's client()) ----
    def has_unified_auth_token(self) -> bool:
        """Return True when Wine's user.reg holds a live Battle.net UnifiedAuth token."""
        reg = self.wine_root / "user.reg"
        if not reg.is_file():
            return False
        in_section = False
        try:
            with reg.open(encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    line = raw.strip()
                    if line.startswith("["):
                        sec = line.split("]", 1)[0][1:].replace("\\\\", "\\").casefold()
                        in_section = sec == r"software\blizzard entertainment\battle.net\unifiedauth"
                    elif in_section and line.startswith('"') and "=" in line:
                        return True
        except OSError:
            return False
        return False

    def client_signed_in(self) -> bool:
        if not self.client_installed():
            return False
        if (self.wine_root / "user.reg").is_file():
            return self.has_unified_auth_token()
        return super().client_signed_in()

    def client_ready(self) -> bool:
        return self.client_installed() and self.client_signed_in()

    async def client(self) -> dict[str, Any] | None:
        if not await self.account():
            return None
        return {
            "name": "Battle.net runtime",
            "why": "Battle.net games need Blizzard's runtime signed in once so Mudos can install and launch them.",
            "signedIn": self.client_ready(),
        }

    def _clear_stale_saved_accounts(self) -> None:
        """Clear stale SavedAccountNames when no UnifiedAuth token is active."""
        users_dir = self.wine_root / "drive_c/users"
        if not users_dir.is_dir():
            return
        for cfg in users_dir.glob("*/AppData/Roaming/Battle.net/Battle.net.config"):
            try:
                data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            client_cfg = data.get("Client")
            if isinstance(client_cfg, dict) and client_cfg.get("SavedAccountNames"):
                client_cfg["SavedAccountNames"] = ""
                try:
                    cfg.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
                except OSError:
                    continue

    async def client_sign_in(self, on_stage=None) -> LaunchSpec:
        if not self.has_unified_auth_token():
            await asyncio.to_thread(self._clear_stale_saved_accounts)
        spec = await self.open_client(on_stage=on_stage)
        spec.retry_quick_exit = True
        return spec

    # ---- Blizzard-signed guided install & Mudos-owned uninstall ------------
    async def install_spec(self, game: dict, install_root: Path | None = None) -> tuple[LaunchSpec, str]:
        """Launch Blizzard's own signed Battle.net.exe straight to this game's install dialog."""
        if not await self.account():
            raise ProviderError("Sign in to Battle.net in System › Accounts first.")
        resolved = resolve_battle_product(game)
        if not resolved:
            raise ProviderError(
                f"{game.get('title') or 'This game'} does not have a mapped Battle.net download code yet."
            )
        product, _, uid, folder = resolved
        if not self.client_ready():
            raise ProviderError(
                "Finish the one-time Battle.net runtime sign-in in System › Accounts first."
            )
        base = Path(install_root) if install_root else self.ctx.paths.install_root(self.id)
        target = base / folder
        target.mkdir(parents=True, exist_ok=True)
        win_dir = to_windows_path(target, self.wine_root)
        env = {
            "WINEPREFIX": str(self.prefix),
            "PROTONPATH": proton_path(self.ctx.paths.home),
            "GAMEID": "umu-default",
            "PROTON_LOG": "0",
            "PROTON_USE_XALIA": "0",
        }
        if getattr(self.ctx, "mode", "console") == "console":
            await prepare_prefix(self.ctx.paths.home, self.prefix, env)
        exe = self.exe.with_name("Battle.net.exe")
        if not exe.is_file():
            exe = self.exe
        spec = LaunchSpec(
            [
                umu_run(),
                str(exe),
                "--install",
                f"--game={uid}",
                "--webinstall",
                f"--gamepath={win_dir}",
            ],
            env=env,
            cwd=str(exe.parent),
            pointer=True,
            retry_quick_exit=True,
        )
        return spec, product

    async def update(self, game: dict, job: Job) -> None:
        return

    async def uninstall(self, game: dict) -> None:
        raw_path = str(game.get("install_path") or "").strip()
        if not raw_path:
            return
        target = Path(raw_path).resolve()
        home = self.ctx.paths.home.resolve()
        if target in (Path("/"), home) or not target.is_dir():
            return
        await asyncio.to_thread(shutil.rmtree, target, True)

    async def catalogue(self) -> list[dict]:
        entries = await super().catalogue()
        # Native Battle.net installs are owned by Mudos (uninstall/update/storage managed in Mudos).
        for item in entries:
            extra = item.setdefault("extra", {})
            extra.pop("managedInstall", None)
        return entries
