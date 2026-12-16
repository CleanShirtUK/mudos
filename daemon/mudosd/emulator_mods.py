"""Mod file formats and their destinations in supported emulators."""

from __future__ import annotations

import re
import uuid
import zipfile
import zlib
from pathlib import Path

PATCH_SYSTEMS = {
    "gb", "gbc", "gba", "gamegear", "genesis", "mastersystem", "n64", "nds",
    "nes", "pcengine", "sega32x", "snes", "supergrafx",
}
PATCH_EXTENSIONS = {".bps", ".ips", ".ups"}
N64_CACHE_EXTENSIONS = {".htc", ".hts"}
N64_RICE_PNG = re.compile(
    r"([^#]+)#[0-9a-f]{8}#[0-9a-f]#[0-9a-f](?:#[0-9a-f]{8})?_(?:all(?:ciByRGBA)?|ci(?:ByRGBA)?|rgb|a)\.png",
    re.IGNORECASE,
)
TEXTURE_IDS = {
    "gamecube": re.compile(r"[A-Z0-9]{6}"),
    "wii": re.compile(r"[A-Z0-9]{6}"),
    "ps2": re.compile(r"[A-Z]{4}-[0-9]{5}"),
    "psp": re.compile(r"[A-Z]{4}[0-9]{5}"),
}
CONTENT_ROOTS = {"3ds": "data/azahar-emu/load/mods", "switch": "data/eden/load"}
TITLE_ID = re.compile(r"[a-fA-F0-9]{16}")
CONTENT_DIRS = {"romfs", "exefs"}
TEXTURE_EXTENSIONS = {".png", ".dds", ".jpg", ".jpeg", ".webp", ".ktx2", ".zim"}
MAX_ROM_SIZE = 128 << 20
MAX_PATCH_SIZE = 64 << 20


def _number(data: bytes, offset: int) -> tuple[int, int]:
    value, scale = 0, 1
    for byte in data[offset:offset + 8]:
        offset += 1
        value += (byte & 0x7f) * scale
        if byte & 0x80:
            return value, offset
        scale <<= 7
        value += scale
    raise ValueError("The ROM patch has an invalid size header.")


def patch_input(path: Path, check) -> tuple[int, int] | None:
    """Check the patch header and limit the sizes its decoder can allocate."""
    if path.stat().st_size > MAX_PATCH_SIZE:
        raise ValueError("The ROM patch is larger than 64 MiB.")
    with path.open("rb") as patch:
        if path.suffix.lower() == ".ips":
            if patch.read(5) != b"PATCH":
                raise ValueError("The file is not a valid IPS patch.")
            while True:
                check()
                offset = patch.read(3)
                if offset == b"EOF":
                    if len(patch.read(4)) in (0, 3):
                        return None
                    break
                size = patch.read(2)
                if len(offset) != 3 or len(size) != 2:
                    break
                length = int.from_bytes(size, "big") or 3  # RLE count and value
                if len(patch.read(length)) != length:
                    break
            raise ValueError("The IPS patch is incomplete or malformed.")
        header = patch.read(20)
        magic = b"BPS1" if path.suffix.lower() == ".bps" else b"UPS1"
        if not header.startswith(magic) or path.stat().st_size < 18:
            raise ValueError("The file is not a valid BPS or UPS patch.")
        source_size, offset = _number(header, 4)
        output_size, _ = _number(header, offset)
        if not 0 < source_size <= MAX_ROM_SIZE or not 0 < output_size <= MAX_ROM_SIZE:
            raise ValueError("The ROM patch declares an unsupported input or output size.")
        patch.seek(0)
        remaining = path.stat().st_size - 4
        checksum = 0
        while remaining:
            check()
            chunk = patch.read(min(remaining, 1 << 20))
            if not chunk:
                raise ValueError("The ROM patch was cut short.")
            checksum = zlib.crc32(chunk, checksum)
            remaining -= len(chunk)
        if checksum != int.from_bytes(patch.read(4), "little"):
            raise ValueError("The ROM patch checksum is incorrect.")
        patch.seek(-12, 2)
        return source_size, int.from_bytes(patch.read(4), "little")


def _rom_identity(rom: Path, extensions: list[str]) -> tuple[int, int]:
    if rom.suffix.lower() == ".zip":
        with zipfile.ZipFile(rom) as archive:
            files = [file for file in archive.infolist() if not file.is_dir()
                     and Path(file.filename).suffix.lower().lstrip(".") in extensions]
            if len(files) == 1 and 0 < files[0].file_size <= MAX_ROM_SIZE:
                return files[0].file_size, files[0].CRC
        raise ValueError("A patched ZIP game must contain one supported ROM file.")
    if rom.suffix.lower().lstrip(".") not in extensions or not rom.is_file():
        raise ValueError("This ROM format cannot be patched.")
    size = rom.stat().st_size
    if not 0 < size <= MAX_ROM_SIZE:
        raise ValueError("The ROM is too large for launch-time patching.")
    checksum = 0
    with rom.open("rb") as content:
        while chunk := content.read(1 << 20):
            checksum = zlib.crc32(chunk, checksum)
    return size, checksum


def patch_arg(path: Path, rom: Path, extensions: list[str]) -> str:
    expected = patch_input(path, lambda: None)
    if expected is not None and expected != _rom_identity(rom, extensions):
        raise ValueError("This patch needs a different ROM revision. Disable it or choose a matching patch.")
    if expected is None:
        if rom.suffix.lower() == ".zip":
            _rom_identity(rom, extensions)
        elif not rom.is_file() or rom.suffix.lower().lstrip(".") not in extensions:
            raise ValueError("This ROM format cannot be patched.")
    return f"--{path.suffix.lower()[1:]}={path}"


