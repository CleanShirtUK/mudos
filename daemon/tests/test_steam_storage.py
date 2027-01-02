"""Steam orphan cleanup on failed/cancelled install, uninstall cleanup, and move_game."""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.base import ProviderError
from mudosd.providers.steam import (
    SteamProvider,
    _cleanup_failed_install,
    _cleanup_leftover_uninstall,
    _register_library_folder,
)


class _FakeJob:
    def __init__(self, *, cancelled_by_player: bool = False) -> None:
        self.cancelled_by_player = cancelled_by_player
        self.updates: list[dict] = []

    def update(self, **kwargs) -> None:
        self.updates.append(kwargs)


class _FakeProc:
    def __init__(self, stdout: bytes = b"", stderr: bytes = b"", returncode: int = 0) -> None:
        self.stdout = asyncio.StreamReader()
        self.stdout.feed_data(stdout)
        self.stdout.feed_eof()
        self.stderr = asyncio.StreamReader()
        self.stderr.feed_data(stderr)
        self.stderr.feed_eof()
        self.returncode = returncode

    async def wait(self) -> int:
        return self.returncode

    def terminate(self) -> None:
        self.returncode = -15

    def kill(self) -> None:
        self.returncode = -9


def _make_provider(root: Path) -> SteamProvider:
    p = SteamProvider.__new__(SteamProvider)
    p.exe = "aurelia"
    p._configured = True
    p.ctx = type("C", (), {
        "paths": type("P", (), {
            "home": root,
            "install_root": lambda _s, _pid: root / "Games" / "steam",
        })(),
        "db": type("D", (), {"setting": lambda _s, _k, d=None: d})(),
    })()
    return p


