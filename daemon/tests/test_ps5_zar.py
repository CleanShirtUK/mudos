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
