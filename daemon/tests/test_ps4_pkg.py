"""Tests for PS4 .pkg inspection/unpacking (Orbis) and RomM/port sharing."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import ps4_pkg
from mudosd.providers.base import ProviderError
from mudosd.providers.emulation import System
from mudosd.providers.ports import PortsProvider
from mudosd.providers.romm import COMPLETE, RommProvider


class FakeJob:
    def __init__(self):
        self.updates = []

    def update(self, *, force=False, **fields):
        self.updates.append(fields)

    def run_token(self):
        return 1

    def check_stop(self, token):
        pass


class FakeDb:
    def __init__(self, games=None, port_games=None):
        self._games = dict(games or {})
        self._port_games = list(port_games or [])
        self.updated = {}

    def game(self, game_id):
        return self._games.get(game_id)

    def games(self, provider):
        if provider == "ports":
            return list(self._port_games)
        return []

    def update_game(self, game_id, **fields):
        self.updated[game_id] = fields
        if game_id in self._games:
            self._games[game_id].update(fields)


def _write_stub_orbis(directory: Path) -> Path:
    script = directory / "stub_orbis.py"
    log_file = directory / "orbis_calls.jsonl"
    script.write_text(
        f"""#!/usr/bin/env python3
import json, pathlib, sys
args = sys.argv[1:]
with open({str(log_file)!r}, "a") as fh:
    fh.write(json.dumps(args) + "\\n")
cmd = args[0]
if cmd == "info":
    pkg = pathlib.Path(args[1])
    name = pkg.name.lower()
    if "retail" in name:
        print(json.dumps({{"metadata": {{"content_id": "UP0001-CUSA99999_00-RETAIL"}}, "warnings": ["missing key for PFS"]}}))
        sys.exit(3)
    if "bad" in name:
        print("corrupt package", file=sys.stderr)
        sys.exit(1)
    if "upd" in name or "update" in name or "patch" in name:
        ver = "01.02" if "102" in name else "01.01"
        print(json.dumps({{
            "metadata": {{"content_id": "UP0001-CUSA12345_00-TESTGAME", "content_type_name": "Patch"}},
            "application": {{"title_id": "CUSA12345", "category": "gp", "app_version": ver}},
        }}))
    else:
        print(json.dumps({{
            "metadata": {{"content_id": "UP0001-CUSA12345_00-TESTGAME", "content_type_name": "Game Data"}},
            "application": {{"title_id": "CUSA12345", "category": "gd", "app_version": "01.00"}},
        }}))
    sys.exit(0)
elif cmd == "extract":
    pkg = pathlib.Path(args[1])
    out = pathlib.Path(args[args.index("--output") + 1])
    if "fail_extract" in pkg.name.lower():
        print("missing passcode for entry", file=sys.stderr)
        sys.exit(3)
    if "skip_license" in pkg.name.lower():
        out.mkdir(parents=True, exist_ok=True)
        (out / "eboot.bin").write_bytes(b"BASE")
        (out / "sce_sys").mkdir(exist_ok=True)
        (out / "sce_sys/param.sfo").write_bytes(b"SFO-1.00")
        print("warning: skipped sce_sys/license.info: no decryption key for slot 2", file=sys.stderr)
        print("Incomplete: 21 files extracted; 1 entries skipped.", file=sys.stderr)
        sys.exit(3)
    if "skip_asset" in pkg.name.lower():
        out.mkdir(parents=True, exist_ok=True)
        (out / "eboot.bin").write_bytes(b"BASE")
        print("warning: skipped archives/data.pak: corrupt block", file=sys.stderr)
        sys.exit(3)
    if "noeboot" in pkg.name.lower():
        out.mkdir(parents=True, exist_ok=True)
        (out / "README.txt").write_text("no binary")
        sys.exit(0)
    out.mkdir(parents=True, exist_ok=True)
    (out / "eboot.bin").write_bytes(b"BASE")
    (out / "sce_sys").mkdir(exist_ok=True)
    (out / "sce_sys/param.sfo").write_bytes(b"SFO-1.00")
    sys.exit(0)
elif cmd == "install":
    pkg = pathlib.Path(args[1])
    base = pathlib.Path(args[args.index("--base") + 1])
    ver = "01.02" if "102" in pkg.name.lower() else "01.01"
    (base / "eboot.bin").write_bytes(f"PATCH-{{ver}}".encode())
    (base / f"patch_{{ver}}.txt").write_text(ver)
    rb = base.parent / f".{{base.name}}.orbis-install"
    rb.mkdir(exist_ok=True)
    (rb / "orig").write_bytes(b"old")
    sys.exit(0)
