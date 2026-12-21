"""Valve's Steam client sign-in, by QR code, without opening the client.

Steam's own client keeps its login in two files: ``config/loginusers.vdf``
(whose account, and that it signs in by itself) and ``local.vdf``, whose
``ConnectCache`` holds the account's refresh token. Found on the BC-250
(2026-12-21) and checked against the client's own file:

    ConnectCache / "<crc32(account name, lower case), hex>1" =
        hex( AES-256 of the token, key sha256(account name) )

in Valve's symmetric format (CCrypto::SymmetricEncrypt): a random 16-byte IV
encrypted with AES-ECB, then the token in AES-CBC with that IV and PKCS#7
padding. A 400-500 character JWT gives the 528 bytes seen there. A third
file is needed too: ``config/config.vdf`` › Accounts › <name> › SteamID. A
fresh client without it logs on as [U:1:0] with the token, and Steam
answers "Invalid Password" (dev.8 on the BC-250; the same token worked from
an install that had it).

So the console can ask Steam for a client token itself, through the same
``IAuthenticationService`` web API the client's own QR code uses
(``BeginAuthSessionViaQR`` with platform SteamClient, then
``PollAuthSessionStatus`` until the phone approves), show the code in its own
interface at once, and write those files. Started afterwards, the client signs
in by itself, with no window: even a client that still has to download its
~200 MB of runtime first.

The token is a separate login from Aurelia's (a second Steam Guard approval),
on purpose: never hand Aurelia's token to anything else (Steam revokes it).

Only the standard library and ``cryptography`` (the daemon's AES elsewhere):
the two messages are encoded by hand (a few fields of protobuf). Nothing here
logs a token.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path

API = "https://api.steampowered.com/IAuthenticationService/{}/v1"
PLATFORM_STEAM_CLIENT = 1        # EAuthTokenPlatformType.k_EAuthTokenPlatformType_SteamClient
OS_LINUX_UNKNOWN = -203          # EOSType.k_eLinuxUnknown
GAMING_DEVICE_STANDARD_PC = 1    # EGamingDeviceType.k_EGamingDeviceType_StandardPC
DEVICE_NAME = "Mudos Console"
# The client's own requests look like this; Steam answers a SteamClient
# session only to a client-looking caller.
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64; Valve Steam Client/default/1734999999; ) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.6478.183 Safari/537.36"),
    "Origin": "https://steamloopback.host",
    "Referer": "https://steamloopback.host/",
    "Accept": "*/*",
}
EResult_OK = 1


class SteamAuthError(Exception):
    """Steam refused or did not answer. ``eresult`` is Steam's code (0 for
    a network failure)."""

    def __init__(self, message: str, eresult: int = 0) -> None:
        super().__init__(message)
        self.eresult = eresult


# ---- a few fields of protobuf ------------------------------------------------
def _varint(value: int) -> bytes:
    if value < 0:
        value += 1 << 64      # int32/int64 negatives: ten bytes, two's complement
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _key(number: int, wire: int) -> bytes:
    return _varint(number << 3 | wire)


def pb_varint(number: int, value: int) -> bytes:
    return _key(number, 0) + _varint(value)


def pb_bytes(number: int, value: bytes | str) -> bytes:
    raw = value.encode() if isinstance(value, str) else value
    return _key(number, 2) + _varint(len(raw)) + raw


def pb_fixed64(number: int, value: int) -> bytes:
    return _key(number, 1) + struct.pack("<Q", value)


def pb_decode(data: bytes) -> dict[int, list]:
    """Field number -> values: ints for varints and fixed, bytes for
    length-delimited (strings, bytes, sub-messages)."""
    fields: dict[int, list] = {}
    i = 0

    def varint() -> int:
        nonlocal i
        shift = result = 0
        while True:
            if i >= len(data):
                raise ValueError("truncated varint")
            byte = data[i]
            i += 1
            result |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return result
            shift += 7
            if shift > 70:
                raise ValueError("varint too long")

    while i < len(data):
        key = varint()
        number, wire = key >> 3, key & 7
        if wire == 0:
            value: int | bytes | float = varint()
        elif wire == 1:
            if i + 8 > len(data):
                raise ValueError("truncated fixed64")
            value = struct.unpack_from("<Q", data, i)[0]
            i += 8
        elif wire == 2:
            length = varint()
            if i + length > len(data):
                raise ValueError("truncated field")
            value = data[i:i + length]
            i += length
        elif wire == 5:
            if i + 4 > len(data):
                raise ValueError("truncated fixed32")
            value = struct.unpack_from("<f", data, i)[0]
            i += 4
        else:
            raise ValueError(f"unsupported wire type {wire}")
        fields.setdefault(number, []).append(value)
    return fields


def _first(fields: dict[int, list], number: int, default=None):
    values = fields.get(number)
    return values[0] if values else default


def _text(fields: dict[int, list], number: int) -> str:
    value = _first(fields, number, b"")
    return value.decode(errors="replace") if isinstance(value, bytes) else ""


# ---- the two messages ----------------------------------------------------------
def begin_request(device_name: str = DEVICE_NAME) -> bytes:
    """CAuthentication_BeginAuthSessionViaQR_Request."""
    details = (pb_bytes(1, device_name) + pb_varint(2, PLATFORM_STEAM_CLIENT)
               + pb_varint(3, OS_LINUX_UNKNOWN) + pb_varint(4, GAMING_DEVICE_STANDARD_PC))
    return (pb_bytes(1, device_name) + pb_varint(2, PLATFORM_STEAM_CLIENT)
            + pb_bytes(3, details) + pb_bytes(4, "Client"))


def poll_request(client_id: int, request_id: bytes) -> bytes:
    """CAuthentication_PollAuthSessionStatus_Request."""
    return pb_varint(1, client_id) + pb_bytes(2, request_id)


@dataclass
class QrSession:
    client_id: int
    request_id: bytes = field(repr=False)
    url: str
    interval: float = 5.0


@dataclass
class Approved:
    account_name: str
    refresh_token: str = field(repr=False)
    steam_id: str


def parse_begin(body: bytes) -> QrSession:
    """CAuthentication_BeginAuthSessionViaQR_Response."""
    fields = pb_decode(body)
    client_id = _first(fields, 1, 0)
    request_id = _first(fields, 3, b"")
    url = _text(fields, 2)
    interval = _first(fields, 4, 5.0)
    if not client_id or not request_id or not url:
        raise SteamAuthError("Steam did not offer a sign-in code.")
    if not isinstance(interval, float) or not 0.5 <= interval <= 30:
        interval = 5.0
    return QrSession(int(client_id), bytes(request_id), url, float(interval))


def parse_poll(body: bytes) -> dict:
    """CAuthentication_PollAuthSessionStatus_Response: {new_client_id,
    new_url, refresh_token, account_name, scanned}."""
    fields = pb_decode(body)
    return {"new_client_id": int(_first(fields, 1, 0) or 0),
            "new_url": _text(fields, 2),
            "refresh_token": _text(fields, 3),
            "scanned": bool(_first(fields, 5, 0)),
            "account_name": _text(fields, 6)}


def steam_id_of(token: str) -> str:
    """The SteamID64 a Steam JWT is for (its ``sub``)."""
    try:
        body = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        sub = str(claims.get("sub") or "")
    except (IndexError, ValueError, binascii.Error):
        sub = ""
    if not re.fullmatch(r"7656\d{13}", sub):
        raise SteamAuthError("Steam's answer did not name the account.")
    return sub


# ---- the web API -------------------------------------------------------------
def call(method: str, message: bytes, timeout: float = 15) -> bytes:
    """POST one IAuthenticationService call; its answer's protobuf body.
    Steam's own result code comes in the X-eresult header."""
    data = urllib.parse.urlencode({"input_protobuf_encoded": base64.b64encode(message).decode()}).encode()
    request = urllib.request.Request(API.format(method), data=data, method="POST", headers={
        **HEADERS, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:   # a fixed https host
            eresult = int(response.headers.get("X-eresult") or EResult_OK)
            body = response.read(65536)
    except urllib.error.HTTPError as err:
        raise SteamAuthError(f"Steam answered {err.code}.", int(err.headers.get("X-eresult") or 0)) from err
    except (OSError, ValueError) as err:
        raise SteamAuthError("Steam could not be reached. Check the network.") from err
    if eresult != EResult_OK:
        raise SteamAuthError(f"Steam refused the sign-in (EResult {eresult}).", eresult)
    return body


def begin(device_name: str = DEVICE_NAME) -> QrSession:
    return parse_begin(call("BeginAuthSessionViaQR", begin_request(device_name)))


def poll(session: QrSession) -> Approved | None:
    """One poll. None while waiting for the phone; the session's url and
    client id move on when Steam rotates the code."""
    answer = parse_poll(call("PollAuthSessionStatus", poll_request(session.client_id, session.request_id)))
    if answer["new_client_id"]:
        session.client_id = answer["new_client_id"]
    if answer["new_url"]:
        session.url = answer["new_url"]
    if answer["refresh_token"]:
        token = answer["refresh_token"]
        name = answer["account_name"]
        if not name:
            raise SteamAuthError("Steam's answer did not name the account.")
        return Approved(name, token, steam_id_of(token))
    return None


# ---- ConnectCache ----------------------------------------------------------------
def connect_cache_key(account_name: str) -> str:
    return format(zlib.crc32(account_name.lower().encode()), "x") + "1"


def _aes(key: bytes):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    return Cipher, algorithms.AES(key), modes


def encrypt_token(account_name: str, token: str, iv: bytes | None = None) -> str:
    """Valve's symmetric encryption of the token: hex, as local.vdf has it."""
    from cryptography.hazmat.primitives import padding
    Cipher, aes, modes = _aes(hashlib.sha256(account_name.encode()).digest())
    iv = iv or secrets.token_bytes(16)
    ecb = Cipher(aes, modes.ECB()).encryptor()
    head = ecb.update(iv) + ecb.finalize()
    padder = padding.PKCS7(128).padder()
    plain = padder.update(token.encode()) + padder.finalize()
    cbc = Cipher(aes, modes.CBC(iv)).encryptor()
    return (head + cbc.update(plain) + cbc.finalize()).hex()


def decrypt_token(account_name: str, blob: str) -> str:
    from cryptography.hazmat.primitives import padding
    data = bytes.fromhex(blob)
    if len(data) < 32 or len(data) % 16:
        raise ValueError("not a ConnectCache entry")
    Cipher, aes, modes = _aes(hashlib.sha256(account_name.encode()).digest())
    ecb = Cipher(aes, modes.ECB()).decryptor()
    iv = ecb.update(data[:16]) + ecb.finalize()
    cbc = Cipher(aes, modes.CBC(iv)).decryptor()
    plain = cbc.update(data[16:]) + cbc.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return (unpadder.update(plain) + unpadder.finalize()).decode()


# ---- KeyValues files ---------------------------------------------------------
def vdf_parse(text: str) -> dict:
    """Valve KeyValues text: quoted (or bare) keys, string values, {} blocks."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|(//[^\n]*)|([{}])|([^\s{}"]+)', text)
    stack: list[dict] = [{}]
    key: str | None = None
    for quoted, comment, brace, bare in tokens:
        if comment:
            continue
        if brace == "{":
            block: dict = {}
            stack[-1][key or ""] = block
            stack.append(block)
            key = None
        elif brace == "}":
            if len(stack) == 1:
                raise ValueError("unbalanced }")
            stack.pop()
            key = None
        else:
            word = quoted if quoted or not bare else bare
            if key is None:
                key = word
            else:
                stack[-1][key] = word
                key = None
    return stack[0]


def vdf_dump(tree: dict, depth: int = 0) -> str:
    pad = "\t" * depth
    out = []
    for key, value in tree.items():
        if isinstance(value, dict):
            out.append(f'{pad}"{key}"\n{pad}{{\n{vdf_dump(value, depth + 1)}{pad}}}\n')
        else:
            out.append(f'{pad}"{key}"\t\t"{value}"\n')
    return "".join(out)


def _child(tree: dict, name: str) -> dict:
    """The block called `name` (any case), made if missing."""
    for key, value in tree.items():
        if key.lower() == name.lower() and isinstance(value, dict):
            return value
    tree[name] = {}
    return tree[name]


def _read_tree(path: Path) -> dict:
    try:
        return vdf_parse(path.read_text(errors="replace"))
    except (OSError, ValueError):
        return {}


def write_private(path: Path, text: str) -> None:
    """Atomically, readable by the owner only (the file holds a login)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.mudos-{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_client_login(root: Path, approved: Approved, registry: Path | None = None,
                       now: float | None = None) -> None:
    """Valve's client, signed in as `approved` the next time it starts:
    loginusers.vdf (this account, remembered, signing in by itself),
    local.vdf's ConnectCache (its token) and registry.vdf's AutoLoginUser."""
    name = approved.account_name
    # loginusers.vdf: this account only, as the most recent.
    users_path = root / "config/loginusers.vdf"
    users = _child(_read_tree(users_path), "users")
    entry = {}
    for key, value in list(users.items()):
        if key == approved.steam_id and isinstance(value, dict):
            entry = value
    persona = str(entry.get("PersonaName") or name)
    write_private(users_path, vdf_dump({"users": {approved.steam_id: {
        "AccountName": name, "PersonaName": persona, "RememberPassword": "1",
        "WantsOfflineMode": "0", "SkipOfflineModeWarning": "0", "AllowAutoLogin": "1",
        "MostRecent": "1", "Timestamp": str(int(now if now is not None else time.time())),
    }}}))
    # local.vdf: the token, in place of any other account's.
    local_path = root / "local.vdf"
    tree = _read_tree(local_path)
    steam = _child(_child(_child(_child(tree, "MachineUserConfigStore"), "Software"), "Valve"), "Steam")
    for key in [k for k in steam if k.lower() == "connectcache"]:
        del steam[key]
    steam["ConnectCache"] = {connect_cache_key(name): encrypt_token(name, approved.refresh_token)}
    write_private(local_path, vdf_dump(tree))
    # config.vdf: the account's SteamID. Without it a client logs on as
    # [U:1:0] with the account's token, and Steam answers "Invalid Password"
    # (a fresh install on the BC-250, dev.8; the same token worked from an
    # install that had it).
    config_path = root / "config/config.vdf"
    config = _read_tree(config_path)
    accounts = _child(_child(_child(_child(_child(config, "InstallConfigStore"), "Software"), "Valve"),
                             "Steam"), "Accounts")
    for key in [k for k in accounts if k.lower() == name.lower()]:
        del accounts[key]
    accounts[name] = {"SteamID": approved.steam_id}
    write_private(config_path, vdf_dump(config))
    # registry.vdf (~/.steam): which account the client signs in as.
    if registry is not None:
        reg = _read_tree(registry)
        valve = _child(_child(_child(_child(_child(reg, "Registry"), "HKCU"), "Software"), "Valve"), "Steam")
        valve["AutoLoginUser"] = name
        valve["RememberPassword"] = "1"
        write_private(registry, vdf_dump(reg))


def client_login_account(root: Path) -> str:
    """The account whose token local.vdf holds, if loginusers.vdf names it
    and the token decrypts (never returned or logged: only the name)."""
    users = _child(_read_tree(root / "config/loginusers.vdf"), "users")
    cache = _child(_child(_child(_child(_child(_read_tree(root / "local.vdf"),
                                               "MachineUserConfigStore"), "Software"), "Valve"), "Steam"),
                   "ConnectCache")
    for value in users.values():
        if not isinstance(value, dict):
            continue
        name = str(value.get("AccountName") or "")
        blob = cache.get(connect_cache_key(name)) if name else None
        if isinstance(blob, str):
            try:
                if decrypt_token(name, blob).count(".") == 2:
                    return name
            except (ValueError, UnicodeDecodeError):
                continue
    return ""
