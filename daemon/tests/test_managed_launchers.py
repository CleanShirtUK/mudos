import asyncio
import shutil
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import AsyncMock, Mock, patch

from mudosd.compat import CompatibilityService
from mudosd.db import Database
from mudosd.gamepad_profiles import BUILTIN_GAMEPAD, BUILTIN_KBM, SETUP_POINTER
from mudosd.launcher import Launcher
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers import managed_launchers as managed
from mudosd.providers.xodus import XodusProvider, _parse_ms_product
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
        prepare = patch.object(managed, "prepare_prefix", new=AsyncMock())
        self.prepare_prefix = prepare.start()
        self.addCleanup(prepare.stop)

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

    async def test_initial_setup_and_reopen_request_pointer(self):
        for client_id in managed.CLIENTS:
            provider = managed.ManagedLauncher(self.ctx, client_id)
            self.prepare_prefix.reset_mock()
            with patch.object(provider, "available", new=AsyncMock(return_value=(True, ""))), patch.object(
                provider, "download_installer", new=AsyncMock(return_value=provider.prefix / provider.installer)
            ) as download, patch.object(
                provider, "_run_unattended_installer", new=AsyncMock(return_value=False)
            ), patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"):
                spec = await provider.open_client()
                self.assertTrue(spec.pointer)
                self.assertEqual(spec.argv[1], str(provider.prefix / provider.installer))
                download.assert_awaited_once()
                self.prepare_prefix.assert_awaited_once_with(self.ctx.paths.home, provider.prefix, spec.env)
                provider.exe.parent.mkdir(parents=True)
                provider.exe.touch()
                spec = await provider.open_client()
                self.assertTrue(spec.pointer)
                self.assertEqual(spec.argv[1], str(provider.exe))
                download.assert_awaited_once()
                self.assertEqual(self.prepare_prefix.await_count, 2)
                self.assertEqual(self.prepare_prefix.call_args.args, (self.ctx.paths.home, provider.prefix, spec.env))

    async def test_unattended_installer_runs_silently_and_deep_links_game(self):
        for client_id, expected_flag, game, expected_uri in (
            ("ubisoft", "/S", {"title": "Assassin's Creed 2"}, "uplay://install/4"),
            ("ea", "/passive", {"title": "Unravel Two", "extra": {"eaOfferId": "Origin.OFR.50:1"}},
             "origin2://game/download?offerIds=Origin.OFR.50%3A1"),
        ):
            with self.subTest(client=client_id):
                provider = managed.ManagedLauncher(self.ctx, client_id)
                installer = provider.prefix / provider.installer
                installer.parent.mkdir(parents=True, exist_ok=True)
                installer.touch()

                async def fake_run(argv, *, flag=expected_flag, target=provider, **_kwargs):
                    self.assertIn(flag, argv)
                    target.exe.parent.mkdir(parents=True, exist_ok=True)
                    target.exe.touch()
                    return ""

                stages = []

                def record_stage(stage, _detail="", *, bucket=stages):
                    bucket.append(stage)

                with patch.object(provider, "available", new=AsyncMock(return_value=(True, ""))), patch.object(
                    provider, "download_installer", new=AsyncMock(return_value=installer)
                ), patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"), patch.object(
                    managed.procutil, "run", side_effect=fake_run
                ):
                    spec = await provider.open_client(target_game=game, on_stage=record_stage)
                self.assertTrue(any("Installing" in s for s in stages))
                self.assertEqual(spec.argv[1], str(provider.exe))
                self.assertEqual(spec.argv[-1], expected_uri)

    async def test_battle_net_deep_link_and_pc_suffix_normalization(self):
        provider = self.provider("battlenet")
        direct_exe = provider.exe.with_name("Battle.net.exe")
        direct_exe.touch()
        self.assertEqual(managed.partner_title("Diablo® IV PC"), managed.partner_title("Diablo IV"))
        self.assertEqual(managed.partner_title("Crash Bandicoot™ 4: It’s About Time (PC)"),
                         managed.partner_title("Crash Bandicoot 4: It's About Time"))
        self.assertEqual(managed.partner_title("Plants vs. Zombies™: Replanted - PC"),
                         managed.partner_title("Plants vs. Zombies: Replanted"))
        with patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"):
            spec = await provider.open_client(target_game={"title": "Diablo® IV PC"})
        self.assertEqual(spec.argv[1], str(direct_exe))
        self.assertEqual(spec.argv[-1], "battlenet://Fen/")

    def test_client_signed_in_detection_per_launcher(self):
        bnet = self.provider("battlenet")
        self.assertFalse(bnet.client_signed_in())
        cfg = bnet.wine_root / "drive_c/users/steamuser/AppData/Roaming/Battle.net/Battle.net.config"
        cfg.parent.mkdir(parents=True)
        cfg.write_text('{"Client": {"SavedAccountNames": "player@example.com"}}')
        self.assertTrue(bnet.client_signed_in())

        ubi = self.provider("ubisoft")
        self.assertFalse(ubi.client_signed_in())
        udat = ubi.wine_root / "drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher/users.dat"
        udat.parent.mkdir(parents=True)
        udat.write_bytes(b"x" * 64)
        self.assertTrue(ubi.client_signed_in())

        ea = self.provider("ea")
        self.assertFalse(ea.client_signed_in())
        ini = ea.wine_root / "drive_c/users/steamuser/AppData/Local/Electronic Arts/EA Desktop/user_123.ini"
        ini.parent.mkdir(parents=True)
        ini.write_text("[User]\nId=123\n")
        self.assertTrue(ea.client_signed_in())

    async def test_desktop_launch_uses_the_hosts_browser(self):
        self.ctx.mode = "desktop"
        provider = self.provider("ubisoft")
        with patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"), patch.object(
            managed, "umu_env", new=AsyncMock(return_value={})
        ):
            await provider.open_client()
            await provider.launch({"key": "4932"})
        self.prepare_prefix.assert_not_awaited()

    async def test_desktop_battle_net_routes_its_browser_through_mudos(self):
        """Battle.net's runtime sign-in posts its token to a self-signed
        https://localbattle.net callback the host's browser refuses: on Desktop
        its prefix's browser is Mudos's link handler too (game.openUrl)."""
        self.ctx.mode = "desktop"
        provider = self.provider("battlenet")
        self.assertTrue(provider.routes_links())
        with patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"), patch.object(
            managed, "umu_env", new=AsyncMock(return_value={})
        ):
            await provider.open_client()
            await provider.launch({"key": "fenris"})
        self.assertEqual(self.prepare_prefix.await_count, 2)
        self.assertFalse(self.provider("ea").routes_links())
        self.ctx.mode = "console"
        self.assertTrue(self.provider("ubisoft").routes_links())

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
                for method in ("_wait", "_discover_units", "_pass_setup_dialogs", "_watch_launch_progress"):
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
                    self.assertEqual(self.prepare_prefix.call_args.args, (self.ctx.paths.home, provider.prefix, spec.env))
                    state = await launcher.launch({"id": f"{client_id}:{key}", "title": "Game"}, spec)
                    self.assertFalse(state["pointer"])
                    self.assertEqual(state["gamepadProfile"], profile)
                    launcher.current = None
                await asyncio.sleep(0)


