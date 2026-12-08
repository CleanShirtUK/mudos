"""Is a game file whole? Checks that need only a file's own header.

A file cut short (a copy that stopped, a download that dropped) still opens:
the emulator fails later, often with no reason given. Most formats say in
their header how big they should be, so a few bytes tell. Used before a
download (on the server's copy, read by range: refused before anything is
fetched) and after it (on the console's copy).

A source is anything with ``read_at(offset, size) -> bytes``.
"""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path

SECTOR = 2048


def expected_size(source, name: str) -> int | None:
    """The size a game file's header says it has, or None when it does not say
    (or the format is not one this knows)."""
    ext = Path(name).suffix.lower()
    try:
        if ext in (".nsp", ".nsz"):
            return _pfs0_size(source, 0)
        if ext in (".xci", ".xcz"):
            return _xci_size(source)
        if ext == ".iso":
            return _iso9660_size(source)
    except (struct.error, ValueError, IndexError):
        return None
    return None


def _pfs0_size(source, base: int) -> int | None:
    """NSP: a PFS0 partition. Header, file entries, string table, then data."""
    head = source.read_at(base, 16)
    if head[:4] != b"PFS0":
        return None
    count, strings = struct.unpack_from("<II", head, 4)
    if not 0 < count < 10000:
        return None
    table = source.read_at(base + 16, 24 * count)
    ends = [o + s for o, s, _, _ in (struct.unpack_from("<QQII", table, 24 * i) for i in range(count))]
    return 16 + 24 * count + strings + max(ends)


def _xci_size(source) -> int | None:
    """XCI: the header gives the end of its valid data, in 512-byte units
    (trimmed dumps end exactly there; untrimmed ones are longer)."""
    head = source.read_at(0x100, 0x20)
    if head[:4] != b"HEAD":
        return None
    valid_end = struct.unpack_from("<I", head, 0x18)[0]
    return (valid_end + 1) * 0x200 if valid_end else None


def _iso9660_size(source) -> int | None:
    """ISO 9660 (PlayStation, PSP and PC discs): volume space size x block size,
    from the primary volume descriptor. Not every .iso is ISO 9660 (GameCube,
    Wii): those say nothing here."""
    pvd = source.read_at(16 * SECTOR, SECTOR)
    if pvd[1:6] != b"CD001" or pvd[0] != 1:
        return None
    blocks = struct.unpack_from("<I", pvd, 80)[0]
    block_size = struct.unpack_from("<H", pvd, 128)[0] or SECTOR
    return blocks * block_size if blocks else None


def check_file(path: Path) -> str | None:
    """A problem with a game file on the console, in words; None if it looks whole."""
    try:
        size = path.stat().st_size
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as zf:   # its directory is at the end: a cut-off zip has none
                zf.infolist()
            return None
        with open(path, "rb") as fh:
            source = _FileReader(fh)
            expected = expected_size(source, path.name)
    except zipfile.BadZipFile:
        return f"{path.name} is incomplete or damaged (its archive cannot be read)"
    except OSError as err:
        return f"{path.name} could not be read ({err.strerror or err})"
    if expected and size < expected:
        return f"{path.name} is incomplete: {bytes_text(size)} of {bytes_text(expected)}"
    return None


class _FileReader:
    def __init__(self, fh) -> None:
        self.fh = fh

    def read_at(self, offset: int, size: int) -> bytes:
        self.fh.seek(offset)
        return self.fh.read(size)


def bytes_text(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n} bytes"
