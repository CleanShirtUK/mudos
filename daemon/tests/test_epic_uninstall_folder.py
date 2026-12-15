"""Epic uninstall removes the game's whole folder, only under an epic folder."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mudosd.providers import epic


class EpicFolderTest(unittest.TestCase):
    def _uninstall(self, path: Path):
        prov = epic.EpicProvider.__new__(epic.EpicProvider)

        async def run(*args, **kw):
            return ""
        with mock.patch.object(prov, "_run", run, create=True):
            asyncio.run(prov.uninstall({"extra": {"appName": "x"}, "install_path": str(path)}))

    def test_leftovers_removed(self):
        with tempfile.TemporaryDirectory() as t:
            game = Path(t) / "Games/epic/Game"
            (game / "Data").mkdir(parents=True)
            (game / "Data/output_log.txt").write_text("log")
            self._uninstall(game)
            self.assertFalse(game.exists())
            self.assertTrue(game.parent.exists())

    def test_outside_epic_folder_left(self):
        with tempfile.TemporaryDirectory() as t:
            odd = Path(t) / "Somewhere/Game"
            odd.mkdir(parents=True)
            self._uninstall(odd)
            self.assertTrue(odd.exists())


if __name__ == "__main__":
    unittest.main()
