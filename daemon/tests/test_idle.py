"""Idle: the display dims, turns off, then the console sleeps (system.idle*)."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest import mock

from mudosd import system as system_mod
from mudosd.rpc import RpcError
from mudosd.system import IDLE_DEFAULTS, System


class Db:
    def __init__(self) -> None:
        self.values: dict = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value) -> None:
        self.values[key] = value


def make(current=None, jobs=()):
    notified: list = []
    ctx = SimpleNamespace(db=Db(), launcher=SimpleNamespace(current=current),
                          jobs=SimpleNamespace(active=lambda: list(jobs)),
                          rpc=SimpleNamespace(notify=lambda m, p: notified.append((m, p))))
    s = System(ctx)
    s._notified = notified
    return s


class IdleTest(unittest.TestCase):
    def test_defaults_and_choices(self):
        with mock.patch.object(system_mod, "_can_suspend", return_value=True):
            out = make().rpc_idle_settings()
        self.assertEqual({k: out[k] for k in IDLE_DEFAULTS}, IDLE_DEFAULTS)
        self.assertTrue(out["canSleep"])

    def test_settings_are_kept_and_checked(self):
        s = make()
        with mock.patch.object(system_mod, "_can_suspend", return_value=True):
            out = s.rpc_set_idle_settings(dim_minutes=2, sleep_minutes=0)
            self.assertEqual((out["dimMinutes"], out["sleepMinutes"]), (2, 0))
            self.assertEqual(s._notified[-1], ("system.idleChanged", out))
            for bad in ({"dim_minutes": 3}, {"dim_minutes": True}, {"off_minutes": "5"}):
                with self.assertRaises(RpcError, msg=bad):
                    s.rpc_set_idle_settings(**bad)

    def test_no_sleep_where_it_cannot(self):
        s = make()
        with mock.patch.object(system_mod, "_can_suspend", return_value=False):
            self.assertEqual(s.rpc_idle_settings()["sleepMinutes"], 0)
            self.assertEqual(asyncio.run(s.rpc_idle_sleep())["reason"], "unsupported")

    def test_idle_never_quits_a_game_or_stops_a_download(self):
        with mock.patch.object(system_mod, "_can_suspend", return_value=True):
            playing = make(current=object())
            playing._power = mock.AsyncMock()
            self.assertEqual(asyncio.run(playing.rpc_idle_sleep())["reason"], "playing")
            playing._power.assert_not_awaited()
            busy = make(jobs=[{"state": "running"}])
            busy._power = mock.AsyncMock()
            self.assertEqual(asyncio.run(busy.rpc_idle_sleep())["reason"], "downloading")
            idle = make(jobs=[{"state": "done"}])
            idle._power = mock.AsyncMock()
            self.assertTrue(asyncio.run(idle.rpc_idle_sleep())["slept"])
            idle._power.assert_awaited_once_with("suspend")


if __name__ == "__main__":
    unittest.main()
