"""Kyty gets the pads' mappings without Guide (the console's menu button)."""
import unittest

from mudosd.sdl_pads import strip_guide


class StripGuideTest(unittest.TestCase):
    def test_guide_left_out(self):
        m = "0300f2005e040000a102000007010000,Xbox 360 Wireless Controller,a:b0,back:b6,guide:b8,start:b7,"
        self.assertEqual(strip_guide(m),
                         "0300f2005e040000a102000007010000,Xbox 360 Wireless Controller,a:b0,back:b6,start:b7,")

    def test_name_starting_with_guide_kept(self):
        m = "03000000aaaa0000bbbb000000010000,guide:pad,a:b0,guide:b8"
        self.assertEqual(strip_guide(m), "03000000aaaa0000bbbb000000010000,guide:pad,a:b0")

    def test_no_guide(self):
        m = "03000000aaaa0000bbbb000000010000,Pad,a:b0,b:b1"
        self.assertEqual(strip_guide(m), m)


if __name__ == "__main__":
    unittest.main()
