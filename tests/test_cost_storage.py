from datetime import datetime, timedelta, timezone
import unittest

import sys
from pathlib import Path

MODULE_DIR = Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"
sys.path.insert(0, str(MODULE_DIR))
from cost_storage import append_cost_interval, reconcile_invoice


class CostStorageTests(unittest.TestCase):
    def test_interval_is_stored_and_daily_net_cost_updated(self):
        start = datetime(2026, 12, 22, 21, 0, tzinfo=timezone.utc)
        end = start + timedelta(hours=1)
        profiles = [
            {"id": "buy", "direction": "import", "price_eur_kwh": 0.3, "weekdays": list(range(7)), "start_time": "00:00", "end_time": "23:59", "enabled": True},
            {"id": "sell", "direction": "feed_in", "price_eur_kwh": 0.08, "weekdays": list(range(7)), "start_time": "00:00", "end_time": "23:59", "enabled": True},
        ]
        data = {"cost_intervals": [], "daily_costs": {}}
        result = append_cost_interval(data, start, end, 2, 1, profiles)
        self.assertEqual(len(result["cost_intervals"]), 1)
        self.assertAlmostEqual(result["daily_costs"]["2026-12-22"]["net_energy_cost_eur"], 0.52)
        self.assertEqual(data["cost_intervals"], [])  # helper returns a candidate copy

    def test_daily_cost_uses_the_actual_tariff_segments_across_midnight(self):
        start = datetime(2026, 12, 22, 23, 30, tzinfo=timezone.utc)
        end = datetime(2026, 12, 23, 0, 30, tzinfo=timezone.utc)
        profiles = [
            {"id": "late", "name": "Late", "direction": "import", "price_eur_kwh": 0.2, "weekdays": list(range(7)), "start_time": "22:00", "end_time": "23:59", "enabled": True},
            {"id": "early", "name": "Early", "direction": "import", "price_eur_kwh": 0.4, "weekdays": list(range(7)), "start_time": "00:00", "end_time": "06:00", "enabled": True},
        ]
        result = append_cost_interval({"cost_intervals": [], "daily_costs": {}}, start, end, 2.0, 0.0, profiles)
        self.assertAlmostEqual(result["cost_intervals"][0]["import_cost_eur"], 0.6)
        self.assertAlmostEqual(result["daily_costs"]["2026-12-22"]["grid_import_cost_eur"], 0.2)
        self.assertAlmostEqual(result["daily_costs"]["2026-12-23"]["grid_import_cost_eur"], 0.4)
        self.assertAlmostEqual(result["daily_costs"]["2026-12-22"]["grid_import_kwh"], 1.0)
        self.assertAlmostEqual(result["daily_costs"]["2026-12-23"]["grid_import_kwh"], 1.0)

    def test_invoice_difference_is_visible(self):
        result = reconcile_invoice({"id": "bill-1", "actual_cost_eur": 100.0}, 92.5)
        self.assertEqual(result["difference_eur"], 7.5)


if __name__ == "__main__":
    unittest.main()
