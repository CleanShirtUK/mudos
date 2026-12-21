"""One game at a time (UAT SD-21, Steam Deck 2026-12-21).

The Deck's journal showed: quit sent SIGTERM, the game was frozen 0.4 s later
(Home came back as its window went), `systemctl stop` refused the frozen unit,
_wait cleared the game and quit() crashed on None before its SIGKILL. Soulstorm
stayed frozen under SuperTux; RPCS3 instances started by `sh -c "flatpak run"`
were never tracked and blocked the next RPCS3 ("another instance").
"""
import asyncio
import unittest
from unittest import mock

from mudosd import launcher


def bare_launcher(current: dict | None) -> launcher.Launcher:
    lch = launcher.Launcher.__new__(launcher.Launcher)
    lch.current = current
    lch._push = lambda: None
    lch._freeze_lock = asyncio.Lock()
    lch._proc = None
    return lch


class SystemctlRecorder:
    """A fake _systemctl: frozen units refuse stop, like systemd does."""

    def __init__(self, frozen: set[str] = frozenset(), active: set[str] = frozenset()) -> None:
        self.calls: list[tuple] = []
        self.frozen = set(frozen)
        self.active = set(active)

    async def __call__(self, verb, unit, check=True, args=(), quiet=False):
        self.calls.append((verb, unit, *args))
        if verb == "freeze":
            self.frozen.add(unit)
        elif verb == "thaw":
            self.frozen.discard(unit)
        elif verb == "stop":
            if unit in self.frozen:
                return False
            self.active.discard(unit)
        elif verb == "is-active":
            return unit in self.active
        return True


class QuitWhileGameEndsTest(unittest.TestCase):
    def test_quit_survives_wait_clearing_the_game_and_still_kills(self):
        unit = "mudos-game-epic_soulstorm.scope"
        lch = bare_launcher({"gameId": "epic:soulstorm", "frozen": False})
        lch._units = lambda: [unit]
        fake = SystemctlRecorder(active={unit})
        polls = {"n": 0}

        async def processes(_unit):
            polls["n"] += 1
            if polls["n"] == 2:
                lch.current = None          # _wait finished the game meanwhile
                fake.frozen.add(unit)       # ...and a freeze landed (00:33:50.498)
            return ["soulstorm.exe"]

        with mock.patch.object(launcher, "_systemctl", fake), \
                mock.patch.object(launcher, "_unit_processes", processes), \
                mock.patch.object(launcher, "QUIT_GRACE", 0.5):
            asyncio.run(lch.quit())        # used to raise AttributeError on None
        verbs = [c[0] for c in fake.calls]
        self.assertEqual(verbs[0], "thaw")  # thawed even though not marked frozen
        self.assertIn(("kill", unit, "--signal=SIGKILL"), fake.calls)
        self.assertNotIn(unit, fake.frozen)
        self.assertNotIn(unit, fake.active)


class FreezeWhileClosingTest(unittest.TestCase):
    def test_a_closing_game_is_not_frozen(self):
        lch = bare_launcher({"gameId": "flatpak:supertux", "frozen": False, "state": "stopping"})
        lch._units = lambda: ["app-flatpak-supertux.scope"]
        fake = SystemctlRecorder()
        with mock.patch.object(launcher, "_systemctl", fake):
            asyncio.run(lch.set_frozen(True))
        self.assertEqual(fake.calls, [])
        self.assertFalse(lch.current["frozen"])

    def test_a_freeze_racing_a_quit_is_undone(self):
        unit = "app-flatpak-supertux.scope"
        lch = bare_launcher({"gameId": "flatpak:supertux", "frozen": False, "state": "running"})
        lch._units = lambda: [unit]
        fake = SystemctlRecorder()
        original = fake.__call__

        async def systemctl(verb, u, check=True, args=(), quiet=False):
            result = await original(verb, u, check, args, quiet)
            if verb == "freeze":
                lch.current["state"] = "stopping"   # quit began while freezing
            return result

        with mock.patch.object(launcher, "_systemctl", systemctl):
            asyncio.run(lch.set_frozen(True))
        self.assertNotIn(unit, fake.frozen)
        self.assertFalse(lch.current["frozen"])


class EndUnitTest(unittest.TestCase):
    def test_frozen_unit_is_thawed_then_stopped(self):
        unit = "mudos-game-epic_soulstorm.scope"
        fake = SystemctlRecorder(frozen={unit}, active={unit})
        with mock.patch.object(launcher, "_systemctl", fake):
            asyncio.run(launcher._end_unit(unit))
        self.assertEqual([c[0] for c in fake.calls], ["thaw", "stop"])
        self.assertNotIn(unit, fake.active)

    def test_still_active_after_failed_stop_is_killed(self):
        unit = "mudos-game-x.scope"
        fake = SystemctlRecorder(active={unit})
        stops = {"n": 0}
        original = fake.__call__

        async def systemctl(verb, u, check=True, args=(), quiet=False):
            if verb == "stop":
                stops["n"] += 1
                if stops["n"] == 1:          # refrozen between thaw and stop
                    fake.calls.append((verb, u))
                    return False
            return await original(verb, u, check, args, quiet)

        with mock.patch.object(launcher, "_systemctl", systemctl):
            asyncio.run(launcher._end_unit(unit))
        self.assertIn(("kill", unit, "--signal=SIGKILL"), fake.calls)
        self.assertNotIn(unit, fake.active)


class LeftoversAtLaunchTest(unittest.TestCase):
    def test_launch_sweep_ends_other_games_and_last_flatpak(self):
        old = "mudos-game-epic_soulstorm.scope"
        flatpak = "app-flatpak-net.rpcs3.RPCS3-1.scope"
        own = "mudos-game-flatpak_supertux.scope"
        lch = bare_launcher(None)
        lch._last_units = {flatpak}
        fake = SystemctlRecorder(frozen={old}, active={old, flatpak})

        async def run(argv, timeout=0):
            return f"{old} loaded active running Mudos: Oddworld Soulstorm\n"

        with mock.patch.object(launcher, "_systemctl", fake), \
                mock.patch.object(launcher.procutil, "run", run):
            asyncio.run(lch._end_leftovers(own))
        self.assertFalse(fake.active & {old, flatpak})
        self.assertNotIn(("kill", own, "--signal=SIGKILL"), fake.calls)   # own: plain stop only
        self.assertEqual(lch._last_units, set())

    def test_listing_failure_does_not_block_launch(self):
        lch = bare_launcher(None)

        async def broken(argv, timeout=0):
            raise RuntimeError("no systemd here")

        with mock.patch.object(launcher, "_systemctl", SystemctlRecorder()), \
                mock.patch.object(launcher.procutil, "run", broken):
            asyncio.run(lch._end_leftovers("mudos-game-x.scope"))


class FlatpakChildUnitsTest(unittest.TestCase):
    def test_flatpak_started_by_a_wrapper_shell_is_tracked(self):
        lch = bare_launcher({"gameId": "romm:235", "unit": "mudos-game-romm_235"})
        units = {101: "app-flatpak-net.rpcs3.RPCS3-2.scope", 102: "mudos-game-romm_235.scope"}
        with mock.patch.object(launcher, "_scope_children", lambda unit: [101, 102]), \
                mock.patch.object(launcher, "_unit_of", lambda pid: units.get(pid, "mudosd.service")):
            found = lch._units()
        self.assertEqual(found, ["mudos-game-romm_235.scope", "app-flatpak-net.rpcs3.RPCS3-2.scope"])
        self.assertEqual(lch._last_units, set(found))


if __name__ == "__main__":
    unittest.main()
