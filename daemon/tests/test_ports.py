"""PC ports from Quiver's catalogue: which are listed, where their game
comes from, and checking the copy the player sends."""
import hashlib
import os
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import errno
import io
import tarfile
from unittest.mock import patch

from mudosd.providers.ports import (
    OLD_ROMS,
    ROMS,
    PortsProvider,
    _as_wanted,
    _data_dir,
    _holding,
    _link_or_copy,
    _link_tree,
    _main_file,
    _overlay,
    _path_size_no_follow,
    _read_state,
    _show_roms,
    _unpack,
    _write_state,
    check_dump,
    find_executable,
    how,
    pick_asset,
    pick_dump,
    pick_env,
    recomp_ids,
    suitable,
    supply_kind,
    wants,
)

ROM = bytes(range(256)) * 64     # 16 KiB, big-endian ("z64")
ROM = bytes.fromhex("80371240") + ROM[4:]
SHA1 = hashlib.sha1(ROM).hexdigest()


def entry(**over):
    e = {"slug": "x", "name": "X", "projectType": "port", "supportedOS": ["linux"], "consoles": ["n64"],
         "verified": {"version": "1", "pinned": True}, "games": [{"title": "Banjo-Kazooie"}],
         "launcher": {"setupFiles": [{"id": "rom", "label": "Banjo ROM", "destination": "bk.z64",
                                      "extensions": ["z64"], "accepted": [{"algo": "sha1", "value": SHA1}]}]}}
    e.update(over)
    return e


class SuitableTest(unittest.TestCase):
    def test_listed(self):
        self.assertTrue(suitable(entry()))

    def test_pc_data_and_folders_and_unpinned_are_not(self):
        self.assertFalse(suitable(entry(consoles=["pc"])))
        self.assertFalse(suitable(entry(verified={"version": "1", "pinned": False})))
        folder = entry()
        folder["launcher"]["setupFiles"][0]["kind"] = "folder"
        self.assertFalse(suitable(folder))
        nowhere = entry()
        del nowhere["launcher"]["setupFiles"][0]["destination"]
        self.assertFalse(suitable(nowhere))


