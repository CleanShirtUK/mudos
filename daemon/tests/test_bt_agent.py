"""The pairing agent answers only for the controller being paired."""
import unittest

from mudosd.bt_agent import ADDR_RE, device_path_matches


class AgentTest(unittest.TestCase):
    def test_only_that_device(self):
        addr = "F4:6A:D7:D1:10:F2"
        self.assertTrue(device_path_matches("/org/bluez/hci0/dev_F4_6A_D7_D1_10_F2", addr))
        self.assertTrue(device_path_matches("/org/bluez/hci0/dev_f4_6a_d7_d1_10_f2", addr.lower()))
        self.assertFalse(device_path_matches("/org/bluez/hci0/dev_F4_6A_D7_D1_10_F3", addr))
        self.assertFalse(device_path_matches("/org/bluez/hci0", addr))

    def test_address_check(self):
        self.assertTrue(ADDR_RE.match("F4:6A:D7:D1:10:F2"))
        self.assertFalse(ADDR_RE.match("F4:6A:D7:D1:10"))
        self.assertFalse(ADDR_RE.match("F4:6A:D7:D1:10:F2; rm"))


if __name__ == "__main__":
    unittest.main()
