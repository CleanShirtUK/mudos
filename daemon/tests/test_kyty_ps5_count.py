"""BC-250 Hardware's PS5 count includes games downloaded from RomM, not only
loose folders in Games/PS5, and counts a listed folder once."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.providers.kyty_ps5 import KytyPs5Provider


class Ps5Count(unittest.TestCase):
    def test_counts_library_and_loose_folders_once(self):
        with tempfile.TemporaryDirectory() as td:
            games = Path(td) / "Games"
            loose = games / "PS5" / "PPSA01316_GT7"
            loose.mkdir(parents=True)
            (loose / "eboot.bin").write_bytes(b"x")
            other = games / "PS5" / "PPSA00001_X"
            other.mkdir()
            (other / "eboot.bin").write_bytes(b"x")
            conn = sqlite3.connect(":memory:")
            conn.execute("CREATE TABLE games (platform TEXT, installed INTEGER, install_path TEXT)")
            conn.executemany("INSERT INTO games VALUES (?, ?, ?)", [
                ("ps5", 1, str(games / "romm/ps5/3582")),     # GTA VI from RomM
                ("ps5", 1, str(loose)),                         # a loose folder, listed
                ("ps5", 0, str(games / "romm/ps5/9")),          # not installed
                ("ps4", 1, "/elsewhere")])
            prov = KytyPs5Provider.__new__(KytyPs5Provider)
            prov.ctx = SimpleNamespace(db=SimpleNamespace(conn=conn), paths=SimpleNamespace(games=games))
            self.assertEqual(prov._count_titles(), 3)


if __name__ == "__main__":
    unittest.main()