class DumpTest(unittest.TestCase):
    def test_byte_swapped_dump_is_put_in_order_and_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            swapped = bytearray(ROM)
            swapped[0::2], swapped[1::2] = ROM[1::2], ROM[0::2]
            path = Path(tmp) / "bk.v64"
            path.write_bytes(bytes(swapped))
            fixed = _as_wanted(path, entry()["launcher"]["setupFiles"][0])
            self.assertEqual(fixed.read_bytes(), ROM)
            self.assertEqual(check_dump(fixed, entry()["launcher"]["setupFiles"][0]), (True, ""))

    def test_other_version_is_refused_by_name(self):
        setup = {"id": "rom", "accepted": [{"algo": "sha1", "value": "00" * 20, "label": "USA 1.0"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.z64"
            path.write_bytes(ROM)
            ok, why = check_dump(path, setup)
            self.assertFalse(ok)
            self.assertIn("USA 1.0", why)

    def test_crc32_verifies(self):
        setup = {"id": "rom", "accepted": [], "crc32": [{"value": f"{zlib.crc32(ROM):08x}"}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.z64"
            path.write_bytes(ROM)
            self.assertTrue(check_dump(path, setup)[0])


class DiscAndArcadeTest(unittest.TestCase):
    def test_cue_comes_with_its_tracks_when_a_track_is_the_dump(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Game (Track 1).bin").write_bytes(ROM)
            (root / "Game (Track 2).bin").write_bytes(b"audio")
            (root / "Game.cue").write_text('FILE "Game (Track 1).bin" BINARY\n  TRACK 01 MODE2/2352\n'
                                           'FILE "Game (Track 2).bin" BINARY\n  TRACK 02 AUDIO\n')
            setup = {"id": "disc", "extensions": ["cue"], "accepted": [{"algo": "sha1", "value": SHA1}]}
            main, extras, why = pick_dump(sorted(root.iterdir()), setup)
            self.assertEqual(main.name, "Game.cue", why)
            self.assertEqual(sorted(t.name for t in extras), ["Game (Track 1).bin", "Game (Track 2).bin"])

    def test_arcade_zip_is_taken_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sonic.zip"
            path.write_bytes(ROM)
            setup = {"id": "set", "extensions": ["zip"], "accepted": [{"algo": "sha1", "value": SHA1}]}
            self.assertEqual(pick_dump([path], setup)[0], path)

    def test_wrong_kind_says_what_it_takes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.txt"
            path.write_text("hi")
            self.assertIn(".cue", pick_dump([path], {"id": "d", "extensions": ["cue"], "accepted": []})[2])


class ReleaseTest(unittest.TestCase):
    def test_linux_appimage_first(self):
        assets = [{"filename": "x-win.zip", "os": "windows", "architecture": "x64", "format": "zip"},
                  {"filename": "x-linux.zip", "os": "linux", "architecture": "x64", "format": "zip"},
                  {"filename": "x.AppImage", "os": "linux", "architecture": "unknown", "format": "appimage"},
                  {"filename": "x-aarch64.AppImage", "os": "linux", "architecture": "unknown", "format": "appimage"}]
        self.assertEqual(pick_asset(assets, "")["filename"], "x.AppImage")

    def test_executable_by_glob(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "soh.appimage").write_bytes(b"\x7fELF")
            (root / "readme.txt").write_text("")
            self.assertEqual(find_executable(root, {"preferredExecutables": {"linux": ["soh.appimage"]}}).name,
                             "soh.appimage")
            self.assertEqual(find_executable(root, {}).name, "soh.appimage")


class KindsTest(unittest.TestCase):
    def test_asks_in_the_game(self):
        e = entry(launcher={})
        self.assertEqual(how(e), "pick")
        [rom] = wants(e)
        self.assertTrue(rom["pick"])
        self.assertIn("z64", rom["extensions"])
        self.assertEqual(rom["label"], "Banjo-Kazooie")

    def test_discs_and_pc_data_need_more(self):
        self.assertEqual(how(entry(launcher={}, consoles=["ps2"])), "pick")
        self.assertIn("cue", wants(entry(launcher={}, consoles=["ps1"]))[0]["extensions"])
        self.assertEqual(how(entry(launcher={}, consoles=["x360"])), "send")
        self.assertIsNone(how(entry(launcher={}, consoles=["pc"])))
        self.assertEqual(how(entry(consoles=["pc"]), {"x": {}}), "pc")
        self.assertEqual(how(entry()), "auto")

    def test_one_file_it_asks_for(self):
        named = {"id": "rom", "label": "Banjo-Tooie ROM", "extensions": ["z64"],
                 "accepted": [{"algo": "sha1", "value": SHA1}]}
        self.assertEqual(how(entry(launcher={"setupFiles": [named]})), "pick")
        self.assertEqual(wants(entry(launcher={"setupFiles": [named]})), [named])   # its hashes are kept
        self.assertIsNone(how(entry(launcher={"setupFiles": [named, {**named, "id": "two"}]})))
        self.assertIsNone(how(entry(launcher={"setupFiles": [{**named, "kind": "folder"}]})))
        # Given through the port's own setup (recomplauncher.json).
        self.assertEqual(how(entry(launcher={"setupFiles": [{**named, "portInput": "disc1"}]})), "auto")

    def test_n64recomp_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "Zelda64Recompiled"
            exe.write_bytes(b"\x7fELF" + b"\0" * 60 + b"mod_config\0mm.n64.us.1.0\0bk.n64.jp\0notmm.n64.us.1.0x")
            self.assertEqual(recomp_ids(exe), ["bk.n64.jp", "mm.n64.us.1.0"])
            other = Path(tmp) / "other"
            other.write_bytes(b"\x7fELF" + b"\0" * 60 + b"mm.n64.us.1.0\0")
            self.assertEqual(recomp_ids(other), [])

    def test_pick_env(self):
        self.assertEqual(pick_env(""), {})


class SentTest(unittest.TestCase):
    def test_kinds(self):
        folder = {"id": "assets", "kind": "folder", "destination": "assets", "label": "CoD2 dump",
                  "contains": ["default.xbe", "media"]}
        self.assertEqual(how(entry(consoles=["og xbox"], launcher={"setupFiles": [folder]})), "send")
        no_place = {**folder, "destination": ""}
        self.assertIsNone(how(entry(consoles=["og xbox"], launcher={"setupFiles": [no_place]})))
        [game] = wants(entry(consoles=["switch"], launcher={}))
        self.assertEqual((game["kind"], game["extensions"][0]), ("any", "nsp"))

    def test_finds_the_dump_and_its_main_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            sent = Path(tmp) / "upload"
            dump = sent / "CoD2BRO"
            (dump / "media").mkdir(parents=True)
            (dump / "Default.xbe").write_bytes(b"x")
            self.assertEqual(_holding(sent, ["default.xbe", "media"]), dump)
            self.assertIsNone(_holding(sent, ["eboot.bin"]))
            self.assertEqual(_main_file(sent, {"extensions": ["iso"]}), dump / "Default.xbe")
            (Path(tmp) / "img").mkdir()
            (Path(tmp) / "img" / "game.iso").write_bytes(b"x" * 10)
            self.assertEqual(_main_file(Path(tmp) / "img", {"extensions": ["iso"]}).name, "game.iso")

    def test_upload_paths(self):
        from mudosd.companion import _safe_relpath
        self.assertEqual(_safe_relpath("Game/media/a.bin"), "Game/media/a.bin")
        self.assertEqual(_safe_relpath("../etc/passwd"), "")
        self.assertEqual(_safe_relpath("/abs/x"), "abs/x")


class SupplyTest(unittest.TestCase):
    """The console's own keys and firmware (for its emulators) go to ports."""

    def test_kinds(self):
        keys = {"id": "prod", "label": "prod.keys", "extensions": ["keys"], "portInput": "keys"}
        self.assertEqual(supply_kind("switch", keys), "switch-keys")
        self.assertEqual(supply_kind("switch", {"label": "title.keys", "extensions": ["keys"]}), "switch-title-keys")
        self.assertEqual(supply_kind("switch", {"role": "key", "label": "Your Switch's keys"}), "switch-keys")
        self.assertEqual(supply_kind("ps3", {"label": "PS3 firmware", "extensions": ["pup"]}), "ps3-firmware")
        self.assertEqual(supply_kind("switch", {"label": "The game", "extensions": ["nsp"]}), "")
        self.assertEqual(supply_kind("x360", keys), "")

    def test_a_port_needing_keys_and_the_game_is_listed(self):
        game = {"id": "game", "label": "Skyward Sword HD", "extensions": ["nsp"], "portInput": "game"}
        keys = {"id": "prod", "label": "prod.keys", "extensions": ["keys"], "portInput": "keys"}
        self.assertEqual(how(entry(consoles=["switch"], launcher={"setupFiles": [game, keys]})), "send")
        flagged = {"id": "prod-keys", "label": "prod.keys", "extensions": ["keys"], "flag": "--keys"}
        self.assertEqual(how(entry(consoles=["switch"], launcher={"setupFiles": [flagged]})), "send")

    def test_pick_env_carries_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            from mudosd.providers import ports
            lib = Path(tmp) / "libmudos-pick.so"
            lib.touch()
            old, ports.PICK_DIR = ports.PICK_DIR, Path(tmp)
            try:
                env = pick_env("/g/game.nsp", "", {"keys": "/b/prod.keys"})
            finally:
                ports.PICK_DIR = old
            self.assertEqual(env["MUDOS_PICK_EXTRA"], "keys=/b/prod.keys")
            self.assertEqual(env["MUDOS_PICK_FOLDER"], "/g")


class PcGameTest(unittest.TestCase):
    def test_finds_the_data_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "Oddworld Abes Oddysee"
            (game / "Data").mkdir(parents=True)
            for name in ("S1.LVL", "r1.lvl", "x.exe"):
                (game / "Data" / name).touch()
            self.assertEqual(_data_dir(game, ["s1.lvl", "r1.lvl"]), game / "Data")
            self.assertIsNone(_data_dir(game, ["st.lvl"]))

    def test_overlay_leaves_the_game_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            game, port = Path(tmp) / "game", Path(tmp) / "port"
            (game / "maps").mkdir(parents=True)
            (game / "maps" / "a.map").write_text("game")
            (game / "Amnesia").write_text("old program")
            (port / "maps").mkdir(parents=True)
            (port / "maps" / "b.map").write_text("port")
            exe = port / "Amnesia"
            exe.write_bytes(b"\x7fELF" + b"\0" * 60)
            exe.chmod(0o755)
            dest = _overlay(game, port, port / ".mudos-play" / "tdd")
            self.assertEqual((dest / "maps" / "a.map").read_text(), "game")
            self.assertEqual((dest / "maps" / "b.map").read_text(), "port")
            self.assertFalse((dest / "Amnesia").is_symlink())          # the port's program, copied
            self.assertEqual((game / "Amnesia").read_text(), "old program")
            self.assertEqual(sorted(p.name for p in (game / "maps").iterdir()), ["a.map"])

    def test_folder_holding_a_file_of_its_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "opengorky-linux-x86_64.tar.xz"
            with tarfile.open(archive, "w:xz") as tf:
                for name in ("opengorky/opengorky", "opengorky/README.md"):
                    info = tarfile.TarInfo(name)
                    info.size = 2
                    tf.addfile(info, io.BytesIO(b"hi"))
            dest = Path(tmp) / "out"
            dest.mkdir()
            _unpack(archive, dest)
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["README.md", "opengorky"])
            self.assertTrue((dest / "opengorky").is_file())

    def test_debian_package_in_a_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w:gz") as tf:
                body = b"#!/bin/sh\n"
                info = tarfile.TarInfo("./usr/bin/relive")
                info.size, info.mode = len(body), 0o755
                tf.addfile(info, io.BytesIO(body))
            members = [("debian-binary", b"2.0\n"), ("control.tar.gz", b""), ("data.tar.gz", data.getvalue())]
            deb = b"!<arch>\n" + b"".join(
                f"{n:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(d):<10}`\n".encode() + d + (b"\n" if len(d) % 2 else b"")
                for n, d in members)
            import zipfile
            archive = Path(tmp) / "Linux-relive.deb.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("relive-0.1-Linux.deb", deb)
            dest = Path(tmp) / "out"
            dest.mkdir()
            _unpack(archive, dest)
            exe = find_executable(dest, {"preferredExecutables": {"linux": ["relive"]}})
            self.assertEqual(exe.relative_to(dest).as_posix(), "bin/relive")


class PlayWithTest(unittest.TestCase):
    def setUp(self):
        from mudosd import library
        self.lib = library
        library.VIA.clear(); library.PLAY_WITH.clear()
        self.addCleanup(library.VIA.clear)
        self.addCleanup(library.PLAY_WITH.clear)

    def test_choice(self):
        play_via, VIA, PLAY_WITH = self.lib.play_via, self.lib.VIA, self.lib.PLAY_WITH
        game = {"id": "steam:15700", "installed": True}
        self.assertEqual(play_via(game), "")                       # no port
        VIA["steam:15700"] = ["ports:relive~ao"]
        self.assertEqual(play_via(game), "")                       # not chosen: the game itself
        PLAY_WITH["steam:15700"] = "ports:relive~ao"
        self.assertEqual(play_via(game), "ports:relive~ao")
        PLAY_WITH["steam:15700"] = "game"
        self.assertEqual(play_via(game), "")
        rom = {"id": "romm:1", "installed": False}                 # only the port is installed
        VIA["romm:1"] = ["ports:zelda"]
        PLAY_WITH["romm:1"] = "game"
        self.assertEqual(play_via(rom), "ports:zelda")

    def test_pick_asset_skips_flatpak_zip(self):
        from mudosd.providers.ports import pick_asset

        assets = [
            {"filename": "BanjoRecompiled-v1.0.2-Linux-Flatpak-X64.zip", "os": "linux", "architecture": "x64", "format": "zip"},
            {"filename": "BanjoRecompiled-v1.0.2-Linux-X64.tar.gz", "os": "linux", "architecture": "x64", "format": "tar.gz"},
        ]
        chosen = pick_asset(assets, "")
        self.assertEqual(chosen["filename"], "BanjoRecompiled-v1.0.2-Linux-X64.tar.gz")

    def test_find_executable_finds_single_nested_elf(self):
        import tempfile

        from mudosd.providers.ports import find_executable

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "bin" / "sub" / "mygame"
            nested.parent.mkdir(parents=True)
            nested.write_bytes(b"\x7fELF\x02\x01\x01\x00")
            self.assertEqual(find_executable(root, {}), nested)

    def test_recomp_launcher_falls_back_to_appimage_exe(self):
        import asyncio
        import tempfile
        from unittest import mock

        from mudosd.providers.ports import PortsProvider

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "game"
            folder.mkdir()
            appimage = folder / "CircleMoon-Linux-x64.AppImage"
            appimage.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02\x00")
            p = PortsProvider.__new__(PortsProvider)
            p.ctx = mock.Mock()
            p.ctx.paths.data = root / "data"
            manifest = {"format": 1, "start": {"program": ["circlemoon"], "args": []}}
            entry = {"slug": "circlemoon", "name": "CircleMoon", "projectName": "CircleMoon"}
            res = asyncio.run(p._recomp_launcher(entry, manifest, folder, appimage, [], mock.Mock()))
            self.assertEqual(res["argv"][0], str(appimage))
            self.assertEqual(res["env"]["APPIMAGE_EXTRACT_AND_RUN"], "1")

    def test_launch_pc_port_relinks_stale_store_path(self):
        import asyncio
        import json
        import tempfile

        from mudosd.providers.ports import PortsProvider

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "ports" / "relive"
            folder.mkdir(parents=True)
            exe = folder / "relive"
            exe.write_bytes(b"\x7fELF")
            stale_dir = root / "steam-old" / "Oddworld Abes Oddysee"
            new_dir = root / "steam-new" / "Oddworld Abes Oddysee"
            new_dir.mkdir(parents=True)
            (new_dir / "abedata.dat").write_bytes(b"ok")
            (folder / ".mudos-port.json").write_text(json.dumps({
                "slug": "relive",
                "version": "1.1.0",
                "exe": "relive",
                "games": {"ao": {"cwd": str(stale_dir), "args": ["--data={data}"], "data": str(stale_dir)}},
            }))
            entry = {"slug": "relive", "projectName": "R.E.L.I.V.E."}
            p = PortsProvider.__new__(PortsProvider)
            p.adapters = {
                "relive": {
                    "games": [{"id": "ao", "title": "Oddworld: Abe's Oddysee",
                               "files": ["abedata.dat"], "args": ["--data={data}"]}]
                }
            }
            p._chosen = lambda: {"relive": entry}
            p._folder = lambda _e: folder
            p._owned = lambda _spec: {"provider": "steam", "installed": True, "install_path": str(new_dir)}
            spec = asyncio.run(p.launch({"key": "relive~ao", "title": "Oddworld: Abe's Oddysee"}))
            self.assertEqual(spec.cwd, str(new_dir))
            self.assertEqual(spec.argv, [str(exe), f"--data={new_dir}"])
            saved = json.loads((folder / ".mudos-port.json").read_text())
            self.assertEqual(saved["games"]["ao"]["data"], str(new_dir))


class Switch2SendRecompTest(unittest.IsolatedAsyncioTestCase):
    def _mkw_entry(self) -> dict:
        return {
            "slug": "mario-kart-world-mkw-recomp",
            "name": "Mario Kart World",
            "projectName": "mkw-recomp",
            "projectType": "port",
            "consoles": ["switch2"],
            "supportedOS": ["linux", "windows"],
            "verified": {"pinned": True, "version": "v0.1.28"},
            "launcher": {},
            "games": [{"title": "Mario Kart World"}],
        }

    async def test_rpc_for_game_matches_switch2_romm_and_local_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            game_dir = root / "Mario Kart World"
            game_dir.mkdir()
            (game_dir / "game.nup").write_bytes(b"nup")
            mkw = self._mkw_entry()

            romm_game = {
                "id": "romm:99", "provider": "romm", "key": "99",
                "title": "Mario Kart World", "installed": False, "install_path": "",
                "extra": {"system": "switch2"},
            }
            local_game = {
                "id": "emulation:switch2/mkw", "provider": "emulation", "key": "switch2/mkw",
                "title": "Mario Kart World", "installed": True, "install_path": str(game_dir),
                "extra": {"system": "switch2"},
            }
            games = {romm_game["id"]: romm_game, local_game["id"]: local_game}
            fake_romm = type("R", (), {
                "_auth": lambda _s: True,
                "rom_index": lambda _s: [{
                    "id": "99", "name": "Mario Kart World", "file": "Mario Kart World.nup",
                    "sha1": "", "crc": "", "platform": "switch2",
                }],
            })()

            p = PortsProvider.__new__(PortsProvider)
            p.adapters = {}
            p._builds = {}
            p._matches_for = None
            p._matches = {}
            p.ctx = type("C", (), {
                "db": type("D", (), {"game": lambda _s, gid: games.get(gid)})(),
                "library": type("L", (), {"providers": {"romm": fake_romm}})(),
                "paths": type("P", (), {"data": root})(),
            })()

            async def _cat():
                return [mkw]

            p.catalogue_entries = _cat

            for gid in (romm_game["id"], local_game["id"]):
                found = await p.rpc_for_game(gid)
                self.assertEqual(len(found), 1, gid)
                self.assertEqual(found[0]["slug"], "mario-kart-world-mkw-recomp")
                self.assertEqual(found[0]["how"], "send")

    async def test_provide_send_uses_installed_copy_or_romm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "port"
            folder.mkdir()
            rom_file = root / "Mario Kart World.nup"
            rom_file.write_bytes(b"mkw-nup-data")
            mkw = {**self._mkw_entry(), "_plays": "romm:99"}
            setup = wants(mkw)[0]
            self.assertIn("nup", setup["extensions"])

            base = {
                "id": "romm:99", "provider": "romm", "key": "99",
                "title": "Mario Kart World", "installed": True, "install_path": str(rom_file),
                "extra": {"system": "switch2"},
            }
            p = PortsProvider.__new__(PortsProvider)
            p.adapters = {}
            p.ctx = type("C", (), {
                "db": type("D", (), {"game": lambda _s, gid: base if gid == "romm:99" else None})(),
                "library": type("L", (), {"providers": {}})(),
                "paths": type("P", (), {"bios": root / "bios"})(),
            })()
            p.held_for = lambda _e, _s: None
            p.supplied = lambda _e, _s: None

            placed = await p._provide(mkw, setup, folder, job=None)
            self.assertEqual(Path(placed["path"]).read_bytes(), b"mkw-nup-data")

            # Uninstalled RomM game: fetch_rom supplies it instead of asking for phone upload.
            base["installed"] = False
            base["install_path"] = ""

            class FakeRomm:
                def _auth(self):
                    return True

                def rom_index(self):
                    return [{
                        "id": "99", "name": "Mario Kart World", "file": "Mario Kart World.nup",
                        "sha1": "", "crc": "", "platform": "switch2",
                    }]

                def installed_files(self, _rom_id):
                    return []

                async def fetch_rom(self, _rom, temp, _job, unpack=True):
                    temp.mkdir(parents=True, exist_ok=True)
                    dst = temp / "Mario Kart World.nup"
                    dst.write_bytes(b"from-romm")
                    return [dst]

            p.ctx.library.providers["romm"] = FakeRomm()
            placed2 = await p._provide(mkw, setup, folder, job=None)
            self.assertEqual(Path(placed2["path"]).read_bytes(), b"from-romm")


class CrossDriveAndMovePortsTest(unittest.IsolatedAsyncioTestCase):
    def test_cross_device_link_or_copy_symlinks_when_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_file = root / "base" / "game.nup"
            src_file.parent.mkdir(parents=True)
            src_file.write_bytes(b"big-rom-payload")
            dest_sym = root / "port" / "sym.nup"
            dest_copy = root / "port" / "copy.nup"
            dest_sym.parent.mkdir(parents=True)

            with patch("os.link", side_effect=OSError(errno.EXDEV, "Invalid cross-device link")):
                _link_or_copy(src_file, dest_sym, allow_symlink=True)
                _link_or_copy(src_file, dest_copy, allow_symlink=False)

            self.assertTrue(dest_sym.is_symlink())
            self.assertEqual(dest_sym.resolve(), src_file.resolve())
            self.assertFalse(dest_copy.is_symlink())
            self.assertEqual(dest_copy.read_bytes(), b"big-rom-payload")

            # Directory tree keeps real dirs and symlinks leaf files cross-device.
            src_dir = root / "base_dir"
            (src_dir / "sub").mkdir(parents=True)
            (src_dir / "sub" / "data.bin").write_bytes(b"dir-data")
            dest_dir = root / "port_dir"
            with patch("os.link", side_effect=OSError(errno.EXDEV, "Invalid cross-device link")):
                _link_tree(src_dir, dest_dir, allow_symlink=True)
            self.assertFalse(dest_dir.is_symlink())
            self.assertTrue((dest_dir / "sub" / "data.bin").is_symlink())
            self.assertEqual((dest_dir / "sub" / "data.bin").resolve(), (src_dir / "sub" / "data.bin").resolve())
            # Size without following symlinks does not double-count base payload.
            self.assertLess(_path_size_no_follow(dest_dir), len(b"dir-data") * 10)

    async def test_uninstall_preserves_symlinked_base_rom(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ports_root = root / "Games" / "ports"
            ports_root.mkdir(parents=True)
            base_rom = root / "sd" / "romm" / "switch2" / "3585" / "game.nup"
            base_rom.parent.mkdir(parents=True)
            base_rom.write_bytes(b"keep-me")
            folder = ports_root / "TestPort"
            (folder / ".mudos-roms" / "game").mkdir(parents=True)
            link = folder / ".mudos-roms" / "game" / "game.nup"
            link.symlink_to(base_rom.resolve())
            _write_state(folder, {"slug": "test-port", "exe": "run", "launch": []})

            chosen = {"test-port": {"slug": "test-port", "launcher": {"folderName": "TestPort"}}}
            p = PortsProvider.__new__(PortsProvider)
            p.ctx = type("C", (), {
                "paths": type("P", (), {"install_root": lambda _s, _id: ports_root, "data": root / "data"})(),
                "storage": None,
            })()
            p._chosen = lambda: dict(chosen)
            p._save_chosen = lambda c: chosen.clear() or chosen.update(c)
            await p.uninstall({"key": "test-port"})
            self.assertFalse(folder.exists())
            self.assertTrue(base_rom.is_file())
            self.assertEqual(base_rom.read_bytes(), b"keep-me")

    def _hidden_port(self, root: Path) -> tuple[Path, dict]:
        folder = root / "Tést"
        fetched = folder / OLD_ROMS / "game" / ".mudos-fetch"
        fetched.mkdir(parents=True)
        (fetched / "base.pkg").write_bytes(b"rom")
        state = {"slug": "t", "exe": "run", "launch": [{"path": str(fetched / "base.pkg"), "folder": str(fetched), "pick": True}]}
        _write_state(folder, state)
        return folder, state

    def test_hidden_game_files_become_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, state = self._hidden_port(Path(tmp))
            moved = _show_roms(folder, state)
            shown = folder / ROMS / "game" / "files"
            self.assertEqual(moved["launch"][0], {"path": str(shown / "base.pkg"), "folder": str(shown), "pick": True})
            self.assertEqual(_read_state(folder), moved)
            self.assertFalse((folder / ROMS).is_symlink())
            # What the port saved itself still opens.
            self.assertEqual(Path(state["launch"][0]["path"]).read_bytes(), b"rom")
            self.assertEqual(os.readlink(folder / OLD_ROMS), ROMS)      # relative: it moves with the folder
            self.assertEqual(_show_roms(folder, moved), moved)

    def test_a_power_cut_in_the_move_is_made_good(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, state = self._hidden_port(Path(tmp))
            (folder / ".mudos-link").symlink_to(ROMS)
            (folder / OLD_ROMS).rename(folder / ROMS)
            moved = _show_roms(folder, state)
            self.assertTrue(Path(moved["launch"][0]["path"]).is_file())
            self.assertTrue(Path(state["launch"][0]["path"]).is_file())
            self.assertFalse(os.path.lexists(folder / ".mudos-link"))

    def test_a_drive_without_links_keeps_the_old_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, state = self._hidden_port(Path(tmp))
            with patch.object(Path, "symlink_to", side_effect=OSError(errno.EPERM, "no links")):
                self.assertEqual(_show_roms(folder, state), state)
            self.assertTrue(Path(state["launch"][0]["path"]).is_file())
            self.assertFalse((folder / ROMS).exists())

    async def test_folder_discovers_across_roots_and_move_rewrites_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            internal_ports = root / "internal" / "ports"
            sd_ports = root / "sd" / "ports"
            internal_ports.mkdir(parents=True)
            sd_ports.mkdir(parents=True)
            base_old = root / "internal" / "romm" / "switch2" / "3585"
            base_new = root / "sd" / "romm" / "switch2" / "3585"
            base_new.mkdir(parents=True)
            (base_new / "game.nup").write_bytes(b"moved-rom")

            port_dir = sd_ports / "TestPort"
            (port_dir / ".mudos-roms" / "game").mkdir(parents=True)
            link = port_dir / ".mudos-roms" / "game" / "game.nup"
            link.symlink_to(base_old / "game.nup")
            _write_state(port_dir, {
                "slug": "test-port",
                "exe": "run",
                "launch": [{"path": str(internal_ports / "TestPort" / ".mudos-roms" / "game" / "game.nup"),
                            "folder": str(internal_ports / "TestPort" / ".mudos-roms" / "game")}],
                "games": {"pc": {"data": str(base_old)}},
            })

            fake_storage = type("S", (), {"provider_roots": lambda _s, _pid: [internal_ports, sd_ports]})()
            p = PortsProvider.__new__(PortsProvider)
            p.ctx = type("C", (), {
                "paths": type("P", (), {"install_root": lambda _s, _id: internal_ports, "data": root / "data"})(),
                "storage": fake_storage,
            })()
            entry_obj = {"slug": "test-port", "launcher": {"folderName": "TestPort"}}
            self.assertEqual(p._folder(entry_obj), port_dir)

            await p.after_move({"key": "test-port"}, internal_ports / "TestPort", port_dir)
            state = _read_state(port_dir)
            self.assertEqual(state["launch"][0]["folder"], str(port_dir / ".mudos-roms" / "game"))

            await p.on_base_game_moved(base_old, base_new)
            self.assertEqual(link.resolve(), (base_new / "game.nup").resolve())
            state = _read_state(port_dir)
            self.assertEqual(state["games"]["pc"]["data"], str(base_new.resolve()))


if __name__ == "__main__":
    unittest.main()
