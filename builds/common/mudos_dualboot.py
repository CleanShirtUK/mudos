"""Disk inspection and partition planning for the Mudos live installer.

Two installation modes share this module:

* ``erase``: the whole drive becomes Mudos (the original layout).
* ``alongside``: Mudos takes a slice of a GPT drive that already holds another
  operating system, either unallocated space or space freed by shrinking one
  Btrfs, ext4 or NTFS filesystem. Existing partitions keep their numbers,
  PARTUUIDs, types and names; the drive is never wiped.

New partitions are created with ``sgdisk -n 0:…`` and found again by the
PARTUUID given to them, so nothing assumes partition numbers 1, 2 and 3.
Everything that reads or writes a disk goes through a ``Shell`` object so the
planning logic can be tested without real drives.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import time
import uuid as uuidlib
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

MiB = 1 << 20
GiB = 1 << 30

ALONGSIDE_MIN_GIB = 48       # the smallest slice Mudos will install into
RECOVERY_SLICE_GIB = 64      # from this size on, the slice gets MUDOS-RECOVERY
RECOVERY_GIB = 24
ERASE_ESP_GIB = 4
ALONGSIDE_ESP_GIB = 2
KEEP_FREE_GIB = 20           # free space a shrunk filesystem always keeps
FS_MARGIN = 64 * MiB         # a shrunk partition stays this much larger than its filesystem
MIN_FREE_SEGMENT = GiB       # smaller gaps are alignment slack, not free space
PRESETS_GIB = (64, 128, 256, 512)

ESP_LABEL = "MUDOS-ESP"
ROOT_LABEL = "MUDOS-ROOT"
RECOVERY_LABEL = "MUDOS-RECOVERY"
MUDOS_LABELS = (ESP_LABEL, ROOT_LABEL, RECOVERY_LABEL)
# Exists only while an install alongside another system is under way: the
# first partition made and the last removed. Its first block lists the exact
# partitions of that install, so after a power cut they are known for certain.
MARKER_LABEL = "MUDOS-UNFINISHED"
MARKER_MAGIC = "mudos-unfinished-install-1"
MARKER_BYTES = 4096
PROVENANCE_MAGIC = "mudos-flatpak-provenance-1"
PROVENANCE_OFFSET = MARKER_BYTES
PROVENANCE_BYTES = 4096
CONSOLE_USER = "mudos"
ESP_TYPE = "ef00"
LINUX_TYPE = "8300"
ESP_GUID = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"

SHRINKABLE = ("btrfs", "ext4", "ntfs")
REFUSED = {
    "crypto_LUKS": "it is encrypted (LUKS); Mudos never resizes encrypted volumes",
    "LVM2_member": "it is an LVM volume; Mudos never resizes LVM",
    "xfs": "XFS filesystems cannot be shrunk",
    "BitLocker": "it is encrypted with BitLocker",
    "zfs_member": "ZFS pools cannot be shrunk here",
    "linux_raid_member": "it is part of a RAID array",
    "swap": "it is a swap partition",
    "vfat": "it is a FAT/EFI system partition",
    "ext2": "only ext4 is resized here",
    "ext3": "only ext4 is resized here",
}

LIMINE_LOADER = r"\EFI\limine\limine_x64.efi"
BOOT_LABEL = "Mudos"


class PlanError(ValueError):
    """The requested layout is not possible or not safe on this drive."""


def align_up(value: int, step: int = MiB) -> int:
    return -(-value // step) * step


def align_down(value: int, step: int = MiB) -> int:
    return value // step * step


def gib(value: int) -> float:
    return round(value / GiB, 1)


# ---- Running commands ----------------------------------------------------

class DiskPin:
    """The drive that was chosen, not whatever has its name by now: the kernel
    numbers every disk it meets (diskseq), and never gives a number twice.
    Held open too, so its name cannot pass to another while this works."""

    def __init__(self, disk: str, expect: str = "") -> None:
        self.disk = disk
        self.seq = expect or disk_seq(disk)
        self._fd = os.open(disk, os.O_RDONLY | os.O_CLOEXEC)
        try:
            self.check()
        except PlanError:
            self.close()
            raise

    def check(self) -> None:
        if not self.seq or disk_seq(self.disk) != self.seq:
            raise PlanError(f"{self.disk} is not the drive you chose any more (was a drive plugged in or out?). "
                            "Mudos stopped before changing anything else: choose the drive again.")

    def close(self) -> None:
        os.close(self._fd)


def disk_seq(disk: str) -> str:
    """The kernel's number for the disk now at that name; "" when unknown."""
    try:
        return (Path("/sys/block") / Path(disk).resolve().name / "diskseq").read_text().strip()
    except OSError:
        return ""


class Shell:
    """Runs the commands the installer needs; tests replace it with a fake."""

    def __init__(self, log: Callable[[list[str]], None] | None = None) -> None:
        self._log = log

    def out(self, argv: list[str], *, ok: tuple[int, ...] = (0,)) -> str:
        r = subprocess.run(argv, check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode not in ok:
            raise subprocess.CalledProcessError(r.returncode, argv, r.stdout, r.stderr)
        return r.stdout

    def run(self, argv: list[str], *, ok: tuple[int, ...] = (0,), input_text: str | None = None) -> int:
        if self._log:
            self._log(argv)
        r = subprocess.run(argv, check=False, text=True, input=input_text,
                           stdin=None if input_text is not None else subprocess.DEVNULL)
        if r.returncode not in ok:
            raise subprocess.CalledProcessError(r.returncode, argv)
        return r.returncode

    def read_bytes(self, path: str, offset: int, length: int) -> bytes:
        with open(path, "rb") as fh:
            fh.seek(offset)
            return fh.read(length)

    def write_bytes(self, path: str, offset: int, data: bytes) -> None:
        with open(path, "r+b") as fh:
            fh.seek(offset)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())

    def is_uefi(self) -> bool:
        return Path("/sys/firmware/efi").is_dir()

    @contextlib.contextmanager
    def mounted(self, device: str, options: str) -> Iterator[Path]:
        # Outside /mnt so the new system's fstab never sees it.
        Path("/run/mudos").mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="shrink-", dir="/run/mudos"))
        try:
            self.run(["mount", "-o", options, device, str(folder)])
            try:
                yield folder
            finally:
                self.run(["sync"])
                self.run(["umount", str(folder)])
        finally:
            with contextlib.suppress(OSError):
                folder.rmdir()

    def settle(self, disk: str) -> None:
        self.run(["partprobe", disk], ok=(0, 1))
        self.run(["udevadm", "settle"], ok=(0, 1, 2))


# ---- Inspecting a drive -------------------------------------------------

@dataclass
class Partition:
    path: str
    number: int
    start: int          # bytes
    size: int           # bytes
    fstype: str = ""
    label: str = ""
    partlabel: str = ""
    partuuid: str = ""
    parttype: str = ""
    uuid: str = ""
    mounted: bool = False

    @property
    def end(self) -> int:       # exclusive
        return self.start + self.size

    @property
    def is_esp(self) -> bool:
        return self.parttype.lower() == ESP_GUID

    def short(self) -> str:
        return f"{self.partlabel or self.label or self.fstype or 'partition'} ({gib(self.size)} GiB)"

    def describe(self) -> str:
        name = self.partlabel or self.label or self.fstype or "partition"
        return f"{self.path}, {name}, {self.fstype or 'unknown'}, {gib(self.size)} GiB"


@dataclass
class Segment:
    start: int          # bytes, aligned
    end: int            # exclusive, aligned

    @property
    def size(self) -> int:
        return self.end - self.start


