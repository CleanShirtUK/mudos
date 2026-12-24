"""PIN-encrypted store and social sign-ins for a new console (`mudos-accounts.enc`).

Mudos Desktop's USB creator signs in to each store in a staging home of its
own (so the console and the desktop never share one refresh token), collects
the files those sign-ins left, encrypts them with a 6-digit PIN and writes
`mudos-accounts.enc` next to `mudos-seed.json` on the `MUDOS-SEED` partition.
On first start the console asks for the PIN once, writes the files back where
each provider keeps them and deletes the bundle.

File format: a JSON object ``{"header": {...}, "ciphertext": "<base64>"}``.
The key is scrypt(PIN, salt); the cipher AES-256-GCM, with the header (its
KDF parameters, nonce and the list of account ids, shown before unlocking) as
associated data, so none of it can be changed without the PIN failing.

A 6-digit PIN is a small space: the bundle is protected against someone who
picks up the USB stick, not against an offline attack with time to spare.
The console rate-limits attempts; Mudos Desktop can make the stick one-time.

Launcher runtimes (Phase 0, 2026-12-21, see docs/known-issues.md):
- Battle.net: HKCU UnifiedAuth + Battle.net.config start signed in on another
  machine with any MachineGuid.
- Ubisoft Connect: ConnectSecureStorage.dat, user.vdat and store/*.bin are one
  session (since Connect 175 user.vdat is encrypted with the store/ key it
  names), bound to the prefix's MachineGuid, and its remember-me token is
  single-use: they are carried together with the MachineGuid (and
  settings.yaml), and the staging copy is never started again.
- Xbox (Xodus): the keyring items only as the full set (user-tokens-only
  fails with ticket-interaction-required).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FORMAT = "mudos-accounts"
VERSION = 1
SCRYPT_N = 2 ** 17
SCRYPT_R = 8
SCRYPT_P = 1
_SCRYPT_MAXMEM = 256 * 1024 * 1024
PIN_RE = re.compile(r"^[0-9]{6}$")

# Where each account's sign-in lives, by root: "config" is Mudos's config
# (~/.config/mudos), "share" XDG data (~/.local/share), "home" the home folder.
# The first file must exist for the account to be carried. Applying writes
# only these paths, whatever else a bundle holds.
ACCOUNT_FILES: dict[str, tuple[tuple[str, str], ...]] = {
    "epic": (("config", "providers/epic/user.json"),),
    "gog": (("config", "providers/gog/auth.json"),),
    "ea": (("config", "providers/ea/auth.json"), ("home", ".local/share/maxima/auth.toml")),
    "ubisoft": (("config", "providers/ubisoft/auth.json"), ("share", "optima/auth.toml")),
    "battlenet": (("config", "providers/battlenet/auth.json"),),
    "xodus": (("config", "providers/xodus/auth.json"),),
    "discord": (("home", ".config/mudos/discord/token.json"),),
    "fluxer": (("config", "providers/fluxer/session.json"),),
}
UBISOFT_RUNTIME = "ubisoft-runtime"
BATTLENET_RUNTIME = "battlenet-runtime"
RUNTIMES = (UBISOFT_RUNTIME, BATTLENET_RUNTIME)
NAMES = {
    "epic": "Epic Games", "gog": "GOG", "ea": "EA", "ubisoft": "Ubisoft", "battlenet": "Battle.net",
    "xodus": "Xbox", "discord": "Discord", "fluxer": "Fluxer",
    UBISOFT_RUNTIME: "Ubisoft Connect runtime", BATTLENET_RUNTIME: "Battle.net runtime",
    "settings": "Keys and servers",
}
# Xodus keeps its Microsoft sign-in in the Secret Service keyring. Only the
# whole set works on another machine.
XODUS_SERVICE = "Xodus Service"
XODUS_KEYRING_ITEMS = ("user-accounts-v2", "nexus-subscription-v2", "device-tokens", "dev_license")
# Connect's saved login. Its session is this file, user.vdat and store/'s keys.
UBISOFT_LOGIN = "ConnectSecureStorage.dat"
UBISOFT_FILES = (UBISOFT_LOGIN, "settings.yaml", "user.vdat")
UBISOFT_KEY = re.compile(r"store/[0-9A-Za-z_-]+\.bin")
UNIFIED_AUTH_KEY = r"Software\Blizzard Entertainment\Battle.net\UnifiedAuth"
CRYPTOGRAPHY_KEY = r"Software\Microsoft\Cryptography"


class BadPin(ValueError):
    """The PIN does not open this bundle (or the bundle was changed)."""


@dataclass(frozen=True)
class Roots:
    home: Path
    config: Path
    share: Path

    @classmethod
    def for_home(cls, home: Path, *, config: Path | None = None, share: Path | None = None) -> Roots:
        return cls(home=home, config=config or home / ".config/mudos", share=share or home / ".local/share")

    @classmethod
    def from_paths(cls, paths: Any) -> Roots:
        share = Path(os.environ.get("XDG_DATA_HOME") or Path(paths.home) / ".local/share")
        return cls(home=Path(paths.home), config=Path(paths.config), share=share)

    def resolve(self, root: str, rel: str) -> Path:
        base = {"home": self.home, "config": self.config, "share": self.share}[root]
        return base / rel

    @property
    def games(self) -> Path:
        return self.home / "Games"

    @property
    def ubisoft_prefix(self) -> Path:
        return self.share / "optima/connect-prefix"

    @property
    def battlenet_prefix(self) -> Path:
        return self.games / "prefixes/battlenet-client"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def new_pin() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


def valid_pin(pin: str) -> bool:
    return bool(PIN_RE.match(str(pin or "")))


def _aad(header: dict[str, Any]) -> bytes:
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _key(pin: str, kdf: dict[str, Any]) -> bytes:
    return hashlib.scrypt(pin.encode("ascii"), salt=_unb64(kdf["salt"]), n=int(kdf["n"]), r=int(kdf["r"]),
                          p=int(kdf["p"]), maxmem=_SCRYPT_MAXMEM, dklen=32)


def encrypt_bundle(payload: dict[str, Any], pin: str, *, n: int = SCRYPT_N) -> bytes:
    """The encrypted `mudos-accounts.enc` contents for ``payload``."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not valid_pin(pin):
        raise ValueError("The PIN must be 6 digits.")
    accounts = sorted(payload.get("accounts") or {})
    if payload.get("settings"):
        accounts.append("settings")
    header = {
        "format": FORMAT,
        "version": VERSION,
        "kdf": {"name": "scrypt", "n": n, "r": SCRYPT_R, "p": SCRYPT_P, "salt": _b64(secrets.token_bytes(16))},
        "cipher": "AES-256-GCM",
        "nonce": _b64(secrets.token_bytes(12)),
        "accounts": accounts,
        "created": int(time.time()),
    }
    plain = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ct = AESGCM(_key(pin, header["kdf"])).encrypt(_unb64(header["nonce"]), plain, _aad(header))
    return json.dumps({"header": header, "ciphertext": _b64(ct)}, indent=1).encode("utf-8")


