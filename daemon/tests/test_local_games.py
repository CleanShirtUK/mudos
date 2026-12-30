"""Games the player adds by hand (providers/local.py, local_import.py):
safe unpacking, finding the program, starting it natively or through
Proton, the installer flow, editing and safe removal."""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from mudosd import local_import
from mudosd.local_import import ImportError_
from mudosd.providers import local as local_mod
from mudosd.providers.base import ProviderError
from mudosd.providers.local import MANIFEST, LocalGameProvider
from mudosd.rpc import RpcError

PE = b"MZ" + b"\0" * 1022
ELF = b"\x7fELF\x02\x01\x01" + b"\0" * 1017
APPIMAGE = b"\x7fELF\x02\x01\x01\0AI\x02" + b"\0" * 1013
INNO = PE + b"Inno Setup Setup Data" + b"\0" * 100


def _zip(path: Path, members: dict[str, bytes], modes: dict[str, int] | None = None,
         links: dict[str, str] | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = ((modes or {}).get(name, 0o644) | stat.S_IFREG) << 16
            zf.writestr(info, data)
        for name, target in (links or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o777 | stat.S_IFLNK) << 16
            zf.writestr(info, target)
    return path


def _tar(path: Path, add) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        add(tf)
    return path


def _tar_file(tf: tarfile.TarFile, name: str, data: bytes, mode: int = 0o644) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), mode
    tf.addfile(info, io.BytesIO(data))


