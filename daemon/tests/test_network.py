"""The clock bar's network icon: one state for the connection, pushed as it changes."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import network

WIFI = "wlan0:wifi:connected:Home\nlo:loopback:connected (externally):lo\n"


class LinkState(unittest.TestCase):
    def state(self, **kw):
        base = {"kind": "", "connecting": False, "connectivity": "unknown", "has_wifi": True, "wifi_enabled": True}
        return network.link_state(**{**base, **kw})

    def test_states(self):
        self.assertEqual(self.state(kind="wifi", connectivity="full"), "wifi")
        self.assertEqual(self.state(kind="ethernet", connectivity="full"), "wired")
        self.assertEqual(self.state(connecting=True), "connecting")
        self.assertEqual(self.state(), "offline")
        self.assertEqual(self.state(wifi_enabled=False), "off")
        self.assertEqual(self.state(has_wifi=False, wifi_enabled=False), "offline")

    def test_no_internet(self):
        for answer in ("none", "limited", "portal"):
            self.assertEqual(self.state(kind="wifi", connectivity=answer), "limited")
        # The check is off or has not run: not evidence of a problem.
        self.assertEqual(self.state(kind="wifi", connectivity="unknown"), "wifi")

    def test_a_second_adapter_connecting_does_not_hide_the_connection(self):
        self.assertEqual(self.state(kind="ethernet", connecting=True), "wired")


class Status(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sent = []
        self.service = network.NetworkService(SimpleNamespace(
            rpc=SimpleNamespace(notify=lambda method, params: self.sent.append((method, params)))))
        self.dev_rc = 0
        self.dev, self.connectivity, self.signal, self.checked = WIFI, "full", 70, 0

        async def nmcli(*args, timeout=20.0):
            if args[:1] == ("radio",):
                return 0, "enabled\n", ""
            if "DEVICE,TYPE,STATE,CONNECTION" in args:
                return self.dev_rc, self.dev if not self.dev_rc else "", ""
            if "IP4.ADDRESS" in args:
                return 0, "192.168.1.5/24\n", ""
            if "ACTIVE,SIGNAL" in args:
                return 0, f"no:90\nyes:{self.signal}\n", ""
            if "CONNECTIVITY" in args:
                return 0, self.connectivity + "\n", ""
            if args == ("networking", "connectivity", "check"):
                self.checked += 1
                self.connectivity = self.after_check
                return 0, "", ""
            raise AssertionError(args)
        self.after_check = "full"
        for patch in (mock.patch.object(network, "_nmcli", nmcli),
                      mock.patch.object(network.shutil, "which", lambda name: "/usr/bin/" + name),
                      mock.patch.object(network, "SETTLE", 0)):
            patch.start()
            self.addCleanup(patch.stop)

    async def look(self):
        self.service._look()
        await self.service._pending

    async def test_wifi(self):
        st = await self.service.rpc_status()
        self.assertEqual((st["state"], st["signal"], st["connection"], st["online"]), ("wifi", 70, "Home", True))

    async def test_a_refused_query_is_not_a_console_without_wifi(self):
        for self.dev_rc in (8, 124):        # NetworkManager stopped; no answer in time
            status = await self.service.rpc_status()
            self.assertFalse(status["available"])
            self.assertEqual(status["state"], "unknown")
        self.dev_rc = 0
        self.assertTrue((await self.service.rpc_status())["available"])

    async def test_connecting(self):
        self.dev = "wlan0:wifi:connecting (getting IP configuration):Home\n"
        st = await self.service.rpc_status()
        self.assertEqual((st["state"], st["online"]), ("connecting", False))

    async def test_only_changes_are_announced(self):
        await self.look()
        await self.look()
        self.assertEqual(len(self.sent), 1)
        self.signal = 40
        await self.look()
        self.assertEqual([p["signal"] for _, p in self.sent], [70, 40])

    async def test_just_connected_is_not_called_offline(self):
        self.connectivity = "limited"
        await self.look()
        self.assertEqual(self.checked, 1)
        self.assertEqual([p["state"] for _, p in self.sent], ["wifi"])

    async def test_no_internet_is_announced(self):
        self.connectivity = self.after_check = "none"
        await self.look()
        self.assertEqual([p["state"] for _, p in self.sent], ["limited"])


if __name__ == "__main__":
    unittest.main()
