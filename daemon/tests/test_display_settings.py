"""Display refresh rate settings (system.displaySettings / setDisplaySettings)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from mudosd.rpc import RpcError
from mudosd.system import DISPLAY_DEFAULTS, System


class Db:
    def __init__(self) -> None:
        self.values: dict = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value) -> None:
        self.values[key] = value


def make():
    notified: list = []
    db = Db()
    ctx = SimpleNamespace(
        db=db,
        launcher=SimpleNamespace(current=None),
        jobs=SimpleNamespace(active=lambda: []),
        rpc=SimpleNamespace(notify=lambda m, p: notified.append((m, p))),
    )
    s = System(ctx)
    s._notified = notified
    s._db = db
    return s


class DisplaySettingsTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(make().rpc_display_settings(), DISPLAY_DEFAULTS)

    def test_save_reload_and_notify(self):
        s = make()
        for hz in (24, 60, 120, 360, 0):
            out = s.rpc_set_display_settings(refresh_hz=hz)
            self.assertEqual(out, {"refreshHz": hz})
            self.assertEqual(s.rpc_display_settings(), {"refreshHz": hz})
            self.assertEqual(s._notified[-1], ("system.displayChanged", out))

    def test_none_preserves_existing(self):
        s = make()
        s.rpc_set_display_settings(refresh_hz=120)
        self.assertEqual(s.rpc_set_display_settings(refresh_hz=None), {"refreshHz": 120})

    def test_invalid_values_rejected(self):
        s = make()
        for bad in (True, False, "60", -1, 10, 23, 361, 59.94):
            with self.assertRaises(RpcError, msg=repr(bad)):
                s.rpc_set_display_settings(refresh_hz=bad)

    def test_corrupt_db_falls_back_to_default(self):
        s = make()
        for bad in ("oops", [], {"refreshHz": True}, {"refreshHz": 999}, {"refreshHz": 12}, {"refreshHz": "60"}):
            s._db.values["display"] = bad
            self.assertEqual(s.rpc_display_settings(), DISPLAY_DEFAULTS, msg=repr(bad))


if __name__ == "__main__":
    unittest.main()
