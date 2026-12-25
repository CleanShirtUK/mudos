"""Publisher clients and their installed games, in separate managed prefixes."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

from .. import authenticode, procutil, seed_accounts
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

# Direct publisher account-connection pages for linking an Xbox / Game Pass account.
XBOX_LINK_URLS = {
    BATTLE_NET: "https://account.battle.net/connections",
    EA: "https://myaccount.ea.com/cp-ui/connectaccounts/index",
    UBISOFT: "https://gamepass.ubisoft.com",
}

# Battle.net logs this UAuth milestone when the desktop client receives the OAuth token.
BATTLE_AUTH_CONFIRMED = re.compile(
    r"UAuth:\s*(?:status changed:\s*ReceivedToken|web login complete)",
    re.IGNORECASE,
)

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
    "d1": ("Diablo", "D1"),
    "d3": ("Diablo III", "D3"),
    "osi": ("Diablo II: Resurrected", "OSI"),
    "fenris": ("Diablo IV", "Fen"),
    "w1r": ("Warcraft I: Remastered", "W1R"),
    "w2r": ("Warcraft II: Remastered", "W2R"),
    "w3": ("Warcraft III", "W3"),
    "rtro": ("Blizzard Arcade Collection", "RTRO"),
    "wlby": ("Crash Bandicoot 4: It's About Time", "WLBY"),
    "codhq": ("Call of Duty HQ", "CODHQ"),
}

# Extra Game Pass title aliases -> Battle.net URI/launch code.
BATTLE_INSTALL_ALIASES = {
    "diabloiiireaperofsoulsultimateeviledition": "D3",
    "diabloiiireaperofsouls": "D3",
    "starcraftremastered": "S1",
    "warcraftiiireforged": "W3",
    "callofduty": "CODHQ",
    "callofdutyblackops6": "CODHQ",
    "callofdutymodernwarfareiii": "CODHQ",
    "callofdutymodernwarfareii": "CODHQ",
    "callofdutywarzone": "CODHQ",
}

# Verified Ubisoft Connect (non-Steam) game IDs for deep-linking uplay://install/<id>.
UBISOFT_GAME_IDS = {
    "assassinscreed2": "4",
    "assassinscreedii": "4",
    "assassinscreedbrotherhood": "26",
    "assassinscreedrevelations": "40",
    "assassinscreedunity": "720",
    "assassinscreedrogue": "895",
    "assassinscreedsyndicate": "1875",
    "assassinscreedorigins": "3539",
    "assassinscreedodyssey": "5059",
    "assassinscreedvalhalla": "13504",
    "assassinscreedmirage": "6100",
    "farcry3": "46",
    "farcry4": "420",
    "farcry5": "1803",
    "farcry6": "5266",
    "anno1800": "4554",
    "watchdogs2": "2688",
    "immortalsfenyxrising": "5405",
    "rainbowsixsiege": "635",
    "tomclancysrainbowsixsiege": "635",
}

_TRAILING_PC_SUFFIX = re.compile(r"(?:\s*\(\s*pc\s*\)|\s*[-–—:]\s*pc|\s+pc)\s*$", re.IGNORECASE)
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
    """Match publisher-installed titles to catalogue titles, ignoring typography and trailing PC tags."""
    title = title.translate(str.maketrans("", "", "™®©"))
    title = _TRAILING_PC_SUFFIX.sub("", title.strip())
    return "".join(c for c in unicodedata.normalize("NFKD", title.casefold()) if c.isalnum())


def _battle_code_for_title(title: str) -> str:
    norm = partner_title(title)
    if not norm:
        return ""
    if code := BATTLE_INSTALL_ALIASES.get(norm):
        return code
    for known_title, launch_code in BATTLE_TITLES.values():
        if partner_title(known_title) == norm:
            return launch_code
    # Match edition suffixes like "Diablo III: Reaper of Souls..." when unambiguous.
    for known_title, launch_code in sorted(
        BATTLE_TITLES.values(), key=lambda item: len(partner_title(item[0])), reverse=True
    ):
        known_norm = partner_title(known_title)
        if len(known_norm) >= 6 and norm.startswith(known_norm):
            return launch_code
    return ""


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

    @property
    def xbox_link_url(self) -> str:
        return XBOX_LINK_URLS.get(self.id, "")

    def client_installed(self) -> bool:
        return self.exe.is_file()

    def client_signed_in(self) -> bool:
        """Best-effort local check for an existing saved account in this launcher's prefix."""
        if not self.client_installed():
            return False
        users_dir = self.wine_root / "drive_c/users"
        if not users_dir.is_dir():
            return False
        try:
            if self.id == BATTLE_NET:
                for cfg in users_dir.glob("*/AppData/Roaming/Battle.net/Battle.net.config"):
                    try:
                        data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
                    except (OSError, ValueError):
                        continue
                    saved = str(((data.get("Client") or {}).get("SavedAccountNames")) or "").strip()
                    if saved:
                        return True
                return False
            if self.id == UBISOFT:
                for users_dat in users_dir.glob("*/AppData/Local/Ubisoft Game Launcher/users.dat"):
                    try:
                        if users_dat.is_file() and users_dat.stat().st_size > 16:
                            return True
                    except OSError:
                        continue
                return False
            if self.id == EA:
                for ea_dir in users_dir.glob("*/AppData/Local/Electronic Arts/EA Desktop"):
                    if not ea_dir.is_dir():
                        continue
                    if any(p.is_file() and p.stat().st_size > 0 for p in ea_dir.glob("user_*.ini")):
                        return True
                    offline = ea_dir / "OfflineCache"
                    if offline.is_dir() and any(p.is_file() and p.stat().st_size > 0 for p in offline.iterdir()):
                        return True
                return False
        except OSError:
            return False
        return False

    def auth_log_files(self) -> list[Path]:
        """Launcher diagnostic logs watched for OAuth token-receipt confirmation."""
        if self.id != BATTLE_NET:
            return []
        users_dir = self.wine_root / "drive_c/users"
        if not users_dir.is_dir():
            return []
        found: list[Path] = []
        try:
            for path in users_dir.glob("*/AppData/Local/Battle.net/Logs/battle.net-*.log"):
                if path.is_file():
                    found.append(path)
        except OSError:
            return []
        return sorted(found)

    def snapshot_auth_logs(self) -> dict[Path, int]:
        offsets: dict[Path, int] = {}
        for path in self.auth_log_files():
            try:
                offsets[path] = path.stat().st_size
            except OSError:
                continue
        return offsets

    def check_auth_confirmed(self, offsets: dict[Path, int]) -> bool:
        """Scan only newly appended Battle.net log bytes for UAuth token confirmation."""
        limit = 512 << 10
        for path in self.auth_log_files():
            try:
                size = path.stat().st_size
            except OSError:
                continue
            start = offsets.get(path, 0)
            if size < start:
                start = 0
            if size == start:
                continue
            try:
                with path.open("rb") as fh:
                    fh.seek(max(start, size - limit))
                    chunk = fh.read(limit).decode("utf-8", errors="replace")
            except OSError:
                continue
            offsets[path] = size
            if BATTLE_AUTH_CONFIRMED.search(chunk):
                return True
        return False

    def install_arg_for(self, game: dict | None) -> str:
        """Return a launcher deep-link URI to jump directly to a game's install page, if known."""
        if not game:
            return ""
        extra = game.get("extra") or {}
        title = str(game.get("title") or "")
        if self.id == BATTLE_NET:
            code = str(extra.get("battleCode") or "").strip() or _battle_code_for_title(title)
            return f"battlenet://{code}/" if code and BATTLE_CODE.fullmatch(code) else ""
        if self.id == UBISOFT:
            uid = str(extra.get("ubisoftId") or "").strip() or UBISOFT_GAME_IDS.get(partner_title(title), "")
            return f"uplay://install/{uid}" if uid and UBISOFT_ID.fullmatch(uid) else ""
        if self.id == EA:
            offer = str(extra.get("eaOfferId") or "").strip()
            return f"origin2://game/download?offerIds={quote(offer)}" if offer and EA_CONTENT_ID.fullmatch(offer) else ""
        return ""

    def _uri_exe(self) -> Path:
        """Executable that accepts URI deep-links directly (Battle.net.exe over Launcher.exe)."""
        exe = self.exe
        if self.id == BATTLE_NET:
            direct = exe.with_name("Battle.net.exe")
            if direct.is_file():
                return direct
        return exe

    async def _run_unattended_installer(self, installer: Path, env: dict[str, str],
                                        on_stage: Callable[[str, str], None] | None = None) -> bool:
        """Install Ubisoft Connect or EA app without requiring wizard clicks, when supported."""
        if self.id == UBISOFT:
            install_args = ["/S"]
        elif self.id == EA:
            install_args = ["/passive", "/norestart", "EAX_LAUNCH_CLIENT=0"]
        else:
            return False
        if on_stage:
            on_stage(f"Installing {self.name}…", "Setting up automatically — no clicks needed")
        try:
            await procutil.run(
                [umu_run(), str(installer), *install_args],
                env={**env, "PROTON_VERB": "run"},
                cwd=str(installer.parent),
                timeout=300,
            )
        except (OSError, procutil.CommandError) as err:
            log.info("%s unattended install did not finish cleanly (%s); falling back to interactive setup",
                     self.id, err)
            return False
        return self.client_installed()

    def routes_links(self) -> bool:
        """Whether this prefix's browser is Mudos's link handler (the URL
        reaches the app as game.openUrl). Always on the console. On Mudos
        Desktop only Battle.net's: its runtime sign-in posts the token to
        https://localbattle.net:<port>, whose self-signed certificate the
        host's browser refuses, so the Wine client never got its callback.
        Mudos Desktop opens that page in its own window, which trusts that
        one certificate (the console trusts it in NSS)."""
        return getattr(self.ctx, "mode", "console") == "console" or self.id == BATTLE_NET

    async def available(self) -> tuple[bool, str]:
        if not umu_run():
            return False, "Windows game support (umu-run) is required."
        if not self.client_installed() and not shutil.which("curl"):
            return False, "curl is required to download the installer."
        return True, ""

    async def open_client(self, target_game: dict | None = None, *,
                          on_stage: Callable[[str, str], None] | None = None) -> LaunchSpec:
        available, reason = await self.available()
        if not available:
            raise ProviderError(reason)
        env = {
            "WINEPREFIX": str(self.prefix), "PROTONPATH": proton_path(self.ctx.paths.home),
            "GAMEID": "umu-default", "PROTON_LOG": "0",
            # Prevent GE-Proton's Xalia from reading the controller in the background
            # while Mudos's web browser / on-screen keyboard is open over the launcher
            # (B in the keyboard otherwise sends Escape and cancels Battle.net OAuth).
            "PROTON_USE_XALIA": "0",
        }
        if self.routes_links():
            await prepare_prefix(self.ctx.paths.home, self.prefix, env)
        if self.id == BATTLE_NET:
            # Signed in on the USB stick (mudos-accounts.enc): before the
            # client (or its installer) first starts, so it starts signed in.
            await seed_accounts.apply_seeded_runtime(self.ctx, seed_accounts.BATTLENET_RUNTIME, self.prefix)
        exe = self.exe
        args: list[str] = []
        if not exe.is_file():
            installer = await self.download_installer()
            if await self._run_unattended_installer(installer, env, on_stage=on_stage):
                exe = self.exe
            else:
                exe = installer
                if self.id == EA:
                    args = ["EAX_LAUNCH_CLIENT=0"]
                elif self.id == BATTLE_NET:
                    args = ["--lang=enUS", r"--installpath=C:\Program Files (x86)\Battle.net"]
        if self.client_installed() and exe == self.exe and (deep_link := self.install_arg_for(target_game)):
            exe = self._uri_exe()
            args = [deep_link]
        return LaunchSpec([umu_run(), str(exe), *args], env=env, cwd=str(exe.parent), pointer=True)

    def _verify_installer(self, path: Path) -> authenticode.SignatureResult:
        expected = authenticode.EXPECTED_PUBLISHERS.get(self.id, ())
        return authenticode.verify_pe_signature(path, expected_publishers=expected)

    async def download_installer(self) -> Path:
        self.prefix.mkdir(parents=True, exist_ok=True)
        installer = self.prefix / self.installer
        if installer.is_file() and time.time() - installer.stat().st_mtime < 86400 and _is_windows_binary(installer):
            cached = await asyncio.to_thread(self._verify_installer, installer)
            if cached.ok:
                return installer
            log.warning("%s cached installer failed signature verification (%s); re-downloading",
                        self.id, cached.reason)
            installer.unlink(missing_ok=True)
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
            sig = await asyncio.to_thread(self._verify_installer, staged)
            if not sig.ok:
                log.warning("%s installer signature verification failed: %s", self.id, sig.reason)
                raise ProviderError(
                    f"Could not verify the {self.name} installer's publisher signature ({sig.reason})."
                )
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
        if self.routes_links():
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
