"""Unit tests for pure energy accounting helpers."""
import importlib.util
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "custom_components" / "ha_energy_manager" / "accounting.py"
SPEC = importlib.util.spec_from_file_location("ha_energy_manager_accounting", MODULE_PATH)
ACCOUNTING = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ACCOUNTING)
meter_increment = ACCOUNTING.meter_increment
calculate_home_power = ACCOUNTING.calculate_home_power
normalize_measurement = ACCOUNTING.normalize_measurement
update_daily_totals = ACCOUNTING.update_daily_totals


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


class HomePowerCalculationTests(unittest.TestCase):
    def test_import_adds_to_home_consumption(self):
        self.assertEqual(calculate_home_power(3000, 500, 0), 3500)

    def test_export_and_battery_charging_reduce_grid_supply(self):
        self.assertEqual(calculate_home_power(3000, -500, -1000), 1500)

    def test_battery_discharge_adds_to_home_supply(self):
        self.assertEqual(calculate_home_power(1000, -500, 200), 700)

    def test_invalid_values_are_rejected(self):
        self.assertIsNone(calculate_home_power(float("nan"), 100, 0))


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


class DailyAggregationTests(unittest.TestCase):
    def test_first_reading_only_sets_baseline(self):
        from datetime import datetime, timezone
        data = {"daily_totals": {}, "meter_baselines": {}}
        update_daily_totals(data, {"pv_energy_entity": 100.0}, datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
        self.assertEqual(data["daily_totals"]["2026-12-22"]["pv_production_kwh"], 0.0)
        self.assertEqual(data["meter_baselines"]["pv_energy_entity"]["value"], 100.0)

    def test_increments_are_added_to_daily_totals(self):
        from datetime import datetime, timezone
        data = {"daily_totals": {}, "meter_baselines": {"pv_energy_entity": {"value": 100.0, "timestamp": "2026-12-22T09:00:00+00:00"}}}
        update_daily_totals(data, {"pv_energy_entity": 101.25}, datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
        self.assertAlmostEqual(data["daily_totals"]["2026-12-22"]["pv_production_kwh"], 1.25)

    def test_midnight_interval_is_flagged(self):
        from datetime import datetime, timezone
        data = {"daily_totals": {}, "meter_baselines": {"grid_import_energy_entity": {"value": 50.0, "timestamp": "2026-12-21T23:55:00+00:00"}}}
        update_daily_totals(data, {"grid_import_energy_entity": 51.0}, datetime(2026, 12, 22, 0, 5, tzinfo=timezone.utc))
        flags = data["daily_totals"]["2026-12-22"]["quality_flags"]
        self.assertIn("grid_import_energy_entity:sample_interval_crossed_day_boundary", flags)
        self.assertEqual(data["daily_totals"]["2026-12-22"]["grid_import_kwh"], 1.0)


    def test_unchanged_meter_reading_does_not_change_stored_data(self):
        from datetime import datetime, timezone
        timestamp = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
        data = {"daily_totals": {}, "meter_baselines": {}}
        update_daily_totals(data, {"pv_energy_entity": 100.0}, timestamp)
        first_snapshot = __import__("copy").deepcopy(data)
        update_daily_totals(data, {"pv_energy_entity": 100.0}, datetime(2026, 12, 22, 10, 0, 30, tzinfo=timezone.utc))
        self.assertEqual(data, first_snapshot)

    def test_invalid_reading_does_not_replace_baseline(self):
        from datetime import datetime, timezone
        data = {"daily_totals": {}, "meter_baselines": {"pv_energy_entity": {"value": 100.0, "timestamp": "2026-12-22T09:00:00+00:00"}}}
        update_daily_totals(data, {"pv_energy_entity": -1}, datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
        self.assertEqual(data["meter_baselines"]["pv_energy_entity"]["value"], 100.0)

    def test_daily_accounting_preserves_configuration_and_other_records(self):
        from datetime import datetime, timezone
        data = {
            "app_config": {"display_name": "Hausenergie", "plants": [{"id": "roof"}]},
            "tariff_history": [{"month": "2026-12", "price": 0.28}],
            "feed_in_history": [{"month": "2026-12", "price": 0.08}],
            "invoices": [{"id": "invoice-1", "total": 123.45}],
            "daily_totals": {},
            "meter_baselines": {},
        }
        update_daily_totals(data, {"grid_import_energy_entity": 100.0}, datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
        self.assertEqual(data["app_config"]["display_name"], "Hausenergie")
        self.assertEqual(data["tariff_history"], [{"month": "2026-12", "price": 0.28}])
        self.assertEqual(data["feed_in_history"], [{"month": "2026-12", "price": 0.08}])
        self.assertEqual(data["invoices"], [{"id": "invoice-1", "total": 123.45}])

    def test_grid_meter_entity_changes_start_a_fresh_baseline(self):
        from datetime import datetime, timedelta
        data = {}
        first = datetime(2026, 12, 22, 10, 0)
        update_daily_totals(data, {"grid_import_energy_entity:sensor.old": 100.0}, first)
        update_daily_totals(data, {"grid_import_energy_entity:sensor.old": 101.0}, first + timedelta(minutes=1))
        update_daily_totals(data, {"grid_import_energy_entity:sensor.new": 0.25}, first + timedelta(minutes=2))
        day = data["daily_totals"]["2026-12-22"]
        self.assertEqual(day["grid_import_kwh"], 1.0)
        self.assertEqual(data["meter_baselines"]["grid_import_energy_entity:sensor.new"]["value"], 0.25)

    def test_multiple_pv_meters_keep_independent_baselines(self):
        from datetime import datetime, timezone
        data = {
            "daily_totals": {},
            "meter_baselines": {
                "pv_energy_entity:roof": {"value": 100.0, "timestamp": "2026-12-22T09:00:00+00:00"},
                "pv_energy_entity:garage": {"value": 50.0, "timestamp": "2026-12-22T09:00:00+00:00"},
            },
        }
        update_daily_totals(data, {
            "pv_energy_entity:roof": 101.0,
            "pv_energy_entity:garage": 55.0,
        }, datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
        self.assertAlmostEqual(data["daily_totals"]["2026-12-22"]["pv_production_kwh"], 6.0)
        update_daily_totals(data, {
            "pv_energy_entity:roof": 0.3,
            "pv_energy_entity:garage": 60.0,
        }, datetime(2026, 12, 22, 11, tzinfo=timezone.utc))
        self.assertAlmostEqual(data["daily_totals"]["2026-12-22"]["pv_production_kwh"], 11.3)
        self.assertEqual(data["meter_baselines"]["pv_energy_entity:roof"]["value"], 0.3)
        self.assertEqual(data["meter_baselines"]["pv_energy_entity:garage"]["value"], 60.0)


if __name__ == "__main__":
    unittest.main()