from datetime import datetime, timedelta, timezone
import unittest

import sys\nfrom pathlib import Path\nMODULE_DIR = Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"\nsys.path.insert(0, str(MODULE_DIR))\nfrom cost_storage import append_cost_interval, reconcile_invoice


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

    def test_invoice_difference_is_visible(self):
        result = reconcile_invoice({"id": "bill-1", "actual_cost_eur": 100.0}, 92.5)
        self.assertEqual(result["difference_eur"], 7.5)


if __name__ == "__main__":
    unittest.main()