sys.exit(2)
"""
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


class Ps4PkgTest(unittest.TestCase):
    def test_orbis_pin_and_appimage_check(self):
        self.assertEqual(ps4_pkg.ORBIS_VERSION, "0.6.0")
        self.assertIn("Antti/orbis/releases/download/v0.6.0", ps4_pkg.ORBIS_URL)
        self.assertEqual(len(ps4_pkg.ORBIS_SHA256), 64)
        with tempfile.TemporaryDirectory() as d:
            good = Path(d) / "orbis.AppImage"
            data = b"\x7fELF\x02\x01\x01\x00AI\x02\x00" + b"x" * 64
            good.write_bytes(data)
            sha = hashlib.sha256(data).hexdigest()
            ps4_pkg._verify_appimage(good, sha)
            with self.assertRaises(ProviderError):
                ps4_pkg._verify_appimage(good, "0" * 64)
            bad = Path(d) / "not_appimage"
            bad.write_bytes(b"#!/bin/sh\necho hi\n")
            with self.assertRaises(ProviderError):
                ps4_pkg._verify_appimage(bad, hashlib.sha256(bad.read_bytes()).hexdigest())

    def test_check_free_space_rejects_insufficient_room(self):
        with tempfile.TemporaryDirectory() as d:
            pkg = Path(d) / "game.pkg"
            pkg.write_bytes(b"0" * 1024)
            fake_usage = SimpleNamespace(total=1000, used=900, free=100)
            with (
                mock.patch("mudosd.ps4_pkg.shutil.disk_usage", return_value=fake_usage),
                self.assertRaises(ProviderError) as ctx,
            ):
                ps4_pkg.check_free_space([pkg], Path(d) / "game")
            self.assertIn("Not enough free space", str(ctx.exception))

    def test_unpack_base_and_updates_in_order_and_keeps_originals(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            orbis = _write_stub_orbis(tmp)
            src = tmp / "src"
            src.mkdir()
            base_pkg = src / "game_base.pkg"
            upd102 = src / "game_update_102.pkg"
            upd101 = src / "game_update_101.pkg"
            base_pkg.write_bytes(b"BASEPKG" * 100)
            upd102.write_bytes(b"UPD102")
            upd101.write_bytes(b"UPD101")
            dest = tmp / "out" / "game"
            paths = SimpleNamespace(data=tmp / "data")
            job = FakeJob()

            with mock.patch.dict(os.environ, {"MUDOS_ORBIS_BIN": str(orbis)}), \
                 mock.patch("mudosd.ps4_pkg.check_free_space"):
                got = asyncio.run(ps4_pkg.unpack_pkgs([upd102, base_pkg, upd101], dest, paths, job))

            self.assertEqual(got, dest)
            self.assertEqual((dest / "eboot.bin").read_bytes(), b"PATCH-01.02")
            self.assertTrue((dest / "patch_01.01.txt").is_file())
            self.assertTrue((dest / "patch_01.02.txt").is_file())
            # Originals untouched.
            self.assertTrue(base_pkg.is_file())
            self.assertTrue(upd101.is_file())
            self.assertTrue(upd102.is_file())
            # No leftover staging/rollback/tmp dirs.
            self.assertEqual(sorted(p.name for p in dest.parent.iterdir()), ["game"])
            calls = [json.loads(line) for line in (tmp / "orbis_calls.jsonl").read_text().splitlines()]
            install_calls = [c for c in calls if c[0] == "install"]
            self.assertEqual(len(install_calls), 2)
            self.assertIn("101", install_calls[0][1])
            self.assertIn("102", install_calls[1][1])

    def test_retail_encrypted_pkg_error_and_originals_kept(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            orbis = _write_stub_orbis(tmp)
            pkg = tmp / "game_retail.pkg"
            pkg.write_bytes(b"RETAIL")
            dest = tmp / "out" / "game"
            with (
                mock.patch.dict(os.environ, {"MUDOS_ORBIS_BIN": str(orbis)}),
                mock.patch("mudosd.ps4_pkg.check_free_space"),
                self.assertRaises(ProviderError) as ctx,
            ):
                asyncio.run(ps4_pkg.unpack_pkgs([pkg], dest, SimpleNamespace(data=tmp / "data")))
            self.assertIn("encrypted retail", str(ctx.exception).lower())
            self.assertTrue(pkg.is_file())
            self.assertFalse(dest.exists())

    def test_failed_extract_and_missing_eboot_clean_staging(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            orbis = _write_stub_orbis(tmp)
            for name, needle in (("fail_extract.pkg", "encrypted retail"), ("noeboot.pkg", "eboot.bin")):
                pkg = tmp / name
                pkg.write_bytes(b"DATA")
                dest = tmp / "out" / f"game-{pkg.stem}"
                with (
                    mock.patch.dict(os.environ, {"MUDOS_ORBIS_BIN": str(orbis)}),
                    mock.patch("mudosd.ps4_pkg.check_free_space"),
                    self.assertRaises(ProviderError) as ctx,
                ):
                    asyncio.run(ps4_pkg.unpack_pkgs([pkg], dest, SimpleNamespace(data=tmp / "data")))
                self.assertIn(needle.lower(), str(ctx.exception).lower())
                self.assertTrue(pkg.is_file())
                self.assertFalse(dest.exists())
                if dest.parent.exists():
                    self.assertEqual(list(dest.parent.iterdir()), [])

    def test_nonessential_metadata_skip_succeeds_and_asset_skip_fails(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            orbis = _write_stub_orbis(tmp)
            src = tmp / "src"
            src.mkdir()
            base_pkg = src / "skip_license_base.pkg"
            upd_pkg = src / "game_update_101.pkg"
            bad_pkg = src / "skip_asset_base.pkg"
            base_pkg.write_bytes(b"BASEPKG" * 100)
            upd_pkg.write_bytes(b"UPD101")
            bad_pkg.write_bytes(b"BADPKG")

            dest = tmp / "out" / "game"
            with mock.patch.dict(os.environ, {"MUDOS_ORBIS_BIN": str(orbis)}), \
                 mock.patch("mudosd.ps4_pkg.check_free_space"):
                got = asyncio.run(ps4_pkg.unpack_pkgs([base_pkg, upd_pkg], dest, SimpleNamespace(data=tmp / "data")))
            self.assertEqual(got, dest)
            self.assertEqual((dest / "eboot.bin").read_bytes(), b"PATCH-01.01")
            self.assertTrue((dest / "patch_01.01.txt").is_file())

            bad_dest = tmp / "out" / "bad"
            with (
                mock.patch.dict(os.environ, {"MUDOS_ORBIS_BIN": str(orbis)}),
                mock.patch("mudosd.ps4_pkg.check_free_space"),
                self.assertRaises(ProviderError),
            ):
                asyncio.run(ps4_pkg.unpack_pkgs([bad_pkg], bad_dest, SimpleNamespace(data=tmp / "data")))
            self.assertFalse(bad_dest.exists())
            self.assertEqual(sorted(p.name for p in bad_dest.parent.iterdir()), ["game"])


class RommAndPortPs4SharingTest(unittest.TestCase):
    def _ps4_system(self):
        return System(
            id="ps4", title="PlayStation 4", extensions=[], aliases=[], libretro=None,
            emulator={"launch_extensions": [], "inbox_tree": True, "boot": ["eboot.bin"]},
            firmware_dir="ps4",
        )

    def _make_romm(self, tmp: Path, db: FakeDb):
        romm = object.__new__(RommProvider)
        paths = SimpleNamespace(data=tmp / "data", roms=tmp / "roms", bios=tmp / "bios",
                                install_root=lambda p: tmp / "Games" / p)
        emu = SimpleNamespace(
            system_for=lambda sid: self._ps4_system() if sid == "ps4" else None,
            install=mock.AsyncMock(),
            prefetch_pads=mock.AsyncMock(),
            launch_rom=lambda system, rom, title, gid: {"system": system.id, "rom": str(rom), "title": title},
        )
        romm.ctx = SimpleNamespace(
            paths=paths,
            db=db,
            library=SimpleNamespace(providers={"emulation": emu}, provider=lambda name: emu if name == "emulation" else None),
        )
        romm._check_before = lambda game, system: None
        romm._check_after = lambda game, system, folder: None
        romm._firmware = mock.AsyncMock()
        romm._file_plan = lambda game: None
        romm._folder = lambda sid, rom_id, install_root=None: tmp / "Games/romm" / sid / str(rom_id)
        return romm

    def test_romm_ps4_pkg_install_unpacks_removes_temp_pkg_and_launches_eboot(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            orbis = _write_stub_orbis(tmp)
            db = FakeDb({"romm:42": {"id": "romm:42", "title": "CTR", "provider": "romm", "key": "42"}})
            romm = self._make_romm(tmp, db)

            def fake_download(path, dest, job, sha1=""):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b"PKGDATA")
                return dest

            romm._download = fake_download
            game = {
                "id": "romm:42",
                "title": "CTR",
                "download_size": 7,
                "extra": {"system": "ps4", "rom_id": 42, "platform_id": 1, "fs_name": "ctr.pkg"},
            }
            with mock.patch.dict(os.environ, {"MUDOS_ORBIS_BIN": str(orbis)}), \
                 mock.patch("mudosd.ps4_pkg.check_free_space"):
                asyncio.run(romm.install(game, FakeJob()))

            folder = tmp / "Games/romm/ps4/42"
            self.assertTrue((folder / COMPLETE).is_file())
            self.assertTrue((folder / "game/eboot.bin").is_file())
            self.assertFalse((folder / "ctr.pkg").exists())
            launched = asyncio.run(romm.launch({**game, "install_path": str(folder)}))
            self.assertEqual(launched["rom"], str(folder / "game/eboot.bin"))

            # Port now sees RomM's already-unpacked files and reuses them without re-unpacking.
            installed = romm.installed_files(42)
            self.assertTrue(any(p.name == "eboot.bin" for p in installed))
            ports = object.__new__(PortsProvider)
            ports.ctx = romm.ctx
            port_folder = tmp / "Games/ports/ctr-port"
            with mock.patch("mudosd.ps4_pkg.unpack_pkgs", side_effect=AssertionError("should not unpack")):
                res = asyncio.run(ports._place_or_unpack_ps4(
                    {"name": "CTR Port", "consoles": ["ps4"]},
                    {"id": "game", "kind": "folder", "contains": ["eboot.bin"]},
                    folder / "game", port_folder, FakeJob(), allow_symlink=True,
                ))
            self.assertEqual(Path(res["path"]).name, "eboot.bin")
            self.assertTrue(Path(res["path"]).is_file())

    def test_romm_reuses_port_unpacked_ps4_folder_without_downloading(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            port_dir = tmp / "Games/ports/ctr-port"
            game_dir = port_dir / "mudos-roms/game/game"
            game_dir.mkdir(parents=True)
            (game_dir / "eboot.bin").write_bytes(b"UNPACKED")
            (game_dir / "data.dat").write_bytes(b"DATA")

            db = FakeDb(
                games={"romm:77": {"id": "romm:77", "title": "CTR", "provider": "romm", "key": "77"}},
                port_games=[{"id": "ports:ctr", "install_path": str(port_dir), "extra": {"plays": "romm:77"}}],
            )
            romm = self._make_romm(tmp, db)
            romm._download = mock.Mock(side_effect=AssertionError("should not download"))

            game = {
                "id": "romm:77",
                "title": "CTR",
                "download_size": 999,
                "extra": {"system": "ps4", "rom_id": 77, "platform_id": 1, "fs_name": "ctr.pkg"},
            }
            with mock.patch("mudosd.ps4_pkg.unpack_pkgs", side_effect=AssertionError("should not unpack")):
                asyncio.run(romm.install(game, FakeJob()))

            folder = tmp / "Games/romm/ps4/77"
            self.assertTrue((folder / COMPLETE).is_file())
            self.assertEqual((folder / "game/eboot.bin").read_bytes(), b"UNPACKED")
            romm._download.assert_not_called()

    def test_port_unpacks_ps4_pkg_and_leaves_held_original_intact(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            orbis = _write_stub_orbis(tmp)
            held = tmp / "held/game_base.pkg"
            held.parent.mkdir(parents=True)
            held.write_bytes(b"PKG")
            ports = object.__new__(PortsProvider)
            ports.ctx = SimpleNamespace(paths=SimpleNamespace(data=tmp / "data"))
            port_folder = tmp / "Games/ports/ctr-port"
            with mock.patch.dict(os.environ, {"MUDOS_ORBIS_BIN": str(orbis)}), \
                 mock.patch("mudosd.ps4_pkg.check_free_space"):
                res = asyncio.run(ports._place_or_unpack_ps4(
                    {"name": "CTR Port", "consoles": ["ps4"]},
                    {"id": "game", "kind": "folder", "contains": ["eboot.bin"]},
                    held, port_folder, FakeJob(), allow_symlink=True,
                ))
            self.assertEqual(Path(res["path"]), port_folder / "mudos-roms/game/game/eboot.bin")
            self.assertTrue(Path(res["path"]).is_file())
            self.assertTrue(held.is_file())


if __name__ == "__main__":
    unittest.main()
