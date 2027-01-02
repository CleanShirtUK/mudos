"""Tests for desktop app discovery and non-Steam shortcut creation in local.py."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.local import LocalGameProvider
from mudosd.rpc import RpcError, RpcServer


class LocalShortcutTest(unittest.TestCase):
    def _make(self, tmp: Path):
        games = tmp / "Games"
        root = games / "local"
        root.mkdir(parents=True)
        paths = SimpleNamespace(
            home=tmp,
            games=games,
            install_root=lambda name: games / name,
        )
        ctx = SimpleNamespace(
            paths=paths,
            library=SimpleNamespace(refresh_now=mock.AsyncMock()),
        )
        return LocalGameProvider(ctx)

    def test_desktop_apps_filters_and_sorts_games_first(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            prov = self._make(tmp)
            apps_dir = tmp / ".local/share/applications"
            apps_dir.mkdir(parents=True)
            fake_bin = tmp / "mygame"
            fake_bin.write_text("#!/bin/sh\n")
            fake_bin.chmod(0o755)
            fake_app = tmp / "editor"
            fake_app.write_text("#!/bin/sh\n")
            fake_app.chmod(0o755)

            (apps_dir / "z-game.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName=Zelda Clone\nExec={fake_bin} --play %u\n"
                "Categories=Game;ActionGame;\nIcon=zelda\n"
            )
            (apps_dir / "a-editor.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName=Alpha Editor\nExec={fake_app} %F\n"
                "Categories=Utility;\n"
            )
            (apps_dir / "hidden.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName=Hidden\nExec={fake_app}\nNoDisplay=true\n"
            )
            (apps_dir / "term.desktop").write_text(
                f"[Desktop Entry]\nType=Application\nName=TermApp\nExec={fake_app}\nTerminal=true\n"
            )
            with mock.patch("mudosd.providers.local._SYSTEM_APPS_DIR", tmp / "empty-sys-apps"):
                apps = prov.rpc_desktop_apps()
            self.assertEqual([a["name"] for a in apps], ["Zelda Clone", "Alpha Editor"])
            self.assertTrue(apps[0]["isGame"])
            self.assertEqual(apps[0]["args"], ["--play"])
            self.assertFalse(apps[1]["isGame"])
            self.assertEqual(apps[1]["args"], [])

    def test_desktop_rpc_discovers_flatpak_and_launches_selected_app(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            prov = self._make(tmp)
            prov.ctx.mode = "desktop"
            apps = tmp / ".local/share/flatpak/exports/share/applications"
            apps.mkdir(parents=True)
            exe = tmp / "test game"
            exe.write_text("#!/bin/sh\n")
            exe.chmod(0o755)
            wd = tmp / "data"
            wd.mkdir()
            (apps / "bad.desktop").write_bytes(b"\xff")
            (apps / "test.desktop").write_text(
                f'[Desktop Entry]\nType=Application\nName=Local Test\nExec="{exe}" --fast %u\nPath={wd}\n'
            )
            server = RpcServer(tmp / "test.sock")
            server.register_object("local", prov)
            app = next(a for a in server._methods["local.desktopApps"]() if a["name"] == "Local Test")
            result = asyncio.run(server._methods["local.addShortcut"](
                title=app["name"], exe=app["exe"], args=app["args"], working_dir=app["workingDir"]))
            prov.ctx.library.refresh_now.assert_awaited_once_with("local")
            spec = asyncio.run(prov.launch(result))
            self.assertEqual(spec.argv, [str(exe), "--fast"])
            self.assertEqual(spec.cwd, str(wd))

    def test_add_shortcut_linux_windows_launch_and_safe_uninstall(self):
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            prov = self._make(tmp)
            ext_dir = tmp / "external"
            ext_dir.mkdir()
            linux_bin = ext_dir / "coolgame.sh"
            linux_bin.write_text("#!/bin/sh\nexit 0\n")
            linux_bin.chmod(0o755)
            win_exe = ext_dir / "win_game.exe"
            win_exe.write_bytes(b"MZ" + b"\x00" * 64)

            lin = asyncio.run(prov.rpc_add_shortcut("Cool Game", str(linux_bin), args=["--fast"]))
            self.assertEqual(lin["platform"], "linux")
            win = asyncio.run(prov.rpc_add_shortcut("Win Game", str(win_exe)))
            self.assertEqual(win["platform"], "windows")

            cat = {e["key"]: e for e in asyncio.run(prov.catalogue())}
            self.assertEqual(cat[lin["key"]]["install_path"], str(ext_dir))
            self.assertEqual(cat[lin["key"]]["extra"]["localSource"], "shortcut")

            spec_lin = asyncio.run(prov.launch({"key": lin["key"]}))
            self.assertEqual(spec_lin.argv, [str(linux_bin), "--fast"])

            with (
                mock.patch("mudosd.providers.local.windows.umu_run", return_value="/usr/bin/umu-run"),
                mock.patch("mudosd.providers.local.windows.prepare_prefix", new=mock.AsyncMock()),
            ):
                spec_win = asyncio.run(prov.launch({"key": win["key"]}))
            self.assertEqual(spec_win.argv, ["/usr/bin/umu-run", str(win_exe)])

            # Uninstall must remove only the shortcut folder, never the external files.
            asyncio.run(prov.uninstall({"id": lin["id"], "key": lin["key"]}))
            self.assertTrue(linux_bin.is_file())
            self.assertFalse((prov.root / lin["key"]).exists())

            with self.assertRaises(RpcError):
                asyncio.run(prov.rpc_add_shortcut("Missing", str(ext_dir / "nope.exe")))


if __name__ == "__main__":
    unittest.main()
