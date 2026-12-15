"""Tests fail on sustained heat, not a spike (user's decision, UAT 2026-12-15)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.hardware.bc250 import ThermalWatch  # noqa: E402


class Watch(unittest.TestCase):
    def test_spike_passes(self):
        w = ThermalWatch(85.0)
        self.assertEqual(w.check(86.0, 0), "")
        self.assertEqual(w.check(84.0, 3), "")          # back under: the clock restarts
        self.assertEqual(w.check(86.0, 5), "")
        self.assertEqual(w.check(85.5, 14), "")         # 9 s at the limit

    def test_sustained_fails(self):
        w = ThermalWatch(85.0)
        for t in range(0, 10):
            self.assertEqual(w.check(86.0, t), "")
        self.assertIn("for 10 s", w.check(86.0, 10))

    def test_ceiling_fails_at_once(self):
        self.assertIn("95 °C", ThermalWatch(85.0).check(95.0, 0))

    def test_no_reading(self):
        self.assertEqual(ThermalWatch(85.0).check(None, 0), "")


if __name__ == "__main__":
    unittest.main()
