"""B23: time zones for onboarding and System, and a seed's zone."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import system  # noqa: E402
from mudosd.rpc import RpcError  # noqa: E402

TAB = "# comment\nGB,GG,IM,JE\t+513030-0000731\tEurope/London\nUS\t+404251-0740023\tAmerica/New_York\n" \
      "US\t+415100-0873900\tAmerica/Chicago\nAR\t-3436-05827\tAmerica/Argentina/Buenos_Aires\n"


class Zones(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tab = Path(self.tmp.name) / "zone1970.tab"
        self.tab.write_text(TAB)

    def tearDown(self):
        self.tmp.cleanup()

    def test_list(self):
        zones = system.zone_list(self.tab)
        ids = [z["id"] for z in zones]
        self.assertEqual(ids, ["America/Argentina/Buenos_Aires", "America/Chicago", "America/New_York",
                               "Europe/London", "UTC"])
        ba = zones[0]
        self.assertEqual((ba["region"], ba["city"], ba["offset"]), ("America", "Argentina · Buenos Aires", "UTC-03:00"))
        self.assertEqual(zones[-1]["region"], "Other")

    def test_country(self):
        zones = system.zone_list(self.tab)
        self.assertEqual(system.zone_for_country(zones, "us"), "America/New_York")
        self.assertEqual(system.zone_for_country(zones, "JE"), "Europe/London")
        self.assertEqual(system.zone_for_country(zones, "FR"), "")


class Setting(unittest.IsolatedAsyncioTestCase):
    def make(self):
        settings = {}
        ctx = SimpleNamespace(db=SimpleNamespace(setting=lambda k, d=None: settings.get(k, d),
                                                 set_setting=settings.__setitem__),
                              rpc=SimpleNamespace(notify=mock.Mock()))
        return system.System(ctx), settings

    async def test_set_goes_through_the_helper(self):
        sysm, settings = self.make()
        with mock.patch.object(system, "zone_list", lambda: [{"id": "Europe/London"}]), \
             mock.patch.object(system.procutil, "run_helper", mock.AsyncMock(return_value="")) as helper:
            await sysm.rpc_set_timezone("Europe/London")
            helper.assert_awaited_with("timezone:Europe/London", timeout=30)
            self.assertTrue(settings["timezone_chosen"])
            with self.assertRaises(RpcError):
                await sysm.rpc_set_timezone("../../etc/passwd")

    async def test_seed_zone_is_suggested(self):
        sysm, settings = self.make()
        settings["timezone_seed"] = "Europe/London"
        with mock.patch.object(system, "zone_list", lambda: []), \
             mock.patch.object(system, "current_zone", lambda: "UTC"):
            r = await sysm.rpc_timezone()
        self.assertEqual((r["zone"], r["chosen"], r["suggested"]), ("UTC", False, "Europe/London"))


if __name__ == "__main__":
    unittest.main()
