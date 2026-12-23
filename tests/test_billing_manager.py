import importlib.util
import unittest
from pathlib import Path
import sys

MODULE_DIR = Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"
sys.path.insert(0, str(MODULE_DIR))
MODULE_PATH = MODULE_DIR / "billing_manager.py"
SPEC = importlib.util.spec_from_file_location("ha_energy_manager_billing", MODULE_PATH)
BILLING = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BILLING)


class BillingManagerTests(unittest.TestCase):
    def test_period_cost_includes_net_energy_and_prorated_fixed_fee(self):
        data = {"daily_costs": {"2026-12-01": {"grid_import_cost_eur": 1.0, "feed_in_revenue_eur": 0.2, "grid_import_kwh": 5, "quality_flags": []}}}
        result = BILLING.calculate_period_cost(data, "2026-12-01", "2026-12-01", 31.0)
        self.assertAlmostEqual(result["fixed_cost_eur"], 1.0)
        self.assertAlmostEqual(result["calculated_total_eur"], 1.8)

    def test_canonical_billing_uses_cost_revenue_and_separate_avoided_value(self):
        data = {
            "energy_model_version": 1,
            "daily_energy": {"2026-12-01": {
                "grid_import_kwh": 2.0, "grid_export_kwh": 1.0,
                "pv_generation_kwh": 3.0, "pv_self_consumption_kwh": 2.0,
                "home_consumption_kwh": 4.0, "observed_flows": ["grid_import", "grid_export", "pv_generation", "pv_self_consumption", "home_consumption"], "quality_flags": ["estimated"],
            }},
            "daily_financials": {"2026-12-01": {
                "grid_import_cost_eur": 0.56, "feed_in_revenue_eur": 0.08,
                "avoided_grid_cost_eur": 0.56, "net_energy_cost_eur": 0.48,
                "observed_valuations": ["cost", "revenue", "avoided_cost"],
                "quality_flags": ["estimated"],
            }},
            "energy_sources": [{"role": "grid_export", "enabled": True}],
        }
        result = BILLING.calculate_period_cost(data, "2026-12-01", "2026-12-01")
        self.assertEqual(result["grid_import_cost_eur"], 0.56)
        self.assertEqual(result["feed_in_revenue_eur"], 0.08)
        self.assertEqual(result["avoided_grid_cost_eur"], 0.56)
        self.assertEqual(result["calculated_total_eur"], 0.48)
        self.assertEqual(result["home_consumption_kwh"], 4.0)

    def test_invoice_records_difference_without_mutating_energy_data(self):
        result = BILLING.create_invoice_record({"id": "invoice-01", "actual_total_eur": 12.0}, {"period_start": "2026-01-01", "period_end": "2026-01-31", "calculated_total_eur": 10.0})
        self.assertEqual(result["difference_eur"], 2.0)
        self.assertEqual(result["reconciliation_status"], "compared_not_auto_corrected")


if __name__ == "__main__":
    unittest.main()
