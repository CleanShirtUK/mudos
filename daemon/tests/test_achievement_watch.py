"""A running game's new unlocks are shown once, and logged (with how late)."""
import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from mudosd.achievements import Achievements


def item(id_, unlocked, at=0.0):
    return {"id": id_, "name": f"Ach {id_}", "unlocked": unlocked, "unlockedAt": at}


class LookTest(unittest.TestCase):
    def test_new_unlock_notified_once_and_logged(self):
        a = Achievements.__new__(Achievements)
        sent = []
        a.ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda m, p: sent.append((m, p))),
                                db=SimpleNamespace(game=lambda gid: {"title": "Pokémon Blue"}))
        data = {"items": [item("1", True, time.time() - 30), item("2", False)], "total": 2, "unlocked": 1}
        a._fetch = mock.AsyncMock(return_value=data)
        seen = set()
        with self.assertLogs("mudosd.achievements", "INFO") as logs:
            asyncio.run(a._look("romm:532", seen))
        unlocked = [p for m, p in sent if m == "achievements.unlocked"]
        self.assertEqual([p["name"] for p in unlocked], ["Ach 1"])
        self.assertIn("Ach 1", logs.output[0])
        self.assertRegex(logs.output[0], r"shown 3\d s after")
        sent.clear()
        asyncio.run(a._look("romm:532", seen))         # the next look: nothing new
        self.assertEqual([m for m, _ in sent], ["achievements.changed"])

class FollowLogTest(unittest.TestCase):
    """RetroArch's award line shows the unlock at once (the stored details,
    its icon included), once, before the source is asked again."""

    def test_award_line_toasts_at_once(self):
        a = Achievements.__new__(Achievements)
        sent = []
        stored = {"items": [{"id": "1234", "name": "Smell Ya Later!", "icon": "https://x/1.png",
                             "unlocked": False, "unlockedAt": 0}]}
        a.ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda m, p: sent.append((m, p))),
                                db=SimpleNamespace(game=lambda gid: {"title": "Pokémon Blue"},
                                                   achievements=lambda gid: stored))
        a._look = mock.AsyncMock()
        lines = [b"[INFO] [Core] something\n",
                 b"[INFO] [RCHEEVOS] Awarding achievement 1234: Smell Ya Later!\n",
                 b"[INFO] [RCHEEVOS] Awarding achievement 1234: Smell Ya Later!\n",   # once only
                 b""]

        class Out:
            async def readline(self):
                return lines.pop(0)

        proc = SimpleNamespace(stdout=Out(), returncode=0, wait=mock.AsyncMock())
        seen = set()
        with mock.patch("asyncio.create_subprocess_exec", mock.AsyncMock(return_value=proc)) as run:
            asyncio.run(a._follow("romm:532", "mudos-game-romm_532", seen))
        self.assertIn("mudos-game-romm_532.scope", run.call_args.args)
        unlocked = [p for m, p in sent if m == "achievements.unlocked"]
        self.assertEqual(len(unlocked), 1)
        self.assertEqual((unlocked[0]["name"], unlocked[0]["icon"], unlocked[0]["unlocked"]),
                         ("Smell Ya Later!", "https://x/1.png", True))
        self.assertEqual(seen, {"1234"})       # the next look won't show it again


if __name__ == "__main__":
    unittest.main()
