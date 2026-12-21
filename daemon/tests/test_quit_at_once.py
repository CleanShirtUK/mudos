"""Quit ends an end-at-once game (RPCS3) frozen: SIGKILL first, no SIGTERM, no grace;
then thaw, or systemd refuses to stop the frozen unit (UAT SD-21)."""
import asyncio
import unittest
from unittest import mock

from mudosd import launcher


class QuitTest(unittest.TestCase):
    def _run(self, at_once: bool) -> list[tuple]:
        calls: list[tuple] = []

        async def fake_systemctl(verb, unit, check=True, args=(), quiet=False):
            calls.append((verb, unit, *args))
            return True

        async def no_processes(unit):
            return []

        lch = launcher.Launcher.__new__(launcher.Launcher)
        lch.current = {"gameId": "romm:235", "frozen": True, "endAtOnce": at_once}
        lch._push = lambda: None
        lch._units = lambda: ["app-flatpak-net.rpcs3.RPCS3-1.scope"]
        with mock.patch.object(launcher, "_systemctl", fake_systemctl), \
                mock.patch.object(launcher, "_unit_processes", no_processes):
            asyncio.run(lch.quit())
        return calls

    def test_at_once_kills_frozen(self):
        verbs = [c[0] for c in self._run(True)]
        self.assertEqual(verbs, ["kill", "thaw", "stop"])
        self.assertIn("--signal=SIGKILL", self._run(True)[0])

    def test_normal_quit_thaws_and_asks_first(self):
        calls = self._run(False)
        self.assertEqual(calls[0][0], "thaw")
        self.assertIn("--signal=SIGTERM", calls[1])


if __name__ == "__main__":
    unittest.main()
