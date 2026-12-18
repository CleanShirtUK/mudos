import asyncio
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from mudosd.gamepad_profiles import BUILTIN_GAMEPAD, BUILTIN_KBM, SETUP_POINTER
from mudosd.launcher import Launcher
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers import managed_launchers as managed
from mudosd.rpc import RpcError


def varint(value):
    data = bytearray()
    while value >= 128:
        data.append((value & 127) | 128)
        value >>= 7
    return bytes(data) + bytes([value])


def proto(field, value):
    if isinstance(value, int):
        return varint(field * 8) + varint(value)
    if isinstance(value, str):
        value = value.encode()
    return varint(field * 8 + 2) + varint(len(value)) + value


class ManagedLauncherTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.ctx = SimpleNamespace(paths=Paths(home, home / "run"))

    def provider(self, key):
        provider = managed.ManagedLauncher(self.ctx, key)
        provider.exe.parent.mkdir(parents=True)
        provider.exe.touch()
        return provider

    async def test_battle_net_requires_agent_installed_state_and_maps_launch_code(self):
        provider = self.provider("battlenet")
        drive = provider.wine_root / "drive_c"
        (drive / "Diablo IV").mkdir()
        db = drive / "ProgramData/Battle.net/Agent/product.db"
        db.parent.mkdir(parents=True)

        def record(code, installed):
            settings = proto(1, r"C:\DIABLO IV")
            state = proto(1, proto(1, int(installed)))
            return proto(1, proto(2, code) + proto(3, settings) + proto(4, state))

        db.write_bytes(record("fenris", True) + record("osi", False) + record("bna", True))
        games = await provider.catalogue()
        self.assertEqual([g["key"] for g in games], ["fenris"])
        self.assertEqual(games[0]["install_path"], str(drive / "Diablo IV"))
        with patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"), patch.object(
            managed, "umu_env", new=AsyncMock(return_value={"WINEPREFIX": str(provider.prefix)})
        ):
            spec = await provider.launch(games[0])
        self.assertEqual(spec.argv[-1], "--exec=launch Fen")
        self.assertEqual(spec.env["WINEPREFIX"], str(provider.prefix))
        db.write_bytes(b"\x0a\xff")
        with self.assertRaises(managed.ProviderError):
            await provider.catalogue()

    async def test_ea_local_manifest_accepts_content_id_and_checks_anticheat(self):
        provider = self.provider("ea")
        folder = provider.wine_root / "drive_c/Program Files/EA Games/Fixture"
        manifest = folder / "__Installer/installerdata.xml"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("<DiPManifest><contentIDs><contentID>Origin.OFR.50:1</contentID></contentIDs></DiPManifest>")
        (folder / "EAAntiCheat.GameServiceLauncher.exe").touch()
        game, = await provider.catalogue()
        self.assertTrue(game["extra"]["managedInstall"])
        self.assertIn("Javelin", game["extra"]["unsupported"])
        with patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"), patch.object(
            managed, "umu_env", new=AsyncMock(return_value={})
        ):
            spec = await provider.launch(game)
        self.assertEqual(spec.argv[-1], "origin2://game/launch?offerIds=Origin.OFR.50%3A1&autoDownload=1")

    async def test_ubisoft_reads_wine_registry_and_ignores_stale_paths(self):
        provider = self.provider("ubisoft")
        folder = provider.wine_root / "drive_c/Ubisoft Games/Far Cry"
        folder.mkdir(parents=True)
        (provider.wine_root / "system.reg").write_text(
            r'[Software\\Wow6432Node\\Ubisoft\\Launcher\\Installs\\46] 1714438956' "\n"
            r'"InstallDir"="C:\\Ubisoft Games\\Far Cry\\"' "\n\n"
            r'[Software\\Ubisoft\\Launcher\\Installs\\47] 1714438956' "\n"
            r'"InstallDir"="C:\\Ubisoft Games\\Removed\\"' "\n\n"
            r'[Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Uplay Install 46] 1714438956' "\n"
            r'"DisplayName"="Far Cry 3"' "\n"
        )
        game, = await provider.catalogue()
        self.assertEqual((game["key"], game["title"]), ("46", "Far Cry 3"))
        self.assertEqual(game["install_path"], str(folder))
        with patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"), patch.object(
            managed, "umu_env", new=AsyncMock(return_value={})
        ):
            spec = await provider.launch(game)
        self.assertEqual(spec.argv[-1], "uplay://launch/46/0")

    async def test_client_setup_is_cancellable_without_launching_a_game(self):
        provider = self.provider("ubisoft")
        ready = asyncio.Event()

        async def prepare():
            ready.set()
            await asyncio.Event().wait()

        class Launcher:
            current = None
            launch = AsyncMock()

            def begin_starting(self, game, _stage, *, pointer=False):
                self.current = game

            def abort_starting(self, game_id):
                if self.current["id"] == game_id:
                    self.current = None

        self.ctx.launcher = Launcher()
        library = Library(self.ctx, [provider])
        with patch.object(provider, "open_client", new=prepare):
            attempt = asyncio.create_task(library.rpc_open_launcher("ubisoft"))
            await asyncio.wait_for(ready.wait(), 5)
            with self.assertRaises(RpcError):
                await library.rpc_open_launcher("ubisoft")
            await library.rpc_quit()
            self.assertEqual(await attempt, {"cancelled": True})
        self.assertIsNone(self.ctx.launcher.current)
        self.ctx.launcher.launch.assert_not_called()

    async def test_accounts_launcher_profile_survives_freeze_and_thaw(self):
        self.ctx.rpc = Mock()
        self.ctx.gamepad = Mock()
        self.ctx.gamepad.resolve_for_game.return_value = BUILTIN_KBM
        launcher = self.ctx.launcher = Launcher(self.ctx)
        launcher.session_env = {"DISPLAY": ":0"}
        for client_id in managed.CLIENTS:
            provider = self.provider(client_id)
            library = Library(self.ctx, [provider])
            with ExitStack() as stack:
                stack.enter_context(patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"))
                stack.enter_context(patch("mudosd.launcher._systemctl", new=AsyncMock(return_value=True)))
                stack.enter_context(patch("mudosd.launcher.asyncio.create_subprocess_exec", new=AsyncMock()))
                stack.enter_context(patch.object(launcher, "_write_game_file"))
                for method in ("_wait", "_discover_units", "_watch_links", "_pass_setup_dialogs", "_watch_launch_progress"):
                    stack.enter_context(patch.object(launcher, method, new=AsyncMock()))
                state = await asyncio.wait_for(library.rpc_open_launcher(client_id), 5)
                self.assertTrue(state["pointer"])
                self.assertEqual(state["gamepadProfile"], SETUP_POINTER)
                announced = [call.args[1] for call in self.ctx.rpc.notify.call_args_list
                             if call.args[0] == "game.state"]
                self.assertEqual(announced[-2]["gamepadProfile"], SETUP_POINTER)
                for frozen in (True, False, True, False):
                    await library.rpc_set_frozen(frozen)
                    state = launcher.state()
                    self.assertEqual(state["frozen"], frozen)
                    self.assertEqual(state["gamepadProfile"], SETUP_POINTER)
                launcher.current = None
                # Playing an installed publisher game uses its saved Controls.
                for profile in (BUILTIN_GAMEPAD, BUILTIN_KBM):
                    self.ctx.gamepad.resolve_for_game.return_value = profile
                    key = {"battlenet": "fenris", "ea": "Origin.OFR.50:1", "ubisoft": "46"}[client_id]
                    with patch.object(managed, "umu_env", new=AsyncMock(return_value={})):
                        spec = await provider.launch({"key": key})
                    state = await launcher.launch({"id": f"{client_id}:{key}", "title": "Game"}, spec)
                    self.assertFalse(state["pointer"])
                    self.assertEqual(state["gamepadProfile"], profile)
                    launcher.current = None
                await asyncio.sleep(0)