def title_id_for(system: str, installed: Path) -> str:
    if installed.is_dir():
        extensions = {".3ds", ".cci", ".cxi"} if system == "3ds" else {".nsp", ".nsz", ".xci", ".xcz"}
        games = [path for path in installed.iterdir() if path.suffix.lower() in extensions and path.is_file()]
        return title_id_for(system, games[0]) if len(games) == 1 else ""
    if system == "switch":
        match = re.search(r"(?<![0-9a-f])01[0-9a-f]{14}(?![0-9a-f])", installed.stem, re.IGNORECASE)
        return match[0].upper() if match else ""
    if system == "3ds" and installed.suffix.lower() in {".3ds", ".cci", ".cxi"} and installed.is_file():
        with installed.open("rb") as rom:
            rom.seek(0x100)
            header = rom.read(0x24)
            if header.startswith(b"NCSD"):
                offset = 0x200 * int.from_bytes(header[0x20:0x24], "little")
                rom.seek(offset + 0x100)
                header = rom.read(0x24)
            if header.startswith(b"NCCH") and len(header) >= 0x20:
                title = int.from_bytes(header[0x18:0x20], "little")
                return f"{title:016X}" if title else ""
    return ""


def stage_payload(raw: Path, dest: Path, system: str, check, title_id: str = "") -> dict:
    files = [path for path in raw.rglob("*") if path.is_file()]
    dest.mkdir()
    if system in CONTENT_ROOTS:
        _stage_title_content(raw, dest, files, system, title_id, check)
        return {"kind": "content"}
    if system == "wiiu":
        for rules in (path for path in files if path.name == "rules.txt"):
            check()
            with rules.open(encoding="utf-8-sig", errors="replace") as definition:
                text = definition.read(1 << 16)
            if re.search(r"^\s*titleIds\s*=\s*[0-9a-f]{16}\b", text, re.IGNORECASE | re.MULTILINE):
                raw.replace(dest / f"mudos-{uuid.uuid4().hex}")
                return {"kind": "content"}
        raise ValueError("The mod ZIP needs a Cemu graphic pack with a rules.txt game ID.")
    patches = [path for path in files if path.suffix.lower() in PATCH_EXTENSIONS]
    if patches:
        if system not in PATCH_SYSTEMS or len(patches) != 1:
            raise ValueError("Choose one ROM patch for a supported cartridge game.")
        patch = patches[0]
        patch_input(patch, check)
        name = "patch" + patch.suffix.lower()
        patch.replace(dest / name)
        return {"kind": "patch", "file": name}

    if system == "n64":
        for path in files:
            if path.suffix.lower() in N64_CACHE_EXTENSIONS:
                check()
                target = dest / (path.stem + path.suffix.lower())
                if target.exists():
                    raise ValueError("The texture pack contains duplicate cache files.")
                path.replace(target)
        if any(dest.iterdir()):
            return {"kind": "textures"}
        for path in files:
            check()
            match = N64_RICE_PNG.fullmatch(path.name)
            if not match or match[1] in {".", ".."}:
                continue
            target = dest / "hires_texture" / match[1] / (path.stem + ".png")
            if target.exists():
                raise ValueError("The texture pack contains duplicate texture files.")
            target.parent.mkdir(parents=True, exist_ok=True)
            path.replace(target)
        if (dest / "hires_texture").is_dir():
            return {"kind": "textures"}
        raise ValueError("Nintendo 64 texture packs need a precompiled .htc or .hts file or Rice PNG textures.")

    if system not in TEXTURE_IDS:
        raise ValueError("This download does not contain a supported ROM patch.")
    textures = 0
    for path in files:
        check()
        is_texture = path.suffix.lower() in TEXTURE_EXTENSIONS
        if not is_texture and not (system == "psp" and path.name.lower() == "textures.ini"):
            continue
        parts = path.relative_to(raw).parts
        depth = next((i for i, part in enumerate(parts[:-1]) if TEXTURE_IDS[system].fullmatch(part.upper())), None)
        if depth is None:
            continue
        tail = parts[depth + 1:]
        if system == "ps2":
            if tail[0].casefold() == "dumps":
                continue
            if tail[0].casefold() == "replacements":
                tail = tail[1:]
            tail = ("replacements", *tail)
        target = dest.joinpath(parts[depth].upper(), *tail)
        if target.exists():
            raise ValueError("The texture pack contains duplicate files.")
        target.parent.mkdir(parents=True, exist_ok=True)
        path.replace(target)
        textures += is_texture
    if not textures:
        raise ValueError("The texture pack needs a game ID folder with supported texture files.")
    return {"kind": "textures"}


def _stage_title_content(raw: Path, dest: Path, files: list[Path], system: str, title_id: str, check) -> None:
    title_ids = set()
    for path in files:
        check()
        parts = path.relative_to(raw).parts
        content = next((i for i, part in enumerate(parts[:-1]) if part.casefold() in CONTENT_DIRS), None)
        if content is None:
            continue
        title = next((part.upper() for part in reversed(parts[:content]) if TITLE_ID.fullmatch(part)), title_id)
        if not title:
            continue
        if title_id and title != title_id:
            raise ValueError("The mod archive identifies a different game title ID.")
        title_ids.add(title)
        directory = dest / title
        if system == "switch":
            directory /= "Mudos"
        target = directory.joinpath(parts[content].casefold(), *parts[content + 1:])
        if target.exists():
            raise ValueError("The mod archive contains multiple versions of the same game file.")
        target.parent.mkdir(parents=True, exist_ok=True)
        path.replace(target)
    if len(title_ids) != 1:
        raise ValueError("The archive must contain one title ID folder with romfs or exefs files.")
