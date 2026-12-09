"""The Flatpak provider's recipes, the order of systems, and moving old
"ports" rows to it."""
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import recipes  # noqa: E402
from mudosd.db import Database  # noqa: E402
from mudosd.library import _platforms  # noqa: E402
from mudosd.providers.emulation import load_systems  # noqa: E402


class RecipesTest(unittest.TestCase):
    def test_flatpak_recipes(self):
        found = recipes.load_flatpaks()
        self.assertEqual(found["supertux"].flatpak, "org.supertuxproject.SuperTux")
        self.assertEqual(found["supertux"].args, ["--fullscreen"])
        self.assertIn("supertuxkart", found)

    def test_every_system_has_a_launch_date(self):
        for system in load_systems().values():
            self.assertRegex(system.released, r"^\d{4}-\d{2}-\d{2}$", system.id)


class SystemOrderTest(unittest.TestCase):
    def test_newest_first(self):
        games = [{"platform": p, "installed": False} for p in ("ps2", "snes", "switch", "gba")]
        self.assertEqual([p["id"] for p in _platforms(games)], ["switch", "gba", "ps2", "snes"])


class RetirePortsTest(unittest.TestCase):
    def test_flatpak_rows_move_and_ports_go(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.db"
            Database(path).conn.close()
            conn = sqlite3.connect(path)
            row = "INSERT INTO games (id, provider, key, title, sort_title, extra, added_at, last_played) VALUES (?,?,?,?,?,?,?,?)"
            conn.execute(row, ("ports:supertux", "ports", "supertux", "SuperTux", "supertux",
                               '{"flatpak": "org.supertuxproject.SuperTux"}', time.time(), 123.0))
            conn.execute(row, ("ports:zelda64recomp", "ports", "zelda64recomp", "Zelda", "zelda",
                               '{"flatpak": ""}', time.time(), 5.0))
            conn.execute("INSERT INTO user_game (id, favourite) VALUES ('ports:supertux', 1)")
            conn.execute("INSERT INTO user_game (id, favourite) VALUES ('ports:zelda64recomp', 1)")
            conn.execute("PRAGMA user_version=2")      # a library from before the change
            conn.commit()
            conn.close()
            db = Database(path)
            self.assertEqual(db.games("ports"), [])
            moved = db.game("flatpak:supertux")
            self.assertEqual(moved["provider"], "flatpak")
            self.assertEqual(moved["last_played"], 123.0)
            self.assertEqual([r[0] for r in db.conn.execute("SELECT id FROM user_game")], ["flatpak:supertux"])
            # Done once: the Store's PC ports, which are "ports" again, stay.
            db.conn.execute(row, ("ports:banjo", "ports", "banjo", "Banjo", "banjo", "{}", time.time(), 9.0))
            db.conn.close()
            self.assertEqual([g["id"] for g in Database(path).games("ports")], ["ports:banjo"])


if __name__ == "__main__":
    unittest.main()
