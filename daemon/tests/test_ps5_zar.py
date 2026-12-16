"""RomM's PS5 games: one .zar each, started by KytyPS5-Native as it is, on
the BC-250 only."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd import emulator_settings
from mudosd.providers.emulation import load_systems
from mudosd.providers.kyty_ps5 import KytyPs5Provider
from mudosd.providers.base import ProviderError


class Ps5ZarTest(unittest.TestCase):
    def kyty(self, root, profile="bc250"):
        k = KytyPs5Provider.__new__(KytyPs5Provider)
        k.ctx = SimpleNamespace(profile=profile,
                                paths=SimpleNamespace(games=root / "Games", home=root,
                                                      data=root, config=root / "config"))
        k._exe_override = str(root / "KytyPS5-Native-x86_64.AppImage")
        k._prior_fan_preset = ""
        return k

    def test_recipe(self):
        ps5 = load_systems()["ps5"]
        self.assertTrue(ps5.kyty)
        self.assertEqual(ps5.extensions, ["zar"])

    def test_zar_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zar = root / "Games/romm/ps5/9/Grand Theft Auto VI (PPSA38500).zar"
            zar.parent.mkdir(parents=True)
            zar.write_bytes(b"zar")
            kyty = self.kyty(root)
            spec = asyncio.run(kyty.launch_file(zar, "romm:3582"))
            self.assertEqual(spec.argv, [str(root / "KytyPS5-Native-x86_64.AppImage"), str(zar)])
            self.assertEqual(spec.cwd, str(zar.parent))
            self.assertTrue(spec.env["KYTY_SAVE_DIR"].endswith("saves/kyty_ps5/PPSA38500"))
            # Kyty tags its window with SteamAppId: the id the console shows.
            self.assertEqual(spec.env["SteamAppId"], "2054164836")
            self.assertNotIn("KYTYPS5_SCREEN", spec.env)
            emulator_settings.settings(kyty.ctx.paths, "ps5", "romm:3582", "output")
            spec = asyncio.run(kyty.launch_file(zar, "romm:3582"))
            self.assertEqual(spec.env["KYTYPS5_SCREEN"], "1280x720")

    def test_other_consoles_refuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            zar = Path(tmp, "x.zar")
            zar.write_bytes(b"zar")
            with self.assertRaises(ProviderError):
                asyncio.run(self.kyty(Path(tmp), profile="pc").launch_file(zar))


if __name__ == "__main__":
    unittest.main()


class FailureReasonTest(unittest.TestCase):
    def test_kyty_elf(self):
        from mudosd.launcher import _failure_reason
        from mudosd.providers.kyty_ps5 import KYTY_FAILURES
        log = ["Title ID: PPSA99999", "elf is not valid: /home/mudos/Games/PS5/PPSA99999/eboot.bin",
               " in /home/runner/work/KytyPS5-Native/src/loader/runtimeLinker.cpp:1700"]
        self.assertIn("not a decrypted PS5 dump", _failure_reason(KYTY_FAILURES, log))
        self.assertEqual(_failure_reason(KYTY_FAILURES, ["all fine"]), "")


class UnpackTest(unittest.TestCase):
    def test_program_layout(self):
        import json, os, stat, tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from mudosd.providers.kyty_ps5 import KytyPs5Provider
        home = Path(tempfile.mkdtemp())
        app = home / "fake.AppImage"
        app.write_text("#!/bin/sh\nmkdir -p squashfs-root/program\necho v2 > squashfs-root/VERSION\n"
                       "touch squashfs-root/program/kyty_emulator\n")
        app.chmod(app.stat().st_mode | stat.S_IXUSR)
        class Fake(KytyPs5Provider):
            appimage_path = app
            version_file = home / "none.json"
        p = Fake.__new__(Fake)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home))
        p._unpack()
        self.assertTrue((p.unpacked_dir / "kyty_emulator").is_file())
        self.assertEqual(p._unpacked_version(), "v2")


class NewLinesTest(unittest.TestCase):
    def test_only_this_start(self):
        import tempfile
        from mudosd.launcher import _new_lines, _file_size
        f = tempfile.NamedTemporaryFile("w", delete=False, suffix=".log")
        f.write("elf is not valid: old run\n"); f.close()
        start = _file_size(f.name)
        with open(f.name, "a") as g:
            g.write("Title ID: PPSA1\nall good\n")
        self.assertEqual(_new_lines(f.name, start), ["Title ID: PPSA1", "all good"])


class Lz4Test(unittest.TestCase):
    def _provider(self, home, script):
        import stat
        from types import SimpleNamespace
        from mudosd.providers.kyty_ps5 import KytyPs5Provider
        tool = home / ".local/share/KytyPS5-Native/appimage/kyl4conv"
        tool.parent.mkdir(parents=True)
        tool.write_text(script)
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
        p = KytyPs5Provider.__new__(KytyPs5Provider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home))
        return p

    def test_repacks_in_place(self):
        import asyncio, tempfile
        from pathlib import Path
        home = Path(tempfile.mkdtemp())
        p = self._provider(home, "#!/bin/sh\necho '  50.0%  in 1.0 GB  out 1.2 GB  900 MB/s raw  1 s'\n"
                                 "printf lz4 > \"$2\"\necho 'done: 1.0 GB -> 1.2 GB (120.0% of zstd), 0 blocks stored raw'\n")
        zar = home / "Game (PPSA38500).zar"
        zar.write_text("zstd")
        seen = []
        job = SimpleJob(seen)
        self.assertTrue(asyncio.run(p.to_lz4(zar, job)))
        self.assertEqual(zar.read_text(), "lz4")
        self.assertIn(0.5, seen)
        self.assertFalse((home / "Game (PPSA38500).zar.lz4.part").exists())

    def test_already_lz4(self):
        import asyncio, tempfile
        from pathlib import Path
        home = Path(tempfile.mkdtemp())
        p = self._provider(home, "#!/bin/sh\necho 'not a zstd ZArchive' >&2\nexit 1\n")
        zar = home / "g.zar"
        zar.write_text("lz4 already")
        self.assertFalse(asyncio.run(p.to_lz4(zar, SimpleJob([]))))
        self.assertEqual(zar.read_text(), "lz4 already")


class SimpleJob:
    def __init__(self, seen):
        self.seen = seen

    def update(self, progress=None, **kw):
        if progress is not None:
            self.seen.append(progress)


class SeedChoicesTest(unittest.TestCase):
    def test_player_edits_win(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock
        from mudosd.providers import kyty_ps5
        home = Path(tempfile.mkdtemp())
        rec = home / "recipes" / "kyty" / "PPSA1" / "menu"
        rec.mkdir(parents=True)
        (rec / "PPSA1").write_text("KYTY_FRAMEGEN=fsr3\n")
        p = kyty_ps5.KytyPs5Provider.__new__(kyty_ps5.KytyPs5Provider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home))
        mine = home / ".config/KytyPS5-Native/menu/PPSA1"
        with mock.patch.object(kyty_ps5, "recipe_dirs", lambda: [home / "recipes"]):
            p._seed_choices("PPSA1")
            self.assertEqual(mine.read_text(), "KYTY_FRAMEGEN=fsr3\n")
            (rec / "PPSA1").write_text("KYTY_FRAMEGEN=off\n")       # Mudos's later version
            p._seed_choices("PPSA1")
            self.assertEqual(mine.read_text(), "KYTY_FRAMEGEN=off\n")
            mine.write_text("KYTY_FRAMEGEN=dlss\n")                 # the in-game menu
            (rec / "PPSA1").write_text("KYTY_FRAMEGEN=fsr3\n")
            p._seed_choices("PPSA1")
            self.assertEqual(mine.read_text(), "KYTY_FRAMEGEN=dlss\n")