class GamePassPartnerTests(unittest.IsolatedAsyncioTestCase):
    TITLES: ClassVar[dict[str, tuple[str, str, str, str]]] = {
        "battlenet": ("Diablo® IV PC", "Blizzard Entertainment", "fenris", "--exec=launch Fen"),
        "ea": ("Unravel™ Two", "Electronic Arts", "Origin.OFR.50:1",
               "origin2://game/launch?offerIds=Origin.OFR.50%3A1&autoDownload=1"),
        "ubisoft": ("Far Cry® 3", "Ubisoft", "46", "uplay://launch/46/0"),
    }

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        paths = Paths(home, home / "run")
        paths.ensure()
        self.ctx = SimpleNamespace(paths=paths, db=Database(paths.database), rpc=Mock(), metadata=Mock())
        self.addCleanup(self.ctx.db.conn.close)
        self.clients = {key: managed.ManagedLauncher(self.ctx, key) for key in self.TITLES}
        self.xodus = XodusProvider(self.ctx)
        self.library = self.ctx.library = Library(self.ctx, [self.xodus, *self.clients.values()])
        self.library.anticheat.table = AsyncMock(return_value={})
        self.ctx.launcher = Mock(current=None, launch=AsyncMock(return_value={"state": "running"}))
        self.ctx.saves = Mock(before=AsyncMock(), in_conflict=Mock(return_value=False))
        self.ctx.framegen = Mock(env_for=Mock(return_value={}))
        for mock in (patch.object(managed, "umu_run", return_value="/usr/bin/umu-run"),
                     patch.object(managed, "umu_env", new=AsyncMock(return_value={})),
                     patch.object(managed, "prepare_prefix", new=AsyncMock())):
            mock.start()
            self.addCleanup(mock.stop)

    def product(self, client_id, packages=()):
        title, publisher, _, _ = self.TITLES[client_id]
        return {"ProductId": client_id.upper(),
                "LocalizedProperties": [{"ProductTitle": title, "PublisherName": publisher}],
                "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": list(packages)}}}]}

    async def discover(self):
        self.xodus._save_auth({"signedIn": True, "market": "GB"})
        sigl = [{"id": client_id.upper()} for client_id in self.clients]
        products = [self.product(client_id) for client_id in self.clients]
        # Xbox-only packages in the display catalogue do not make a PC title native GDK.
        products[0] = self.product("battlenet", [{"PackageFormat": "XVC",
                          "PlatformDependencies": [{"PlatformName": "Xbox"}]}])
        with patch("mudosd.providers.xodus._http_json", side_effect=lambda url, _: (
                sigl if "sigls" in url else {"Products": products})):
            entries = await self.xodus.catalogue()
        self.assertEqual({g["extra"]["partnerLauncher"] for g in entries}, set(self.clients))
        self.assertTrue(all(not g["extra"].get("unsupported") for g in entries))
        self.ctx.db.sync_provider("xodus", entries)

    def view(self, game_id):
        return next(g for g in self.library.rpc_list() if g["id"] == game_id)

    def install_fixture(self, client_id):
        client = self.clients[client_id]
        drive = client.wine_root / "drive_c"
        if client_id == "battlenet":
            folder = drive / "Diablo IV"
            folder.mkdir()
            product_db = drive / "ProgramData/Battle.net/Agent/product.db"
            product_db.parent.mkdir(parents=True)
            settings = proto(1, r"C:\Diablo IV")
            state = proto(1, proto(1, 1))
            product_db.write_bytes(proto(1, proto(2, "fenris") + proto(3, settings) + proto(4, state)))
        elif client_id == "ea":
            folder = drive / "Program Files/EA Games/Unravel2"
            manifest = folder / "__Installer/installerdata.xml"
            manifest.parent.mkdir(parents=True)
            manifest.write_text("<DiPManifest><contentIDs><contentID>Origin.OFR.50:1</contentID></contentIDs>"
                                '<gameTitles><gameTitle locale="en_US">Unravel Two</gameTitle></gameTitles></DiPManifest>')
        else:
            folder = drive / "Ubisoft Games/Far Cry 3"
            folder.mkdir(parents=True)
            (client.wine_root / "system.reg").write_text(
                r'[Software\\Ubisoft\\Launcher\\Installs\\46] 1714438956' "\n"
                r'"InstallDir"="C:\\Ubisoft Games\\Far Cry 3\\"' "\n"
            )
        return folder

    async def test_partner_setup_install_rescan_and_play_for_all_publishers(self):
        await self.discover()
        for client_id, client in self.clients.items():
            with self.subTest(client=client_id):
                game_id = f"xodus:{client_id.upper()}"
                game = self.view(game_id)
                self.assertFalse(game["installed"])
                self.assertFalse(game["partnerReady"])
                self.assertTrue(game["partnerNeedsSetup"])
                self.assertEqual(game["partnerLauncher"], client_id)
                self.assertTrue(game["partnerLinkUrl"].startswith("https://"))
                # Installing before launcher setup now starts client setup directly
                # from the game page instead of redirecting to System › Accounts.
                installer = client.prefix / client.installer
                installer.parent.mkdir(parents=True, exist_ok=True)
                installer.touch()
                with patch.object(client, "available", new=AsyncMock(return_value=(True, ""))), patch.object(
                    client, "download_installer", new=AsyncMock(return_value=installer)
                ), patch.object(client, "_run_unattended_installer", new=AsyncMock(return_value=False)):
                    await self.library.rpc_install(game_id)
                pseudo, setup_spec = self.ctx.launcher.launch.call_args.args
                self.assertEqual(pseudo["id"], f"system:{client_id}-launcher")
                self.assertEqual(setup_spec.argv[1], str(installer))
                self.ctx.launcher.launch.reset_mock()
                # Once the client executable is installed, clicking Install opens it
                # directly (with a game deep-link where known) and skips setup prompts.
                client.exe.parent.mkdir(parents=True)
                client.exe.touch()
                await self.library.refresh_now(client_id)
                self.assertTrue(self.view(game_id)["partnerReady"])
                self.assertFalse(self.view(game_id)["partnerNeedsSetup"])
                self.assertFalse(self.view(game_id)["installed"])
                await self.library.rpc_install(game_id)
                pseudo, spec = self.ctx.launcher.launch.call_args.args
                self.assertEqual(pseudo["id"], f"system:{client_id}-launcher")
                self.assertTrue(spec.pointer)
                self.assertEqual(spec.env["WINEPREFIX"], str(client.prefix))
                if client_id == "battlenet":
                    self.assertEqual(spec.argv[-1], "battlenet://Fen/")
                elif client_id == "ubisoft":
                    self.assertEqual(spec.argv[-1], "uplay://install/46")
                folder = self.install_fixture(client_id)
                # The launcher invokes this same hook on natural exit or Quit.
                await spec.after_exit()
                title, _, key, argument = self.TITLES[client_id]
                installed_id = f"{client_id}:{key}"
                linked = self.view(game_id)
                self.assertTrue(linked["installed"])
                self.assertEqual(linked["playsFor"], installed_id)
                self.assertEqual(linked["partnerGameId"], installed_id)
                installed = self.view(installed_id)
                self.assertTrue(installed["gamePass"])
                self.assertTrue(installed["managedInstall"])
                self.assertFalse(installed["playsFor"])
                visible = [g for g in self.library.rpc_list() if not g["playsFor"]
                           and managed.partner_title(g["title"]) == managed.partner_title(title)]
                self.assertEqual([g["id"] for g in visible], [installed_id])
                with self.assertRaisesRegex(RpcError, "already installed"):
                    await self.library.rpc_install(game_id)
                await self.library.rpc_launch(game_id)
                target, play_spec = self.ctx.launcher.launch.call_args.args
                self.assertEqual(target["id"], installed_id)
                self.assertEqual(play_spec.argv[-1], argument)
                self.assertFalse(play_spec.pointer)
                # The same scan after removal restores the original Game Pass listing.
                shutil.rmtree(folder)
                await spec.after_exit()
                self.assertFalse(self.view(game_id)["installed"])
                self.assertFalse(self.view(game_id)["playsFor"])
                self.assertIsNone(self.ctx.db.game(installed_id))
                self.ctx.launcher.launch.reset_mock()

    async def test_partner_link_is_unique_and_preserves_anticheat(self):
        await self.discover()
        client = self.clients["ea"]
        client.exe.parent.mkdir(parents=True)
        client.exe.touch()
        folder = self.install_fixture("ea")
        self.ctx.db.sync_provider("ea", [managed.game_entry("one", "Unravel Two", folder, unsupported="Blocked")])
        self.assertEqual(self.view("xodus:EA")["unsupported"], "Blocked")
        with self.assertRaisesRegex(RpcError, "Blocked"):
            await self.library.rpc_launch("xodus:EA")
        self.ctx.db.sync_provider("ea", [managed.game_entry("one", "Unravel Two", folder),
                                         managed.game_entry("two", "Unravel Two", folder)])
        self.assertFalse(self.view("xodus:EA")["installed"])
        self.assertFalse(self.view("xodus:EA")["playsFor"])
        # Native PC packages retain Xodus even when the same publisher is listed.
        native = _parse_ms_product(self.product("ea", [{"PackageFormat": "MSIXVC", "ContentId": "pc"}]), {}, "GB")
        self.assertNotIn("partnerLauncher", native["extra"])
        self.assertEqual(native["extra"]["contentId"], "pc")
        listing = self.product("ubisoft")
        listing["LocalizedProperties"][0] = {"ProductTitle": "Example", "ShortDescription": "Requires Ubisoft Connect"}
        self.assertEqual(_parse_ms_product(listing, {}, "GB")["extra"]["partnerLauncher"], "ubisoft")
        # A stale unsupported/GDK compatibility badge must not mislabel a partner game.
        compat = CompatibilityService(self.ctx)
        self.addCleanup(compat.close)
        compat._mem["xodus:EA"] = {"tier": "unsupported"}
        self.assertEqual(compat.cached_for(self.ctx.db.game("xodus:EA")), {})
        self.assertEqual(await compat.lookup(self.ctx.db.game("xodus:EA")), {})

    async def test_xbox_sign_out_clears_sso_storage_and_partner_setup_state(self):
        await self.discover()
        self.library.rpc_mark_partner_setup("battlenet")
        self.assertEqual(self.ctx.db.setting("partner_setup_seen", []), ["battlenet"])
        sso_dir = self.ctx.paths.home / ".local/share/mudos-shell/QtWebEngine/mudos-sso"
        org_sso_dir = self.ctx.paths.home / ".local/share/mudos/mudos-shell/QtWebEngine/mudos-sso"
        sso_dir.mkdir(parents=True)
        org_sso_dir.mkdir(parents=True)
        (sso_dir / "Cookies").write_text("fixture")
        (org_sso_dir / "Cookies").write_text("fixture")
        with patch.dict("os.environ", {"XDG_DATA_HOME": str(self.ctx.paths.home / ".local/share"),
                                       "XDG_CACHE_HOME": str(self.ctx.paths.home / ".cache")}):
            await self.library.rpc_sign_out("xodus")
        self.assertFalse(sso_dir.exists())
        self.assertFalse(org_sso_dir.exists())
        self.assertEqual(self.ctx.db.setting("partner_setup_seen", []), [])
