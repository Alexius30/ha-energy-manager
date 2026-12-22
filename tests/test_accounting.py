"""Unit tests for pure energy accounting helpers."""
import unittest

from custom_components.ha_energy_manager.accounting import meter_increment, normalize_measurement


class NormalizeMeasurementTests(unittest.TestCase):
    def test_power_units(self):
        self.assertEqual(normalize_measurement(1.5, "kW", "power"), (1500.0, "W"))
        self.assertEqual(normalize_measurement(850, "W", "power"), (850, "W"))

    def test_energy_units(self):
        self.assertEqual(normalize_measurement(1250, "Wh", "energy"), (1.25, "kWh"))
        self.assertEqual(normalize_measurement(2.5, "kWh", "energy"), (2.5, "kWh"))

    def test_unsupported_unit(self):
        self.assertIsNone(normalize_measurement(10, "A", "power"))
        self.assertIsNone(normalize_measurement(10, "kWh", "power"))


class MeterIncrementTests(unittest.TestCase):
    def test_first_reading_sets_baseline(self):
        self.assertEqual(meter_increment(None, 12.5), (None, "baseline"))

    def test_normal_increase(self):
        self.assertEqual(meter_increment(12.5, 13.0), (0.5, "normal"))

    def test_reset_is_flagged(self):
        self.assertEqual(meter_increment(12.5, 0.3), (0.3, "reset_detected"))

    def test_invalid_readings_are_not_counted(self):
        self.assertEqual(meter_increment(12.5, -1), (None, "invalid"))
        self.assertEqual(meter_increment(12.5, float("nan")), (None, "invalid"))


if __name__ == "__main__":
    unittest.main()