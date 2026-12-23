from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

import sys
from pathlib import Path

MODULE_DIR = Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"
sys.path.insert(0, str(MODULE_DIR))
from energy_model import (
    append_energy_interval, append_meter_interval, ensure_energy_schema,
    make_energy_interval, make_energy_source, make_energy_valuation, integrate_power_interval, make_energy_consumer, make_energy_allocation, mark_daily_quality, flush_completed_intervals,
    migrate_legacy_energy_data, summarize_period, sync_energy_sources,
    sync_tariff_versions, ensure_closed_period_snapshots, create_tariff_version, pv_meter_intervals_aligned,
)
from history_provider import HomeAssistantStoreHistoryProvider


class EnergyModelTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 22, 23, 55, tzinfo=timezone.utc)
        self.end = self.start + timedelta(minutes=10)

    def test_source_has_canonical_units_and_stable_identity(self):
        source = make_energy_source("grid:import", "sensor.grid_import", "house:grid", "energy", "kWh", "grid_import")
        self.assertEqual(source["source_id"], "grid:import")
        with self.assertRaises(ValueError):
            make_energy_source("bad", "sensor.power", "house", "power", "kWh", "grid_power")

    def test_generic_consumer_allocation_does_not_change_site_interval(self):
        consumer = make_energy_consumer("consumer:heatpump", "house", "Wärmepumpe", "heating")
        allocation = make_energy_allocation("interval-grid-1", consumer["consumer_id"], 0.75, allocation_method="submeter")
        self.assertEqual(consumer["consumer_id"], "consumer:heatpump")
        self.assertEqual(allocation["energy_kwh"], 0.75)
        self.assertEqual(allocation["interval_id"], "interval-grid-1")

    def test_interval_rejects_bad_energy_and_has_deterministic_id(self):
        interval = make_energy_interval("grid:import", "house:grid", "grid_import", self.start, self.end, 1.25)
        repeated = make_energy_interval("grid:import", "house:grid", "grid_import", self.start, self.end, 1.25)
        self.assertEqual(interval["id"], repeated["id"])
        self.assertEqual(interval["unit"], "kWh")
        with self.assertRaises(ValueError):
            make_energy_interval("grid:import", "house:grid", "grid_import", self.start, self.end, float("nan"))

    def test_power_integration_uses_trapezoid_and_rejects_long_gaps(self):
        interval = integrate_power_interval(
            "derived:home_consumption", "house", "home_consumption",
            self.start, self.start + timedelta(minutes=5), 1000, 2000,
        )
        self.assertAlmostEqual(interval["energy_kwh"], 0.125)
        self.assertEqual(interval["quality"], "estimated")
        self.assertIsNone(integrate_power_interval(
            "derived:home_consumption", "house", "home_consumption",
            self.start, self.start + timedelta(minutes=10), 1000, 2000,
        ))

    def test_valuation_freezes_price_and_amount(self):
        interval = make_energy_interval("grid:import", "house:grid", "grid_import", self.start, self.end, 2.0)
        valuation = make_energy_valuation(interval["id"], self.start, self.end, "import", 2.0, 0.28, tariff_id="night", tariff_version_id="night-v1")
        self.assertEqual(valuation["amount_eur"], 0.56)
        self.assertEqual(valuation["tariff_version_id"], "night-v1")
        self.assertEqual(valuation["valuation_type"], "cost")

    def test_daily_rollup_splits_interval_at_midnight(self):
        data = ensure_energy_schema({})
        interval = make_energy_interval("grid:import", "house:grid", "grid_import", self.start, self.end, 1.0)
        data = append_energy_interval(data, interval)
        self.assertAlmostEqual(data["daily_energy"]["2026-12-22"]["grid_import_kwh"], 0.5)
        self.assertAlmostEqual(data["daily_energy"]["2026-12-23"]["grid_import_kwh"], 0.5)

    def test_canonical_meter_pipeline_values_tariff_segments(self):
        data = ensure_energy_schema({})
        profiles = [
            {"id": "night", "direction": "import", "price_eur_kwh": 0.2, "start_time": "00:00", "end_time": "23:59", "weekdays": list(range(7)), "enabled": True}
        ]
        data = append_meter_interval(data, "grid:import", "house:grid", "grid_import", self.start, self.end, 1.0, direction="import", tariff_profiles=profiles, fallback_price=0.3)
        data = flush_completed_intervals(data, self.end + timedelta(minutes=5))
        self.assertEqual(len(data["energy_intervals"]), 2)
        self.assertGreater(len(data["energy_valuations"]), 0)
        self.assertAlmostEqual(sum(x["amount_eur"] for x in data["energy_valuations"]), 0.2, places=5)
        self.assertAlmostEqual(data["daily_financials"]["2026-12-22"]["grid_import_cost_eur"], 0.1, places=5)
        self.assertAlmostEqual(data["daily_financials"]["2026-12-23"]["grid_import_cost_eur"], 0.1, places=5)

    def test_period_summary_reports_energy_cashflows_and_quality(self):
        data = ensure_energy_schema({})
        pv = make_energy_interval("pv:1", "pv:1", "pv_generation", self.start, self.end, 3.0, quality="measured")
        data = append_energy_interval(data, pv)
        imp = make_energy_interval("grid:import", "house:grid", "grid_import", self.start, self.end, 1.0)
        val = make_energy_valuation(imp["id"], self.start, self.end, "import", 1.0, 0.28)
        data = append_energy_interval(data, imp, [val])
        report = summarize_period(data, "2026-12-22", "2026-12-23")
        self.assertEqual(report["energy_kwh"]["pv_generation_kwh"], 3.0)
        self.assertEqual(report["energy_kwh"]["grid_import_kwh"], 1.0)
        self.assertAlmostEqual(report["financial_eur"]["grid_import_cost_eur"], 0.28)
        self.assertIn("estimated", report["quality_flags"])

    def test_report_coverage_uses_all_calendar_days_in_requested_range(self):
        data = ensure_energy_schema({})
        data["daily_energy"]["2026-12-22"] = {
            "grid_import_kwh": 1.0,
            "observed_flows": ["grid_import"],
            "quality_flags": [],
        }
        report = summarize_period(data, "2026-12-22", "2026-12-24")
        coverage = report["flow_coverage"]["grid_import"]
        self.assertEqual(coverage["days_with_data"], 1)
        self.assertEqual(coverage["days_with_any_data"], 1)
        self.assertEqual(coverage["days_expected"], 3)
        self.assertAlmostEqual(coverage["coverage_ratio"], 1 / 3)
        self.assertIn("flow_coverage_incomplete:grid_import", report["quality_flags"])

    def test_legacy_migration_preserves_totals_without_double_count(self):
        legacy = {
            "daily_totals": {"2026-12-22": {"pv_production_kwh": 4.0, "grid_import_kwh": 1.0, "grid_export_kwh": 2.0, "quality_flags": []}},
            "daily_costs": {"2026-12-22": {"grid_import_kwh": 1.0, "grid_import_cost_eur": 0.28, "grid_export_kwh": 2.0, "feed_in_revenue_eur": 0.1, "net_energy_cost_eur": 0.18, "quality_flags": []}},
            "cost_intervals": [],
        }
        migrated = migrate_legacy_energy_data(legacy)
        self.assertEqual(migrated["energy_model_version"], 1)
        self.assertEqual(migrated["daily_energy"]["2026-12-22"]["pv_generation_kwh"], 4.0)
        self.assertEqual(migrated["daily_financials"]["2026-12-22"]["grid_import_cost_eur"], 0.28)
        self.assertEqual(migrated["daily_financials"]["2026-12-22"]["feed_in_revenue_eur"], 0.1)

    def test_source_registry_tracks_current_config(self):
        data = sync_energy_sources({}, {
            "plants": [{"id": "south", "name": "Süd", "power_entity": "sensor.pv_power", "energy_entity": "sensor.pv_energy"}],
            "grid": {"power_entity": "sensor.grid_power", "import_energy_entity": "sensor.grid_import", "export_energy_entity": "sensor.grid_export"},
            "battery": {"power_entity": "sensor.battery_power", "soc_entity": "sensor.battery_soc"},
        })
        ids = {item["source_id"] for item in data["energy_sources"]}
        self.assertIn("pv:south:energy", ids)
        self.assertIn("grid:import", ids)
        self.assertIn("battery:soc", ids)


    def test_five_minute_history_buffer_is_idempotent_and_compact(self):
        data = ensure_energy_schema({})
        interval = make_energy_interval("house:power", "house", "home_consumption", self.start, self.start + timedelta(minutes=1), 0.1, quality="estimated")
        data = append_energy_interval(data, interval)
        data = append_energy_interval(data, interval)
        self.assertAlmostEqual(data["daily_energy"]["2026-12-22"]["home_consumption_kwh"], 0.1)
        self.assertEqual(len(data["energy_intervals"]), 0)
        data = flush_completed_intervals(data, self.start + timedelta(minutes=5))
        self.assertEqual(len(data["energy_intervals"]), 1)
        data = append_energy_interval(data, interval)
        self.assertAlmostEqual(data["daily_energy"]["2026-12-22"]["home_consumption_kwh"], 0.1)
        self.assertEqual(len(data["energy_intervals"]), 1)

    def test_accounting_accepts_an_injected_history_backend(self):
        class ExternalHistoryBackend:
            def __init__(self):
                self.appended = []
                self.flushed = False
            def append_records(self, data, interval, valuations):
                self.appended.append((interval, valuations))
                return data
            def flush_completed(self, data, now):
                self.flushed = True
                data["external_history_backend_used"] = True
                return data
            def query_intervals(self, data, start, end, source_ids=None):
                return []

        backend = ExternalHistoryBackend()
        interval = make_energy_interval(
            "grid:import", "house:grid", "grid_import",
            datetime(2026, 12, 22, 10, tzinfo=timezone.utc),
            datetime(2026, 12, 22, 10, 5, tzinfo=timezone.utc), 0.25,
        )
        data = append_energy_interval({}, interval, history_provider=backend)
        self.assertEqual(len(backend.appended), 1)
        self.assertEqual(data["daily_energy"]["2026-12-22"]["grid_import_kwh"], 0.25)
        data = flush_completed_intervals(data, datetime(2026, 12, 22, 10, 10, tzinfo=timezone.utc), backend)
        self.assertTrue(backend.flushed)
        self.assertTrue(data["external_history_backend_used"])

    def test_history_provider_queries_valuations_by_time_and_type(self):
        data = ensure_energy_schema({})
        valuation = make_energy_valuation(
            "interval-1", self.start, self.end, "import", 1.0, 0.25,
            valuation_type="cost",
        )
        data["energy_valuations"].append(valuation)
        provider = HomeAssistantStoreHistoryProvider()
        start = self.start + timedelta(minutes=2)
        end = self.end + timedelta(minutes=2)
        self.assertEqual(provider.query_valuations(data, start, end), [valuation])
        self.assertEqual(provider.query_valuations(data, start, end, {"revenue"}), [])
        self.assertEqual(provider.query_valuations(data, self.end, end), [])

    def test_history_provider_queries_overlapping_intervals(self):
        data = ensure_energy_schema({})
        interval = make_energy_interval("grid:import", "house:grid", "grid_import", self.start, self.end, 1.0)
        data = append_energy_interval(data, interval)
        data = flush_completed_intervals(data, self.end + timedelta(minutes=5))
        repository = HomeAssistantStoreHistoryProvider()
        found = repository.query_intervals(data, self.start + timedelta(minutes=2), self.start + timedelta(minutes=4))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["source_id"], interval["source_id"])
        self.assertAlmostEqual(found[0]["energy_kwh"], interval["energy_kwh"] / 2)

    def test_meter_valuation_uses_old_and_new_tariff_versions_inside_one_interval(self):
        data = ensure_energy_schema({})
        first = datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc)
        changed = first + timedelta(minutes=30)
        price = {"import_price": 0.2, "feedin_price": 0.08, "source": "manual", "tariff_profiles": []}
        data = sync_tariff_versions(data, price, first)
        data = sync_tariff_versions(data, dict(price, import_price=0.4), changed)
        data = append_meter_interval(
            data, "grid:import", "house:grid", "grid_import",
            first, first + timedelta(hours=1), 2.0,
            direction="import", tariff_profiles=[], fallback_price=0.4,
            tariff_versions=data["tariff_versions"],
        )
        data = flush_completed_intervals(data, first + timedelta(hours=1))
        self.assertAlmostEqual(sum(item["amount_eur"] for item in data["energy_valuations"]), 0.6)
        versions = {item["tariff_version_id"] for item in data["energy_valuations"]}
        self.assertEqual(len(versions), 2)

    def test_migration_normalizes_legacy_intervals_without_double_counting_daily_costs(self):
        legacy = {
            "daily_totals": {"2026-12-22": {"pv_production_kwh": 0, "grid_import_kwh": 1, "grid_export_kwh": 0, "quality_flags": []}},
            "daily_costs": {"2026-12-22": {"grid_import_kwh": 1, "grid_import_cost_eur": 0.2, "feed_in_revenue_eur": 0, "net_energy_cost_eur": 0.2, "quality_flags": []}},
            "cost_intervals": [{
                "id": "old-interval", "start": self.start.isoformat(), "end": self.end.isoformat(),
                "import_kwh": 1, "export_kwh": 0,
                "import_calculation": {"segments": [{"start": self.start.isoformat(), "end": self.end.isoformat(), "energy_kwh": 1, "price_eur_kwh": 0.2, "tariff_id": "night"}]},
                "export_calculation": {"segments": []},
            }],
        }
        migrated = migrate_legacy_energy_data(legacy)
        self.assertEqual(len(migrated["energy_intervals"]), 1)
        self.assertEqual(len(migrated["energy_valuations"]), 1)
        self.assertAlmostEqual(migrated["daily_financials"]["2026-12-22"]["grid_import_cost_eur"], 0.2)

    def test_period_summary_does_not_invent_zero_for_unobserved_flows(self):
        data = ensure_energy_schema({})
        interval = make_energy_interval("pv:roof", "pv:roof", "pv_generation", self.start, self.end, 1.0)
        data = append_energy_interval(data, interval)
        report = summarize_period(data, "2026-12-22", "2026-12-23")
        self.assertEqual(report["energy_kwh"]["pv_generation_kwh"], 1.0)
        self.assertNotIn("grid_import_kwh", report["energy_kwh"])
        self.assertIn("pv_generation", report["observed_flows"])

    def test_incomplete_pv_self_consumption_is_not_reported_as_a_partial_total(self):
        data = ensure_energy_schema({})
        data["energy_sources"] = [{"role": "grid_export", "enabled": True}]
        pv = make_energy_interval("pv:1", "pv:1", "pv_generation", self.start, self.end, 2.0)
        data = append_energy_interval(data, pv)
        data = mark_daily_quality(data, self.start.date(), "pv_self_consumption_incomplete")
        report = summarize_period(data, "2026-12-22", "2026-12-23")
        self.assertNotIn("pv_self_consumption_kwh", report["energy_kwh"])
        self.assertIsNone(report["pv_self_consumption_ratio"])
        self.assertIn("pv_self_consumption_incomplete", report["quality_flags"])

    def test_completed_month_snapshot_is_created_once(self):
        from datetime import date
        data = ensure_energy_schema({})
        interval = make_energy_interval("grid:import", "house:grid", "grid_import", datetime(2026, 11, 1, tzinfo=timezone.utc), datetime(2026, 11, 2, tzinfo=timezone.utc), 1.0)
        data = append_energy_interval(data, interval)
        data = ensure_closed_period_snapshots(data, date(2026, 12, 1), self.end)
        snapshots = [item for item in data["billing_periods"] if item["period_id"] == "month:2026-11"]
        self.assertEqual(len(snapshots), 1)
        data = ensure_closed_period_snapshots(data, date(2026, 12, 2), self.end + timedelta(days=1))
        self.assertEqual(len([item for item in data["billing_periods"] if item["period_id"] == "month:2026-11"]), 1)

    def test_removing_export_sensor_does_not_rewrite_historical_self_consumption(self):
        config = {"plants": [{"id": "roof", "name": "Dach", "power_entity": "sensor.pv_power", "energy_entity": "sensor.pv_energy"}], "grid": {"export_energy_entity": "sensor.export"}, "battery": {}}
        data = sync_energy_sources({}, config, self.start)
        source = next(item for item in data["energy_sources"] if item["source_id"] == "derived:pv_self_consumption")
        interval = make_energy_interval("derived:pv_self_consumption", "house:pv", "pv_self_consumption", self.start, self.end, 1.5, quality="estimated", source_version_id=source["source_version_id"])
        data = append_energy_interval(data, interval)
        historical = data["daily_energy"]["2026-12-22"]["pv_self_consumption_kwh"]
        changed = {"plants": config["plants"], "grid": {}, "battery": {}}
        data = sync_energy_sources(data, changed, self.end)
        self.assertEqual(data["daily_energy"]["2026-12-22"]["pv_self_consumption_kwh"], historical)

    def test_legacy_price_history_migrates_to_effective_dated_versions(self):
        legacy = {"price_history": [{
            "id": "night-old", "tariff_id": "night", "name": "Nacht",
            "direction": "import", "price_eur_kwh": 0.21,
            "recorded_at": "2026-11-01T00:00:00+00:00",
            "valid_to": "2026-12-01T00:00:00+00:00",
            "start_time": "22:00", "end_time": "06:00",
            "weekdays": list(range(7)), "enabled": True,
        }]}
        migrated = migrate_legacy_energy_data(legacy)
        version = next(item for item in migrated["tariff_versions"] if item["tariff_version_id"] == "legacy:night-old")
        self.assertEqual(version["effective_at"], "2026-11-01T00:00:00+00:00")
        self.assertEqual(version["effective_to"], "2026-12-01T00:00:00+00:00")
        self.assertEqual(version["price_eur_kwh"], 0.21)

    def test_live_price_sensor_value_survives_restart_without_a_reading(self):
        first = datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc)
        config = {"source": "ha_entity", "price_entity": "sensor.energy_price", "import_price": 0.2, "feedin_price": 0.08, "tariff_profiles": []}
        data = sync_tariff_versions({}, config, first, live_import_price=0.34)
        count = len(data["tariff_versions"])
        data = sync_tariff_versions(data, config, first + timedelta(minutes=5))
        self.assertEqual(len(data["tariff_versions"]), count)
        active = next(item for item in data["tariff_versions"] if item["tariff_id"] == "base_import" and item["effective_to"] is None)
        self.assertEqual(active["price_eur_kwh"], 0.34)
        self.assertEqual(active["source_entity_id"], "sensor.energy_price")

    def test_source_assignment_changes_create_a_new_version(self):
        first = datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc)
        second = first + timedelta(days=1)
        original = {
            "plants": [{"id": "roof", "name": "Dach", "power_entity": "sensor.pv_power", "energy_entity": "sensor.pv_energy"}],
            "grid": {}, "battery": {},
        }
        changed = {
            "plants": [{"id": "roof", "name": "Dach", "power_entity": "sensor.pv_power", "energy_entity": "sensor.pv_energy_new"}],
            "grid": {}, "battery": {},
        }
        data = sync_energy_sources({}, original, first)
        old_version = next(item for item in data["energy_sources"] if item["role"] == "pv_generation")
        data = sync_energy_sources(data, changed, second)
        versions = [item for item in data["energy_sources"] if item["source_id"] == old_version["source_id"]]
        self.assertEqual(len(versions), 2)
        self.assertNotEqual(versions[0]["source_version_id"], versions[1]["source_version_id"])
        self.assertEqual(sum(1 for item in versions if item["enabled"]), 1)
        retired = next(item for item in versions if not item["enabled"])
        self.assertEqual(retired["valid_to"], second.isoformat())

    def test_pv_self_consumption_requires_every_meter_on_same_interval(self):
        first = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
        end = first + timedelta(minutes=5)
        bounds = [(first, end), (first, end)]
        self.assertTrue(pv_meter_intervals_aligned(bounds, 2, first.isoformat(), "normal"))
        self.assertFalse(pv_meter_intervals_aligned(bounds[:1], 2, first.isoformat(), "normal"))
        self.assertFalse(pv_meter_intervals_aligned([(first, end), (first + timedelta(minutes=1), end)], 2, first.isoformat(), "normal"))
        self.assertFalse(pv_meter_intervals_aligned(bounds, 2, first.isoformat(), "invalid"))

    def test_interval_rejects_mixed_timezone_awareness(self):
        start = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
        end = datetime(2026, 12, 22, 11)
        with self.assertRaises(ValueError):
            make_energy_interval("grid:import", "house:grid", "grid_import", start, end, 1.0)

    def test_valuation_rejects_mixed_timezone_awareness(self):
        start = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
        end = datetime(2026, 12, 22, 11)
        with self.assertRaises(ValueError):
            make_energy_valuation("interval-1", start, end, "import", 1.0, 0.2)

    def test_tariff_price_entity_change_creates_new_version(self):
        first = datetime(2026, 12, 22, tzinfo=timezone.utc)
        second = first + timedelta(hours=1)
        original = {
            "source": "ha_entity", "price_entity": "sensor.price_old",
            "import_price": 0.2, "feedin_price": 0.08, "tariff_profiles": [],
        }
        changed = dict(original, price_entity="sensor.price_new")
        data = sync_tariff_versions({}, original, first, live_import_price=0.2)
        data = sync_tariff_versions(data, changed, second, live_import_price=0.2)
        versions = [item for item in data["tariff_versions"] if item["tariff_id"] == "base_import"]
        self.assertEqual(len(versions), 2)
        self.assertEqual(versions[0]["effective_to"], second.isoformat())
        self.assertEqual(versions[1]["source_entity_id"], "sensor.price_new")
        self.assertIsNone(versions[1]["effective_to"])

    def test_tariff_version_identity_changes_when_rule_changes_same_price_and_time(self):
        effective = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
        base = {
            "id": "night", "name": "Nacht", "direction": "import",
            "price_eur_kwh": 0.2, "start_time": "22:00", "end_time": "06:00",
            "weekdays": list(range(5)), "enabled": True,
        }
        changed_rule = dict(base, start_time="23:00")
        first = create_tariff_version(base, effective)
        second = create_tariff_version(changed_rule, effective)
        self.assertNotEqual(first["tariff_version_id"], second["tariff_version_id"])

    def test_tariff_versions_are_immutable_and_idempotent(self):
        data = ensure_energy_schema({})
        price = {"import_price": 0.28, "feedin_price": 0.08, "source": "manual", "tariff_profiles": []}
        first = datetime(2026, 12, 22, tzinfo=timezone.utc)
        second = first + timedelta(hours=1)
        data = sync_tariff_versions(data, price, first)
        count = len(data["tariff_versions"])
        data = sync_tariff_versions(data, price, second)
        self.assertEqual(len(data["tariff_versions"]), count)
        changed = dict(price, import_price=0.3)
        data = sync_tariff_versions(data, changed, second)
        versions = [x for x in data["tariff_versions"] if x["tariff_id"] == "base_import"]
        self.assertEqual(len(versions), 2)
        self.assertEqual(versions[0]["effective_to"], second.isoformat())


if __name__ == "__main__":
    unittest.main()