def bundle_header(data: bytes) -> dict[str, Any]:
    """The bundle's header (account ids, date): readable without the PIN."""
    doc = json.loads(data.decode("utf-8"))
    header = doc.get("header") if isinstance(doc, dict) else None
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise ValueError("not a Mudos accounts bundle")
    if int(header.get("version") or 0) > VERSION:
        raise ValueError("this accounts bundle is from a newer Mudos")
    return header


def decrypt_bundle(data: bytes, pin: str) -> dict[str, Any]:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not valid_pin(pin):
        raise BadPin("The PIN is 6 digits.")
    header = bundle_header(data)
    kdf = header.get("kdf") or {}
    if kdf.get("name") != "scrypt" or header.get("cipher") != "AES-256-GCM":
        raise ValueError("unsupported accounts bundle")
    ct = _unb64(json.loads(data.decode("utf-8"))["ciphertext"])
    try:
        plain = AESGCM(_key(pin, kdf)).decrypt(_unb64(header["nonce"]), ct, _aad(header))
    except InvalidTag as err:
        raise BadPin("That PIN does not open these accounts.") from err
    payload = json.loads(plain.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("accounts bundle holds no accounts")
    return payload


# ---- Wine registry text -----------------------------------------------------
def _reg_key(header_line: str) -> str:
    return header_line.split("]", 1)[0][1:].replace("\\\\", "\\").casefold()


def reg_section(text: str, key: str) -> list[str] | None:
    """The value lines of ``key`` in a Wine .reg file (``#time`` and values), or None."""
    want = key.casefold()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("[") and _reg_key(line) == want:
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("["):
                    break
                body.append(nxt)
            while body and not body[-1].strip():
                body.pop()
            return body
    return None


def set_reg_section(text: str, key: str, body: list[str]) -> str:
    """``text`` with ``key``'s section replaced by ``body`` (added when missing)."""
    want = key.casefold()
    escaped = key.replace("\\", "\\\\")
    header = f"[{escaped}] {int(time.time())}"
    lines = text.splitlines()
    out: list[str] = []
    i, done = 0, False
    while i < len(lines):
        line = lines[i]
        if line.startswith("[") and _reg_key(line) == want and not done:
            out.append(header)
            out.extend(body)
            out.append("")
            i += 1
            while i < len(lines) and not lines[i].startswith("["):
                i += 1
            done = True
            continue
        out.append(line)
        i += 1
    if not done:
        while out and not out[-1].strip():
            out.pop()
        out += ["", header, *body, ""]
    return "\n".join(out) + "\n"


# One line of a value as Wine writes it. It wraps only binary data, each line
# but the last ending in a backslash; control characters are always escaped.
_REG_TEXT = r'"(?:[^"\\\x00-\x1f\x7f\x85\u2028\u2029]|\\[^\x00-\x1f\x7f\x85\u2028\u2029])*"'
_REG_HEX = r"[0-9a-fA-F]{2}(?:,[0-9a-fA-F]{2})*"
_REG_WHOLE = re.compile(rf"(?:@|{_REG_TEXT})=(?:(?:str\([0-9a-f]+\):)?{_REG_TEXT}|dword:[0-9a-fA-F]{{8}}"
                        rf"|hex(?:\([0-9a-f]+\))?:(?:{_REG_HEX})?)")
_REG_WRAPPED = re.compile(rf"(?:@|{_REG_TEXT})=hex(?:\([0-9a-f]+\))?:(?:{_REG_HEX},)?\\")
_REG_MORE = re.compile(rf"[ \t]+{_REG_HEX},\\")
_REG_LAST = re.compile(rf"[ \t]+{_REG_HEX}")


def reg_values(lines: list[Any]) -> list[str]:
    """The whole values among ``lines``, unchanged, wrapped ones with all their
    lines (B38). Anything else is dropped, so a damaged seed can neither open
    another section nor leave half a value."""
    out: list[str] = []
    part: list[str] = []
    for line in map(str, lines):
        if part and _REG_MORE.fullmatch(line):
            part.append(line)
        elif part and _REG_LAST.fullmatch(line):
            out += [*part, line]
            part = []
        else:
            part = [line] if _REG_WRAPPED.fullmatch(line) else []
            if _REG_WHOLE.fullmatch(line):
                out.append(line)
    return out


def machine_guid(system_reg: str) -> str:
    for line in reg_section(system_reg, CRYPTOGRAPHY_KEY) or []:
        if m := re.match(r'^"MachineGuid"="([0-9A-Fa-f-]{36})"$', line.strip()):
            return m.group(1)
    return ""


def set_machine_guid(system_reg: str, guid: str) -> str:
    if not re.fullmatch(r"[0-9A-Fa-f-]{36}", guid):
        raise ValueError("not a MachineGuid")
    body = reg_section(system_reg, CRYPTOGRAPHY_KEY) or []
    value = f'"MachineGuid"="{guid}"'
    if any(line.startswith('"MachineGuid"=') for line in body):
        body = [value if line.startswith('"MachineGuid"=') else line for line in body]
    else:
        body.append(value)
    return set_reg_section(system_reg, CRYPTOGRAPHY_KEY, body)


def wine_root(prefix: Path) -> Path:
    return prefix / "pfx" if (prefix / "pfx").is_dir() else prefix


def _user_dir(root: Path) -> Path:
    """The Wine user folder holding a launcher's files (Proton's steamuser)."""
    users = root / "drive_c/users"
    if (users / "steamuser").is_dir() or not users.is_dir():
        return users / "steamuser"
    for d in sorted(users.iterdir()):
        if d.is_dir() and d.name.lower() not in ("public",):
            return d
    return users / "steamuser"


# ---- the Secret Service (Xodus) -----------------------------------------------
def _secret():
    import gi

    gi.require_version("Secret", "1")
    from gi.repository import Secret

    return Secret


def keyring_lookup(username: str) -> str | None:
    Secret = _secret()
    return Secret.password_lookup_sync(None, {"service": XODUS_SERVICE, "username": username}, None)


def keyring_store(username: str, secret: str) -> bool:
    Secret = _secret()
    return bool(Secret.password_store_sync(None, {"service": XODUS_SERVICE, "username": username},
                                           Secret.COLLECTION_DEFAULT, f"keyring:{username}@{XODUS_SERVICE}",
                                           secret, None))


# ---- collecting (Mudos Desktop, from its staging home) -------------------------
def _xodus_keyring() -> dict[str, str]:
    items = {}
    for name in XODUS_KEYRING_ITEMS:
        try:
            value = keyring_lookup(name)
        except Exception:  # noqa: BLE001 - no keyring: the account stays out
            value = None
        if value:
            items[name] = value
    return items


def uncarried(roots: Roots) -> dict[str, str]:
    """B29: the accounts signed in here that a stick cannot carry, and why
    (the USB creator says so before writing, rather than leave one off)."""
    out: dict[str, str] = {}
    root, rel = ACCOUNT_FILES["xodus"][0]
    try:
        signed_in = bool(roots.resolve(root, rel).read_bytes())
    except OSError:
        signed_in = False
    if signed_in:
        missing = [n for n in XODUS_KEYRING_ITEMS if n not in _xodus_keyring()]
        if missing:
            # Xbox signs in elsewhere only with all four keyring items; this
            # PC's sign-in has not written them all (nexus-subscription-v2,
            # seen on 2026-12-22).
            out["xodus"] = "Xbox can't be carried on this stick: sign in to Xbox on the console"
    # Connect's session goes whole or not at all.
    login = _user_dir(wine_root(roots.ubisoft_prefix)) / "AppData/Local/Ubisoft Game Launcher" / UBISOFT_LOGIN
    try:
        saved = login.stat().st_size > 0
    except OSError:
        saved = False
    if saved and _collect_ubisoft_runtime(roots) is None:
        out[UBISOFT_RUNTIME] = ("Ubisoft Connect's sign-in can't be carried on this stick: "
                                "sign in to Ubisoft Connect on the console")
    return out


def collect_accounts(roots: Roots, *, include: set[str] | None = None, runtimes: bool = True,
                     keyring: bool = True) -> dict[str, Any]:
    """Everything a console needs to be signed in to the stores ``roots`` is signed in to."""
    accounts: dict[str, Any] = {}
    for aid, specs in ACCOUNT_FILES.items():
        if include is not None and aid not in include:
            continue
        files: dict[str, str] = {}
        for idx, (root, rel) in enumerate(specs):
            path = roots.resolve(root, rel)
            try:
                data = path.read_bytes()
            except OSError:
                data = b""
            if not data:
                if idx == 0:
                    break
                continue
            files[f"{root}:{rel}"] = _b64(data)
        if not files:
            continue
        entry: dict[str, Any] = {"files": files}
        if aid == "xodus" and keyring:
            items = _xodus_keyring()
            if set(items) != set(XODUS_KEYRING_ITEMS):
                continue   # only the full set signs in on another machine (uncarried says so)
            entry["keyring"] = items
        accounts[aid] = entry
    if runtimes:
        if (include is None or UBISOFT_RUNTIME in include) and (ubi := _collect_ubisoft_runtime(roots)):
            accounts[UBISOFT_RUNTIME] = ubi
        if (include is None or BATTLENET_RUNTIME in include) and (bnet := _collect_battlenet_runtime(roots)):
            accounts[BATTLENET_RUNTIME] = bnet
    return {"version": VERSION, "accounts": accounts}


def _collect_ubisoft_runtime(roots: Roots) -> dict[str, Any] | None:
    root = wine_root(roots.ubisoft_prefix)
    folder = _user_dir(root) / "AppData/Local/Ubisoft Game Launcher"
    try:
        storage = (folder / UBISOFT_LOGIN).read_bytes()
        guid = machine_guid((root / "system.reg").read_text(encoding="utf-8", errors="surrogateescape"))
    except OSError:
        return None
    if not storage or not guid:
        return None
    files = {UBISOFT_LOGIN: _b64(storage)}
    keys = sorted(f"store/{path.name}" for path in (folder / "store").glob("*.bin"))
    for name in (*UBISOFT_FILES[1:], *keys):
        try:
            files[name] = _b64((folder / name).read_bytes())
        except FileNotFoundError:
            pass            # an older Connect has no store/
        except OSError:
            return None     # there but unreadable: part of a session signs in nowhere
    return {"files": files, "machineGuid": guid}


def _collect_battlenet_runtime(roots: Roots) -> dict[str, Any] | None:
    root = wine_root(roots.battlenet_prefix)
    try:
        body = reg_section((root / "user.reg").read_text(encoding="utf-8", errors="surrogateescape"),
                           UNIFIED_AUTH_KEY)
    except OSError:
        return None
    if not body or not any(line.startswith('"') for line in body):
        return None
    entry: dict[str, Any] = {"unifiedAuth": [line for line in body if not line.startswith("#time")]}
    try:
        entry["files"] = {"Battle.net.config": _b64(
            (_user_dir(root) / "AppData/Roaming/Battle.net/Battle.net.config").read_bytes())}
    except OSError:
        entry["files"] = {}
    return entry


# ---- applying (the console) -----------------------------------------------------
def write_private(path: Path, data: bytes, mode: int = 0o600) -> None:
    """Write ``data`` with mode 0600 (folders made 0700), replacing atomically.
    ``mode``: 0700 for a script."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def replace_registry(path: Path, text: str) -> None:
    """Rewrite a Wine registry file (system.reg, user.reg) through a file
    beside it and a rename, keeping its mode: a crash mid-write leaves the
    old registry whole, never a truncated one (P2-19)."""
    mode = path.stat().st_mode & 0o7777
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(text)
            fh.flush()
            os.fchmod(fh.fileno(), mode)
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def apply_account_files(roots: Roots, aid: str, entry: dict[str, Any]) -> list[str]:
    """Write one account's files where its provider reads them; the paths written."""
    files = entry.get("files") or {}
    written = []
    for root, rel in ACCOUNT_FILES.get(aid, ()):
        if (b64 := files.get(f"{root}:{rel}")) is None:
            continue
        path = roots.resolve(root, rel)
        write_private(path, _unb64(b64))
        written.append(str(path))
    return written


def apply_keyring(entry: dict[str, Any]) -> int:
    items = entry.get("keyring") or {}
    stored = 0
    for name in XODUS_KEYRING_ITEMS:
        if isinstance(items.get(name), str) and keyring_store(name, items[name]):
            stored += 1
    return stored


def runtime_stash(config: Path) -> Path:
    return config / "seed/runtime"


def stash_runtime(config: Path, rid: str, entry: dict[str, Any]) -> None:
    write_private(runtime_stash(config) / f"{rid}.json", json.dumps(entry).encode("utf-8"))


def pending_runtimes(config: Path) -> list[str]:
    return [rid for rid in RUNTIMES if (runtime_stash(config) / f"{rid}.json").is_file()]


def wineserver_running(prefix: Path) -> bool:
    """Whether a wineserver for ``prefix`` is up: it rewrites the registry when it exits."""
    want = str(prefix.resolve())
    proc = Path("/proc")
    if not proc.is_dir():
        return False
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if (entry / "comm").read_text().strip() != "wineserver":
                continue
            env = (entry / "environ").read_bytes().split(b"\0")
        except OSError:
            continue
        for var in env:
            if var.startswith(b"WINEPREFIX="):
                try:
                    got = str(Path(var[11:].decode()).resolve())
                except (OSError, ValueError):
                    got = ""
                if got == want or got.startswith(want + "/") or want.startswith(got + "/"):
                    return True
    return False


def apply_ubisoft_runtime(prefix: Path, entry: dict[str, Any]) -> bool:
    """Put a seeded Connect sign-in into an installed Connect prefix (False: not yet)."""
    root = wine_root(prefix)
    exe = root / "drive_c/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe"
    reg = root / "system.reg"
    if not exe.is_file() or not reg.is_file() or wineserver_running(prefix):
        return False
    # Only the names we know: a bundle cannot write anywhere else. All decoded
    # before the old session goes, so a damaged one costs nothing.
    files = {str(name): _unb64(b64) for name, b64 in (entry.get("files") or {}).items()
             if name in UBISOFT_FILES or UBISOFT_KEY.fullmatch(str(name))}
    login = files.pop(UBISOFT_LOGIN, b"")
    if not login:
        return True   # nothing to put in: done
    folder = _user_dir(root) / "AppData/Local/Ubisoft Game Launcher"
    # The prefix's earlier session goes first: Connect must never see one's
    # user.vdat with the other's keys. The login itself is written last.
    (folder / "user.vdat").unlink(missing_ok=True)
    store = folder / "store"
    if store.is_symlink() or store.is_file():
        store.unlink()
    elif store.exists():
        shutil.rmtree(store)
    for name, data in files.items():
        write_private(folder / name, data)
    write_private(folder / UBISOFT_LOGIN, login)
    text = reg.read_text(encoding="utf-8", errors="surrogateescape")
    replace_registry(reg, set_machine_guid(text, str(entry["machineGuid"])))
    return True


def apply_battlenet_runtime(prefix: Path, entry: dict[str, Any]) -> bool:
    """Put a seeded Battle.net sign-in into a made Battle.net prefix (False: not yet)."""
    root = wine_root(prefix)
    reg = root / "user.reg"
    if not reg.is_file() or wineserver_running(prefix):
        return False
    body = reg_values(entry.get("unifiedAuth") or [])
    if not body:
        return True   # nothing to put in: done
    text = reg.read_text(encoding="utf-8", errors="surrogateescape")
    replace_registry(reg, set_reg_section(text, UNIFIED_AUTH_KEY, body))
    if (b64 := (entry.get("files") or {}).get("Battle.net.config")) is not None:
        write_private(_user_dir(root) / "AppData/Roaming/Battle.net/Battle.net.config", _unb64(b64))
    return True


async def apply_seeded_runtime(ctx: Any, rid: str, prefix: Path, *, wait: float = 30.0) -> bool:
    """For a provider about to start its client: a seeded sign-in, if one is
    waiting, put into ``prefix`` once its wineserver (which writes the
    registry as it exits) has gone."""
    import asyncio

    seed = getattr(ctx, "seed", None)
    config = getattr(getattr(ctx, "paths", None), "config", None)
    if seed is None or config is None or rid not in pending_runtimes(Path(config)):
        return False
    deadline = time.monotonic() + wait
    while wineserver_running(prefix) and time.monotonic() < deadline:
        await asyncio.sleep(1.0)
    return rid in seed.apply_pending_runtimes(rid)


def apply_pending_runtime(roots: Roots, rid: str) -> bool:
    """Apply a stashed launcher runtime once its prefix is ready; True once done."""
    stash = runtime_stash(roots.config) / f"{rid}.json"
    try:
        entry = json.loads(stash.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if rid == UBISOFT_RUNTIME:
        done = apply_ubisoft_runtime(roots.ubisoft_prefix, entry)
    elif rid == BATTLENET_RUNTIME:
        done = apply_battlenet_runtime(roots.battlenet_prefix, entry)
    else:
        done = False
    if done:
        stash.unlink(missing_ok=True)
    return done
