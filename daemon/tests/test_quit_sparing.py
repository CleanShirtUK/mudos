"""B9: Quit ends a Game Pass game but lets xodus-cli finish (its save upload)."""
import asyncio
import signal
import unittest
from unittest import mock

from mudosd import launcher


class QuitSparingTest(unittest.TestCase):
    def test_game_ended_xodus_left_to_finish(self):
        procs = {10: "xodus-cli", 11: "Game.exe", 12: "wineserver"}
        sent, calls = [], []

        def fake_signal(pid, sig):
            sent.append((procs.get(pid), sig))
            if sig in (signal.SIGTERM, signal.SIGKILL) and procs.get(pid) != "xodus-cli":
                procs.pop(pid, None)

        async def fake_pids(unit):
            return list(procs.items())

        async def fake_systemctl(verb, unit, check=True, args=(), quiet=False):
            calls.append((verb, *args))
            return True

        async def upload_then_exit():
            await asyncio.sleep(0.05)
            procs.pop(10, None)            # xodus-cli done uploading

        lch = launcher.Launcher.__new__(launcher.Launcher)
        lch.current = {"gameId": "xodus:9PK", "frozen": False, "quitKeeps": ["xodus-cli"]}
        lch._push = lambda: None
        lch._units = lambda: ["mudos-game-xodus_9PK"]

        async def run():
            t = asyncio.create_task(upload_then_exit())
            await lch.quit()
            await t

        with mock.patch.object(launcher, "_signal", fake_signal), \
                mock.patch.object(launcher, "_unit_pids", fake_pids), \
                mock.patch.object(launcher, "_systemctl", fake_systemctl):
            asyncio.run(run())
        self.assertNotIn("xodus-cli", [n for n, _ in sent])          # never asked to close
        self.assertIn(("Game.exe", signal.SIGTERM), sent)
        self.assertEqual(lch.current["detail"], "Saving to the cloud")
        self.assertEqual(calls[-3:], [("kill", "--signal=SIGKILL"), ("thaw",), ("stop",)])   # only after it finished


if __name__ == "__main__":
    unittest.main()
