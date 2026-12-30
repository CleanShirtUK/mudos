"""Bringing the player's own games onto the console: unpacking what they
upload or plug in, safely, and finding the program that starts the game.

Everything lands in a folder of its own (``<install_root>/local/<slug>/``)
and nothing is ever written outside it: archive members with absolute
paths, ``..`` or links that point out of the folder are refused, never
"fixed". Executable bits survive (a Linux game's launcher script needs its
+x); setuid and the like do not.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tarfile
import unicodedata
import zipfile
from pathlib import Path

ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")
SEVENZIP_MAGIC = b"7z\xbc\xaf\x27\x1c"
RAR_MAGIC = b"Rar!\x1a\x07"
ELF_MAGIC = b"\x7fELF"

# Executables that come with a game but do not start it.
HELPER_PATTERNS = re.compile(
    r"^(unins\d*|uninstall.*|.*uninst.*|.*ereg.*|ea_?register.*"
    r"|vcredist.*|vc_redist.*|dxsetup.*|dxwebsetup.*|directx.*|dotnet.*|ndp\d.*"
    r"|crashhandler.*|unitycrashhandler.*|crashreport.*|crashpad.*|.*crashreporter.*|bugsplat.*"
    r"|ue4prereqsetup.*|ueprereqsetup.*|physx.*|oalinst.*|xnafx.*|easyanticheat_setup.*|battleye.*_setup.*"
    r"|setup.*redist.*|redist.*|quicksfv.*|notification_helper.*|cefsharp.*|zfgamebrowser.*"
    r"|.*-helper|.*_helper|helper|7z.*|winrar.*|python\w*|pythonw|java\w*|node|update(r)?|.*updater.*)$",
    re.IGNORECASE)
# Folders whose programs are never the game.
SKIP_DIRS = {"__macosx", "_commonredist", "commonredist", "redist", "redistributables", "__redist", "directx",
             "vcredist", "dotnetfx", "support", "_support", "prereqs", "prerequisites", "installers",
             "$pluginsdir", "engine/extras/redist", "easyanticheat", "battleye"}
# In a Wine prefix: Windows' own programs.
PREFIX_SKIP = {"windows", "programdata", "users", "common files", "windows media player", "windows nt",
               "internet explorer", "microsoft.net", "windowspowershell"}
INSTALLER_NAMES = re.compile(
    r"^(autorun|setup|install|installer|easetup)([ _.-].*)?\.exe$|.*[ _-]?(setup|installer)\.exe$|^.*\.msi$",
    re.IGNORECASE)


class ImportError_(Exception):
    """A user-presentable reason an import was refused or failed."""


# ---- names ---------------------------------------------------------------------
def slugify(title: str) -> str:
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60].strip("-") or "game"


_NAME_TAG = re.compile(
    r"(?:[\s._-]+(?:pc|windows|win32|win64|x86_64|x64|x86|linux|macos|repack|portable|gog|iso|dvd))+$",
    re.IGNORECASE,
)


def title_from_name(name: str) -> str:
    """A readable title from a file or folder name ("my_game-v1.2.zip" → "My Game")."""
    stem = name
    for ext in (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tgz", ".txz", ".zip", ".7z", ".rar", ".iso",
                ".appimage", ".exe", ".msi", ".x86_64", ".x86", ".sh", ".tar"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    stem = re.sub(r"[-_ ]v?\d+(\.\d+)+.*$", "", stem)               # version suffixes
    while True:
        prev = stem
        stripped = re.sub(r"(?:\s*[\(\[][^)\]]*[\)\]])+$", "", stem)
        if stripped.strip(" _.-"):
            stem = stripped
        cleaned = _NAME_TAG.sub("", stem)
        if cleaned.strip(" _.-"):
            stem = cleaned
        if stem == prev:
            break
    stem = re.sub(r"[_.]+", " ", stem).replace("-", " ")
    stem = re.sub(r"\s+", " ", stem).strip()
    return stem.title() if stem.islower() or stem.isupper() else (stem or name)


# ---- what a file is --------------------------------------------------------------
def _head(path: Path, n: int = 64) -> bytes:
    try:
        with open(path, "rb") as fh:
            return fh.read(n)
    except OSError:
        return b""


def _is_iso(path: Path) -> bool:
    """ISO 9660 (CD001) or UDF (BEA01/NSR02/NSR03) volume descriptor check."""
    try:
        with open(path, "rb") as fh:
            for offset in (0x8001, 0x8801, 0x9001):
                fh.seek(offset)
                sig = fh.read(5)
                if sig in (b"CD001", b"BEA01", b"NSR02", b"NSR03"):
                    return True
    except OSError:
        pass
    return False


def kind_of(path: Path) -> str:
    """zip | tar | 7z | rar | iso | appimage | elf | pe | msi | script | dir | unknown."""
    if path.is_dir():
        return "dir"
    head = _head(path, 64)
    name = path.name.lower()
    if head.startswith(ZIP_MAGIC):
        return "zip"
    if head.startswith(SEVENZIP_MAGIC):
        return "7z"
    if head.startswith(RAR_MAGIC):
        return "rar"
    if _is_iso(path):
        return "iso"
    if head.startswith(ELF_MAGIC):
        return "appimage" if head[8:11] == b"AI\x02" or name.endswith(".appimage") else "elf"
    if head.startswith(b"MZ"):
        return "pe"
    if head.startswith(b"\xd0\xcf\x11\xe0") and name.endswith(".msi"):
        return "msi"
    if head.startswith(b"#!"):
        return "script"
    try:
        if tarfile.is_tarfile(path):
            with tarfile.open(path) as tf:
                if tf.next() is not None:
                    return "tar"
    except (OSError, tarfile.TarError):
        pass
    return "unknown"


def is_installer(path: Path) -> bool:
    """A Windows installer (Inno Setup, NSIS, InstallShield, MSI), not a game."""
    if path.suffix.lower() == ".msi":
        return True
    if kind_of(path) != "pe":
        return False
    if INSTALLER_NAMES.match(path.name):
        return True
    try:
        with open(path, "rb") as fh:
            blob = fh.read(4 << 20)
    except OSError:
        return False
    return any(sig in blob for sig in (b"Inno Setup", b"Nullsoft.NSIS", b"NullsoftInst", b"InstallShield",
                                        b"Smart Install Maker", b"7zS.sfx", b"Setup Factory"))


# ---- unpacking ------------------------------------------------------------------
def _inside(root: Path, target: Path) -> bool:
    root = root.resolve()
    try:
        target.resolve().relative_to(root)
        return True
    except ValueError:
        return False


def _member_path(dest: Path, name: str) -> Path:
    """Where an archive member goes, or ImportError_ if it would leave dest."""
    clean = name.replace("\\", "/")
    if clean.startswith("/") or re.match(r"^[A-Za-z]:", clean):
        raise ImportError_(f"The archive has a file with an absolute path ({name}), so it was not unpacked.")
    parts = [p for p in clean.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ImportError_(f"The archive has a file that points outside its folder ({name}), so it was not unpacked.")
    target = dest.joinpath(*parts) if parts else dest
    if not _inside(dest, target.parent if parts else dest):
        raise ImportError_(f"The archive's {name} would land outside the game's folder.")
    return target


def check_tree(root: Path) -> None:
    """Every link under root stays under root; no device files or fifos."""
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            st = p.lstat()
            if stat.S_ISLNK(st.st_mode):
                target = Path(os.readlink(p))
                full = target if target.is_absolute() else p.parent / target
                if not _inside(root, full):
                    raise ImportError_(f"{p.relative_to(root)} links outside the game's folder, so it was not imported.")
            elif not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
                raise ImportError_(f"{p.relative_to(root)} is not a regular file.")


def _extract_zip(archive: Path, dest: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        for info in members:           # all checked before anything is written
            _member_path(dest, info.filename)
        links: list[tuple[Path, str]] = []
        for info in members:
            target = _member_path(dest, info.filename)
            mode = (info.external_attr >> 16) & 0xFFFF
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if stat.S_ISLNK(mode):
                links.append((target, zf.read(info).decode("utf-8", "replace")))
                continue
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            perm = mode & 0o777
            if perm:
                os.chmod(target, perm & 0o755 | (0o644 if not perm & 0o400 else 0))
        for target, link in links:
            full = Path(link) if link.startswith("/") else target.parent / link
            if not _inside(dest, full):
                raise ImportError_(f"The archive's {target.relative_to(dest)} links outside the game's folder.")
            target.symlink_to(link)


def _extract_tar(archive: Path, dest: Path) -> None:
    with tarfile.open(archive) as tf:
        members = tf.getmembers()
        if not members:
            raise ImportError_("The archive is empty.")
        for member in members:
            _member_path(dest, member.name)
            if member.issym() or member.islnk():
                base = dest if member.islnk() else _member_path(dest, member.name).parent
                full = Path(member.linkname) if member.linkname.startswith("/") else base / member.linkname
                if not _inside(dest, full):
                    raise ImportError_(f"The archive's {member.name} links outside the game's folder.")
            elif not (member.isfile() or member.isdir()):
                raise ImportError_(f"The archive's {member.name} is not a regular file.")
        # The "data" filter refuses the same again and drops setuid bits; +x stays.
        tf.extractall(dest, filter="data")


def _ensure_user_writable(dest: Path) -> None:
    """Disc images store read-only modes; ensure the owner can modify/remove files."""
    for dirpath, dirnames, filenames in os.walk(dest, followlinks=False):
        d = Path(dirpath)
        try:
            st = d.lstat()
            if stat.S_ISDIR(st.st_mode) and (st.st_mode & 0o700) != 0o700:
                os.chmod(d, (st.st_mode & 0o777) | 0o700)
        except OSError:
            pass
        for name in filenames:
            p = d / name
            try:
                st = p.lstat()
                if stat.S_ISREG(st.st_mode) and (st.st_mode & 0o600) != 0o600:
                    os.chmod(p, (st.st_mode & 0o777) | 0o600)
            except OSError:
                pass


def _extract_with_tool(archive: Path, dest: Path, *, prefer_bsdtar: bool = False) -> None:
    """7z, RAR and ISO images through 7z or bsdtar, then checked."""
    seven = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz")
    bsdtar = shutil.which("bsdtar")
    use_bsdtar = bool(bsdtar) and (prefer_bsdtar or not seven)
    if seven and not use_bsdtar:
        listing = subprocess.run([seven, "l", "-slt", "-ba", str(archive)], capture_output=True, text=True,
                                 timeout=300, check=False)
        if listing.returncode != 0:
            raise ImportError_("The archive could not be read.")
        for line in listing.stdout.splitlines():
            if line.startswith("Path = "):
                _member_path(dest, line[len("Path = "):])
        argv = [seven, "x", "-y", "-bd", f"-o{dest}", str(archive)]
    elif bsdtar:
        listing = subprocess.run([bsdtar, "-tf", str(archive)], capture_output=True, text=True,
                                 timeout=300, check=False)
        if listing.returncode != 0:
            raise ImportError_("The archive could not be read.")
        for line in listing.stdout.splitlines():
            _member_path(dest, line)
        # bsdtar refuses absolute paths and .. unless -P is given.
        argv = [bsdtar, "-x", "--no-same-owner", "--no-same-permissions", "-f", str(archive), "-C", str(dest)]
    else:
        raise ImportError_("This console can't unpack .7z or .iso files (7z and bsdtar are missing). "
                           "Upload a .zip or the game's folder instead.")
    res = subprocess.run(argv, capture_output=True, text=True, timeout=6 * 3600, check=False)
    if res.returncode != 0:
        raise ImportError_("The archive could not be unpacked: " + (res.stderr or res.stdout).strip()[-200:])
    _ensure_user_writable(dest)
    check_tree(dest)
    if not any(p.is_file() for p in dest.rglob("*")):
        raise ImportError_("The archive or disc image did not contain any files.")


def extract(archive: Path, dest: Path) -> None:
    """Unpack an archive or disc image into dest (which must be empty or missing)."""
    dest.mkdir(parents=True, exist_ok=True)
    kind = kind_of(archive)
    if kind == "zip":
        _extract_zip(archive, dest)
    elif kind == "tar":
        _extract_tar(archive, dest)
    elif kind in ("7z", "rar", "iso"):
        _extract_with_tool(archive, dest, prefer_bsdtar=(kind == "iso"))
    else:
        raise ImportError_(f"{archive.name} is not an archive this console can unpack.")
    check_tree(dest)
    flatten(dest)


def _resolve_ci(root: Path, rel: str) -> Path | None:
    """Resolve a relative path inside root case-insensitively."""
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    cur = root
    for part in parts:
        if not cur.is_dir():
            return None
        match = next((child for child in cur.iterdir() if child.name.lower() == part.lower()), None)
        if match is None:
            return None
        cur = match
    if not _inside(root, cur) or not cur.is_file() or cur.is_symlink():
        return None
    return cur


def disc_installer(root: Path) -> str | None:
    """Find the installer executable inside an unpacked PC disc image."""
    autorun = next((p for p in root.iterdir() if p.is_file() and not p.is_symlink()
                    and p.name.lower() == "autorun.inf"), None)
    if autorun is not None:
        try:
            text = autorun.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        for line in text.splitlines():
            m = re.match(r"^\s*open\s*=\s*(.+?)\s*$", line, re.IGNORECASE)
            if not m:
                continue
            raw = m.group(1).strip()
            if raw.startswith('"'):
                end = raw.find('"', 1)
                cmd = raw[1:end] if end > 1 else raw[1:]
            else:
                exe_match = re.match(r"^(.+?\.(?:exe|msi))(?:\s|$)", raw, re.IGNORECASE)
                cmd = exe_match.group(1) if exe_match else raw.split()[0]
            cand = _resolve_ci(root, cmd)
            if cand is not None and kind_of(cand) in ("pe", "msi"):
                return cand.relative_to(root).as_posix()

    explicit: list[str] = []
    autoruns: list[str] = []
    for p in sorted(root.iterdir(), key=lambda x: x.name.lower()):
        if p.is_file() and not p.is_symlink() and is_installer(p):
            rel = p.relative_to(root).as_posix()
            (autoruns if p.name.lower().startswith("autorun") else explicit).append(rel)
    for d in sorted(root.iterdir(), key=lambda x: x.name.lower()):
        if not d.is_dir() or d.is_symlink() or d.name.lower() in SKIP_DIRS:
            continue
        for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
            if p.is_file() and not p.is_symlink() and is_installer(p):
                rel = p.relative_to(root).as_posix()
                (autoruns if p.name.lower().startswith("autorun") else explicit).append(rel)
    if explicit:
        return explicit[0]
    if autoruns:
        return autoruns[0]
    return None


def embedded_iso(root: Path) -> Path | None:
    """Return the sole ISO image at depth 0–1 under root, if there is exactly one."""
    found: list[Path] = []
    for p in root.iterdir():
        if p.is_file() and not p.is_symlink() and kind_of(p) == "iso":
            found.append(p)
        elif p.is_dir() and not p.is_symlink() and not p.name.startswith("."):
            for child in p.iterdir():
                if child.is_file() and not child.is_symlink() and kind_of(child) == "iso":
                    found.append(child)
    return found[0] if len(found) == 1 else None


def flatten(dest: Path) -> None:
    """An archive that holds one folder: its contents become the game folder."""
    entries = [p for p in dest.iterdir() if p.name not in ("__MACOSX", ".DS_Store")]
    if len(entries) != 1 or not entries[0].is_dir() or entries[0].is_symlink():
        return
    inner = entries[0]
    tmp = dest / f".flatten-{os.getpid()}"
    inner.rename(tmp)
    for child in tmp.iterdir():
        child.rename(dest / child.name)
    tmp.rmdir()
    for junk in ("__MACOSX",):
        shutil.rmtree(dest / junk, ignore_errors=True)


def copy_folder(src: Path, dest: Path) -> None:
    """A game folder from a USB drive or the console's own disk, links kept
    only when they stay inside it."""
    if not src.is_dir():
        raise ImportError_(f"{src} is not a folder.")
    shutil.copytree(src, dest, symlinks=True, dirs_exist_ok=True)
    try:
        check_tree(dest)
    except ImportError_:
        shutil.rmtree(dest, ignore_errors=True)
        raise


def place_file(src: Path, dest: Path, move: bool = False) -> Path:
    """A single program (AppImage, Linux binary, Windows .exe) into dest."""
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / src.name
    if move:
        shutil.move(src, target)
    else:
        shutil.copy2(src, target)
    if kind_of(target) in ("appimage", "elf", "script"):
        target.chmod(target.stat().st_mode | 0o755)
    return target


# ---- which program starts the game ------------------------------------------------
def _words(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) > 1}


def candidates(root: Path, title: str = "", prefix: bool = False, limit: int = 40) -> list[dict]:
    """Programs under root that could start the game, best first:
    [{path (relative), kind (pe|elf|appimage|script), size, score}].
    prefix: root is a Wine prefix's drive_c (Windows' own programs skipped)."""
    found: list[dict] = []
    want = _words(title)
    root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root)
        depth = len(rel_dir.parts)
        low = [p.lower() for p in rel_dir.parts]
        dirnames[:] = [d for d in dirnames
                       if d.lower() not in SKIP_DIRS and not d.startswith(".")
                       and not (prefix and depth == 0 and d.lower() in PREFIX_SKIP)
                       and not (prefix and d.lower() in PREFIX_SKIP and depth <= 2)]
        if depth > 6:
            dirnames[:] = []
        for name in filenames:
            p = Path(dirpath) / name
            lower = name.lower()
            stem = lower.rsplit(".", 1)[0] if "." in lower else lower
            if p.is_symlink() or HELPER_PATTERNS.match(stem):
                continue
            if lower.endswith((".dll", ".so", ".pak", ".dat", ".txt", ".png", ".jpg", ".json", ".ini", ".cfg",
                               ".pdb", ".log", ".xml", ".ogg", ".wav", ".mp4", ".bik", ".bin", ".py")):
                continue
            ext_ok = lower.endswith((".exe", ".appimage", ".sh", ".x86_64", ".x86", ".bat")) or "." not in name
            if not ext_ok:
                continue
            kind = kind_of(p)
            if kind not in ("pe", "elf", "appimage", "script"):
                continue
            if kind == "elf" and not os.access(p, os.X_OK) and "." in name and not lower.endswith((".x86_64", ".x86")):
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            score = 0.0
            words = _words(stem)
            score += 40 * len(words & want)
            if want and stem.replace(" ", "") == "".join(sorted(want)):
                score += 20
            score += min(size / (1 << 20), 200) / 4                       # bigger is likelier the game
            score -= 12 * depth
            if kind == "appimage":
                score += 30
            if lower.endswith((".x86_64", ".appimage")):
                score += 15
            if "win64" in low or "x64" in low or "64" in stem:
                score += 8
            if lower.endswith("-shipping.exe"):
                score += 10
            if re.search(r"launcher|config|settings|setup|install|server|editor|benchmark|tool|report|test",
                         stem):
                score -= 35
            if kind == "script" and not lower.endswith(".sh"):
                score -= 20
            if lower.endswith(".bat"):
                score -= 30
            found.append({"path": str(p.relative_to(root)), "kind": kind, "size": size, "score": round(score, 1)})
    found.sort(key=lambda c: (-c["score"], c["path"]))
    return found[:limit]


def platform_of(kind: str) -> str:
    return "windows" if kind == "pe" else "linux"
