"""Tests for power readings and energy arithmetic."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finops.power import average_watts, energy_wh, read_power_watts


class TestPower(unittest.TestCase):
    def test_nvidia_smi_returns_watts_in_range_on_the_spark(self):
        watts = read_power_watts()
        self.assertIsNotNone(watts, "nvidia-smi gave no reading on the Spark")
        self.assertIsInstance(watts, float)
        self.assertGreater(watts, 0)
        self.assertLessEqual(watts, 1000)

    def test_energy_wh_math(self):
        self.assertEqual(energy_wh(100.0, 3600.0), 100.0)
        self.assertEqual(energy_wh(60.0, 60.0), 1.0)
        self.assertEqual(energy_wh(50.0, 0.0), 0.0)

    def test_average_watts(self):
        self.assertEqual(average_watts([10.0, 20.0, 30.0]), 20.0)
        self.assertIsNone(average_watts([]))


if __name__ == "__main__":
    unittest.main()
