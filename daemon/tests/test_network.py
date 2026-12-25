"""The clock bar's network icon: one state for the connection, pushed as it changes."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import network
from mudosd.rpc import RpcError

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


class Scan(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = network.NetworkService(SimpleNamespace(rpc=SimpleNamespace(notify=lambda *_: None)))

    def patch_nmcli(self, fn):
        for p in (mock.patch.object(network, "_nmcli", fn),
                  mock.patch.object(network.shutil, "which", lambda name: "/usr/bin/" + name)):
            p.start()
            self.addCleanup(p.stop)

    async def test_refused_scan_raises_real_error_instead_of_empty_list(self):
        calls = []

        async def nmcli(*args, timeout=20.0):
            calls.append(args)
            return 1, "", "Error: Scanning not allowed immediately.\n"

        self.patch_nmcli(nmcli)
        with self.assertRaises(RpcError) as ctx:
            await self.service.rpc_scan(rescan=True)
        self.assertIn("Scanning not allowed immediately", str(ctx.exception))
        self.assertEqual(len(calls), 2)

    async def test_refused_rescan_with_empty_cache_raises_refusal(self):
        async def nmcli(*args, timeout=20.0):
            if "--rescan" in args and "yes" in args:
                return 4, "", "Error: Not authorized to scan.\n"
            if "con" in args:
                return 0, "", ""
            return 0, "", ""

        self.patch_nmcli(nmcli)
        with self.assertRaises(RpcError) as ctx:
            await self.service.rpc_scan(rescan=True)
        self.assertIn("Not authorized to scan", str(ctx.exception))

    async def test_refused_rescan_falls_back_to_nonempty_cache(self):
        async def nmcli(*args, timeout=20.0):
            if "--rescan" in args and "yes" in args:
                return 1, "", "Error: Scanning not allowed immediately.\n"
            if "con" in args:
                return 0, "Home:802-11-wireless\n", ""
            return 0, "Home:70:WPA2:no\n", ""

        self.patch_nmcli(nmcli)
        found = await self.service.rpc_scan(rescan=True)
        self.assertEqual([n["ssid"] for n in found], ["Home"])

    async def test_failed_cached_scan_raises_error(self):
        async def nmcli(*args, timeout=20.0):
            return 8, "", "Error: NetworkManager is not running.\n"

        self.patch_nmcli(nmcli)
        with self.assertRaises(RpcError) as ctx:
            await self.service.rpc_scan(rescan=False)
        self.assertIn("NetworkManager is not running", str(ctx.exception))

    async def test_missing_nmcli_raises_error(self):
        with mock.patch.object(network.shutil, "which", lambda _name: None):
            with self.assertRaises(RpcError) as ctx:
                await self.service.rpc_scan()
        self.assertIn("nmcli", str(ctx.exception))

    async def test_successful_empty_scan_returns_empty_list(self):
        async def nmcli(*args, timeout=20.0):
            return 0, "", ""

        self.patch_nmcli(nmcli)
        self.assertEqual(await self.service.rpc_scan(rescan=True), [])

    async def test_scan_connect_forget_preserve_leading_and_trailing_spaces(self):
        calls = []
        spaced = " My WiFi "

        async def nmcli(*args, timeout=20.0):
            calls.append(args)
            if args[:4] == ("-t", "-f", "SSID,SIGNAL,SECURITY,ACTIVE", "dev"):
                return 0, f"{spaced}:80:WPA2:no\nMy WiFi:60:WPA2:no\n   :90:Open:no\n", ""
            if args[:4] == ("-t", "-f", "NAME,TYPE", "con"):
                return 0, f"{spaced}:802-11-wireless\n", ""
            if args[:1] == ("radio",):
                return 0, "enabled\n", ""
            if "DEVICE,TYPE,STATE,CONNECTION" in args:
                return 0, f"wlan0:wifi:connected:{spaced}\n", ""
            if "IP4.ADDRESS" in args:
                return 0, "192.168.1.5/24\n", ""
            if "ACTIVE,SIGNAL" in args:
                return 0, "yes:80\n", ""
            if "CONNECTIVITY" in args:
                return 0, "full\n", ""
            return 0, "", ""

        self.patch_nmcli(nmcli)
        found = await self.service.rpc_scan(rescan=False)
        by_ssid = {n["ssid"]: n for n in found}
        self.assertEqual(set(by_ssid), {spaced, "My WiFi"})
        self.assertTrue(by_ssid[spaced]["saved"])
        self.assertFalse(by_ssid["My WiFi"]["saved"])

        await self.service.rpc_connect(spaced)
        self.assertIn(("con", "up", spaced), calls)

        await self.service.rpc_connect(spaced, password="secret")
        self.assertIn(("dev", "wifi", "connect", spaced, "password", "secret"), calls)

        await self.service.rpc_forget(spaced)
        self.assertIn(("con", "delete", spaced), calls)

        for bad in ("", "   ", "bad\x00ssid", "bad\nssid", "bad\rssid"):
            with self.assertRaises(RpcError):
                await self.service.rpc_connect(bad)
            with self.assertRaises(RpcError):
                await self.service.rpc_forget(bad)


if __name__ == "__main__":
    unittest.main()