class SafeExtraction(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dest = self.tmp / "game"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_zip_slip_and_absolute_paths_are_refused_before_writing(self):
        for bad in ("../evil.sh", "a/../../evil.sh", "/etc/evil", "C:/evil.exe", "..\\evil.exe"):
            archive = _zip(self.tmp / "bad.zip", {"ok.txt": b"x", bad: b"pwn"})
            with self.assertRaises(ImportError_, msg=bad):
                local_import.extract(archive, self.dest)
            self.assertFalse((self.tmp / "evil.sh").exists())
            self.assertFalse((self.dest / "ok.txt").exists(), "nothing is written when one member is bad")
            shutil.rmtree(self.dest, ignore_errors=True)

    def test_zip_symlinks_must_stay_inside(self):
        archive = _zip(self.tmp / "l.zip", {"game/bin": ELF}, links={"game/escape": "../../../etc"})
        with self.assertRaises(ImportError_):
            local_import.extract(archive, self.dest)
        shutil.rmtree(self.dest, ignore_errors=True)
        archive = _zip(self.tmp / "ok.zip", {"game/bin/run": ELF}, links={"game/start": "bin/run"})
        local_import.extract(archive, self.dest)
        self.assertTrue((self.dest / "start").is_symlink())       # flattened: game/ is the folder

    def test_zip_keeps_the_executable_bit_but_not_setuid(self):
        archive = _zip(self.tmp / "x.zip", {"run.sh": b"#!/bin/sh\n", "data.pak": b"d"},
                       modes={"run.sh": 0o4755})
        local_import.extract(archive, self.dest)
        mode = (self.dest / "run.sh").stat().st_mode
        self.assertTrue(mode & 0o100)
        self.assertFalse(mode & stat.S_ISUID)
        self.assertFalse((self.dest / "data.pak").stat().st_mode & 0o111)

    def test_tar_escapes_and_devices_are_refused(self):
        def slip(tf):
            _tar_file(tf, "../evil", b"x")
        def link(tf):
            info = tarfile.TarInfo("game/etc")
            info.type, info.linkname = tarfile.SYMTYPE, "/etc"
            tf.addfile(info)
        def device(tf):
            info = tarfile.TarInfo("game/null")
            info.type = tarfile.CHRTYPE
            tf.addfile(info)
        for add in (slip, link, device):
            archive = _tar(self.tmp / "t.tar.gz", add)
            with self.assertRaises(ImportError_):
                local_import.extract(archive, self.dest)
            shutil.rmtree(self.dest, ignore_errors=True)
        self.assertFalse((self.tmp / "evil").exists())

    def test_tar_keeps_x_and_flattens_one_folder(self):
        def add(tf):
            _tar_file(tf, "MyGame/MyGame.x86_64", ELF, 0o755)
            _tar_file(tf, "MyGame/data/level.pak", b"d")
        local_import.extract(_tar(self.tmp / "g.tar.gz", add), self.dest)
        self.assertTrue(os.access(self.dest / "MyGame.x86_64", os.X_OK))
        self.assertTrue((self.dest / "data/level.pak").is_file())

    @unittest.skipUnless(shutil.which("bsdtar") or shutil.which("7z"), "no 7z or bsdtar")
    def test_7z_through_the_system_tool(self):
        src = self.tmp / "src" / "Game"
        src.mkdir(parents=True)
        (src / "Game.exe").write_bytes(PE)
        archive = self.tmp / "g.7z"
        if shutil.which("bsdtar"):
            subprocess.run(["bsdtar", "--format", "7zip", "-cf", str(archive), "-C", str(src.parent), "Game"],
                           check=True)
        else:
            subprocess.run(["7z", "a", str(archive), str(src)], check=True, capture_output=True)
        self.assertEqual(local_import.kind_of(archive), "7z")
        local_import.extract(archive, self.dest)
        self.assertTrue((self.dest / "Game.exe").is_file())

    def test_folder_copy_refuses_links_out(self):
        src = self.tmp / "usb" / "Game"
        src.mkdir(parents=True)
        (src / "run").write_bytes(ELF)
        (src / "home").symlink_to(Path.home())
        with self.assertRaises(ImportError_):
            local_import.copy_folder(src, self.dest)
        self.assertFalse(self.dest.exists())


class FindingTheProgram(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _put(self, rel: str, data: bytes, mode: int = 0o644) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(mode)

    def test_helpers_are_never_the_game(self):
        for helper in ("unins000.exe", "vcredist_x64.exe", "vc_redist.x86.exe", "dxsetup.exe", "dotnetfx40.exe",
                       "CrashHandler.exe", "UnityCrashHandler64.exe", "_CommonRedist/DirectX/DXSETUP.exe"):
            self._put(helper, PE + b"\0" * 900_000)
        self._put("Hollow Quest.exe", PE)
        found = local_import.candidates(self.root, "Hollow Quest")
        self.assertEqual(found[0]["path"], "Hollow Quest.exe")
        self.assertEqual([c["path"] for c in found], ["Hollow Quest.exe"])

    def test_linux_build_and_launcher_scripts(self):
        self._put("game.x86_64", ELF, 0o755)
        self._put("lib/libfoo.so", ELF, 0o755)
        self._put("start.sh", b"#!/bin/sh\nexec ./game.x86_64\n", 0o755)
        found = local_import.candidates(self.root, "Game")
        self.assertEqual(found[0]["path"], "game.x86_64")
        self.assertNotIn("lib/libfoo.so", [c["path"] for c in found])

    def test_prefix_scan_skips_windows_own_programs(self):
        self._put("windows/system32/notepad.exe", PE)
        self._put("Program Files/Common Files/thing.exe", PE)
        self._put("Program Files/Internet Explorer/iexplore.exe", PE)
        self._put("Program Files/Star Pilot/StarPilot.exe", PE)
        found = local_import.candidates(self.root, "Star Pilot", prefix=True)
        self.assertEqual([c["path"] for c in found], ["Program Files/Star Pilot/StarPilot.exe"])

    def test_kinds_and_installers(self):
        self._put("a.AppImage", APPIMAGE, 0o755)
        self._put("setup_game_1.0.exe", PE)
        self._put("game.exe", INNO)
        self._put("plain.exe", PE)
        self.assertEqual(local_import.kind_of(self.root / "a.AppImage"), "appimage")
        self.assertTrue(local_import.is_installer(self.root / "setup_game_1.0.exe"))
        self.assertTrue(local_import.is_installer(self.root / "game.exe"))      # Inno Setup inside
        self.assertFalse(local_import.is_installer(self.root / "plain.exe"))

    def test_titles_and_slugs(self):
        self.assertEqual(local_import.title_from_name("hollow_quest-v1.2.3.zip"), "Hollow Quest")
        self.assertEqual(local_import.slugify("Hollow Quest: Director's Cut!"), "hollow-quest-director-s-cut")
        self.assertEqual(local_import.slugify("☃"), "game")


class FakeJobs:
    def __init__(self):
        self.jobs, self.pending = [], []

    def submit(self, game_id, title, kind, work):
        job = SimpleNamespace(game_id=game_id, title=title, kind=kind, resumable=True, state="queued",
                              stage="", error="")
        job.update = lambda **kw: job.__dict__.update({k: v for k, v in kw.items() if k != "force"})
        job.public = lambda: {"gameId": game_id, "state": job.state, "stage": job.stage}
        self.jobs.append(job)
        self.pending.append((job, work))
        return job

    async def run(self):
        while self.pending:
            job, work = self.pending.pop(0)
            try:
                await work(job)
                job.state = "done"
            except Exception as err:  # noqa: BLE001
                job.state, job.error = "failed", str(err)


class ProviderTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        games = self.tmp / "Games"
        paths = SimpleNamespace(games=games, home=self.tmp / "home", inbox=self.tmp / "inbox",
                                install_root=lambda pid: games / pid)
        self.jobs = FakeJobs()
        self.library = SimpleNamespace(refresh=Mock(), refresh_now=AsyncMock(), rpc_launch=AsyncMock(),
                                       rpc_uninstall=Mock())
        self.saves = SimpleNamespace(keep_prefix_saves=Mock(return_value=True))
        self.ctx = SimpleNamespace(paths=paths, jobs=self.jobs, library=self.library, saves=self.saves,
                                   rpc=SimpleNamespace(notify=Mock()))
        self.p = LocalGameProvider(self.ctx)
        self.umu = patch.object(local_mod.windows, "umu_run", return_value="/usr/bin/umu-run")
        self.prep = patch.object(local_mod.windows, "prepare_prefix", AsyncMock())
        self.umu.start()
        self.prep.start()

    def tearDown(self):
        self.umu.stop()
        self.prep.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add(self, src: Path, title: str = "", **kw) -> str:
        out = self.p.start_import(src, title, **kw)
        asyncio.run(self.jobs.run())
        failed = [j for j in self.jobs.jobs if j.state == "failed"]
        if failed:
            raise AssertionError(failed[-1].error)
        return out["gameId"].split(":", 1)[1]

    def game(self, key: str) -> dict:
        m = self.p.read_manifest(key)
        return {"id": f"local:{key}", "key": key, "title": m["title"], "provider": "local",
                "extra": {"platform": m.get("platform")}}


class LocalProvider(ProviderTestCase):
    def test_zip_of_a_linux_game_is_added_and_started_natively(self):
        archive = _zip(self.tmp / "hollow_quest.zip", {"Hollow/hollow.x86_64": ELF, "Hollow/data.pak": b"d",
                                                         "Hollow/unins000.exe": PE},
                       modes={"Hollow/hollow.x86_64": 0o755})
        key = self.add(archive, "Hollow Quest")
        folder = self.p.root / key
        self.assertEqual(folder.parent, self.ctx.paths.games / "local")
        m = json.loads((folder / MANIFEST).read_text())
        self.assertEqual((m["exe"], m["platform"], m["source"]), ("hollow.x86_64", "linux", "folder"))
        self.assertEqual((folder / MANIFEST).stat().st_mode & 0o777, 0o600)     # its arguments can hold a password
        (folder / MANIFEST).chmod(0o644)            # an earlier version's
        cat = asyncio.run(self.p.catalogue())
        self.assertEqual((folder / MANIFEST).stat().st_mode & 0o777, 0o600)
        self.assertEqual([(e["key"], e["installed"]) for e in cat], [(key, True)])
        spec = asyncio.run(self.p.launch(self.game(key)))
        self.assertEqual(spec.argv, [str((folder / "hollow.x86_64").resolve())])
        self.assertEqual(spec.cwd, str(folder.resolve()))

    def test_appimage_runs_without_fuse(self):
        src = self.tmp / "Runner.AppImage"
        src.write_bytes(APPIMAGE)
        key = self.add(src)
        spec = asyncio.run(self.p.launch(self.game(key)))
        self.assertEqual(spec.env.get("APPIMAGE_EXTRACT_AND_RUN"), "1")
        self.assertTrue(os.access(spec.argv[0], os.X_OK))

    def test_windows_game_runs_through_umu_in_its_own_prefix(self):
        src = self.tmp / "Star Pilot"
        (src / "bin").mkdir(parents=True)
        (src / "bin/StarPilot.exe").write_bytes(PE)
        (src / "bin/UnityCrashHandler64.exe").write_bytes(PE)
        key = self.add(src)
        asyncio.run(self.p.rpc_update(f"local:{key}", {"args": "-windowed -lang en", "dllOverrides": "dinput8=n,b",
                                                       "env": {"DXVK_HUD": "fps"}}))
        spec = asyncio.run(self.p.launch(self.game(key)))
        self.assertEqual(spec.argv[0], "/usr/bin/umu-run")
        self.assertTrue(spec.argv[1].endswith("bin/StarPilot.exe"))
        self.assertEqual(spec.argv[2:], ["-windowed", "-lang", "en"])
        self.assertEqual(spec.env["WINEPREFIX"], str(self.ctx.paths.games / "prefixes" / f"local-{key}"))
        self.assertEqual(spec.env["GAMEID"], "umu-default")
        self.assertEqual(spec.env["WINEDLLOVERRIDES"], "dinput8=n,b")
        self.assertEqual(spec.env["DXVK_HUD"], "fps")

    def test_installer_runs_with_the_pointer_then_its_program_is_found(self):
        src = self.tmp / "setup_star_pilot.exe"
        src.write_bytes(INNO)
        key = self.add(src, "Star Pilot")
        m = self.p.read_manifest(key)
        self.assertTrue(m["pendingInstaller"])
        self.assertEqual(asyncio.run(self.p.catalogue())[0]["extra"]["needsSetup"], True)
        spec = asyncio.run(self.p.launch(self.game(key)))
        self.assertTrue(spec.pointer)
        self.assertTrue(spec.argv[1].endswith(".installer/setup_star_pilot.exe"))
        # What the installer wrote into the prefix.
        drive_c = self.ctx.paths.games / "prefixes" / f"local-{key}" / "drive_c"
        for rel, data in (("windows/system32/notepad.exe", PE), ("Program Files/Star Pilot/StarPilot.exe", PE),
                          ("Program Files/Star Pilot/unins000.exe", PE)):
            (drive_c / rel).parent.mkdir(parents=True, exist_ok=True)
            (drive_c / rel).write_bytes(data)
        asyncio.run(spec.after_exit())
        m = self.p.read_manifest(key)
        self.assertEqual((m["exe"], m["exeRoot"]), ("drive_c/Program Files/Star Pilot/StarPilot.exe", "prefix"))
        self.assertNotIn("pendingInstaller", m)
        self.assertFalse((self.p.root / key / ".installer").exists())
        spec = asyncio.run(self.p.launch(self.game(key)))
        self.assertFalse(spec.pointer)
        self.assertTrue(spec.argv[1].endswith("Star Pilot/StarPilot.exe"))

    def test_a_cancelled_installer_runs_again(self):
        src = self.tmp / "setup.exe"
        src.write_bytes(INNO)
        key = self.add(src, "Nothing")
        asyncio.run(self.p.after_installer(key))
        self.assertTrue(self.p.read_manifest(key).get("pendingInstaller"))

    def test_folder_with_only_an_installer_is_an_installer(self):
        src = self.tmp / "GOG Offline"
        src.mkdir()
        (src / "setup_game_1.0.exe").write_bytes(PE)
        (src / "setup_game_1.0-1.bin").write_bytes(b"\0" * 10)
        key = self.add(src, "Offline Game")
        self.assertEqual(self.p.read_manifest(key)["pendingInstaller"]["file"], "setup_game_1.0.exe")

    def test_edits_stay_inside_the_game(self):
        src = self.tmp / "G"
        (src / "sub").mkdir(parents=True)
        (src / "g.x86_64").write_bytes(ELF)
        (src / "g.x86_64").chmod(0o755)
        key = self.add(src)
        gid = f"local:{key}"
        for bad in ({"exe": "../../../../bin/sh"}, {"exe": "/bin/sh"}, {"workingDir": "../.."},
                    {"env": {"LD_PRELOAD": "/tmp/x.so"}}, {"env": {"PATH": "/tmp"}}, {"title": ""},
                    {"dllOverrides": "d3d9=n;$(rm -rf ~)"}, {"protonOpts": {"LD_PRELOAD": "x"}}):
            with self.assertRaises(RpcError, msg=bad):
                asyncio.run(self.p.rpc_update(gid, bad))
        out = asyncio.run(self.p.rpc_update(gid, {"title": "Renamed", "workingDir": "sub", "args": ["--x"]}))
        self.assertEqual((out["title"], out["workingDir"], out["args"]), ("Renamed", "sub", "--x"))
        with self.assertRaises(RpcError):
            asyncio.run(self.p.rpc_update("steam:123", {"title": "x"}))

    def test_uninstall_only_removes_a_direct_child(self):
        src = self.tmp / "G"
        src.mkdir()
        (src / "g.exe").write_bytes(PE)
        key = self.add(src)
        for bad in ("../Games", "..", "", "a/b", ".uploads"):
            with self.assertRaises(ProviderError, msg=bad):
                asyncio.run(self.p.uninstall({"id": f"local:{bad}", "key": bad}))
        outside = self.tmp / "precious"
        outside.mkdir()
        (self.p.root / "linked").symlink_to(outside)
        with self.assertRaises(ProviderError):
            asyncio.run(self.p.uninstall({"id": "local:linked", "key": "linked"}))
        self.assertTrue(outside.is_dir())
        asyncio.run(self.p.uninstall(self.game(key)))
        self.assertFalse((self.p.root / key).exists())
        self.assertTrue(self.p.root.is_dir())

    def test_uninstalling_an_installed_game_keeps_its_saves_aside(self):
        src = self.tmp / "setup.exe"
        src.write_bytes(INNO)
        key = self.add(src, "Saver")
        prefix = self.ctx.paths.games / "prefixes" / f"local-{key}"
        (prefix / "drive_c/Program Files/Saver").mkdir(parents=True)
        (prefix / "drive_c/Program Files/Saver/Saver.exe").write_bytes(PE)
        asyncio.run(self.p.after_installer(key))
        self.saves.keep_prefix_saves.return_value = False       # not safe: nothing goes
        with self.assertRaises(ProviderError):
            asyncio.run(self.p.uninstall(self.game(key)))
        self.assertTrue(prefix.exists())
        self.saves.keep_prefix_saves.return_value = True
        asyncio.run(self.p.uninstall(self.game(key)))
        self.assertFalse(prefix.exists())

    def test_import_from_a_drive_cannot_leave_it(self):
        usb = self.tmp / "inbox"
        (usb / "Game").mkdir(parents=True)
        (usb / "Game/g.exe").write_bytes(PE)
        for bad in ("../", "../../etc", "Game/../../"):
            with self.assertRaises(RpcError, msg=bad):
                self.p.rpc_import_path("inbox", bad)
        with self.assertRaises(RpcError):
            self.p.rpc_import_path("nowhere", "Game")
        listing = self.p.rpc_browse("inbox", "")
        self.assertEqual(listing["entries"][0]["name"], "Game")
        out = self.p.rpc_import_path("inbox", "Game", "From USB")
        asyncio.run(self.jobs.run())
        self.assertTrue((self.p.root / out["gameId"].split(":")[1] / "g.exe").is_file())
        self.assertTrue((usb / "Game/g.exe").is_file(), "a copy: the drive keeps its files")

    def test_a_bad_archive_leaves_nothing_behind(self):
        archive = _zip(self.tmp / "bad.zip", {"../../escape": b"x"})
        self.p.start_import(archive, "Bad")
        asyncio.run(self.jobs.run())
        self.assertEqual(self.jobs.jobs[-1].state, "failed")
        self.assertEqual([p.name for p in self.p.root.iterdir()], [])

    def test_two_games_with_one_name_get_their_own_folders(self):
        for _ in range(2):
            src = self.tmp / "G"
            src.mkdir(exist_ok=True)
            (src / "g.exe").write_bytes(PE)
            self.add(src, "Same Name")
        self.assertEqual(sorted(p.name for p in self.p.root.iterdir()), ["same-name", "same-name-2"])

    def test_staged_upload_folder_becomes_a_game(self):
        session = "a1b2c3d4"
        up = self.p.upload_dir(session) / "Cool Game"
        up.mkdir(parents=True)
        (up / "Cool.exe").write_bytes(PE)
        out = asyncio.run(self.p.import_staged(session))
        asyncio.run(self.jobs.run())
        key = out["gameId"].split(":")[1]
        self.assertEqual(self.p.read_manifest(key)["exe"], "Cool.exe")
        self.assertFalse(self.p.upload_dir(session).exists(), "the upload's folder goes once it is a game")
        with self.assertRaises(ProviderError):
            self.p.upload_dir("../../etc")

    def _make_iso(self, dest: Path, files: dict[str, bytes]) -> Path:
        disc = self.tmp / f"disc-{dest.stem}"
        disc.mkdir(parents=True, exist_ok=True)
        for rel, data in files.items():
            p = disc / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        subprocess.run(["bsdtar", "-cf", str(dest), "--format", "iso9660", "-C", str(disc), "."], check=True)
        return dest

    def test_iso_detection_and_title(self):
        iso9660 = self.tmp / "a.iso"
        buf = bytearray(65536)
        buf[0x8001:0x8006] = b"CD001"
        iso9660.write_bytes(buf)
        self.assertEqual(local_import.kind_of(iso9660), "iso")

        udf = self.tmp / "b.iso"
        buf2 = bytearray(65536)
        buf2[0x8001:0x8006] = b"BEA01"
        udf.write_bytes(buf2)
        self.assertEqual(local_import.kind_of(udf), "iso")

        zeros = self.tmp / "zeros.bin"
        zeros.write_bytes(b"\x00" * 65536)
        self.assertEqual(local_import.kind_of(zeros), "unknown")

        self.assertEqual(local_import.title_from_name("Need for Speed Carbon PC.iso"), "Need for Speed Carbon")
        self.assertEqual(local_import.title_from_name("Need for Speed Carbon (PC) [Repack].iso"), "Need for Speed Carbon")
        self.assertEqual(local_import.title_from_name("Need for Speed Carbon (USA) PC.iso"), "Need for Speed Carbon")
        self.assertEqual(local_import.title_from_name("Sonic CD.zip"), "Sonic CD")
        self.assertEqual(local_import.title_from_name("PC Building Simulator.zip"), "PC Building Simulator")

    @unittest.skipUnless(shutil.which("bsdtar"), "no bsdtar")
    def test_direct_installer_iso_maps_d_drive_and_picks_game_exe(self):
        iso = self._make_iso(self.tmp / "Need for Speed Carbon PC.iso", {
            "AutoRun.inf": b"[autorun]\r\nopen=AutoRun.exe\r\n",
            "AutoRun.exe": PE,
            "EASetup.exe": PE,
            "data.cab": b"MSCF" + b"\x00" * 32,
        })
        key = self.add(iso, "")
        m = self.p.read_manifest(key)
        self.assertEqual(m["title"], "Need for Speed Carbon")
        self.assertEqual(m["platform"], "windows")
        self.assertEqual(m["exeRoot"], "prefix")
        self.assertEqual(m["source"], "installer")
        self.assertEqual(m["pendingInstaller"], {"file": ".installer/AutoRun.exe", "args": [], "disc": True})
        folder = self.p.game_dir(key)
        self.assertTrue((folder / ".installer" / "data.cab").is_file())

        with patch("mudosd.providers.local.windows.umu_run", return_value="/bin/true"), \
                patch("mudosd.providers.local.windows.prepare_prefix", new=AsyncMock()):
            spec = asyncio.run(self.p.launch(self.game(key)))
        self.assertTrue(spec.pointer)
        d_link = self.p.wine_root(self.p.prefix(key)) / "dosdevices" / "d:"
        self.assertTrue(d_link.is_symlink())
        self.assertEqual(d_link.resolve(), (folder / ".installer").resolve())

        drive_c = self.p.wine_root(self.p.prefix(key)) / "drive_c" / "Program Files" / "EA Games" / "NFSC"
        drive_c.mkdir(parents=True)
        (drive_c / "EAUninstall.exe").write_bytes(PE + b"\0" * 50000)
        (drive_c / "Carbon_eReg.exe").write_bytes(PE + b"\0" * 50000)
        (drive_c / "NFSC.exe").write_bytes(PE)

        asyncio.run(self.p.after_installer(key))
        m2 = self.p.read_manifest(key)
        self.assertEqual(m2["exe"], "drive_c/Program Files/EA Games/NFSC/NFSC.exe")
        self.assertNotIn("pendingInstaller", m2)
        self.assertFalse((folder / ".installer").exists())
        self.assertFalse(d_link.is_symlink())
        entry = next(e for e in asyncio.run(self.p.catalogue()) if e["key"] == key)
        self.assertEqual(entry["extra"]["modPath"], str(drive_c.resolve()))

    @unittest.skipUnless(shutil.which("bsdtar"), "no bsdtar")
    def test_direct_portable_iso_sets_game_exe(self):
        iso = self._make_iso(self.tmp / "Portable Game.iso", {
            "Game.exe": PE,
            "data.pak": b"data",
        })
        key = self.add(iso, "Portable Game")
        m = self.p.read_manifest(key)
        self.assertEqual(m["exe"], "Game.exe")
        self.assertEqual(m["platform"], "windows")
        self.assertEqual(m["exeRoot"], "game")
        self.assertNotIn("pendingInstaller", m)
        entry = next(e for e in asyncio.run(self.p.catalogue()) if e["key"] == key)
        self.assertEqual(entry["extra"]["modPath"], str(self.p.game_dir(key)))

    @unittest.skipUnless(shutil.which("bsdtar"), "no bsdtar")
    def test_zip_with_embedded_installer_iso_preserves_siblings(self):
        iso = self._make_iso(self.tmp / "setup_disc.iso", {
            "AutoRun.inf": b"[autorun]\r\nopen=AutoRun.exe\r\n",
            "AutoRun.exe": PE,
            "data.cab": b"MSCF" + b"\x00" * 32,
        })
        archive = _zip(self.tmp / "bundle.zip", {
            "NFSC/setup_disc.iso": iso.read_bytes(),
            "NFSC/Serial.txt": b"XXXX-XXXX",
            "NFSC/NoCD/NFSC.exe": PE,
        })
        key = self.add(archive, "Need for Speed Carbon")
        m = self.p.read_manifest(key)
        folder = self.p.game_dir(key)
        self.assertEqual(m["platform"], "windows")
        self.assertEqual(m["exeRoot"], "prefix")
        self.assertEqual(m["pendingInstaller"], {"file": ".installer/AutoRun.exe", "args": [], "disc": True})
        self.assertFalse((folder / "setup_disc.iso").exists())
        self.assertTrue((folder / ".installer" / "AutoRun.exe").is_file())
        self.assertTrue((folder / "Serial.txt").is_file())
        self.assertTrue((folder / "NoCD" / "NFSC.exe").is_file())


class SavesForLocalGames(unittest.TestCase):
    def test_home_saves_and_prefix_key(self):
        from mudosd import saves
        cs = saves.CloudSaves.__new__(saves.CloudSaves)
        cs.home = SimpleNamespace(on=True)
        game = {"id": "local:g", "key": "g", "provider": "local", "extra": {"platform": "windows"}}
        self.assertEqual(cs.service(game), "home")
        cs.home = SimpleNamespace(on=False)
        self.assertEqual(cs.service(game), "")
        self.assertEqual(saves.CloudSaves._prefix_key(game), "g")


if __name__ == "__main__":
    unittest.main()


class CompanionAddGame(unittest.IsolatedAsyncioTestCase):
    """Companion › Add game: streamed uploads into a session, never outside it."""

    async def asyncSetUp(self):
        from mudosd.companion import Companion
        from mudosd.db import Database
        from mudosd.paths import Paths
        home = Path(tempfile.mkdtemp())
        self.home = home
        self.paths = Paths(home=home, runtime=home / "run")
        self.paths.ensure()
        self.jobs = FakeJobs()
        ctx = SimpleNamespace(paths=self.paths, db=Database(home / "lib.db"), jobs=self.jobs,
                              rpc=SimpleNamespace(notify=lambda *a: None))
        self.local = LocalGameProvider(ctx)
        ctx.library = SimpleNamespace(refresh=Mock(), refresh_now=AsyncMock(), providers={"local": self.local},
                                      rpc_launch=AsyncMock(return_value={"state": "starting"}),
                                      rpc_uninstall=Mock(return_value={"id": "j"}))
        self.ctx = ctx
        self.c = Companion(ctx, port=0)
        await self.c.start()
        self.port = self.c._server.sockets[0].getsockname()[1]
        code = self.c.rpc_start_pairing()["pairUrl"].split("code=")[1]
        try:
            from tests.test_companion import request
        except ImportError:                   # run as a top-level module (the whole suite)
            from test_companion import request
        self.request = request
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={code}")
        self.cookie = {"Cookie": hdrs["Set-Cookie"].split(";")[0]}

    async def asyncTearDown(self):
        await self.c.close()
        shutil.rmtree(self.home, ignore_errors=True)

    async def test_folder_upload_import_edit_and_remove(self):
        status, _, body = await self.request(self.port, "POST", "/api/local/session", headers=self.cookie)
        session = json.loads(body)["session"]
        for rel, data in (("Cool Game/Cool.exe", PE), ("Cool Game/data/a.pak", b"d")):
            status, _, _ = await self.request(
                self.port, "PUT", f"/api/local/upload/{Path(rel).name}?session={session}&rel={rel.replace(' ', '%20')}",
                body=data, headers=self.cookie)
            self.assertEqual(status, 201)
        for bad in ("../../evil.exe", "/etc/evil", "a/../../evil", ".hidden/x"):
            status, _, _ = await self.request(self.port, "PUT", f"/api/local/upload/x.exe?session={session}&rel={bad}",
                                              body=b"x", headers=self.cookie)
            self.assertEqual(status, 400, bad)
        status, _, _ = await self.request(self.port, "PUT", "/api/local/upload/x.exe?session=../../tmp",
                                          body=b"x", headers=self.cookie)
        self.assertEqual(status, 400)
        self.assertFalse(any(self.home.rglob("evil*")))
        body = json.dumps({"session": session, "title": ""}).encode()
        status, _, out = await self.request(self.port, "POST", "/api/local/import", body=body,
                                            headers={**self.cookie, "Content-Type": "application/json"})
        self.assertEqual(status, 200, out)
        await self.jobs.run()
        game_id = json.loads(out)["gameId"]
        status, _, out = await self.request(self.port, "GET", "/api/local/games", headers=self.cookie)
        games = json.loads(out)["games"]
        self.assertEqual([(g["id"], g["title"], g["exe"]) for g in games], [(game_id, "Cool Game", "Cool.exe")])
        body = json.dumps({"id": game_id, "args": "-x", "exe": "../../../bin/sh"}).encode()
        status, _, _ = await self.request(self.port, "POST", "/api/local/edit", body=body, headers=self.cookie)
        self.assertEqual(status, 400)
        body = json.dumps({"id": "steam:1"}).encode()
        status, _, _ = await self.request(self.port, "POST", "/api/local/remove", body=body, headers=self.cookie)
        self.assertEqual(status, 404)
        self.ctx.library.rpc_uninstall.assert_not_called()
        body = json.dumps({"id": game_id}).encode()
        status, _, _ = await self.request(self.port, "POST", "/api/local/remove", body=body, headers=self.cookie)
        self.assertEqual(status, 200)
        self.ctx.library.rpc_uninstall.assert_called_once_with(game_id)

    async def test_unpaired_devices_get_nothing(self):
        status, _, _ = await self.request(self.port, "GET", "/api/local/games")
        self.assertEqual(status, 403)