class SteamCleanupTests(unittest.IsolatedAsyncioTestCase):
    def test_cleanup_failed_install_preserves_existing_and_manifested(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lib = Path(td) / "steam"
            common = lib / "steamapps" / "common"
            dl = lib / "steamapps" / "downloading" / "1755580"
            common.mkdir(parents=True)
            dl.mkdir(parents=True)
            (common / "SteamLinuxRuntime_sniper").mkdir()
            (common / "ExistingManifested").mkdir()
            (common / "The Jackbox Party Starter").mkdir()
            before = {"SteamLinuxRuntime_sniper"}
            (lib / "steamapps" / "appmanifest_999.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"999"\n\t"installdir"\t\t"ExistingManifested"\n}\n'
            )

            _cleanup_failed_install(lib, "1755580", before)
            self.assertTrue((common / "SteamLinuxRuntime_sniper").is_dir())
            self.assertTrue((common / "ExistingManifested").is_dir())
            self.assertFalse((common / "The Jackbox Party Starter").exists())
            self.assertFalse(dl.exists())

            # Never touches an app that already has a manifest.
            (common / "Partial").mkdir()
            (lib / "steamapps" / "appmanifest_1755580.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"1755580"\n\t"installdir"\t\t"Partial"\n}\n'
            )
            _cleanup_failed_install(lib, "1755580", before)
            self.assertTrue((common / "Partial").is_dir())

    async def test_install_failure_and_cancel_cleanup_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p = _make_provider(root)
            lib = p.library
            (lib / "steamapps" / "common" / "KeepMe").mkdir(parents=True)
            p._choose_platform = AsyncMock(return_value=("linux", False))
            game = {"extra": {"appId": "1755580"}, "title": "Jackbox"}

            async def fail_install(*_args, **_kwargs):
                (lib / "steamapps" / "common" / "Jackbox").mkdir(parents=True)
                (lib / "steamapps" / "downloading" / "1755580").mkdir(parents=True)
                raise ProviderError("HTTP 401")

            p._install = fail_install
            with self.assertRaises(ProviderError):
                await p.install(game, _FakeJob())
            self.assertTrue((lib / "steamapps" / "common" / "KeepMe").is_dir())
            self.assertFalse((lib / "steamapps" / "common" / "Jackbox").exists())
            self.assertFalse((lib / "steamapps" / "downloading" / "1755580").exists())

            # Paused / daemon stop keeps partial files.
            async def cancel_paused(*_args, **_kwargs):
                (lib / "steamapps" / "common" / "JackboxPaused").mkdir(parents=True)
                raise asyncio.CancelledError

            p._install = cancel_paused
            with self.assertRaises(asyncio.CancelledError):
                await p.install(game, _FakeJob(cancelled_by_player=False))
            self.assertTrue((lib / "steamapps" / "common" / "JackboxPaused").is_dir())

            # Player cancel removes unmanifested partial dir.
            async def cancel_player(*_args, **_kwargs):
                (lib / "steamapps" / "common" / "JackboxCancelled").mkdir(parents=True)
                raise asyncio.CancelledError

            p._install = cancel_player
            with self.assertRaises(asyncio.CancelledError):
                await p.install(game, _FakeJob(cancelled_by_player=True))
            self.assertFalse((lib / "steamapps" / "common" / "JackboxCancelled").exists())
            self.assertTrue((lib / "steamapps" / "common" / "JackboxPaused").is_dir())

    async def test_uninstall_removes_leftover_unmanifested_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p = _make_provider(root)
            common = p.library / "steamapps" / "common"
            target = common / "Jackbox"
            target.mkdir(parents=True)
            (target / "big.bin").write_bytes(b"data")
            p._json = AsyncMock(return_value={"ok": True})
            await p.uninstall({"extra": {"appId": "1755580"}, "install_path": str(target)})
            self.assertFalse(target.exists())

            # Manifested dir must survive.
            kept = common / "Descenders"
            kept.mkdir(parents=True)
            (p.library / "steamapps" / "appmanifest_681280.acf").write_text(
                '"AppState"\n{\n\t"appid"\t\t"681280"\n\t"installdir"\t\t"Descenders"\n}\n'
            )
            _cleanup_leftover_uninstall(kept, "681280")
            self.assertTrue(kept.is_dir())

    def test_register_library_folder_creates_and_appends(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vdf = root / "steamapps" / "libraryfolders.vdf"
            lib0 = root / "Games" / "steam"
            lib1 = root / "sd" / "steam"
            _register_library_folder(vdf, lib0)
            text0 = vdf.read_text()
            self.assertIn(f'"path"\t\t"{lib0}"', text0)
            self.assertIn('"0"', text0)

            # Idempotent.
            _register_library_folder(vdf, lib0)
            self.assertEqual(vdf.read_text().count(str(lib0)), 1)

            # Append second library.
            _register_library_folder(vdf, lib1)
            text1 = vdf.read_text()
            self.assertIn('"1"', text1)
            self.assertIn(f'"path"\t\t"{lib1}"', text1)

    async def test_move_game_registers_library_and_returns_exact_folder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p = _make_provider(root)
            target_lib = root / "sd" / "MudosLibrary" / "steam"
            (p.library / "steamapps").mkdir(parents=True)
            p._json = AsyncMock(return_value={"libraries": [{"path": str(p.library)}]})

            stderr = json.dumps({"event": "progress", "phase": "moving", "percent": 50,
                                 "bytes_moved": 50, "total_bytes": 100}).encode() + b"\n"
            fake_proc = _FakeProc(stdout=b"{}", stderr=stderr, returncode=0)

            async def fake_exec(*_args, **_kwargs):
                (target_lib / "steamapps").mkdir(parents=True, exist_ok=True)
                (target_lib / "steamapps" / "appmanifest_681280.acf").write_text(
                    '"AppState"\n{\n\t"appid"\t\t"681280"\n\t"installdir"\t\t"Descenders"\n}\n'
                )
                return fake_proc

            job = _FakeJob()
            with patch("mudosd.providers.steam.asyncio.create_subprocess_exec", side_effect=fake_exec):
                dest = await p.move_game(
                    {"extra": {"appId": "681280"}, "title": "Descenders",
                     "install_path": str(p.library / "steamapps" / "common" / "Descenders")},
                    target_lib,
                    job,
                )
            self.assertEqual(dest, target_lib / "steamapps" / "common" / "Descenders")
            vdf = p.library / "steamapps" / "libraryfolders.vdf"
            self.assertTrue(vdf.is_file())
            self.assertIn(str(target_lib.resolve()), vdf.read_text())
            self.assertTrue(any(u.get("progress") == 0.5 for u in job.updates))


if __name__ == "__main__":
    unittest.main()
