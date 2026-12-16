import asyncio
import shutil
import subprocess
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mudosd import gamebanana
from mudosd.jobs import Job
from mudosd.mods import Mods
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec, ProviderError
from mudosd.providers.emulation import EmulationProvider, System
from mudosd.rpc import RpcError


class ModsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.install = self.root / "installed"
        self.install.mkdir()
        self.game = {
            "id": "gog:example", "title": "Example", "provider": "gog", "platform": "linux",
            "installed": True, "install_path": str(self.install),
        }
        self.ctx = SimpleNamespace(
            paths=Paths(self.root, self.root), mode="console",
            library=SimpleNamespace(game=lambda _id: self.game),
            launcher=SimpleNamespace(current=None),
        )
        self.mods = Mods(self.ctx)
        self.mods.rpc_status(self.game["id"])

    async def _import(self, name, filename, data):
        archive = name + ".zip"
        with zipfile.ZipFile(self.mods.inbox / archive, "w") as stream:
            stream.writestr(filename, data)
        return await self.mods.rpc_import(self.game["id"], archive)

    def _rom(self, system, filename, provider="emulation"):
        rom = self.install / filename
        rom.write_bytes(b"stock game")
        self.game.update(id=f"{provider}:{system}-example", provider=provider, platform=system,
                         install_path=str(rom), extra={"system": system})
        return rom

    async def test_bad_paths_leave_profile_and_game_untouched(self):
        with self.assertRaisesRegex(RpcError, "outside the game"):
            await self._import("bad", "../outside", "bad")
        self.assertEqual(self.mods.rpc_status(self.game["id"])["mods"], [])
        self.assertEqual(list(self.install.iterdir()), [])
        self.assertFalse((self.root / "outside").exists())
        with self.assertRaises(RpcError):
            await self.mods.rpc_import(self.game["id"], local_path="/tmp/unmanaged.zip")

    async def test_profiles_keep_load_order_and_do_not_change_a_running_game(self):
        first = (await self._import("First", "example", "first"))["mods"][0]
        second = (await self._import("Second", "example", "second"))["mods"][1]
        game_id = self.game["id"]
        self.mods.rpc_edit(game_id, first["id"], "toggle")
        self.mods.rpc_edit(game_id, second["id"], "toggle")
        reordered = self.mods.rpc_edit(game_id, second["id"], "earlier")["mods"]
        self.assertEqual([entry["name"] for entry in reordered], ["Second", "First"])
        self.ctx.launcher.current = {"gameId": game_id}
        with self.assertRaisesRegex(RpcError, "Quit"):
            self.mods.rpc_edit(game_id, first["id"], "remove")
        self.ctx.launcher.current = None
        self.assertEqual([entry["id"] for entry in Mods(self.ctx).rpc_status(game_id)["mods"]],
                         [second["id"], first["id"]])

    async def test_cancelled_import_waits_for_extraction_before_removing_staging(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = Event()

        def extract(_archive, _dest, check):
            loop.call_soon_threadsafe(started.set)
            release.wait(timeout=5)
            check()

        with patch("mudosd.mods.extract_mod", extract):
            task = asyncio.create_task(self._import("Pending", "example", "data"))
            try:
                await asyncio.wait_for(started.wait(), timeout=5)
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task

        game_id = self.game["id"]
        self.assertEqual(self.mods.rpc_status(game_id)["mods"], [])
        self.assertEqual(list(self.mods._dir(game_id).iterdir()), [])
        self.assertEqual(len((await self._import("Retry", "example", "data"))["mods"]), 1)

    async def test_rom_patch_checks_revision_through_shared_emulator_launch(self):
        rom = self._rom("snes", "game.sfc", provider="romm")
        old, new = rom.read_bytes(), b"patched game"
        patch_data = b"BPS1" + bytes([0x80 | len(old), 0x80 | len(new), 0x80, 0x81 | ((len(new) - 1) << 2)]) + new
        patch_data += b"".join(zlib.crc32(data).to_bytes(4, "little") for data in (old, new))
        patch_data += zlib.crc32(patch_data).to_bytes(4, "little")
        first = (await self._import("First", "first.ips", b"PATCHEOF"))["mods"][0]
        second = (await self._import("Second", "version.bps", patch_data))["mods"][1]
        game_id = self.game["id"]
        self.mods.rpc_edit(game_id, first["id"], "toggle")
        profile = self.mods.rpc_edit(game_id, second["id"], "toggle")["mods"]
        self.assertEqual([mod["enabled"] for mod in profile], [False, True])
        self.ctx.mods = self.mods
        emulation = EmulationProvider(self.ctx)
        system = System("snes", "SNES", "", ["sfc"], [], {"core": "snes9x"})
        self.ctx.paths.bios.mkdir(parents=True)
        with patch.object(emulation, "_launch_rom_configured", side_effect=lambda *_: LaunchSpec(["retroarch", str(rom)])):
            spec = emulation.launch_rom(system, rom, game_id=game_id)
            self.assertTrue(spec.argv[-2].startswith("--bps="))
            self.assertEqual(spec.argv[-1], str(rom))
            self.assertEqual(rom.read_bytes(), old)
            rom.write_bytes(b"other game")
            with self.assertRaisesRegex(ProviderError, "different ROM revision"):
                emulation.launch_rom(system, rom, game_id=game_id)

    async def test_texture_and_title_packs_get_emulator_relative_paths(self):
        self._rom("ps2", "game.chd")
        texture = (await self._import("Textures", "textures/SLUS-12345/replacements/abc.png", b"image"))["mods"][0]
        game_id = self.game["id"]
        self.mods.rpc_edit(game_id, texture["id"], "toggle")
        _, packs = self.mods.emulator_profile(game_id)
        self.assertEqual((packs[0] / "SLUS-12345/replacements/abc.png").read_bytes(), b"image")

        self._rom("switch", "game.nsp", provider="romm")
        path = "atmosphere/contents/0100123456789000/romfs/texture.bin"
        content = (await self._import("Content", path, b"replacement"))["mods"][0]
        game_id = self.game["id"]
        self.mods.rpc_edit(game_id, content["id"], "toggle")
        _, packs = self.mods.emulator_profile(game_id)
        self.assertEqual((packs[0] / "0100123456789000/Mudos/romfs/texture.bin").read_bytes(), b"replacement")

        self._rom("switch", "game [0100123456789001].nsp")
        content = (await self._import("Named title", "Mod/romfs/texture.bin", b"example"))["mods"][0]
        game_id = self.game["id"]
        self.mods.rpc_edit(game_id, content["id"], "toggle")
        _, packs = self.mods.emulator_profile(game_id)
        self.assertEqual((packs[0] / "0100123456789001/Mudos/romfs/texture.bin").read_bytes(), b"example")

    async def test_cemu_graphic_pack_enables_only_in_launch_settings(self):
        self._rom("wiiu", "game.wua")
        game_id = self.game["id"]
        rules = b"[Definition]\ntitleIds = 0005000010101C00\n"
        entry = (await self._import("Graphic pack", "Test/rules.txt", rules))["mods"][0]
        self.mods.rpc_edit(game_id, entry["id"], "toggle")
        _, packs = self.mods.emulator_profile(game_id)
        system = System("wiiu", "Wii U", "", ["wua"], [], {"flatpak": "info.cemu.Cemu"})
        target, scoped, config = EmulationProvider(self.ctx)._cemu_pack_config(system, packs)
        relative = next(packs[0].rglob("rules.txt")).relative_to(packs[0])
        self.assertIn(str(target / relative), scoped.read_text())
        self.assertNotIn("GraphicPack", config.read_text())

    async def test_nintendo_64_texture_cache_keeps_its_internal_rom_name(self):
        self._rom("n64", "game.z64")
        texture = (await self._import("Textures", "cache/GAME NAME_HIRESTEXTURES.htc", b"cache"))["mods"][0]
        game_id = self.game["id"]
        self.mods.rpc_edit(game_id, texture["id"], "toggle")
        _, packs = self.mods.emulator_profile(game_id)
        self.assertEqual((packs[0] / "GAME NAME_HIRESTEXTURES.htc").read_bytes(), b"cache")

    async def test_nintendo_64_launch_uses_the_enabled_texture_pack_format(self):
        rom = self._rom("n64", "game.z64")
        game_id = self.game["id"]
        hts = "GAME NAME_HIRESTEXTURES.hts"
        (self.mods.inbox / hts).write_bytes(b"enhanced cache")
        cache = (await self.mods.rpc_import(game_id, hts))["mods"][0]
        png = "GAME NAME#12345678#0#2_all.png"
        rice = (await self._import("Rice", f"Texture pack/{png}", b"texture"))["mods"][1]
        self.mods.rpc_edit(game_id, cache["id"], "toggle")
        self.ctx.mods = self.mods
        emulation = EmulationProvider(self.ctx)
        system = System("n64", "Nintendo 64", "", ["z64"], [], {"core": "mupen64plus_next"})
        options = self.root / "retroarch/config/Mupen64Plus-Next/Mupen64Plus-Next.opt"
        options.parent.mkdir(parents=True)
        defaults = 'mupen64plus-txHiresEnable = "False"\n'
        options.write_text(defaults)

        with (patch.object(emulation, "_launch_rom_configured", side_effect=lambda *_: LaunchSpec(["retroarch", str(rom)])),
              patch("mudosd.providers.emulation.retroarch_home", return_value=self.root / "retroarch"),
              patch("mudosd.providers.emulation.shutil.which", return_value="/usr/bin/bwrap")):
            spec = emulation.launch_rom(system, rom, game_id=game_id)
            bound_options = Path(spec.argv[spec.argv.index("--ro-bind") + 1])
            self.assertIn('mupen64plus-EnableEnhancedHighResStorage = "True"', bound_options.read_text())
            self.assertIn(str(self.ctx.paths.bios / "Mupen64plus/cache"), spec.argv)

            self.mods.rpc_edit(game_id, rice["id"], "toggle")
            spec = emulation.launch_rom(system, rom, game_id=game_id)
            rice_pack = self.mods._dir(game_id) / rice["id"] / "hires_texture"
            self.assertEqual((rice_pack / "GAME NAME" / png).read_bytes(), b"texture")
            self.assertIn(str(rice_pack), spec.argv)
            self.assertIn('mupen64plus-EnableTextureCache = "False"', bound_options.read_text())

            self.mods.rpc_edit(game_id, cache["id"], "toggle")
            self.mods.rpc_edit(game_id, rice["id"], "toggle")
            self.assertEqual(emulation.launch_rom(system, rom, game_id=game_id).argv, ["retroarch", str(rom)])
        self.assertEqual(options.read_text(), defaults)

    async def test_catalogue_download_goes_through_patch_profile(self):
        self._rom("snes", "game.sfc")
        game_id = self.game["id"]
        package = "gamebanana:100"
        record = {"id": package, "name": "Translation", "chooseFile": True}
        file = {"id": "200", "name": "translation.ips", "size": 8, "version": "1.0"}
        self.mods.gamebanana = SimpleNamespace(search=lambda *_: [record.copy()], files=lambda *_: ("Translation", [file]))
        self.assertEqual((await self.mods.rpc_catalogue(game_id))[0]["installed"], "")
        self.assertEqual((await self.mods.rpc_files(game_id, package))[0]["id"], "200")

        def downloaded(_file, path, check):
            check()
            path.write_bytes(b"PATCHEOF")

        job = Job("mods:" + game_id, "Translation", "mod")

        def submit(_game_id, _name, _kind, work):
            job.work = work
            return job

        self.ctx.jobs = SimpleNamespace(submit=submit)
        with patch("mudosd.gamebanana.download", downloaded):
            await self.mods.rpc_install_package(game_id, package, "200")
            await job.work(job)
        self.assertEqual((await self.mods.rpc_catalogue(game_id))[0]["installed"], "200")
        installed, _ = self.mods.emulator_profile(game_id)
        self.assertEqual(installed.suffix, ".ips")

    async def test_workshop_checks_owner_before_installing_and_removing(self):
        self.game.update(provider="steam", id="steam:620", extra={"appId": "620"})
        game_id = self.game["id"]
        commands = AsyncMock()
        self.ctx.library.provider = lambda _provider: SimpleNamespace(workshop=commands)
        commands.return_value = [{"id": 20, "app_id": 21, "kind": "Item"}]
        job = Job("mods:" + game_id, "Workshop", "mod")
        with self.assertRaisesRegex(RpcError, "different game"):
            await self.mods._install_workshop(game_id, "workshop:20", "20", job)
        commands.assert_awaited_once_with("info", "20", timeout=30)

        commands.return_value = [{"id": 20, "app_id": 620, "kind": "Item", "title": "Map"}]
        await self.mods._install_workshop(game_id, "workshop:20", "20", job)
        entry = self.mods.rpc_status(game_id)["mods"][0]
        self.assertEqual(entry["kind"], "workshop")
        commands.assert_any_await("subscribe", "20", timeout=30)
        self.assertEqual((await self.mods.rpc_remove_workshop(game_id, entry["id"]))["mods"], [])
        commands.assert_any_await("uninstall", "--no-recurse", "20", timeout=30)

    def test_gamebanana_rechecks_game_at_the_download_boundary(self):
        store = gamebanana.GameBanana()
        game_search = {"_aRecords": [{"_sModelName": "Game", "_sName": "Example", "_idRow": 10}]}
        wrong_game = {"_aGame": {"_idRow": 11}, "_sName": "Other game's mod"}
        with (patch("mudosd.gamebanana._json", side_effect=[game_search, wrong_game]),
              self.assertRaisesRegex(ValueError, "different game")):
            store.files("Example", "gamebanana:20", {".zip"})

    @unittest.skipUnless(shutil.which("bwrap"), "bubblewrap is required")
    async def test_overlay_keeps_base_and_retains_game_local_writes(self):
        game_id = self.game["id"]
        (self.install / "file").write_text("base")
        mod = (await self._import("Example", "file", "mod"))["mods"][0]
        self.mods.rpc_edit(game_id, mod["id"], "toggle")
        spec = LaunchSpec(["/bin/sh", "-c", "cat file && printf progress > save"], cwd=str(self.install))
        self.mods.prepare(self.game, spec)
        result = await asyncio.to_thread(subprocess.run, spec.argv, cwd=spec.cwd,
                                         capture_output=True, text=True, check=False)
        if result.returncode and ("Operation not permitted" in result.stderr or "Unknown option" in result.stderr):
            self.skipTest(result.stderr.strip())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "mod")
        self.assertEqual((self.install / "file").read_text(), "base")
        self.assertFalse((self.install / "save").exists())
        self.mods.rpc_edit(game_id, mod["id"], "toggle")
        clean = LaunchSpec(["/bin/sh", "-c", "cat file save"], cwd=str(self.install))
        self.mods.prepare(self.game, clean)
        output = await asyncio.to_thread(subprocess.check_output, clean.argv, cwd=clean.cwd, text=True)
        self.assertEqual(output, "baseprogress")
