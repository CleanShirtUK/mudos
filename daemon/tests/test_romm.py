"""RomM: sign-in input handling and platform mapping."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.providers.emulation import EmulationProvider  # noqa: E402
import tempfile  # noqa: E402

from mudosd.providers.romm import (_find_token, _normalise_url, _served_name,  # noqa: E402
                                   _version_key, pick_boot)


class SignInInput(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(_normalise_url("romm.example.org/"), "https://romm.example.org")
        self.assertEqual(_normalise_url(" http://10.0.0.5:8080/api "), "http://10.0.0.5:8080")
        self.assertEqual(_normalise_url("https://"), "")
        self.assertEqual(_normalise_url(""), "")

    def test_served_name(self):
        header = "attachment; filename=\"A%20B.chd\"; filename*=UTF-8''A%20B.chd"
        self.assertEqual(_served_name(header), "A B.chd")
        self.assertEqual(_served_name('attachment; filename="../../x.bin"'), "x.bin")
        self.assertEqual(_served_name(""), "")

    def test_token_found_anywhere(self):
        self.assertEqual(_find_token({"token": {"raw": "rmm_abc"}}), "rmm_abc")
        self.assertEqual(_find_token({"name": "x", "id": 3}), "")


class Platforms(unittest.TestCase):
    def test_romm_slugs_map_to_systems(self):
        emu = EmulationProvider.__new__(EmulationProvider)
        emu.systems = {}
        cases = {("psx", "ps"): "psx", ("ngc", "ngc"): "gamecube", ("dc", "dc"): "dreamcast",
                 ("arcade", "mame"): "arcade", ("genesis", "genesis"): "genesis",
                 ("nds", "nds"): "nds", ("gbc", "gbc"): "gbc"}
        for names, system in cases.items():
            with self.subTest(names):
                self.assertEqual(emu.system_for(*names).id, system)
        self.assertIsNone(emu.system_for("3do", "3do"))
        for names, system in {("2600", "atari2600"): "atari2600", ("switch", "switch"): "switch",
                              ("ps3", "ps3"): "ps3"}.items():
            with self.subTest(names):
                self.assertEqual(emu.system_for(*names).id, system)


class Boot(unittest.TestCase):
    def systems(self):
        emu = EmulationProvider.__new__(EmulationProvider)
        emu.systems = {}
        return emu

    def make(self, root, files):
        for name, size in files.items():
            path = Path(root) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * size)
        return sorted(Path(root).rglob("*.*"))

    def test_ps3_folder_boots_eboot(self):
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"PS3_GAME/USRDIR/EBOOT.BIN": 1, "PS3_GAME/PARAM.SFO": 1,
                                    "PS3_DISC.SFB": 1})
            self.assertEqual(pick_boot(self.systems().system_for("ps3"), roms).name, "EBOOT.BIN")

    def test_switch_folder_boots_base_game(self):
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"MK8 [v0].nsp": 50, "MK8 [v1.7].nsp": 9, "MK8 DLC.nsp": 20})
            self.assertEqual(pick_boot(self.systems().system_for("switch"), roms).name, "MK8 [v0].nsp")

    def test_experimental_platforms_select_only_supported_game_files(self):
        emu = self.systems()
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"data.bin": 80, "default.xex": 3, "other.xex": 3,
                                    "Game.iso": 60, "Game.xci": 20, "eboot.bin": 2})
            for system, filename in (("ps4", "eboot.bin"), ("xbox360", "default.xex"),
                                     ("xbox", "Game.iso"), ("switch2", "Game.xci")):
                with self.subTest(system=system):
                    self.assertEqual(pick_boot(emu.system_for(system), roms).name, filename)
            self.assertIsNone(pick_boot(emu.system_for("ps4"), roms[:1]))

    def test_playlist_first(self):
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"G (Disc 1).chd": 5, "G.m3u": 1})
            next(r for r in roms if r.suffix == ".m3u").write_text("G (Disc 1).chd\n")
            self.assertEqual(pick_boot(self.systems().system_for("psx"), roms).name, "G.m3u")

    def test_playlist_missing_discs_trimmed(self):
        """RomM's playlist names discs the server lacks: start from the ones
        there (RetroArch refuses the whole game over one missing), same name."""
        with tempfile.TemporaryDirectory() as root:
            roms = self.make(root, {"G (Disc 1).chd": 5, "G (Disc 2).chd": 5, "G.m3u": 1})
            m3u = next(r for r in roms if r.suffix == ".m3u")
            m3u.write_text("G (Disc 1).chd\nG (Disc 2).chd\nG (Disc 3).chd\nG (Disc 4).chd\n")
            with self.assertLogs("mudosd.providers.romm", "WARNING"):
                boot = pick_boot(self.systems().system_for("psx"), roms)
            self.assertEqual((boot.name, boot.parent.name), ("G.m3u", ".mudos"))
            self.assertEqual([(boot.parent / l).resolve() for l in boot.read_text().splitlines()],
                             [(m3u.parent / "G (Disc 1).chd").resolve(), (m3u.parent / "G (Disc 2).chd").resolve()])
            # Started again with the trimmed copy among the files: still the original's copy.
            self.assertEqual(pick_boot(self.systems().system_for("psx"), roms + [boot]), boot)

    def test_firmware_versions_order(self):
        names = ["Firmware 9.2.0.zip", "Firmware 19.0.0.zip", "Firmware 17.0.1.zip"]
        self.assertEqual(max(names, key=_version_key), "Firmware 19.0.0.zip")




class Catalogue(unittest.TestCase):
    """A whole catalogue pass against a fake server: games for emulated
    systems, and every ROM (emulated or not) in the index ports look in."""

    def test_entries_and_index(self):
        import asyncio
        import json
        from types import SimpleNamespace
        from mudosd.providers.romm import RommProvider

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            emu = EmulationProvider.__new__(EmulationProvider)
            emu.systems = {}
            notes = []
            ctx = SimpleNamespace(
                paths=SimpleNamespace(data=root, install_root=lambda pid: root / pid,
                                      provider_config=lambda pid: root / "cfg" / pid),
                library=SimpleNamespace(provider=lambda pid: emu, providers={}), db=SimpleNamespace(games=lambda _p: []),
                rpc=SimpleNamespace(notify=lambda m, p: notes.append(m)))
            romm = RommProvider(ctx)
            romm._auth = lambda: {"url": "https://romm.test", "token": "t"}
            rom = {"id": 7, "name": "Banjo-Kazooie", "fs_name": "Banjo-Kazooie.zip", "platform_id": 1,
                   "fs_size_bytes": 100, "sha1_hash": "DED6EE", "md5_hash": "", "crc_hash": "fb7ffb10"}
            other = {**rom, "id": 8, "name": "Some PS4 Game", "platform_id": 2}
            answers = {"/api/platforms": [{"id": 1, "slug": "n64", "fs_slug": "n64", "rom_count": 1},
                                          {"id": 2, "slug": "ps4", "fs_slug": "ps4", "rom_count": 1}]}
            romm._get_json = lambda path, auth=None: answers.get(path) or {"items": [rom, other], "total": 2}
            entries = asyncio.run(romm.catalogue())
            self.assertEqual([e["title"] for e in entries], ["Banjo-Kazooie", "Some PS4 Game"])
            index = romm.rom_index()
            self.assertEqual([(r["platform"], r["sha1"]) for r in index], [("n64", "ded6ee"), ("ps4", "ded6ee")])
            self.assertEqual(json.loads((root / "romm-index.json").read_text()), index)
            self.assertIn("romm.indexChanged", notes)

    def test_malformed_rows_are_skipped_without_aborting_refresh(self):
        import asyncio
        from types import SimpleNamespace
        from mudosd.providers.romm import RommProvider

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            emu = EmulationProvider.__new__(EmulationProvider)
            emu.systems = {}
            ctx = SimpleNamespace(
                paths=SimpleNamespace(data=root, install_root=lambda pid: root / pid,
                                      provider_config=lambda pid: root / "cfg" / pid),
                library=SimpleNamespace(provider=lambda pid: emu, providers={}),
                db=SimpleNamespace(games=lambda _p: []),
                rpc=SimpleNamespace(notify=lambda _m, _p: None))
            romm = RommProvider(ctx)
            romm._auth = lambda: {"url": "https://romm.test", "token": "t"}
            good = {"id": 1, "name": "Good Game", "fs_name": "Good.zip", "platform_id": 1, "fs_size_bytes": 100}
            bad_rows = [
                {**good, "id": True},
                {**good, "id": 2, "fs_size_bytes": "not-a-number"},
                {**good, "id": 3, "metadatum": ["not-a-dict"]},
                {**good, "id": 4, "igdb_metadata": {"genres": 123}},
                {**good, "id": 5, "metadatum": {"developers": [None]}},
                {**good, "id": 6, "platform_id": ["unhashable"]},
            ]
            answers = {
                "/api/platforms": [
                    None,
                    {"slug": "missing-id"},
                    {"id": ["bad"], "slug": "n64", "fs_slug": "n64", "rom_count": 1},
                    {"id": 1, "slug": "n64", "fs_slug": "n64", "rom_count": 1},
                ],
            }
            romm._get_json = lambda path, auth=None: answers.get(path) or {"items": [*bad_rows, good], "total": 7}
            with self.assertLogs("mudosd.providers.romm", "WARNING") as logged:
                entries = asyncio.run(romm.catalogue())
            self.assertEqual([e["title"] for e in entries], ["Good Game"])
            self.assertEqual([r["id"] for r in romm.rom_index()], [1])
            self.assertGreaterEqual(len(logged.output), len(bad_rows) + 3)

    def test_malformed_slug_and_size_rows_do_not_break_db_or_ports(self):
        import asyncio
        import json
        from types import SimpleNamespace
        from mudosd.db import Database
        from mudosd.providers.ports import PortsProvider
        from mudosd.providers.romm import RommProvider

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "mudos.db")
            self.addCleanup(db.conn.close)
            emu = EmulationProvider.__new__(EmulationProvider)
            emu.systems = {}
            ctx = SimpleNamespace(
                paths=SimpleNamespace(data=root, install_root=lambda pid: root / pid,
                                      provider_config=lambda pid: root / "cfg" / pid),
                library=SimpleNamespace(provider=lambda pid: emu, providers={}),
                db=db,
                rpc=SimpleNamespace(notify=lambda _m, _p: None))
            romm = RommProvider(ctx)
            romm._auth = lambda: {"url": "https://romm.test", "token": "t"}
            huge_json = json.loads('{"fs_size_bytes": 1e999}')["fs_size_bytes"]
            good = {"id": 10, "name": "Good ROM", "fs_name": "Good.n64", "platform_id": 2,
                    "fs_size_bytes": (1 << 63) - 1}
            good_unmapped = {"id": 11, "name": "Bad Platform Game", "fs_name": "Other.bin",
                             "platform_id": 1, "fs_size_bytes": 100}
            bad_rows = [
                {**good, "id": 20, "fs_size_bytes": 1 << 63},
                {**good, "id": 21, "fs_size_bytes": huge_json},
                {**good, "id": 22, "fs_size_bytes": float("nan")},
                {**good, "id": 23, "fs_size_bytes": -1},
                {**good, "id": 24, "fs_size_bytes": True},
                {**good, "id": 25, "fs_size_bytes": False},
                {**good, "id": 26, "fs_size_bytes": 1e20},
                {**good, "id": 27, "fs_size_bytes": "1e999"},
                # Invalid size on a non-emulated platform must still be excluded from index.
                {**good_unmapped, "id": 28, "platform_id": 3, "fs_size_bytes": 1 << 63},
            ]
            answers = {
                "/api/platforms": [
                    {"id": 1, "slug": ["n64"], "fs_slug": "n64", "rom_count": 1},
                    {"id": 4, "slug": "n64", "fs_slug": ["bad"], "rom_count": 1},
                    {"id": 5, "slug": None, "fs_slug": "n64", "rom_count": 1},
                    {"id": 2, "slug": "n64", "fs_slug": "n64", "rom_count": 1},
                    {"id": 3, "slug": "ps4", "fs_slug": "ps4", "rom_count": 1},
                ],
            }
            romm._get_json = lambda path, auth=None: answers.get(path) or {
                "items": [*bad_rows, good_unmapped, good], "total": len(bad_rows) + 2,
            }
            with self.assertLogs("mudosd.providers.romm", "WARNING"):
                entries = asyncio.run(romm.catalogue())

            self.assertEqual([e["key"] for e in entries], ["10"])
            index = romm.rom_index()
            self.assertEqual([r["id"] for r in index], [11, 10])
            self.assertTrue(all(isinstance(r["platform"], str) for r in index))
            self.assertEqual(index[0]["platform"], "")

            # Consumer 1: SQLite insertion must succeed without OverflowError.
            db.sync_provider("romm", entries)
            stored = db.games("romm")
            self.assertEqual([g["key"] for g in stored], ["10"])
            self.assertEqual(stored[0]["download_size"], (1 << 63) - 1)

            # Consumer 2: PortsProvider._romm_match must succeed without TypeError.
            ports = PortsProvider.__new__(PortsProvider)
            hit = ports._romm_match(
                {"consoles": ["n64"], "games": [{"title": "Good ROM"}]},
                {"extensions": ["n64"]},
                index,
            )
            self.assertIsNotNone(hit)
            self.assertEqual(hit["id"], 10)

            # Reloading a persisted index containing a list platform drops the bad row.
            (root / "romm-index.json").write_text(json.dumps([
                {"id": 99, "name": "Corrupt", "file": "Corrupt.n64", "platform": ["n64"], "size": 10},
                {"id": 10, "name": "Good ROM", "file": "Good.n64", "platform": "n64", "size": 10},
            ]))
            romm._index = None
            self.assertEqual([r["id"] for r in romm.rom_index()], [10])

    def test_malformed_rom_name_falls_back_to_stem_for_ports_and_reload(self):
        import asyncio
        import json
        from types import SimpleNamespace
        from mudosd.db import Database
        from mudosd.providers.ports import PortsProvider
        from mudosd.providers.romm import RommProvider

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "mudos.db")
            self.addCleanup(db.conn.close)
            emu = EmulationProvider.__new__(EmulationProvider)
            emu.systems = {}
            ctx = SimpleNamespace(
                paths=SimpleNamespace(data=root, install_root=lambda pid: root / pid,
                                      provider_config=lambda pid: root / "cfg" / pid),
                library=SimpleNamespace(provider=lambda pid: emu, providers={}),
                db=db,
                rpc=SimpleNamespace(notify=lambda _m, _p: None))
            romm = RommProvider(ctx)
            romm._auth = lambda: {"url": "https://romm.test", "token": "t"}
            bad_name = {"id": 31, "name": ["bad"], "fs_name": "Star Fox 64.n64",
                        "platform_id": 2, "fs_size_bytes": 100}
            blank_name = {"id": 32, "name": "   ", "fs_name": "F-Zero X.n64",
                          "platform_id": 2, "fs_size_bytes": 100}
            answers = {"/api/platforms": [{"id": 2, "slug": "n64", "fs_slug": "n64", "rom_count": 2}]}
            romm._get_json = lambda path, auth=None: answers.get(path) or {
                "items": [bad_name, blank_name], "total": 2,
            }
            entries = asyncio.run(romm.catalogue())
            self.assertEqual([e["title"] for e in entries], ["Star Fox 64", "F-Zero X"])
            index = romm.rom_index()
            self.assertEqual([r["name"] for r in index], ["Star Fox 64", "F-Zero X"])

            ports = PortsProvider.__new__(PortsProvider)
            hit = ports._romm_match(
                {"consoles": ["n64"], "games": [{"title": "Star Fox 64"}]},
                {"extensions": ["n64"]},
                index,
            )
            self.assertIsNotNone(hit)
            self.assertEqual(hit["id"], 31)

            # Reloading a cached index with non-string name sanitizes via stem and matches cleanly.
            (root / "romm-index.json").write_text(json.dumps([
                {"id": 41, "name": ["bad"], "file": "Mario Kart 64.n64", "platform": "n64", "size": 100,
                 "sha1": "", "md5": "", "crc": ""},
                {"id": 42, "name": ["bad"], "file": "", "platform": "n64", "size": 100,
                 "sha1": "", "md5": "", "crc": ""},
            ]))
            romm._index = None
            reloaded = romm.rom_index()
            self.assertEqual([(r["id"], r["name"]) for r in reloaded], [(41, "Mario Kart 64")])
            hit2 = ports._romm_match(
                {"consoles": ["n64"], "games": [{"title": "Mario Kart 64"}]},
                {"extensions": ["n64"]},
                reloaded,
            )
            self.assertIsNotNone(hit2)
            self.assertEqual(hit2["id"], 41)

class DiscListOnlyTest(unittest.TestCase):
    """RomM's Valkyrie Profile is a folder with only its 72-byte .m3u: the
    discs it names are not on the server, so it says so instead of
    installing something that starts nothing."""

    def check(self, rom, exts=("cue", "bin", "chd", "m3u", "pbp")):
        from mudosd.providers.romm import _unplayable
        from types import SimpleNamespace
        return _unplayable(rom, SimpleNamespace(extensions=list(exts)))

    def test_lone_disc_list(self):
        rom = {"fs_name": "Valkyrie Profile (USA)", "has_simple_single_file": False,
               "has_nested_single_file": True, "has_multiple_files": False, "fs_size_bytes": 72}
        self.assertIn("disc list", self.check(rom))

    def test_discs_with_their_list_are_fine(self):
        rom = {"fs_name": "Legend of Dragoon, The (USA)", "has_simple_single_file": False,
               "has_nested_single_file": False, "has_multiple_files": True, "fs_size_bytes": 496506572}
        self.assertEqual(self.check(rom), "")

    def test_one_disc_in_a_folder_is_fine(self):
        rom = {"has_nested_single_file": True, "fs_size_bytes": 482492749}
        self.assertEqual(self.check(rom), "")

    def test_disc_system_without_extensions(self):
        from types import SimpleNamespace
        from mudosd.providers.romm import _unplayable
        rom = {"has_nested_single_file": True, "fs_size_bytes": 90}
        self.assertTrue(_unplayable(rom, SimpleNamespace(id="ps2", extensions=[])))
        self.assertFalse(_unplayable(rom, SimpleNamespace(id="nes", extensions=["nes"])))

    def test_small_cartridge_games_are_fine(self):
        rom = {"has_nested_single_file": True, "fs_size_bytes": 32768}
        self.assertEqual(self.check(rom, exts=("gb", "gbc", "zip")), "")

class LocalAddressTest(unittest.TestCase):
    """The address at home is used once it has answered; the public one
    until then and whenever it does not (F7). Adding it keeps the token."""

    def provider(self, root):
        from types import SimpleNamespace
        from mudosd.providers.romm import RommProvider
        ctx = SimpleNamespace(paths=SimpleNamespace(data=root, install_root=lambda pid: root / pid,
                                                    provider_config=lambda pid: root / "cfg" / pid))
        return RommProvider(ctx)

    def test_local_used_only_when_it_answers(self):
        import time
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            romm = self.provider(Path(tmp))
            romm._save_auth("https://romm.example", "rmm_t", "http://192.168.0.5:8080")
            with mock.patch("threading.Thread") as thread:
                self.assertEqual(romm._auth()["url"], "https://romm.example")   # not checked yet
                thread.assert_called_once()
                romm._check_local = lambda local: None
            romm._local_seen = ("http://192.168.0.5:8080", True, time.monotonic())
            auth = romm._auth()
            self.assertEqual((auth["url"], auth["publicUrl"]), ("http://192.168.0.5:8080", "https://romm.example"))
            romm._local_seen = ("http://192.168.0.5:8080", False, time.monotonic())
            self.assertEqual(romm._auth()["url"], "https://romm.example")

    def test_adding_local_keeps_token(self):
        import asyncio
        import json
        with tempfile.TemporaryDirectory() as tmp:
            romm = self.provider(Path(tmp))
            romm._save_auth("https://romm.example", "rmm_t")
            romm._get_json = lambda path, auth=None: [{"id": 1}]
            asyncio.run(romm.sign_in_complete({"url": "https://romm.example", "code": "",
                                               "localUrl": "192.168.0.5:8080"}))
            saved = json.loads(romm._auth_file.read_text())
            self.assertEqual(saved["token"], "rmm_t")
            self.assertEqual(saved["localUrl"], "http://192.168.0.5:8080")

    def test_unmatched_rom_title_is_cleaned_while_matched_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            romm = self.provider(Path(tmp))
            from mudosd.providers.emulation import load_systems
            system = load_systems()["3ds"]
            unmatched = romm._entry(
                {
                    "id": 3584,
                    "name": "Super Mario 3D Land (USA) (En,Fr,Es) Decrypted",
                    "fs_name": "Super Mario 3D Land (USA) (En,Fr,Es) Decrypted.3ds",
                    "fs_name_no_ext": "Super Mario 3D Land (USA) (En,Fr,Es) Decrypted",
                    "platform_id": 139,
                    "igdb_id": 0,
                    "sgdb_id": 0,
                },
                system,
            )
            self.assertEqual(unmatched["title"], "Super Mario 3D Land")
            # Libretro thumbnail keeps the raw No-Intro filename stem.
            self.assertIn("Decrypted", unmatched["art"]["cover"])
            matched = romm._entry(
                {
                    "id": 3585,
                    "name": "Super Mario 3D Land (Special)",
                    "fs_name": "Super Mario 3D Land (USA) Decrypted.3ds",
                    "fs_name_no_ext": "Super Mario 3D Land (USA) Decrypted",
                    "platform_id": 139,
                    "igdb_id": 1074,
                    "sgdb_id": 0,
                },
                system,
            )
            self.assertEqual(matched["title"], "Super Mario 3D Land (Special)")


if __name__ == "__main__":
    unittest.main()
