"""Publisher clients and their installed games, in separate managed prefixes."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

from .base import LaunchSpec, Provider, ProviderError
from .windows import prefix_path, prepare_prefix, proton_path, umu_env, umu_run

log = logging.getLogger(__name__)
BATTLE_NET = "battlenet"
EA = "ea"
UBISOFT = "ubisoft"

# The publisher download pages for these endpoints are recorded in the UAT notes.
CLIENTS = {
    BATTLE_NET: (
        "Battle.net",
        "https://downloader.battle.net/download/getInstaller?os=win&installer=Battle.net-Setup.exe",
        "Battle.net-Setup.exe",
        "Program Files (x86)/Battle.net/Battle.net Launcher.exe",
    ),
    EA: (
        "EA app",
        "https://origin-a.akamaihd.net/EA-Desktop-Client-Download/installer-releases/EAappInstaller.exe",
        "EAappInstaller.exe",
        "Program Files/Electronic Arts/EA Desktop/EA Desktop/EALauncher.exe",
    ),
    UBISOFT: (
        "Ubisoft Connect",
        "https://static3.cdn.ubi.com/orbit/launcher_installer/UbisoftConnectInstaller.exe",
        "UbisoftConnectInstaller.exe",
        "Program Files (x86)/Ubisoft/Ubisoft Game Launcher/UbisoftConnect.exe",
    ),
}

# Some Battle.net product codes differ from the desktop client's launch codes.
BATTLE_TITLES = {
    "s1": ("StarCraft", "S1"),
    "s2": ("StarCraft II", "S2"),
    "pro": ("Overwatch 2", "Pro"),
    "hsb": ("Hearthstone", "WTCG"),
    "hero": ("Heroes of the Storm", "Hero"),
    "wow": ("World of Warcraft", "WoW"),
    "wow_classic": ("World of Warcraft Classic", "WoW_wow_classic"),
    "wow_classic_era": ("World of Warcraft Classic Era", "WoW_wow_classic_era"),
    "d3": ("Diablo III", "D3"),
    "osi": ("Diablo II: Resurrected", "OSI"),
    "fenris": ("Diablo IV", "Fen"),
    "w3": ("Warcraft III", "W3"),
    "rtro": ("Blizzard Arcade Collection", "RTRO"),
    "wlby": ("Crash Bandicoot 4: It's About Time", "WLBY"),
    "codhq": ("Call of Duty HQ", "CODHQ"),
}
EA_CONTENT_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}")
BATTLE_CODE = re.compile(r"[a-zA-Z0-9_]{1,40}")
UBISOFT_ID = re.compile(r"[0-9]{1,12}")
UBISOFT_KEY = re.compile(
    r"software\\(?:wow6432node\\)?ubisoft\\launcher\\installs\\([0-9]{1,12})",
    re.IGNORECASE,
)
UBISOFT_UNINSTALL = re.compile(
    r"software\\(?:wow6432node\\)?microsoft\\windows\\currentversion"
    r"\\uninstall\\uplay install ([0-9]{1,12})",
    re.IGNORECASE,
)


def partner_title(title: str) -> str:
    """Match publisher-installed titles to catalogue titles, ignoring typography."""
    title = title.translate(str.maketrans("", "", "™®©"))
    return "".join(c for c in unicodedata.normalize("NFKD", title.casefold()) if c.isalnum())


class ManagedLauncher(Provider):
    managed_launcher = True

    def __init__(self, ctx, client_id: str) -> None:
        super().__init__(ctx)
        self.id = client_id
        self.name, self.url, self.installer, self.client_path = CLIENTS[client_id]

    @property
    def prefix(self) -> Path:
        return prefix_path(self.ctx.paths.games, self.id, "client")

    @property
    def wine_root(self) -> Path:
        return self.prefix / "pfx" if (self.prefix / "pfx").is_dir() else self.prefix

    @property
    def exe(self) -> Path:
        exe = self.wine_root / "drive_c" / self.client_path
        if exe.is_file():
            return exe
        if self.id == EA:
            versions = sorted(exe.parent.parent.glob("*/EA Desktop/EALauncher.exe"), reverse=True,
                              key=lambda p: tuple(int(n) for n in re.findall(r"\d+", p.parents[1].name)))
            for candidate in (exe.with_name("EADesktop.exe"), *versions):
                if candidate.is_file():
                    return candidate
        if self.id == BATTLE_NET:
            fallback = exe.with_name("Battle.net.exe")
            if fallback.is_file():
                return fallback
        if self.id == UBISOFT:
            fallback = exe.with_name("upc.exe")
            if fallback.is_file():
                return fallback
        return exe

    def client_installed(self) -> bool:
        return self.exe.is_file()

    async def available(self) -> tuple[bool, str]:
        if not umu_run():
            return False, "Windows game support (umu-run) is required."
        if not self.client_installed() and not shutil.which("curl"):
            return False, "curl is required to download the installer."
        return True, ""

    async def open_client(self) -> LaunchSpec:
        available, reason = await self.available()
        if not available:
            raise ProviderError(reason)
        exe = self.exe
        args = []
        if not exe.is_file():
            exe = await self.download_installer()
            if self.id == EA:
                args = ["EAX_LAUNCH_CLIENT=0"]
        env = {
            "WINEPREFIX": str(self.prefix), "PROTONPATH": proton_path(self.ctx.paths.home),
            "GAMEID": "umu-default", "PROTON_LOG": "0",
        }
        if getattr(self.ctx, "mode", "console") == "console":
            await prepare_prefix(self.ctx.paths.home, self.prefix, env)
        return LaunchSpec([umu_run(), str(exe), *args], env=env, cwd=str(exe.parent), pointer=True)

    async def download_installer(self) -> Path:
        self.prefix.mkdir(parents=True, exist_ok=True)
        installer = self.prefix / self.installer
        if installer.is_file() and time.time() - installer.stat().st_mtime < 86400 and _is_windows_binary(installer):
            return installer
        curl = shutil.which("curl")
        if not curl:
            raise ProviderError("curl is required to download the installer.")
        with tempfile.TemporaryDirectory(dir=self.prefix) as temp:
            staged = Path(temp) / self.installer
            proc = await asyncio.create_subprocess_exec(
                curl, "--fail", "--silent", "--show-error", "--location",
                "--proto", "=https", "--proto-redir", "=https", "--user-agent", "mudos",
                "--connect-timeout", "15", "--max-time", "300", "--max-filesize", "536870912",
                "--output", str(staged), self.url,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, error = await proc.communicate()
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode or not _is_windows_binary(staged):
                log.warning("%s installer download failed: %s", self.id, error.decode(errors="replace").strip())
                raise ProviderError(f"Could not download the {self.name} installer. Try again.")
            # The installer runs in a different process, after this method returns.
            staged.replace(installer)
        return installer

    async def catalogue(self) -> list[dict]:
        if not self.client_installed():
            return []
        scan = {BATTLE_NET: battle_games, EA: ea_games, UBISOFT: ubisoft_games}[self.id]
        try:
            return await asyncio.to_thread(scan, self.wine_root)
        except (OSError, ValueError) as err:
            raise ProviderError(f"Could not read installed {self.name} games.") from err

    async def launch(self, game: dict) -> LaunchSpec:
        if not umu_run() or not self.client_installed():
            raise ProviderError(f"Open {self.name} from Accounts to set it up.")
        key = game["key"]
        if self.id == BATTLE_NET and BATTLE_CODE.fullmatch(key):
            code = BATTLE_TITLES.get(key, ("", key))[1]
            arg = f"--exec=launch {code}"
        elif self.id == EA and EA_CONTENT_ID.fullmatch(key):
            arg = f"origin2://game/launch?offerIds={quote(key)}&autoDownload=1"
        elif self.id == UBISOFT and UBISOFT_ID.fullmatch(key):
            arg = f"uplay://launch/{key}/0"
        else:
            raise ProviderError("Refresh the library to repair this game's launch entry.")
        env = await umu_env(self.id, key, self.prefix)
        if getattr(self.ctx, "mode", "console") == "console":
            await prepare_prefix(self.ctx.paths.home, self.prefix, env)
        return LaunchSpec([umu_run(), str(self.exe), arg], env=env, cwd=str(self.exe.parent))


def _is_windows_binary(path: Path) -> bool:
    try:
        with path.open("rb") as data:
            header = data.read(64)
            if len(header) != 64 or not header.startswith(b"MZ"):
                return False
            data.seek(int.from_bytes(header[60:64], "little"))
            return data.read(4) == b"PE\x00\x00"
    except OSError:
        return False


def game_entry(key: str, title: str, folder: Path, *, unsupported: str = "", aliases: tuple[str, ...] = ()) -> dict:
    extra = {"managedInstall": True}
    if titles := sorted({alias for alias in aliases if alias and alias != title}):
        extra["partnerTitles"] = titles
    if unsupported:
        extra["unsupported"] = unsupported
    return {
        "key": key, "title": title, "platform": "windows", "installed": True,
        "install_path": str(folder), "extra": extra,
    }


def installed_folder(wine_root: Path, raw_path: str) -> Path | None:
    path = PureWindowsPath(raw_path)
    if not re.fullmatch("[a-zA-Z]:", path.drive) or not path.is_absolute() or ".." in path.parts:
        return None
    letter = path.drive.lower()
    drive = wine_root / ("drive_c" if letter == "c:" else f"dosdevices/{letter}")
    if not drive.is_dir() or len(path.parts) < 2:
        return None
    folder = drive.joinpath(*path.parts[1:])
    if folder.is_dir():
        return folder.resolve()
    # The launchers write Windows paths. Wine's host filesystem may be case-sensitive.
    for part in path.parts[1:]:
        match = next((p for p in drive.iterdir() if p.name.casefold() == part.casefold()), None)
        if match is None or not match.is_dir():
            return None
        drive = match
    return drive.resolve()


def ea_games(wine_root: Path) -> list[dict]:
    games = {}
    drive = wine_root / "drive_c"
    for root in (drive / "Program Files/EA Games", drive / "Program Files (x86)/EA Games", drive / "EA Games"):
        for manifest in sorted(root.glob("*/__Installer/installerdata.xml")):
            try:
                with manifest.open("rb") as source:
                    payload = source.read((1 << 20) + 1)
                if len(payload) > 1 << 20 or b"<!DOCTYPE" in payload.upper().replace(b"\x00", b""):
                    continue
                info = ET.fromstring(payload)
            except (OSError, ET.ParseError):
                continue
            key = next((v for node in info.findall("./contentIDs/contentID")
                        if (v := (node.text or "").strip()) and EA_CONTENT_ID.fullmatch(v)), "")
            if not key:
                continue
            folder = manifest.parents[1].resolve()
            # EA often uses a shortened install directory. The manifest can
            # supply the localized game title used in the Game Pass catalogue.
            titles = [node for node in info.findall("./gameTitles/gameTitle") if (node.text or "").strip()]
            english = next((node for node in titles if node.get("locale", "").lower().startswith("en")), None)
            title = english.text.strip() if english is not None else folder.name
            aliases = (folder.name, *(node.text.strip() for node in titles))
            blocked = ""
            if (any(re.match(r"^battlefield 6\b", name, re.IGNORECASE) for name in (title, folder.name))
                    or any(p.name.lower().startswith("eaanticheat.") for p in folder.glob("*.exe"))
                    or (folder / "__Installer/EAAntiCheat/EAAntiCheat.Installer.exe").is_file()):
                blocked = "This game uses EA Javelin Anticheat, which prevents play on Linux."
            games.setdefault(key, game_entry(key, title, folder, unsupported=blocked, aliases=aliases))
    return list(games.values())


def ubisoft_games(wine_root: Path) -> list[dict]:
    path = wine_root / "system.reg"
    if not path.is_file():
        return []
    installs, titles = {}, {}
    field = None
    with path.open(encoding="utf-8", errors="replace") as source:
        for line in source:
            if line.startswith("["):
                key = line.split("]", 1)[0][1:].replace(r"\\", "\\")
                if match := UBISOFT_KEY.fullmatch(key):
                    field = (installs, match[1], '"InstallDir"=')
                elif match := UBISOFT_UNINSTALL.fullmatch(key):
                    field = (titles, match[1], '"DisplayName"=')
                else:
                    field = None
            elif field:
                values, product, prefix = field
                if line.startswith(prefix + '"') and line.rstrip().endswith('"'):
                    values[product] = line.rstrip()[len(prefix) + 1:-1].replace(r"\\", "\\")
    games = []
    for key, location in installs.items():
        if folder := installed_folder(wine_root, location):
            games.append(game_entry(key, titles.get(key) or folder.name, folder, aliases=(folder.name,)))
    return games


def battle_games(wine_root: Path) -> list[dict]:
    path = wine_root / "drive_c/ProgramData/Battle.net/Agent/product.db"
    if not path.is_file():
        return []
    with path.open("rb") as source:
        limit = 8 << 20
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Battle.net product database exceeds the size limit")
    games = {}
    # Agent's protobuf contains a list of installed products (field 1).
    # settings.install_path = 3.1, cached_product_state.base_product_state = 4.1.
    for number, item in _protobuf(data):
        if number != 1 or not isinstance(item, bytes):
            continue
        product = dict(_protobuf(item))
        key = _pb_bytes(product, 2).decode()
        if key in ("bna", "agent") or not BATTLE_CODE.fullmatch(key):
            continue
        settings = dict(_protobuf(_pb_bytes(product, 3)))
        cached = dict(_protobuf(_pb_bytes(product, 4)))
        state = dict(_protobuf(_pb_bytes(cached, 1)))
        if state.get(1) != 1:
            continue
        if folder := installed_folder(wine_root, _pb_bytes(settings, 1).decode()):
            title = BATTLE_TITLES.get(key, (folder.name, ""))[0]
            blocked = "This game uses RICOCHET Anti-Cheat, which prevents play on Linux." if key == "codhq" else ""
            games[key] = game_entry(key, title, folder, unsupported=blocked, aliases=(folder.name,))
    return list(games.values())


def _pb_bytes(fields: dict, key: int) -> bytes:
    field = fields.get(key)
    return field if isinstance(field, bytes) else b""


def _varint(data: bytes, start: int) -> tuple[int, int]:
    value = 0
    for index in range(10):
        if start + index >= len(data):
            break
        byte = data[start + index]
        value |= (byte & 0x7f) << (7 * index)
        if byte < 128:
            return value, start + index + 1
    raise ValueError("Invalid protobuf varint")


def _protobuf(data: bytes):
    offset = 0
    while offset < len(data):
        tag, offset = _varint(data, offset)
        field, wire = divmod(tag, 8)
        if field == 0 or wire not in (0, 1, 2, 5):
            raise ValueError("Invalid protobuf field")
        if wire == 0:
            value, offset = _varint(data, offset)
            yield field, value
            continue
        count, offset = _varint(data, offset) if wire == 2 else (8 if wire == 1 else 4, offset)
        end = offset + count
        if end > len(data):
            raise ValueError("Truncated protobuf field")
        if wire == 2:
            yield field, data[offset:end]
        offset = end
