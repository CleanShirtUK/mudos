"""RomM's PS5 games: one .zar each, started by KytyPS5-Native as it is, on
the BC-250 only."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.providers.emulation import load_systems
from mudosd.providers.kyty_ps5 import KytyPs5Provider
from mudosd.providers.base import ProviderError


class Ps5ZarTest(unittest.TestCase):
    def kyty(self, root, profile="bc250"):
        k = KytyPs5Provider.__new__(KytyPs5Provider)
        k.ctx = SimpleNamespace(profile=profile, paths=SimpleNamespace(games=root / "Games", home=root, data=root))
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
            spec = asyncio.run(self.kyty(root).launch_file(zar))
            self.assertEqual(spec.argv, [str(root / "KytyPS5-Native-x86_64.AppImage"), str(zar)])
            self.assertEqual(spec.cwd, str(zar.parent))
            self.assertTrue(spec.env["KYTY_SAVE_DIR"].endswith("saves/kyty_ps5/PPSA38500"))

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