@dataclass
class ShrinkCandidate:
    partition: Partition
    used: int = 0
    min_fs: int = 0               # the filesystem may not go below this
    following_free: int = 0       # free bytes directly after the partition
    max_give: int = 0             # bytes Mudos can have in total from here
    reason: str = ""              # why it cannot be shrunk, if it cannot
    devid: int = 1

    @property
    def eligible(self) -> bool:
        return not self.reason and self.max_give >= ALONGSIDE_MIN_GIB * GiB

    def to_json(self) -> dict:
        return {"path": self.partition.path, "fstype": self.partition.fstype,
                "name": self.partition.partlabel or self.partition.label,
                "size_gib": gib(self.partition.size), "used_gib": gib(self.used),
                "max_gib": self.max_give // GiB, "eligible": self.eligible, "reason": self.reason}


@dataclass
class DiskInfo:
    path: str
    size: int
    sector: int
    table: str                    # gpt, msdos, loop, unknown
    partitions: list[Partition] = field(default_factory=list)
    free: list[Segment] = field(default_factory=list)

    @property
    def largest_free(self) -> Segment | None:
        return max(self.free, key=lambda s: s.size, default=None)


def parse_parted(text: str) -> tuple[str, int, list[tuple[int, int]]]:
    """(table, logical sector, free segments as (start, end exclusive) bytes)."""
    lines = [ln.strip().rstrip(";") for ln in text.splitlines() if ln.strip()]
    table, sector, free = "unknown", 512, []
    for ln in lines:
        fields = ln.split(":")
        if ln.startswith("/dev/") and len(fields) >= 6:
            sector = int(fields[3] or 512)
            table = fields[5] or "unknown"
        elif len(fields) >= 5 and fields[4] == "free":
            start, end = int(fields[1].rstrip("B")), int(fields[2].rstrip("B"))
            free.append((start, end + 1))
    return table, sector, free


def parse_lsblk(text: str, disk: str) -> tuple[int, list[Partition]]:
    """Disk size and its partitions from ``lsblk -J -b -o …`` (START in 512-byte units)."""
    data = json.loads(text)
    devs = data.get("blockdevices") or []
    if not devs:
        raise PlanError(f"{disk} was not found.")
    top = devs[0]
    parts = []
    for child in top.get("children") or []:
        if child.get("type") != "part":
            continue
        name = str(child.get("name") or "")
        number = child.get("partn")
        if number is None:
            m = re.search(r"(\d+)$", name)
            number = int(m[1]) if m else 0
        mps = child.get("mountpoints") or []
        parts.append(Partition(
            path=str(child.get("path") or ""), number=int(number),
            start=int(child.get("start") or 0) * 512, size=int(child.get("size") or 0),
            fstype=str(child.get("fstype") or ""), label=str(child.get("label") or ""),
            partlabel=str(child.get("partlabel") or ""), partuuid=str(child.get("partuuid") or "").lower(),
            parttype=str(child.get("parttype") or "").lower(), uuid=str(child.get("uuid") or ""),
            mounted=any(mps),
        ))
    return int(top.get("size") or 0), sorted(parts, key=lambda p: p.start)


def usable_free(raw: list[tuple[int, int]], disk_size: int) -> list[Segment]:
    out = []
    for start, end in raw:
        start = align_up(start)
        # The backup GPT lives in the last 33 sectors: never come near it.
        end = align_down(min(end, disk_size - MiB))
        if end - start >= MIN_FREE_SEGMENT:
            out.append(Segment(start, end))
    return out


def parse_blkid_export(text: str) -> dict[str, str]:
    """``blkid -o export`` lines; values have shell-style backslash escapes."""
    pairs = (ln.split("=", 1) for ln in text.splitlines() if "=" in ln)
    return {k: re.sub(r"\\(.)", r"\1", v) for k, v in pairs}


def probe(p: Partition, sh: Shell) -> None:
    """Fill identity fields from the disk itself (``blkid -p``), not udev's
    database, which may lag behind a partition table that was just written."""
    kv = parse_blkid_export(sh.out(["blkid", "-p", "-o", "export", p.path], ok=(0, 2)))
    p.fstype = kv.get("TYPE", "")
    p.label = kv.get("LABEL", "")
    p.uuid = kv.get("UUID", "")
    p.partuuid = kv.get("PART_ENTRY_UUID", p.partuuid).lower()
    p.partlabel = kv.get("PART_ENTRY_NAME", p.partlabel)
    p.parttype = kv.get("PART_ENTRY_TYPE", p.parttype).lower()
    if kv.get("PART_ENTRY_NUMBER", "").isdigit():
        p.number = int(kv["PART_ENTRY_NUMBER"])


LSBLK_COLUMNS ="NAME,PATH,TYPE,START,SIZE,FSTYPE,LABEL,PARTLABEL,PARTUUID,PARTTYPE,UUID,MOUNTPOINTS,PARTN"


def inspect(disk: str, sh: Shell) -> DiskInfo:
    try:
        lsblk = sh.out(["lsblk", "-J", "-b", "-o", LSBLK_COLUMNS, disk])
    except subprocess.CalledProcessError:   # util-linux without PARTN
        lsblk = sh.out(["lsblk", "-J", "-b", "-o", LSBLK_COLUMNS.removesuffix(",PARTN"), disk])
    size, parts = parse_lsblk(lsblk, disk)
    for p in parts:
        probe(p, sh)
    # parted exits 1 on a drive with no partition table; that's "unknown".
    table, sector, raw = parse_parted(sh.out(["parted", "-m", "-s", disk, "unit", "B", "print", "free"], ok=(0, 1)))
    return DiskInfo(disk, size, sector, table, parts, usable_free(raw, size))


def _kv(text: str, sep: str) -> dict[str, str]:
    out = {}
    for ln in text.splitlines():
        if sep in ln:
            k, v = ln.split(sep, 1)
            out.setdefault(k.strip(), v.strip())
    return out


def btrfs_super(dev: str, sh: Shell) -> dict[str, int]:
    # dump-super prints "name<tabs>value"; keep the numeric ones.
    vals: dict[str, int] = {}
    for ln in sh.out(["btrfs", "inspect-internal", "dump-super", dev]).splitlines():
        bits = ln.split()
        if len(bits) >= 2 and bits[1].isdigit():
            vals.setdefault(bits[0], int(bits[1]))
    return vals


def ext4_info(dev: str, sh: Shell) -> dict[str, str]:
    return _kv(sh.out(["dumpe2fs", "-h", dev]), ":")


def ntfs_volume_size(dev: str, sh: Shell) -> int:
    """The NTFS volume size from its boot sector (bytes per sector × total sectors)."""
    boot = sh.read_bytes(dev, 0, 512)
    if boot[3:11] != b"NTFS    ":
        raise PlanError(f"{dev} has no NTFS boot sector.")
    bps = int.from_bytes(boot[0x0B:0x0D], "little")
    total = int.from_bytes(boot[0x28:0x30], "little")
    return bps * total


def fs_size(part: Partition, sh: Shell) -> int:
    if part.fstype == "btrfs":
        return btrfs_super(part.path, sh)["dev_item.total_bytes"]
    if part.fstype == "ext4":
        info = ext4_info(part.path, sh)
        return int(info["Block count"]) * int(info["Block size"])
    if part.fstype == "ntfs":
        return ntfs_volume_size(part.path, sh)
    raise PlanError(f"Cannot read the size of {part.fstype or 'an unknown filesystem'}.")


def probe_candidate(part: Partition, info: DiskInfo, sh: Shell) -> ShrinkCandidate:
    cand = ShrinkCandidate(part)
    following = next((s for s in info.free if 0 <= s.start - part.end < MiB * 2), None)
    cand.following_free = following.size if following else 0
    fs = part.fstype
    if part.partlabel in MUDOS_LABELS:
        cand.reason = "it belongs to Mudos"
    elif part.is_esp:
        cand.reason = "it is an EFI system partition"
    elif fs in REFUSED:
        cand.reason = REFUSED[fs]
    elif fs not in SHRINKABLE:
        cand.reason = f"its filesystem ({fs or 'unknown'}) cannot be shrunk safely"
    elif part.mounted:
        cand.reason = "it is mounted"
    if cand.reason:
        return cand
    try:
        if fs == "btrfs":
            sup = btrfs_super(part.path, sh)
            if sup.get("num_devices", 1) != 1:
                cand.reason = "the Btrfs filesystem spans several devices"
                return cand
            cand.used = sup["bytes_used"]
            cand.devid = sup.get("dev_item.devid", 1)
            cand.min_fs = cand.used
        elif fs == "ext4":
            e = ext4_info(part.path, sh)
            bs = int(e["Block size"])
            cand.used = (int(e["Block count"]) - int(e["Free blocks"])) * bs
            cand.min_fs = cand.used
            if e.get("Filesystem state", "clean") not in ("clean",):
                cand.reason = "the ext4 filesystem was not cleanly unmounted; boot its system and shut it down cleanly"
                return cand
        elif fs == "ntfs":
            text = sh.out(["ntfsresize", "--info", "--no-action", part.path], ok=(0, 1))
            m = re.search(r"You might resize at (\d+) bytes", text)
            used = re.search(r"Space in use\s*:\s*(\d+) MB", text)
            if not m:
                cand.reason = ("Windows did not shut down fully (hibernation or Fast Startup); "
                               "turn off Fast Startup and shut Windows down")
                return cand
            cand.min_fs = int(m[1])
            cand.used = int(used[1]) * 1000 * 1000 if used else cand.min_fs
    except (subprocess.CalledProcessError, KeyError, ValueError, OSError) as err:
        cand.reason = f"its filesystem could not be checked ({err.__class__.__name__})"
        return cand
    floor = max(cand.used, cand.min_fs) + KEEP_FREE_GIB * GiB + FS_MARGIN
    give = align_down(part.size - floor, GiB) if part.size > floor else 0
    cand.max_give = give + align_down(cand.following_free, GiB)
    if cand.max_give < ALONGSIDE_MIN_GIB * GiB:
        cand.reason = (f"it would need to keep {KEEP_FREE_GIB} GiB free and Mudos needs {ALONGSIDE_MIN_GIB} GiB; "
                       f"only {cand.max_give // GiB} GiB could be freed")
    return cand


# ---- Planning ------------------------------------------------------------

@dataclass
class NewPartition:
    label: str
    typecode: str
    start: int          # bytes
    end: int            # exclusive

    @property
    def size(self) -> int:
        return self.end - self.start


@dataclass
class ShrinkStep:
    partition: Partition
    new_size: int       # the partition's new size
    fs_size: int        # the filesystem's new size (new_size - FS_MARGIN)
    devid: int = 1


@dataclass
class Plan:
    disk: str
    mode: str           # erase | alongside
    strategy: str       # erase | free | shrink
    sector: int = 512
    slice_size: int = 0
    recovery: bool = True
    shrink: ShrinkStep | None = None
    create: list[NewPartition] = field(default_factory=list)
    keep: list[Partition] = field(default_factory=list)
    # PARTUUIDs of the partitions apply() made in this run: what a failed
    # install takes back out (P1-10), never anything else.
    created: list[str] = field(default_factory=list)
    # The new system is whole and on the disk: a failure after this never
    # takes it out again.
    committed: bool = False
    marker: NewPartition | None = None      # alongside: see MARKER_LABEL
    # Alongside: {label: the UUID its file system is to be made with}, on the
    # drive before any of them exists.
    filesystems: dict[str, str] = field(default_factory=dict)
    # Alongside: the PARTUUIDs of the unfinished install whose place this takes.
    replaces: list[str] = field(default_factory=list)
    # Erase: the confirmed disk's serial number, checked with its size
    # (slice_size) just before wipefs (P2-14). None: not known.
    serial: str | None = None

    def summary(self) -> dict:
        resize = []
        if self.shrink:
            p = self.shrink.partition
            resize.append(f"{p.path} ({p.fstype}, {p.partlabel or p.label or 'unnamed'}): "
                          f"{gib(p.size)} GiB → {gib(self.shrink.new_size)} GiB")
        notes = []
        if self.mode == "alongside":
            if self.replaces:
                notes.append("This starts the unfinished install again, in the space it already had.")
            notes.append("What starts your other systems is not touched.")
            notes.append("The PC will start Mudos first. Choose the other system in the PC's boot menu.")
            if not self.recovery:
                notes.append(f"No installer is kept on the drive: the space for Mudos is under {RECOVERY_SLICE_GIB} GiB.")
            if self.shrink and self.shrink.partition.fstype == "ntfs":
                notes.append("Windows will check its disk once on its next start.")
            # Any BitLocker volume on the drive, not only one being shrunk
            # (P2-17): a new boot entry can make Windows ask for its key.
            if any(p.fstype.lower() == "bitlocker" for p in self.keep):
                notes.append("Windows uses BitLocker on this drive: at its next start it may ask for its "
                             "BitLocker recovery key. Have the key ready (aka.ms/myrecoverykey) before installing.")
        return {
            "disk": self.disk, "mode": self.mode, "strategy": self.strategy,
            "slice_gib": gib(self.slice_size), "recovery": self.recovery,
            "keep": [p.describe() for p in self.keep if not (self.shrink and p.path == self.shrink.partition.path)],
            "keep_short": [p.short() for p in self.keep if not (self.shrink and p.path == self.shrink.partition.path)],
            "resize": resize,
            "create": [f"{n.label}, {gib(n.size)} GiB" for n in self.create],
            "notes": notes,
        }


def layout(start: int, end: int, esp_gib: int, with_recovery: bool) -> list[NewPartition]:
    start, end = align_up(start), align_down(end)
    esp_end = start + esp_gib * GiB
    rec_start = end - RECOVERY_GIB * GiB if with_recovery else end
    if rec_start - esp_end < 16 * GiB:
        raise PlanError("Not enough space for the Mudos system partition.")
    out = [NewPartition(ESP_LABEL, ESP_TYPE, start, esp_end),
           NewPartition(ROOT_LABEL, LINUX_TYPE, esp_end, rec_start)]
    if with_recovery:
        out.append(NewPartition(RECOVERY_LABEL, LINUX_TYPE, rec_start, end))
    return out


# ---- An install that stopped partway --------------------------------------

@dataclass
class Unfinished:
    marker: Partition
    parts: list[Partition]      # its other partitions that exist, exactly as recorded
    start: int                  # the space it took, bytes
    end: int
    filesystems: dict[str, str] = field(default_factory=dict)   # the UUIDs it was to give them

    @property
    def owned(self) -> list[Partition]:
        return [*self.parts, self.marker]

    @property
    def guids(self) -> list[str]:
        return [p.partuuid for p in self.owned]


def marker_block(record: dict) -> bytes:
    body = json.dumps({"magic": MARKER_MAGIC, **record}, sort_keys=True)
    block = (body + "\n" + hashlib.sha256(body.encode()).hexdigest() + "\n").encode()
    if len(block) > MARKER_BYTES:
        raise PlanError("Internal error: the install record is too long.")
    return block.ljust(MARKER_BYTES, b"\0")


def read_marker(block: bytes) -> dict | None:
    try:
        body, digest = block.rstrip(b"\0").decode().splitlines()
        if hashlib.sha256(body.encode()).hexdigest() != digest:
            return None
        record = json.loads(body)
    except ValueError:
        return None
    return record if isinstance(record, dict) and record.get("magic") == MARKER_MAGIC else None


def _sha256_file(path: Path) -> str:
    """SHA-256 hex digest of a regular file without following symlinks."""
    h = hashlib.sha256()
    with _open_regular(path) as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def flatpak_manifest(home_dir: Path) -> dict[str, str]:
    """Map installer-created Flatpak relative paths to their SHA-256 hex digests."""
    manifest: dict[str, str] = {}
    for name in _files(home_dir):
        if not name:
            raise PlanError("Unexpected symlink in console home directory.")
        if name in HOME_WRITTEN_FLATPAK or HOME_WRITTEN_FLATPAK_RE.fullmatch(name):
            path = home_dir / name
            info = _lstat(path)
            if info is None or not stat.S_ISREG(info.st_mode):
                raise PlanError(f"Unexpected Flatpak entry: {name}")
            manifest[name] = _sha256_file(path)
    return manifest


def provenance_block(files: dict[str, str]) -> bytes:
    body = json.dumps({"magic": PROVENANCE_MAGIC, "files": files}, sort_keys=True)
    block = (body + "\n" + hashlib.sha256(body.encode()).hexdigest() + "\n").encode()
    if len(block) > PROVENANCE_BYTES:
        raise PlanError("Internal error: the Flatpak provenance record is too long.")
    return block.ljust(PROVENANCE_BYTES, b"\0")


def read_provenance(block: bytes) -> dict[str, str] | None:
    try:
        body, digest = block.rstrip(b"\0").decode().splitlines()
        if hashlib.sha256(body.encode()).hexdigest() != digest:
            return None
        record = json.loads(body)
    except ValueError:
        return None
    if not isinstance(record, dict) or record.get("magic") != PROVENANCE_MAGIC:
        return None
    files = record.get("files")
    if not isinstance(files, dict):
        return None
    out: dict[str, str] = {}
    for name, value in files.items():
        if (not isinstance(name, str)
                or (name not in HOME_WRITTEN_FLATPAK and not HOME_WRITTEN_FLATPAK_RE.fullmatch(name))
                or not isinstance(value, str)
                or not re.fullmatch(r"[0-9a-f]{64}", value)):
            return None
        out[name] = value
    return out


def record_flatpak_provenance(plan: Plan, home_dir: Path, sh: Shell) -> dict[str, str]:
    """Record SHA-256 hashes of installer-created Flatpak files in the marker partition."""
    if plan.mode != "alongside" or plan.marker is None:
        return {}
    marker = next((p for p in inspect(plan.disk, sh).partitions
                   if p.partlabel == MARKER_LABEL and p.partuuid in plan.created), None)
    if marker is None:
        return {}
    files = flatpak_manifest(home_dir)
    if files:
        sh.write_bytes(plan.disk, marker.start + PROVENANCE_OFFSET, provenance_block(files))
    return files


def find_unfinished(info: DiskInfo, sh: Shell) -> Unfinished | None:
    """The install of ours that stopped partway on this drive, or None when
    anything about it is in doubt."""
    found = marked_unfinished(info, sh)
    return None if found is None or used_since(found, sh) else found


def marked_unfinished(info: DiskInfo, sh: Shell) -> Unfinished | None:
    """What the marker says. The name only says where to look: the
    record inside must name this very partition, and every other partition it
    lists must have the recorded PARTUUID, name, start and size."""
    markers = [p for p in info.partitions if p.partlabel == MARKER_LABEL]
    if len(markers) != 1:
        return None
    marker = markers[0]
    try:
        record = read_marker(sh.read_bytes(marker.path, 0, MARKER_BYTES))
        if record is None:
            return None
        listed = {g: (label, start, size) for label, g, start, size in record["partitions"]}
        start, end = int(record["start"]), int(record["end"])
        filesystems = {str(k): str(v) for k, v in record["filesystems"].items()}
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None
    if listed.get(marker.partuuid) != (MARKER_LABEL, marker.start, marker.size):
        return None
    parts = []
    for p in info.partitions:
        if p is marker:
            continue
        if p.partuuid in listed:
            if listed[p.partuuid] != (p.partlabel, p.start, p.size) or p.mounted:
                return None
            parts.append(p)
        elif p.partlabel in MUDOS_LABELS or (p.start < end and start < p.end):
            return None         # another Mudos, or something made there since
    return None if marker.mounted else Unfinished(marker, parts, start, end, filesystems)


# All the installer puts at the top of its own partitions. Anything else there
# was put there by someone since.
SUBVOLUMES = {"@", "@home", "@log", "@cache", "@tmp", "@swap"}
ROOT_FOLDERS = {"bin", "boot", "dev", "etc", "home", "lib", "lib64", "mnt", "opt", "proc", "root", "run", "sbin", "srv",
                "sys", "tmp", "usr", "var", "swap", ".snapshots"}
# Installer- and base-package-created entries under /opt, /usr/local, and /var/lib.
OPT_ENTRIES = frozenset({"mudos", "mudos-src", "kyty-ps5"})
USR_LOCAL_FOLDERS = frozenset({"bin", "etc", "games", "include", "lib", "man", "sbin", "share", "src"})
USR_LOCAL_BIN = frozenset({"bc250-fancurve", "bc250-fancurve.toolkit", "bc250-cu-live-manager"})
VAR_LIB_FILES = frozenset({"logrotate.status"})
# Strictly empty on a fresh cut-off install: any file or symlink inside marks it used.
VAR_LIB_EMPTY_DIRS = frozenset({
    "AccountsService", "NetworkManager", "avahi", "bluetooth", "boltd", "btrfs",
    "colord", "dhcpcd", "empty", "flatpak", "fonts", "fwupd", "games", "geoclue",
    "gssproxy", "iwd", "krb5kdc", "lastlog", "libuuid", "limine", "lock",
    "logrotate", "machines", "misc", "mudos", "nfs", "ntp", "os-prober",
    "plocate", "plymouth", "portables", "power-profiles-daemon", "private",
    "rpcbind", "samba", "sddm", "swtpm-localca", "udisks2", "upower",
    "usb_modeswitch", "wtmpdb", "xfsprogs",
})
# Only genuine pacstrap/installer package-metadata dirs are exempt from empty checks.
VAR_LIB_DIRS = VAR_LIB_EMPTY_DIRS | frozenset({
    "alsa", "chwd", "dbus", "dkms", "ldconfig", "pacman", "polkit-1",
    "snapper", "systemd", "tpm2-tss", "urandom", "xkb",
})
ESP_NAMES = {"efi", "amd-ucode.img", "intel-ucode.img"}
EFI_FOLDERS = {"boot", "limine", "linux", "mudos"}
# In the console user's home, beside copies of /etc/skel: the Flathub source,
# and a development build's SSH key.
DEV_SSH_KEYS = Path("/root/.ssh/authorized_keys")
ROOT_WRITTEN = (".ssh/authorized_keys",)
HOME_WRITTEN_SSH = (".ssh/authorized_keys",)
HOME_WRITTEN_FLATPAK = frozenset({
    ".local/share/flatpak/.changed",
    ".local/share/flatpak/repo/config",
    ".local/share/flatpak/repo/flathub.trustedkeys.gpg",
    ".local/share/flatpak/repo/tmp/cache/summaries/flathub.idx",
    ".local/share/flatpak/repo/tmp/cache/summaries/flathub.idx.sig",
})
HOME_WRITTEN_FLATPAK_RE = re.compile(
    r"\.local/share/flatpak/repo/tmp/cache/summaries/flathub-[A-Za-z0-9_]+-[0-9a-f]{64}\.sub"
)
FS_TYPES = {ESP_LABEL: "vfat", ROOT_LABEL: "btrfs", RECOVERY_LABEL: "ext4"}


def used_since(unfinished: Unfinished, sh: Shell) -> str:
    """What says that its partitions hold more than that install left in them,
    or "". The entry in the partition table stays the same when another system
    is put into it, so each must be as blank as it was made, or hold the file
    system the installer made, with nothing in it that is not the installer's.
    Whatever cannot be read counts as used."""
    try:
        return _used_since(unfinished, sh)
    except (OSError, subprocess.SubprocessError) as err:
        return str(err) or "something that can't be read"


def _used_since(unfinished: Unfinished, sh: Shell) -> str:
    ours = ("", b"")        # the root first: it says which files on the ESP are its own
    try:
        flatpak_hashes = read_provenance(sh.read_bytes(unfinished.marker.path, PROVENANCE_OFFSET, PROVENANCE_BYTES))
    except (OSError, subprocess.SubprocessError):
        flatpak_hashes = None
    for p in sorted(unfinished.parts, key=lambda p: p.partlabel != ROOT_LABEL):
        if not p.fstype:
            if any(sh.read_bytes(p.path, 0, MiB)):
                return f"{p.path} is not blank"
            continue
        if p.fstype != FS_TYPES.get(p.partlabel) or not p.uuid or \
                p.uuid.lower() != unfinished.filesystems.get(p.partlabel, "").lower():
            return f"{p.path} was formatted since"
        options = {"btrfs": "ro,rescue=nologreplay,subvolid=5", "ext4": "ro,noload"}.get(p.fstype, "ro")
        with sh.mounted(p.path, options) as top:
            if p.partlabel == ROOT_LABEL:
                other, ours = _other_on_root(top, flatpak_hashes=flatpak_hashes), _boot_files(top / "@")
            elif p.partlabel == ESP_LABEL:
                other = _other_on_esp(top, *ours)
            else:
                other = _other_on_recovery(top)
            if other:
                return f"{p.path} holds {other}"
    return ""


def _lstat(path: Path) -> os.stat_result | None:
    """None only when it is not there. exists() and is_dir() say the same of
    what a damaged drive can't read; here that is an error."""
    try:
        return os.lstat(path)
    except FileNotFoundError:
        with contextlib.suppress(FileNotFoundError):
            if path.name in os.listdir(path.parent):        # its name is there, it is not
                raise OSError(f"{path.name} can't be read") from None
        return None


def _names(folder: Path) -> list[str]:
    info = _lstat(folder)
    return sorted(os.listdir(folder)) if info and stat.S_ISDIR(info.st_mode) else []


def _was_started(top: Path) -> bool:
    """The console's own folder in the player's home, even an empty one."""
    folder = top / "@home"
    for name in (CONSOLE_USER, ".local", "share", "mudos"):
        if name not in _names(folder):
            return False
        folder /= name
    return True


def _files(folder: Path) -> Iterator[str]:
    """Every file below, links and devices too, as paths from the folder."""
    def stop(err: OSError) -> None:
        raise err
    info = _lstat(folder)
    if info is None:
        return
    if stat.S_ISLNK(info.st_mode):      # never the installer's, and leads off this drive
        yield ""
        return
    for at, folders, files in os.walk(folder, onerror=stop):
        for name in (*files, *folders):
            path = Path(at, name)
            if (info := _lstat(path)) is None or not stat.S_ISDIR(info.st_mode):
                yield os.path.relpath(path, folder)


def _boot_files(root: Path) -> tuple[str, bytes]:
    """What names that system's own files on the ESP: (its machine id, the
    boot loader copied to EFI/BOOT), empty where it has none yet."""
    def read(path: Path) -> bytes:
        info = _lstat(path)
        return path.read_bytes() if info and stat.S_ISREG(info.st_mode) else b""
    machine = read(root / "etc/machine-id").decode("ascii", "replace").strip()
    return machine if re.fullmatch(r"[0-9a-f]{32}", machine) else "", read(root / "usr/share/limine/BOOTX64.EFI")


def _other_on_esp(top: Path, machine: str, loader: bytes) -> str:
    """Another system may have this as its /boot without formatting it: then
    its kernels are here."""
    for name in _names(top):
        if not (name.lower() in ESP_NAMES or name.lower().startswith(("limine.conf", ".limine.conf"))
                or (machine and name.lower() == machine)):
            return name
    for name in _names(top / "EFI"):
        if name.lower() not in EFI_FOLDERS:
            return f"EFI/{name}"
    for name in _names(top / "EFI/Linux"):
        if not (machine and name.lower().startswith(machine)):
            return f"EFI/Linux/{name}"
    for name in _names(top / "EFI/BOOT"):
        # Empty: the copy was cut off.
        if name.lower() != "bootx64.efi" or (top / "EFI/BOOT" / name).read_bytes() not in (b"", loader):
            return f"EFI/BOOT/{name}"
    return ""


def _other_on_recovery(top: Path) -> str:
    return next((n for n in _names(top) if n not in (
        "lost+found", "versions", "current", "installation.json", "installation.json.new")), "")


INSTALL_LOG = "mudos-install.log"
# The last line of a log kept from an install that failed (the installer's
# keep_failed_log). Any other log is a finished install's: it was only ever
# left there last of all.
INSTALL_FAILED = "install did not finish"


def _log_of_finished_install(log: Path) -> bool:
    """Whether the installer's log on a drive says it finished. Only a log
    that ends by saying otherwise does not; OSError when it can't be read."""
    with _open_regular(log) as fh:
        fh.seek(max(0, os.fstat(fh.fileno()).st_size - 4096))
        lines = fh.read().decode("utf-8", "replace").split("\n")
    last = next((ln for ln in reversed(lines) if ln.strip()), "")
    return not last.rstrip().endswith(INSTALL_FAILED)


def _install_log_or_journal(top: Path) -> str:
    """Markers left by a finished or booted Mudos install inside @log."""
    logs = _names(top / "@log")
    if INSTALL_LOG in logs and _log_of_finished_install(top / "@log" / INSTALL_LOG):
        return "a finished Mudos install"
    if "journal" in logs and any(
        name.endswith(".journal")
        for machine in _names(top / "@log/journal")
        for name in _names(top / "@log/journal" / machine)
    ):
        return "a Mudos that was started"
    return ""


def _open_regular(path: Path):
    """Open path for reading without following symlinks."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        return os.fdopen(fd, "rb")
    except Exception:
        os.close(fd)
        raise


def _is_readable_regular(path: Path) -> bool:
    """True only if path is a regular file (never a symlink/device) and can be read."""
    info = _lstat(path)
    if info is None or not stat.S_ISREG(info.st_mode):
        return False
    with _open_regular(path) as fh:
        fh.read(1)
    return True


def _matches_exact_file(path: Path, expected: Path) -> bool:
    """True only if both paths are regular files with identical byte contents."""
    hinfo = _lstat(path)
    sinfo = _lstat(expected)
    if hinfo is None or sinfo is None:
        return False
    if stat.S_IFMT(hinfo.st_mode) != stat.S_IFMT(sinfo.st_mode):
        return False
    if not stat.S_ISREG(hinfo.st_mode):
        return False
    if hinfo.st_size != sinfo.st_size:
        return False
    with _open_regular(path) as hf, _open_regular(expected) as sf:
        while True:
            hc = hf.read(65536)
            sc = sf.read(65536)
            if hc != sc:
                return False
            if not hc:
                return True


def _matches_skel(home_entry: Path, skel_entry: Path) -> bool:
    """True only if home_entry matches skel_entry in type and exact byte content."""
    return _matches_exact_file(home_entry, skel_entry)


def _matches_dev_ssh_keys(entry: Path) -> bool:
    """True only if entry is a regular file matching the live installer's dev SSH keys."""
    if not _is_readable_regular(entry):
        return False
    try:
        ref_info = _lstat(DEV_SSH_KEYS)
        if ref_info is None or not stat.S_ISREG(ref_info.st_mode):
            return False
        with _open_regular(DEV_SSH_KEYS) as ref_fh:
            expected = ref_fh.read()
    except OSError:
        return False
    with _open_regular(entry) as entry_fh:
        actual = entry_fh.read(len(expected) + 1)
    return actual == expected


def _is_installer_flatpak_file(name: str, path: Path, flatpak_hashes: dict[str, str] | None) -> bool:
    """True only for exact regular files matching the installer's recorded SHA-256."""
    if name not in HOME_WRITTEN_FLATPAK and not HOME_WRITTEN_FLATPAK_RE.fullmatch(name):
        return False
    if not _is_readable_regular(path):
        return False
    if flatpak_hashes is None or name not in flatpak_hashes:
        return False
    return _sha256_file(path) == flatpak_hashes[name]


def _other_on_system_dirs(top: Path) -> str:
    """Unexpected entries or entry types placed under /opt, /usr/local, or /var/lib."""
    opt_dir = top / "@/opt"
    for name in _names(opt_dir):
        entry = opt_dir / name
        info = _lstat(entry)
        if name not in OPT_ENTRIES or info is None or not stat.S_ISDIR(info.st_mode):
            return f"opt/{name}"
    local_dir = top / "@/usr/local"
    for name in _names(local_dir):
        if name not in USR_LOCAL_FOLDERS:
            return f"usr/local/{name}"
        entry = local_dir / name
        info = _lstat(entry)
        if info is None:
            return f"usr/local/{name}"
        if name == "man":
            if stat.S_ISLNK(info.st_mode):
                if os.readlink(entry) != "share/man":
                    return "usr/local/man"
                continue
            if not stat.S_ISDIR(info.st_mode):
                return "usr/local/man"
            for other in _files(entry):
                return f"usr/local/man/{other}" if other else "usr/local/man"
            continue
        if not stat.S_ISDIR(info.st_mode):
            return f"usr/local/{name}"
        if name == "bin":
            for other in _files(entry):
                finfo = _lstat(entry / other) if other else None
                if other not in USR_LOCAL_BIN or finfo is None or not stat.S_ISREG(finfo.st_mode):
                    return f"usr/local/bin/{other}" if other else "usr/local/bin"
        else:
            for other in _files(entry):
                return f"usr/local/{name}/{other}" if other else f"usr/local/{name}"
    var_lib = top / "@/var/lib"
    for name in _names(var_lib):
        entry = var_lib / name
        info = _lstat(entry)
        if info is None:
            return f"var/lib/{name}"
        if name in VAR_LIB_FILES:
            if not stat.S_ISREG(info.st_mode):
                return f"var/lib/{name}"
        elif name in VAR_LIB_DIRS:
            if not stat.S_ISDIR(info.st_mode):
                return f"var/lib/{name}"
            if name in VAR_LIB_EMPTY_DIRS:
                for other in _files(entry):
                    return f"var/lib/{name}/{other}" if other else f"var/lib/{name}"
        else:
            return f"var/lib/{name}"
    return ""


def _other_on_root(top: Path, *, flatpak_hashes: dict[str, str] | None = None) -> str:
    for folder, known in ((top, SUBVOLUMES), (top / "@", ROOT_FOLDERS), (top / "@home", {CONSOLE_USER})):
        if other := next((n for n in _names(folder) if n not in known), ""):
            return other
    for name in ("mnt", "srv", "home"):         # empty but for the packages' own folders
        for other in _files(top / "@" / name):
            return f"{name}/{other}"
    if other := _other_on_system_dirs(top):
        return other
    root_dir = top / "@/root"
    if other := next((n for n in _names(root_dir) if n != ".ssh"), ""):
        return f"root/{other}"
    for name in _files(root_dir):
        if name not in ROOT_WRITTEN or not _matches_dev_ssh_keys(root_dir / name):
            return f"root/{name}" if name else "root"
    if found := _install_log_or_journal(top):
        return found
    if _was_started(top):
        return "a Mudos that was started"       # even before it wrote a file there
    skel = top / "@/etc/skel"
    home_dir = top / "@home" / CONSOLE_USER
    for name in _files(home_dir):
        if not name:
            return "home"
        if name in HOME_WRITTEN_SSH:
            if not _matches_dev_ssh_keys(home_dir / name):
                return f"home/{name}"
            continue
        if name in HOME_WRITTEN_FLATPAK or HOME_WRITTEN_FLATPAK_RE.fullmatch(name):
            if not _is_installer_flatpak_file(name, home_dir / name, flatpak_hashes):
                return f"home/{name}"
            continue
        if not _matches_skel(home_dir / name, skel / name):
            return f"home/{name}"
    return ""


def the_unfinished(info: DiskInfo, sh: Shell) -> Unfinished:
    """The unfinished install to go on with, or why there is none."""
    found = marked_unfinished(info, sh)
    if found is None:
        raise PlanError("There is no unfinished Mudos install on this drive.")
    if used_since(found, sh):
        raise PlanError(why_used(info, found, sh))
    return found


def remove_unfinished(disk: str, sh: Shell, *, expect: list[str] | None = None) -> list[str]:
    """Delete the unfinished install's partitions and nothing else, the marker
    last: a power cut in the middle leaves it recognised. Returns the paths."""
    found = the_unfinished(inspect(disk, sh), sh)
    if expect is not None and found.guids != expect:
        raise PlanError("The unfinished Mudos install was not found as it was. Nothing was changed.")
    for p in found.owned:
        delete_partition(disk, p, sh)
    sh.settle(disk)
    return [p.path for p in found.owned]


def delete_partition(disk: str, p: Partition, sh: Shell) -> None:
    # The number must still name the same partition, or nothing is written.
    if sh.out(["sfdisk", "--part-uuid", disk, str(p.number)]).strip().lower() != p.partuuid:
        raise PlanError(f"Partition {p.number} on {disk} is not {p.path}; it was not removed.")
    sh.run(["sgdisk", "-d", str(p.number), disk])


def finish(plan: Plan, sh: Shell) -> None:
    """The install is complete: its marker goes, and it is a Mudos like any other."""
    if plan.mode != "alongside" or plan.marker is None:
        return
    marker = next((p for p in inspect(plan.disk, sh).partitions
                   if p.partlabel == MARKER_LABEL and p.partuuid in plan.created), None)
    if marker:
        delete_partition(plan.disk, marker, sh)
        sh.settle(plan.disk)


def suggest(info: DiskInfo, sh: Shell) -> dict:
    """What the Installation Mode screen offers for this drive."""
    has_existing = bool(info.partitions) or info.table == "gpt"
    out: dict = {"disk": info.path, "size_gib": gib(info.size), "table": info.table,
                 "partitions": [asdict(p) for p in info.partitions],
                 "largest_free_gib": gib(info.largest_free.size) if info.largest_free else 0,
                 "show_alongside": has_existing, "alongside": None, "reason": "", "candidates": [],
                 "unfinished": None}
    if not has_existing:
        return out
    if found := find_unfinished(info, sh):
        out["unfinished"] = {"size_gib": gib(found.end - found.start), "can_continue": sh.is_uefi(),
                             "partitions": [p.describe() for p in found.owned]}
        out["reason"] = UNFINISHED
        return out
    left = marked_unfinished(info, sh)
    reason = why_used(info, left, sh) if left else alongside_blocker(info, sh)
    if reason:
        out["reason"] = reason
        return out
    big = info.largest_free
    if big and big.size >= ALONGSIDE_MIN_GIB * GiB:
        out["alongside"] = {"strategy": "free", "size_gib": big.size // GiB,
                            "recovery": big.size >= RECOVERY_SLICE_GIB * GiB}
        return out
    cands = [probe_candidate(p, info, sh) for p in info.partitions]
    out["candidates"] = [c.to_json() for c in cands]
    best = max((c for c in cands if c.eligible), key=lambda c: c.max_give, default=None)
    if best is None:
        why = "; ".join(f"{c.partition.path}: {c.reason}" for c in cands if c.reason) or "no partition can be shrunk"
        out["reason"] = (f"There is not {ALONGSIDE_MIN_GIB} GiB of free space and no partition can be shrunk "
                         f"safely ({why}). Free up space from the other system first, or erase the drive.")
        return out
    top = best.max_give // GiB
    presets = [p for p in PRESETS_GIB if p <= top]
    if top not in presets:
        presets.append(top)
    out["alongside"] = {"strategy": "shrink", "partition": best.partition.path, "fstype": best.partition.fstype,
                        "min_gib": ALONGSIDE_MIN_GIB, "max_gib": top, "presets": presets,
                        "default_gib": min(128, top)}
    return out


UNFINISHED = "An earlier Mudos install on this drive did not finish. Continue it, or remove it first."


REUSED = ("An earlier Mudos install on this drive did not finish, and its partitions have been used for something else "
          "since. Mudos leaves them as they are. If you do not need what is on them, remove them with your own "
          "partition tool, then try again.")


def finished_install(info: DiskInfo, sh: Shell) -> bool | None:
    """Whether the Mudos on this drive was installed to the end: the installer
    leaves its log there last of all (a failed one's says so), and one that was started has journals or
    the player's folder. False only if all of it could be looked at: None for
    a damaged or encrypted one, which may hold games and saves. (Path.exists
    and glob hide read errors; listdir does not.)"""
    roots = [p for p in info.partitions if p.partlabel == ROOT_LABEL]
    if not roots or any(p.fstype != "btrfs" for p in roots):
        return None
    try:
        for root in roots:
            with sh.mounted(root.path, "ro,rescue=nologreplay,subvolid=5") as top:
                logs = os.listdir(top / "@log")
                if INSTALL_LOG in logs and _log_of_finished_install(top / "@log" / INSTALL_LOG):
                    return True
                journal = top / "@log/journal"
                if "journal" in logs and any(name.endswith(".journal") for machine in os.listdir(journal)
                                             for name in os.listdir(journal / machine)):
                    return True
                os.listdir(top / "@home")
                if _was_started(top):
                    return True
    except (OSError, subprocess.SubprocessError):
        return None
    return False


def mudos_there(finished: bool | None) -> str:
    return (("This drive already has Mudos on it. Start it from the PC's boot menu to use it. " if finished else
             "This drive may hold a Mudos with games and saves. Try to start it from the PC's boot menu first. ")
            + "Erasing the drive deletes it, its games and saves, and every other system on the drive.")


def why_used(info: DiskInfo, found: Unfinished, sh: Shell) -> str:
    """Why an install with its marker is neither continued nor removed: a
    Mudos that works after all (the power went in the last second), something
    else in its place, or one that can't be read."""
    finished = finished_install(info, sh)
    try:
        reason = _used_since(found, sh)
    except (OSError, subprocess.SubprocessError):
        return mudos_there(finished or None)
    other = any(p.partlabel == ROOT_LABEL and p.fstype in ("ext4", "xfs", "f2fs", "ntfs", "vfat", "exfat", "swap")
                for p in info.partitions)
    if other:
        return REUSED
    if finished is not False:
        return mudos_there(finished)
    if reason and any(p.partlabel == ROOT_LABEL and p.fstype == "btrfs"
                      and p.uuid and p.uuid.lower() == found.filesystems.get(ROOT_LABEL, "").lower()
                      and reason.startswith(f"{p.path} holds ")
                      for p in found.parts):
        return f"{mudos_there(finished)} ({reason}.)"
    return REUSED if reason else mudos_there(finished)


def _root_has_other_files(info: DiskInfo, sh: Shell) -> bool:
    """Whether any MUDOS-ROOT partition holds unexpected/player files, or cannot be checked."""
    roots = [p for p in info.partitions if p.partlabel == ROOT_LABEL]
    if not roots or any(p.fstype != "btrfs" for p in roots):
        return True
    try:
        for root in roots:
            with sh.mounted(root.path, "ro,rescue=nologreplay,subvolid=5") as top:
                if _other_on_root(top):
                    return True
    except (OSError, subprocess.SubprocessError):
        return True
    return False


def alongside_blocker(info: DiskInfo, sh: Shell) -> str:
    if not sh.is_uefi():
        return "Installing alongside another system needs the installer to be started in UEFI mode."
    if info.table != "gpt":
        return "Installing alongside another system needs a GPT drive; this one uses " + (
            "an MBR (DOS) partition table." if info.table == "msdos" else f"'{info.table}'.")
    if any(p.partlabel in (*MUDOS_LABELS, MARKER_LABEL) for p in info.partitions):
        # Never "delete them and try again": it may be a working Mudos.
        finished = finished_install(info, sh)
        if finished is False and not _root_has_other_files(info, sh):
            return ("An earlier Mudos install on this drive did not finish. Erase the drive to start again. "
                    "That deletes everything on it: every other system, games and saves too.")
        return mudos_there(finished)
    if any(p.mounted for p in info.partitions):
        return "A partition on this drive is in use."
    return ""


def plan_erase(info: DiskInfo) -> Plan:
    return Plan(info.path, "erase", "erase", info.sector, info.size, True)


def plan_alongside(info: DiskInfo, sh: Shell, *, size_gib: int | None = None, shrink: str | None = None,
                   resume: bool = False) -> Plan:
    if resume:
        return plan_resume(info, sh, the_unfinished(info, sh))
    if find_unfinished(info, sh):
        raise PlanError(UNFINISHED)
    if left := marked_unfinished(info, sh):
        raise PlanError(why_used(info, left, sh))
    if reason := alongside_blocker(info, sh):
        raise PlanError(reason)
    if size_gib is not None and size_gib < ALONGSIDE_MIN_GIB:
        raise PlanError(f"Mudos needs at least {ALONGSIDE_MIN_GIB} GiB.")
    plan = Plan(info.path, "alongside", "shrink" if shrink else "free", info.sector)
    plan.keep = list(info.partitions)
    if not shrink:
        big = info.largest_free
        if not big or big.size < ALONGSIDE_MIN_GIB * GiB:
            raise PlanError(f"There is no {ALONGSIDE_MIN_GIB} GiB block of free space on {info.path}.")
        size = big.size if size_gib is None else size_gib * GiB
        if size > big.size:
            raise PlanError(f"Only {big.size // GiB} GiB of free space is available.")
        start, end = big.start, big.start + size
    else:
        if size_gib is None:
            raise PlanError("Choose how much space to give Mudos.")
        part = next((p for p in info.partitions if Path(p.path).resolve() == Path(shrink).resolve()
                     or p.path == shrink), None)
        if part is None:
            raise PlanError(f"{shrink} is not a partition on {info.path}.")
        cand = probe_candidate(part, info, sh)
        if cand.reason:
            raise PlanError(f"{part.path} cannot be shrunk: {cand.reason}.")
        if size_gib * GiB > cand.max_give:
            raise PlanError(f"At most {cand.max_give // GiB} GiB can be freed from {part.path} "
                            f"(it keeps {KEEP_FREE_GIB} GiB free).")
        give = size_gib * GiB
        take = max(0, give - align_down(cand.following_free))
        new_size = align_down(part.size - take)
        fs_target = new_size - FS_MARGIN
        if fs_target < max(cand.used, cand.min_fs) + KEEP_FREE_GIB * GiB:
            raise PlanError(f"{part.path} must keep {KEEP_FREE_GIB} GiB free.")
        plan.shrink = ShrinkStep(part, new_size, fs_target, cand.devid)
        start = align_up(part.start + new_size)
        end = start + give
    fill_slice(plan, start, end)
    check_no_overlap(plan, info)
    return plan


def fill_slice(plan: Plan, start: int, end: int) -> None:
    plan.slice_size = end - start
    plan.recovery = plan.slice_size >= RECOVERY_SLICE_GIB * GiB
    plan.create = layout(start, end - MiB, ALONGSIDE_ESP_GIB, plan.recovery)
    plan.marker = NewPartition(MARKER_LABEL, LINUX_TYPE, plan.create[-1].end, plan.create[-1].end + MiB)


def plan_resume(info: DiskInfo, sh: Shell, found: Unfinished) -> Plan:
    """The unfinished install again, in exactly the space it had."""
    others = [p for p in info.partitions if p.partuuid not in found.guids]
    rest = replace(info, partitions=others)
    if reason := alongside_blocker(rest, sh):
        raise PlanError(reason)
    plan = Plan(info.path, "alongside", "free", info.sector, keep=others, replaces=found.guids)
    fill_slice(plan, found.start, found.end)
    check_no_overlap(plan, rest)
    return plan


def check_no_overlap(plan: Plan, info: DiskInfo) -> None:
    for new in [*plan.create, *([plan.marker] if plan.marker else [])]:
        if new.start < MiB or new.end > info.size - MiB:
            raise PlanError("A new partition would fall outside the drive.")
        for p in info.partitions:
            end = p.start + plan.shrink.new_size if plan.shrink and p.path == plan.shrink.partition.path else p.end
            if new.start < end and p.start < new.end:
                raise PlanError(f"A new partition would overlap {p.path}.")


# ---- Applying ------------------------------------------------------------

def fingerprint(parts: list[Partition]) -> list[tuple]:
    return [(p.partuuid, p.start, p.size, p.fstype, p.uuid) for p in parts]


def layout_id(info: DiskInfo) -> str:
    """One value for the partitions and file systems a plan was shown for."""
    seen = [info.size, info.table, [(p.number, p.partlabel, *part) for p, part in
                                    zip(info.partitions, fingerprint(info.partitions))]]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()


def shrink_filesystem(step: ShrinkStep, sh: Shell) -> None:
    """Shrink the filesystem only; the partition entry is changed afterwards."""
    p, target = step.partition, step.fs_size
    if target % MiB:
        raise PlanError("Internal error: unaligned filesystem size.")
    if p.fstype == "btrfs":
        with sh.mounted(p.path, "rw,noatime") as mnt:
            sh.run(["btrfs", "filesystem", "resize", f"{step.devid}:{target}", str(mnt)])
    elif p.fstype == "ext4":
        sh.run(["e2fsck", "-f", "-p", p.path], ok=(0, 1))
        sh.run(["resize2fs", p.path, f"{target // MiB}M"])
        sh.run(["e2fsck", "-f", "-n", p.path])
    elif p.fstype == "ntfs":
        sh.run(["ntfsresize", "--no-action", "--size", str(target), p.path])
        sh.run(["ntfsresize", "--force", "--size", str(target), p.path])
    else:
        raise PlanError(f"{p.fstype} cannot be shrunk.")
    actual = fs_size(p, sh)
    if actual > step.new_size - MiB:
        raise PlanError(f"{p.path} is still {actual} bytes; its partition was left unchanged.")


def shrink_partition(disk: str, step: ShrinkStep, sector: int, sh: Shell) -> None:
    """Change only the size of the partition entry: start, type, PARTUUID and name stay."""
    sectors = step.new_size // sector
    number = str(step.partition.number)
    # The number must still name the same partition, or nothing is written.
    on_disk = sh.out(["sfdisk", "--part-uuid", disk, number]).strip().lower()
    if not on_disk or on_disk != step.partition.partuuid.lower():
        raise PlanError(f"Partition {number} on {disk} is not {step.partition.path}; nothing was changed.")
    if step.new_size % sector or step.new_size >= step.partition.size:
        raise PlanError("Internal error: the new partition size is invalid.")
    sh.run(["sfdisk", "--no-reread", "--no-tell-kernel", "-N", str(step.partition.number), disk],
           input_text=f", {sectors}\n")


def apply(plan: Plan, sh: Shell, *, expect: list[tuple] | None = None) -> dict[str, str]:
    """Create the Mudos partitions; return {label: device}. Formatting is the caller's."""
    if plan.mode == "erase":
        return _apply_erase(plan, sh)
    if plan.mode != "alongside":
        raise PlanError("Unknown installation mode.")
    if plan.replaces:
        rest = [p for p in inspect(plan.disk, sh).partitions if p.partuuid not in plan.replaces]
        if fingerprint(plan.keep) != fingerprint(rest):
            raise PlanError("The drive changed since the plan was made. Nothing was changed.")
        remove_unfinished(plan.disk, sh, expect=plan.replaces)
    info = inspect(plan.disk, sh)
    before = fingerprint(info.partitions)
    if expect is not None and before != expect:
        raise PlanError("The drive changed since it was inspected. Inspect it again.")
    if fingerprint(plan.keep) != before:
        raise PlanError("The drive changed since the plan was made.")
    if plan.shrink:
        shrink_filesystem(plan.shrink, sh)
        shrink_partition(plan.disk, plan.shrink, plan.sector, sh)
        sh.settle(plan.disk)
        after = inspect(plan.disk, sh)
        moved = next((p for p in after.partitions if p.partuuid == plan.shrink.partition.partuuid), None)
        if (moved is None or moved.start != plan.shrink.partition.start or moved.size != plan.shrink.new_size
                or fs_size(moved, sh) > moved.size):
            raise PlanError("The shrunk partition does not match the plan; stopping before creating anything.")
        info = after
    todo = [*([plan.marker] if plan.marker else []), *plan.create]
    guids = {new.label: str(uuidlib.uuid4()) for new in todo}
    if plan.marker:
        plan.filesystems = {new.label: new_fs_uuid(new.label) for new in plan.create}
        # The record first, into the free space its partition is then made
        # over: there is never a new partition without it.
        if not any(s.start <= plan.marker.start and plan.marker.end <= s.end for s in info.free):
            raise PlanError("The space for Mudos is not free any more.")
        sh.write_bytes(plan.disk, plan.marker.start, marker_block({
            "start": plan.create[0].start, "end": plan.marker.end,
            "partitions": [[new.label, guids[new.label], new.start, new.size] for new in todo],
            "filesystems": plan.filesystems}))
        # Nothing an earlier partition left at these places shows through the
        # new ones: until they are formatted they are blank (used_since).
        for new in plan.create:
            sh.write_bytes(plan.disk, new.start, bytes(MiB))
    created: dict[str, str] = {}
    for new in todo:
        guid = guids[new.label]
        first = new.start // plan.sector
        last = new.end // plan.sector - 1
        plan.created.append(guid)
        sh.run(["sgdisk", "-n", f"0:{first}:{last}", "-t", f"0:{new.typecode}",
                "-c", f"0:{new.label}", "-u", f"0:{guid}", plan.disk])
        if new is not plan.marker:
            created[new.label] = guid
    sh.settle(plan.disk)
    devices = resolve(plan.disk, created, sh)
    final = inspect(plan.disk, sh)
    keep = {p.partuuid: (p.start, plan.shrink.new_size if plan.shrink and p.partuuid == plan.shrink.partition.partuuid
                         else p.size) for p in plan.keep}
    for p in final.partitions:
        if p.partuuid in keep and keep.pop(p.partuuid) != (p.start, p.size):
            raise PlanError(f"{p.path} changed unexpectedly.")
    if keep:
        raise PlanError("An existing partition is missing after partitioning.")
    return devices


def new_fs_uuid(label: str) -> str:
    if FS_TYPES[label] == "vfat":
        number = uuidlib.uuid4().hex[:8].upper()
        return f"{number[:4]}-{number[4:]}"
    return str(uuidlib.uuid4())


def remove_created(plan: Plan, sh: Shell) -> list[str]:
    """After a failed "install alongside": delete the partitions this run
    created (found by their PARTUUIDs), so a retry is not blocked by "this
    drive already has Mudos partitions" and Erase (which wipes the other
    system) is not the only way on (v1 review P1-10). Nothing else on the
    drive is touched; a shrunk partition stays its new size (free space
    beside it). Returns the paths removed."""
    if plan.mode != "alongside" or not plan.created or plan.committed:
        return []
    wanted = {g.lower() for g in plan.created}
    keep = {p.partuuid.lower() for p in plan.keep}
    info = inspect(plan.disk, sh)
    removed = []
    ours = [p for p in info.partitions if p.partuuid.lower() in wanted and p.partuuid.lower() not in keep
            and p.partlabel in (*MUDOS_LABELS, MARKER_LABEL)]
    if busy := [p.path for p in ours if p.mounted]:
        # All of them stay, with the marker: the next try can then continue or
        # remove them. Without it they would only be in the way for ever.
        raise PlanError(f"{', '.join(busy)} is still in use.")
    # The marker last: cut off in the middle, the rest is still recognised.
    for p in sorted(ours, key=lambda p: (p.partlabel == MARKER_LABEL, -p.number)):
        sh.run(["sgdisk", "-d", str(p.number), plan.disk])
        removed.append(p.path)
    if removed:
        sh.settle(plan.disk)
    plan.created.clear()
    return removed


def disk_identity(disk: str, sh: Shell) -> tuple[int, str]:
    """(size in bytes, serial number) of a whole disk, as lsblk sees it now."""
    devs = json.loads(sh.out(["lsblk", "-J", "-b", "-d", "-o", "PATH,SIZE,SERIAL", disk])).get("blockdevices") or []
    dev = devs[0] if devs else {}
    return int(dev.get("size") or 0), str(dev.get("serial") or "").strip()


def _apply_erase(plan: Plan, sh: Shell) -> dict[str, str]:
    disk = plan.disk
    # The disk chosen, not whatever now has its name after a hotplug (P2-14).
    size, serial = disk_identity(disk, sh)
    if (plan.slice_size and size != plan.slice_size) or (plan.serial is not None and serial != plan.serial):
        raise PlanError(f"{disk} is not the drive you chose (was a drive plugged in or out?). "
                        "Nothing was changed: choose the drive again.")
    sh.run(["wipefs", "-af", disk])
    sh.run(["sgdisk", "--zap-all", disk])
    ids = {label: str(uuidlib.uuid4()) for label in MUDOS_LABELS}
    # Same places and numbers as before: ESP (1), root (2), recovery at the end (3).
    sh.run(["sgdisk", "-n", f"0:0:+{ERASE_ESP_GIB}G", "-t", f"0:{ESP_TYPE}", "-c", f"0:{ESP_LABEL}",
            "-u", f"0:{ids[ESP_LABEL]}", disk])
    sh.run(["sgdisk", "-n", f"0:0:-{RECOVERY_GIB}G", "-t", f"0:{LINUX_TYPE}", "-c", f"0:{ROOT_LABEL}",
            "-u", f"0:{ids[ROOT_LABEL]}", disk])
    sh.run(["sgdisk", "-n", "0:0:0", "-t", f"0:{LINUX_TYPE}", "-c", f"0:{RECOVERY_LABEL}",
            "-u", f"0:{ids[RECOVERY_LABEL]}", disk])
    sh.settle(disk)
    return resolve(disk, ids, sh)


def resolve(disk: str, ids: dict[str, str], sh: Shell, tries: int = 10) -> dict[str, str]:
    """Find each new partition by its PARTUUID and check its PARTLABEL."""
    for attempt in range(tries):
        info = inspect(disk, sh)
        by_id = {p.partuuid: p for p in info.partitions}
        found = {label: by_id.get(guid.lower()) for label, guid in ids.items()}
        if all(found.values()):
            for label, p in found.items():
                if p.partlabel != label:
                    raise PlanError(f"{p.path} has label {p.partlabel!r}, expected {label}.")
            return {label: p.path for label, p in found.items()}
        if attempt + 1 < tries:
            time.sleep(1)
            sh.settle(disk)
    raise PlanError("The new Mudos partitions did not appear.")


# ---- UEFI boot entry -------------------------------------------------------

def register_boot_entry(disk: str, esp: Partition, sh: Shell, *, label: str = BOOT_LABEL,
                        loader: str = LIMINE_LOADER) -> str:
    """Add Mudos to the firmware boot menu, first in BootOrder; leave every other entry."""
    def find(rows: str) -> str | None:
        for line in rows.splitlines():
            m = re.match(r"Boot([0-9A-Fa-f]{4})\*?\s", line)
            if m and esp.partuuid.lower() in line.lower() and loader.lower() in line.lower().replace("/", "\\"):
                return m[1]
        return None

    before = sh.out(["efibootmgr", "--verbose"])
    entry = find(before)
    if entry is None:
        sh.run(["efibootmgr", "--create-only", "--disk", disk, "--part", str(esp.number),
                "--label", label, "--loader", loader, "--unicode"])
        entry = find(sh.out(["efibootmgr", "--verbose"]))
        if entry is None:
            raise PlanError("The firmware did not register the Mudos boot entry.")
    order_line = next((ln for ln in sh.out(["efibootmgr"]).splitlines() if ln.startswith("BootOrder:")), "")
    order = [x for x in order_line.partition(":")[2].strip().split(",") if x]
    order = [entry] + [x for x in order if x.upper() != entry.upper()]
    sh.run(["efibootmgr", "--bootorder", ",".join(order)])
    return entry


def partition_by_uuid(disk: str, partuuid: str, sh: Shell) -> Partition:
    p = next((p for p in inspect(disk, sh).partitions if p.partuuid == partuuid.lower()), None)
    if p is None:
        raise PlanError(f"No partition with PARTUUID {partuuid}.")
    return p
