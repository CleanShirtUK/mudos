import asyncio
import gzip
import io
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from mudosd import gamebanana
from mudosd.jobs import Job
from mudosd.mods import Mods, supported
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec, ProviderError
from mudosd.providers.emulation import EmulationProvider, System
from mudosd.providers.steam import SteamProvider
from mudosd.rpc import RpcError, RpcServer


def banana_page(records, complete=True, *, count=None, size=15):
    metadata = {"_nRecordCount": len(records) if count is None else count, "_nPerpage": size}
    if complete is not None:
        metadata["_bIsComplete"] = complete
    return {"_aRecords": records, "_aMetadata": metadata}


def banana_game(game_id, name):
    return {"_sModelName": "Game", "_sName": name, "_idRow": game_id}


def banana_mod(mod_id, game_id):
    return {"_sModelName": "Mod", "_sName": f"Mod {mod_id}", "_idRow": mod_id,
            "_bHasFiles": True, "_aGame": {"_idRow": game_id}}


def banana_profile(mod_id, game_id, filename):
    return {"_sName": f"Mod {mod_id}", "_aGame": {"_idRow": game_id},
            "_aFiles": [{"_sFile": filename, "_idRow": 200, "_nFilesize": 8, "_sMd5Checksum": "a" * 32}]}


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
        self.mods.fusionfix.match = lambda *_: None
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

    async def _catalogue_page(self, **params):
        return await self._rpc("cataloguePage", **params)

    async def _rpc(self, method, **params):
        server = RpcServer(self.root / "rpc.sock")
        server.register_object("mods", self.mods)
        await server.start()
        try:
            reader, writer = await asyncio.open_unix_connection(server.path)
            try:
                message = {"jsonrpc": "2.0", "id": 1, "method": "mods." + method,
                           "params": {"gameId": self.game["id"], **params}}
                writer.write(json.dumps(message).encode() + b"\n")
                await writer.drain()
                reply = json.loads(await asyncio.wait_for(reader.readline(), timeout=3))
                self.assertNotIn("error", reply)
                return reply["result"]
            finally:
                writer.close()
                await writer.wait_closed()
        finally:
            await server.close()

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
            self.assertEqual(spec.argv[:4], ["/usr/bin/bwrap", "--dev-bind", "/", "/"])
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
        self.mods.gamebanana = SimpleNamespace(
            search=lambda *_: ([record.copy()], False), files=lambda *_: ("Translation", [file]),
        )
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
        commands.reset_mock()
        commands.return_value = [{"id": 20, "app_id": 21, "kind": "Item"}]
        with self.assertRaisesRegex(RpcError, "different game"):
            await self.mods.rpc_remove_workshop(game_id, entry["id"])
        commands.assert_awaited_once_with("info", "20", timeout=30)
        self.assertEqual(self.mods.rpc_status(game_id)["mods"], [entry])

        commands.return_value = [{"id": 20, "app_id": 620, "kind": "Item", "title": "Map"}]
        self.assertEqual((await self.mods.rpc_remove_workshop(game_id, entry["id"]))["mods"], [])
        commands.assert_any_await("uninstall", "--no-recurse", "20", timeout=30)

    def test_gamebanana_rechecks_game_at_the_download_boundary(self):
        store = gamebanana.GameBanana()
        game_search = banana_page([banana_game(10, "Example")])
        wrong_game = {"_aGame": {"_idRow": 11}, "_sName": "Other game's mod"}
        with (patch("mudosd.gamebanana._json", side_effect=[game_search, wrong_game]),
              self.assertRaisesRegex(ValueError, "different game")):
            store.files("Example", "switch", "gamebanana:20", {".zip"})

    async def test_catalogue_matches_verified_platform_ids_for_the_same_title(self):
        self._rom("switch", "game.xci")
        self.game["title"] = "Zelda: Breath of the Wild"

        def response(request, **_):
            url = urlsplit(request.full_url)
            if url.path.endswith("/Mod/Index"):
                owner = int(parse_qs(url.query)["_aFilters[Generic_Game]"][0])
                data = banana_page([banana_mod(owner, owner)])
            elif url.path.endswith("/ProfilePage"):
                owner = int(url.path.split("/")[-2])
                data = banana_profile(owner, owner, "mod.zip")
            else:
                self.fail(f"Unexpected GameBanana request {url.path}")
            return io.BytesIO(json.dumps(data).encode())

        with patch("mudosd.gamebanana.urllib.request.urlopen", side_effect=response):
            switch, = await self._catalogue_page()
            self._rom("wiiu", "game.wua", "romm")
            wiiu, = await self._catalogue_page()
            self.game.update(provider="gog", platform="windows", install_path=str(self.install))
            _, other = await self._catalogue_page()
        self.assertEqual([mod["id"] for mod in switch["items"]], ["gamebanana:6386"])
        self.assertEqual([mod["id"] for mod in wiiu["items"]], ["gamebanana:5866"])
        self.assertEqual(other["state"], "unmapped")

    def test_gamebanana_finds_platform_suffixes_on_later_pages_without_guessing_editions(self):
        fuzzy = banana_page([banana_game(10, "Example Special Edition")], complete=False)
        exact = banana_page([banana_game(20, "Example (Wii U)"), banana_game(30, "Example [Switch]")])
        with patch("mudosd.gamebanana._json", side_effect=[fuzzy, exact] * 3) as request:
            store = gamebanana.GameBanana()
            self.assertEqual(store.game_id("Example", "switch"), 30)
            self.assertEqual(store.game_id("Example", "wiiu"), 20)
            self.assertIsNone(store.game_id("Example", "windows"))
            self.assertEqual([call.kwargs["_nPage"] for call in request.call_args_list], [1, 2] * 3)
        ambiguous = banana_page([banana_game(10, "Example (Switch)"), banana_game(11, "Example (Switch)")])
        with patch("mudosd.gamebanana._json", side_effect=[ambiguous, exact]):
            store = gamebanana.GameBanana()
            self.assertIsNone(store.game_id("Example", "switch"))
            self.assertEqual(store.game_id("Example", "switch"), 30)

    async def test_gamebanana_catalogue_uses_provider_pages_and_labels_file_compatibility(self):
        self._rom("switch", "game.xci")
        self.game["title"] = "The Legend of Zelda: Tears of the Kingdom"

        def response(request, **_):
            url = urlsplit(request.full_url)
            params = parse_qs(url.query)
            owner = 7617
            if url.path.endswith("/Mod/Index"):
                self.assertEqual(params["_aFilters[Generic_Game]"], [str(owner)])
                page = int(params["_nPage"][0])
                data = banana_page([banana_mod(page, owner), banana_mod(99, 5866)],
                                   complete=page == 2, size=30, count=32)
            elif url.path.endswith("/Util/Search/Results"):
                self.assertEqual(params["_sSearchString"], ["zelda"])
                self.assertEqual(params["_idGameRow"], [str(owner)])
                page = int(params["_nPage"][0])
                data = banana_page([banana_mod(page, owner)], complete=None, size=15, count=152)
            else:
                mod_id = int(url.path.split("/")[-2])
                filename = {1: "mod.rar", 2: "mod.bnp"}.get(mod_id, "mod.zip")
                data = banana_profile(mod_id, owner, filename)
            return io.BytesIO(json.dumps(data).encode())

        with patch("mudosd.gamebanana.urllib.request.urlopen", side_effect=response):
            first, = await self._catalogue_page()
            last, = await self._catalogue_page(source=first["id"], cursor=first["nextCursor"])
            search, = await self._catalogue_page(source="gamebanana", cursor="10", query="zelda")
            tail, = await self._catalogue_page(source="gamebanana", cursor=search["nextCursor"], query="zelda")
            self.assertEqual(await self.mods.rpc_files(self.game["id"], "gamebanana:2"), [])
        self.assertEqual([item["compatibility"] for item in first["items"]], ["incompatible"])
        self.assertEqual([item["compatibility"] for item in last["items"]], ["incompatible"])
        self.assertEqual(last["nextCursor"], "")
        self.assertEqual(search["nextCursor"], "11")
        self.assertEqual(tail["nextCursor"], "")
        self.assertEqual([(item["id"], item["compatibility"]) for item in tail["items"]],
                         [("gamebanana:11", "compatible")])

    async def test_thunderstore_catalogue_pages_survive_a_gamebanana_failure(self):
        self.game.update(title="Inscryption", platform="windows")
        packages = [{
            "full_name": f"Author-Mod_{n}", "name": f"Mod_{n}", "owner": "Author", "is_deprecated": n == 65,
            "versions": [{"version_number": "1.0.0", "description": "Tribe" if n < 31 else "", "downloads": 100 - n}],
        } for n in range(66)]
        shards = ["https://ccdn.thunderstore.io/one", "https://ccdn.thunderstore.io/two"]
        responses = [shards, packages[:33], packages[33:]]
        with (patch("mudosd.thunderstore.read_url", side_effect=[
                  io.BytesIO(gzip.compress(json.dumps(data).encode())) for data in responses]) as read,
              patch("mudosd.gamebanana._json", side_effect=OSError("unreachable"))):
            ff, first, failed = await self._catalogue_page()
            self.assertEqual((ff["id"], ff["state"]), ("fusionfix", "unmapped"))
            second, = await self._catalogue_page(source=first["id"], cursor=first["nextCursor"])
            last, = await self._catalogue_page(source=second["id"], cursor=second["nextCursor"])
            _, search, _ = await self._catalogue_page(query="tribe")
            tail, = await self._catalogue_page(source=search["id"], cursor=search["nextCursor"], query="tribe")
        self.assertEqual([call.args[0] for call in read.call_args_list],
                         ["https://thunderstore.io/c/inscryption/api/v1/package-listing-index/", *shards])
        self.assertEqual((failed["name"], failed["state"]), ("GameBanana", "unavailable"))
        self.assertEqual([len(page["items"]) for page in (first, second, last, search, tail)], [30, 30, 5, 30, 1])
        self.assertEqual([page["nextCursor"] for page in (last, tail)], ["", ""])
        self.assertEqual(last["items"][-1]["id"], "Author-Mod_64")

    async def test_thunderstore_streaming_fallback_and_cached_versions(self):
        from mudosd import thunderstore
        package = {"full_name": "Author-Mod", "name": "Mod", "owner": "Author", "versions": [
            {"version_number": "2.0.0", "file_size": 10, "dependencies": [], "description": "x" * 100000},
            {"version_number": "1.0.0", "file_size": 20, "dependencies": []},
        ]}
        dependency = {"full_name": "Author-Other", "name": "Other", "owner": "Author", "versions": [
            {"version_number": "1.0.0", "file_size": 30, "dependencies": ["Author-Mod-1.0.0"]},
        ]}
        with patch("mudosd.thunderstore.read_url", side_effect=[OSError("index blocked"),
                   io.BytesIO(json.dumps([package, dependency]).encode())]):
            catalogue = await asyncio.to_thread(self.mods.store.catalogue, "valheim")
        self.assertEqual(catalogue.page("mod", 1, 30)[0][0]["id"], "Author-Mod")
        plan = thunderstore.resolve(catalogue, "Author-Other", {"Author-Mod": {"version": "1.0.0"}})
        self.assertEqual([(key, v["version_number"]) for key, v in plan], [("Author-Mod", "1.0.0"), ("Author-Other", "1.0.0")])
        with patch("mudosd.thunderstore.read_url", side_effect=AssertionError("cache should be reused")):
            restored = thunderstore.Thunderstore(self.mods.store.root).catalogue("valheim")
        self.assertEqual(restored["Author-Mod"]["versions"], catalogue["Author-Mod"]["versions"])

    async def test_thunderstore_incomplete_refresh_does_not_publish_partial_cache(self):
        package = {"full_name": "Author-Mod", "name": "Mod", "owner": "Author", "versions": [
            {"version_number": "1.0.0", "file_size": 10, "dependencies": []},
        ]}
        raw = json.dumps([package]).encode()[:-1]
        with (patch("mudosd.thunderstore.read_url", side_effect=[OSError("index blocked"), io.BytesIO(raw)]),
              self.assertRaises(ValueError)):
            await asyncio.to_thread(self.mods.store.catalogue, "lethal-company")
        self.assertFalse((self.mods.store.root / "lethal-company.sqlite3").exists())
        with patch("mudosd.thunderstore.read_url", side_effect=[OSError("index blocked"), io.BytesIO(json.dumps([package]).encode())]):
            catalogue = await asyncio.to_thread(self.mods.store.catalogue, "lethal-company")
        self.assertIn("Author-Mod", catalogue)

    async def test_catalogue_reports_empty_search_and_unmapped_game_separately(self):
        mapped = banana_page([banana_game(20, "Example")])
        empty = banana_page([])
        with patch("mudosd.gamebanana._json", side_effect=[mapped, empty, empty]):
            _, search = await self._catalogue_page(query="no match")
            self.game["title"] = "Different Game"
            _, missing = await self._catalogue_page()
        self.assertEqual((search["state"], search["items"]), ("ready", []))
        self.assertEqual((missing["state"], missing["items"]), ("unmapped", []))

    async def test_catalogue_keeps_gamebanana_results_when_thunderstore_fails(self):
        self.game.update(title="Cult of the Lamb", platform="windows")
        game = banana_page([banana_game(10, "Cult of the Lamb")])
        items = banana_page([banana_mod(21, 10)])
        profile = banana_profile(21, 10, "mod.zip")
        with (patch("mudosd.thunderstore.read_url", side_effect=OSError("unreachable")),
              patch("mudosd.gamebanana._json", side_effect=[game, items, profile])):
            _, failed, ready = await self._catalogue_page()
        self.assertEqual((failed["name"], failed["state"]), ("Thunderstore", "unavailable"))
        self.assertEqual([item["id"] for item in ready["items"]], ["gamebanana:21"])

    async def test_workshop_catalogue_uses_aurelia_cursors_and_filters_items_on_later_pages(self):
        self.game.update(provider="steam", id="steam:620", extra={"appId": "620"})
        steam = SteamProvider(self.ctx)
        self.ctx.library.provider = lambda _: steam
        next_cursor = "AoJ+7/= opaque"
        first_item = {"id": 20, "app_id": 620, "kind": "Item", "title": "Map"}
        later = {"id": 21, "app_id": 620, "kind": "Item", "title": "Another map"}
        foreign = {"id": 22, "app_id": 10, "kind": "Item", "title": "Other game"}
        collection = {"id": 23, "app_id": 620, "kind": "Collection", "title": "Collection"}
        commands = [
            {"app_id": 620, "items": [first_item], "next_cursor": next_cursor},
            {"app_id": 620, "items": [later, foreign, collection], "next_cursor": next_cursor},
        ]
        with patch.object(steam, "_json", new=AsyncMock(side_effect=commands)) as aurelia:
            first, = await self._catalogue_page(query="maps")
            last, = await self._catalogue_page(source=first["id"], cursor=first["nextCursor"], query="maps")
        first_args = ("workshop", "browse", "620", "--count", "30", "--search=maps", "--sort", "text")
        self.assertEqual([call.args for call in aurelia.call_args_list], [first_args, (*first_args, f"--cursor={next_cursor}")])
        self.assertEqual([item["id"] for item in last["items"]], ["workshop:21"])
        self.assertEqual(last["nextCursor"], "")

    async def test_gamebanana_categories_description_gallery_and_cached_detail(self):
        self._rom("switch", "game.xci")
        self.game["title"] = "Zelda: Breath of the Wild"
        mod = banana_mod(42, 6386)
        mod["_aRootCategory"] = {"_sName": "Skins"}
        mod["_aPreviewMedia"] = {"_aImages": [{"_sBaseUrl": "https://images.gamebanana.com/img/ss",
                                                "_sFile": "one.jpg", "_sFile530": "one-530.jpg"}]}
        profile = {**mod, **banana_profile(42, 6386, "mod.zip"), "_sDescription": "Cool &amp; new",
                   "_sText": "<p>New <b>skins</b> &amp; textures.</p><p>Two styles<br>Enjoy! &lt;3</p><script>hide()</script>",
                   "_aSubmitter": {"_sName": "Maker"}, "_sVersion": "2.0", "_nDownloadCount": 500, "_nLikeCount": 12}
        profile["_aPreviewMedia"] = {"_aImages": mod["_aPreviewMedia"]["_aImages"] + [
            {"_sBaseUrl": "https://images.gamebanana.com/img/ss", "_sFile": "two.jpg"},
            {"_sBaseUrl": "https://gamebanana.com.evil.example", "_sFile": "evil.jpg"},
            {"_sBaseUrl": "http://images.gamebanana.com", "_sFile": "insecure.jpg"},
        ]}
        categories = [{"_idRow": 12, "_sName": "Skins", "_nItemCount": 25},
                      {"_idRow": 13, "_sName": "Audio", "_nItemCount": 8},
                      {"_idRow": 14, "_sName": "Empty", "_nItemCount": 0}]
        with patch("mudosd.gamebanana._json", side_effect=[categories, banana_page([mod], complete=False), profile,
                                                        banana_page([mod])]) as request:
            result = await self._rpc("categories")
            self.assertEqual(result, [{"id": "gamebanana:12", "name": "Skins", "count": 25, "source": "gamebanana"},
                                      {"id": "gamebanana:13", "name": "Audio", "count": 8, "source": "gamebanana"}])
            first, = await self._catalogue_page(category=result[0]["id"], query="Link")
            second, = await self._catalogue_page(category=result[0]["id"], source="gamebanana",
                                                 query="Link", cursor=first["nextCursor"])
            self.assertEqual(await self._rpc("categories"), result)
            detail = await self._rpc("detail", package="gamebanana:42")
            self.assertEqual(await self.mods.rpc_files(self.game["id"], "gamebanana:42"), detail["files"])
        self.assertEqual(request.call_count, 4)
        self.assertEqual(request.call_args_list[0].kwargs, {"_idGameRow": 6386, "_sSort": "count"})
        self.assertEqual(request.call_args_list[1].args, ("Mod/Index",))
        self.assertEqual(request.call_args_list[1].kwargs, {"_aFilters[Generic_Game]": 6386, "_nPerpage": 30,
                         "_nPage": 1, "_aFilters[Generic_Category]": "12", "_aFilters[Generic_Name]": "contains,Link"})
        self.assertEqual(request.call_args_list[3].kwargs["_nPage"], 2)
        item, = first["items"]
        self.assertEqual(second["items"], first["items"])
        self.assertEqual(item["description"], "Cool & new")
        self.assertEqual(item["category"], "Skins")
        self.assertEqual(item["thumbnail"], "https://images.gamebanana.com/img/ss/one-530.jpg")
        self.assertEqual(item["compatibility"], "compatible")
        self.assertEqual(detail["description"], "New skins & textures.\nTwo styles\nEnjoy! <3")
        self.assertEqual(detail["screenshots"], ["https://images.gamebanana.com/img/ss/one.jpg",
                                                "https://images.gamebanana.com/img/ss/two.jpg"])
        self.assertEqual((detail["author"], detail["version"], detail["downloads"], detail["likes"]), ("Maker", "2.0", 500, 12))
        self.assertEqual(detail["files"][0]["id"], "200")
        with (patch("mudosd.gamebanana._json", return_value=banana_profile(42, 5866, "mod.zip")),
              self.assertRaisesRegex(RpcError, "different game")):
            await self.mods.rpc_detail(self.game["id"], "gamebanana:43")

    async def test_thunderstore_schema_upgrade_categories_and_detail(self):
        from mudosd import thunderstore
        self.game.update(title="Inscryption", platform="windows")
        self.mods.store.root.mkdir(parents=True)
        path = self.mods.store.root / "inscryption.sqlite3"
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE packages (key TEXT PRIMARY KEY, payload TEXT)")
            db.execute("INSERT INTO packages VALUES ('old-package', '{}')")
        packages = [{"full_name": f"Author-Mod_{i}", "name": f"Mod_{i}", "owner": "Author",
                     "categories": cats, "is_deprecated": i == 3, "versions": [
                         {"version_number": "1.0.0", "description": "A &amp; B", "downloads": 100-i,
                          "icon": "https://gcdn.thunderstore.io/icon.png" if i == 0 else "http://bad.example/icon.png"}]}
                    for i, cats in enumerate([["Gameplay", "Audio", "Audio"], ["Gameplay"], [], ["Deprecated"]])]
        with (patch("mudosd.thunderstore.read_url", side_effect=[OSError("index unavailable"),
                    io.BytesIO(json.dumps(packages).encode())]) as read,
              patch("mudosd.gamebanana._json", side_effect=OSError("unreachable"))):
            categories = await self._rpc("categories")
            page, = await self._catalogue_page(category="thunderstore:Audio", query="mod")
            item, = page["items"]
            detail = await self._rpc("detail", package=item["id"])
            self.assertEqual(read.call_count, 2)
        self.assertEqual([(row["name"], row["count"]) for row in categories], [("Gameplay", 2), ("Audio", 1)])
        self.assertEqual(item["categories"], ["Gameplay", "Audio"])
        self.assertEqual(detail["description"], "A & B")
        self.assertEqual(detail["screenshots"], ["https://gcdn.thunderstore.io/icon.png"])
        with sqlite3.connect(path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], thunderstore.SCHEMA_VERSION)
        with patch("mudosd.thunderstore.read_url", side_effect=AssertionError("reuse upgraded cache")):
            catalogue = thunderstore.Thunderstore(self.mods.store.root).catalogue("inscryption")
        self.assertNotIn("old-package", catalogue)
        self.assertEqual(catalogue.detail("Author-Mod_1")["screenshots"], [])
        first, cursor = catalogue.page("", 1, 1, "Gameplay")
        second, end = catalogue.page("", int(cursor), 1, "Gameplay")
        self.assertEqual([first[0]["id"], second[0]["id"], end], ["Author-Mod_0", "Author-Mod_1", ""])

    async def test_workshop_metadata_tags_and_full_detail(self):
        self.game.update(provider="steam", id="steam:620", extra={"appId": "620"})
        steam = SteamProvider(self.ctx)
        self.ctx.library.provider = lambda _: steam
        item = {"id": 20, "app_id": 620, "kind": "Item", "title": "Map", "creator_name": "Maker",
                "short_description": "A short description", "tags": ["Map", "Co-op"],
                "preview_url": "https://steamusercontent.com/preview.jpg", "subscriptions": 125,
                "previews": ["https://steamusercontent.com/extra.jpg", "file:///etc/passwd"]}
        listing = {"app_id": 620, "items": [item], "next_cursor": ""}
        detail = {"item": item, "description": "[h1]Full map[/h1]\n[b]Description[/b] &amp; more",
                  "media": [{"kind": "image", "url": "https://steamusercontent.com/full.jpg"},
                            {"kind": "video", "url": "https://youtube.com/video"}]}
        with patch.object(steam, "_json", new=AsyncMock(side_effect=[listing, listing, detail])) as aurelia:
            tags = await self._rpc("categories")
            result, = await self._catalogue_page(category="workshop:Map", query="puzzle")
            full = await self._rpc("detail", package="workshop:20")
        self.assertEqual([cat["id"] for cat in tags], ["workshop:Co-op", "workshop:Map"])
        self.assertIsNone(tags[0]["count"])
        self.assertIn("--tag=Map", aurelia.call_args_list[1].args)
        self.assertIn("--search=puzzle", aurelia.call_args_list[1].args)
        self.assertEqual(aurelia.call_args_list[2].args, ("workshop", "show", "20"))
        mod, = result["items"]
        self.assertEqual(mod["description"], "A short description")
        self.assertEqual(mod["category"], "Map, Co-op")
        self.assertEqual(mod["subscriptions"], 125)
        self.assertEqual(full["description"], "Full map\nDescription & more")
        self.assertEqual(full["screenshots"], [item["preview_url"], item["previews"][0], detail["media"][0]["url"]])
        self.assertFalse(full["chooseFile"])
        self.assertEqual(full["compatibility"], "compatible")
        with (patch.object(steam, "_json", new=AsyncMock(return_value={"item": {**item, "app_id": 10}})),
              self.assertRaisesRegex(RpcError, "different game")):
            await self.mods.rpc_detail(self.game["id"], "workshop:20")
        with patch.object(steam, "_json", new=AsyncMock(return_value={**listing, "items": [{**item, "tags": []}]})):
            self.assertEqual(await self._rpc("categories"), [])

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

    async def test_missing_mod_folder_does_not_block_play(self):
        game_id = self.game["id"]
        (self.install / "file").write_text("base")
        mod = (await self._import("GoneMod", "file", "mod"))["mods"][0]
        self.mods.rpc_edit(game_id, mod["id"], "toggle")
        shutil.rmtree(self.mods._dir(game_id) / mod["id"])
        spec = LaunchSpec(["/bin/true"], cwd=str(self.install))
        with self.assertLogs("mudosd.mods", "WARNING") as logged:
            self.mods.prepare(self.game, spec)
        self.assertEqual(spec.argv, ["/bin/true"])
        self.assertTrue(any("GoneMod" in line for line in logged.output))

    async def test_missing_mod_folder_skipped_alongside_present_mod(self):
        game_id = self.game["id"]
        (self.install / "file").write_text("base")
        gone = (await self._import("GoneMod", "file", "gone"))["mods"][0]
        good = next(m for m in (await self._import("GoodMod", "other", "good"))["mods"] if m["name"] == "GoodMod")
        self.mods.rpc_edit(game_id, gone["id"], "toggle")
        self.mods.rpc_edit(game_id, good["id"], "toggle")
        shutil.rmtree(self.mods._dir(game_id) / gone["id"])
        spec = LaunchSpec(["/bin/true"], cwd=str(self.install))
        with patch("mudosd.mods.shutil.which", return_value="/usr/bin/bwrap"), \
                self.assertLogs("mudosd.mods", "WARNING") as logged:
            self.mods.prepare(self.game, spec)
        self.assertTrue(any("GoneMod" in line for line in logged.output))
        self.assertIn(str(self.mods._dir(game_id) / good["id"]), spec.argv)
        self.assertNotIn(str(self.mods._dir(game_id) / gone["id"]), spec.argv)

    def test_missing_emulator_overlay_folder_is_skipped(self):
        game_id = self.game["id"]
        profile_path = self.mods._dir(game_id) / "profile.json"
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        present = profile_path.parent / "good"
        present.mkdir()
        profile_path.write_text(json.dumps([
            {"id": "gone", "name": "Missing Textures", "kind": "textures", "enabled": True},
            {"id": "good", "name": "Present Textures", "kind": "textures", "enabled": True},
        ]))
        with self.assertLogs("mudosd.mods", "WARNING") as logged:
            patch_path, overlays = self.mods.emulator_profile(game_id)
        self.assertIsNone(patch_path)
        self.assertEqual(overlays, [present])
        self.assertTrue(any("Missing Textures" in line for line in logged.output))

    def test_local_game_mods_supported_and_uses_mod_path_with_case_insensitive_dlls(self):
        self.assertEqual(gamebanana._game_title("Need for Speed Carbon PC"), ("need for speed carbon", "pc"))
        self.assertEqual(gamebanana._game_title("Need for Speed Carbon Windows"), ("need for speed carbon", "windows"))
        self.assertEqual(gamebanana._game_title("PC Building Simulator"), ("pc building simulator", ""))

        mod_target = self.root / "prefix" / "drive_c" / "Games" / "NFSC"
        mod_target.mkdir(parents=True)
        local_game = {
            "id": "local:nfsc", "provider": "local", "title": "Need for Speed Carbon",
            "platform": "windows", "installed": True, "install_path": str(self.install),
            "extra": {"needsSetup": False, "modPath": str(mod_target)},
        }
        self.assertTrue(supported(local_game))
        self.assertFalse(supported({**local_game, "extra": {"needsSetup": True}}))

        profile_dir = self.mods._dir(local_game["id"])
        mod_dir = profile_dir / "asi"
        mod_dir.mkdir(parents=True)
        (mod_dir / "DINPUT8.dll").write_bytes(b"dll")
        (mod_dir / "Version.DLL").write_bytes(b"dll")
        (profile_dir / "profile.json").write_text(json.dumps([
            {"id": "asi", "name": "ASI Loader", "enabled": True},
        ]))
        spec = LaunchSpec(["/bin/true"], cwd=str(mod_target))
        with patch("mudosd.mods.shutil.which", return_value="/usr/bin/bwrap"):
            self.mods.prepare(local_game, spec)
        self.assertIn(str(mod_target.resolve()), spec.argv)
        self.assertNotIn(str(self.install.resolve()), spec.argv)
        self.assertEqual(spec.env.get("WINEDLLOVERRIDES"), "dinput8,version=native,builtin")
