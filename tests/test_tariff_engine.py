"""Tests for tariff profile resolution and interval cost allocation."""
from datetime import datetime, timedelta, timezone
import unittest

import sys
from pathlib import Path

MODULE_DIR = Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"
sys.path.insert(0, str(MODULE_DIR))
from tariff_engine import (
    calculate_interval_cost, profile_matches, resolve_price, validate_tariff_profile,
)


class TariffEngineTests(unittest.TestCase):
    def profile(self, **overrides):
        data = {
            "id": "night", "name": "Nacht", "direction": "import",
            "price_eur_kwh": 0.22, "weekdays": list(range(7)),
            "start_time": "22:00", "end_time": "06:00",
            "valid_from": "2026-01-01", "valid_to": None, "enabled": True,
        }
        data.update(overrides)
        return validate_tariff_profile(data)

    def test_overnight_profile_matches_both_sides_of_midnight(self):
        profile = self.profile()
        self.assertTrue(profile_matches(profile, datetime(2026, 12, 22, 23, 30), "import"))
        self.assertTrue(profile_matches(profile, datetime(2026, 12, 23, 5, 30), "import"))
        self.assertFalse(profile_matches(profile, datetime(2026, 12, 23, 12, 0), "import"))

    def test_overnight_early_morning_uses_start_day_weekday_and_validity(self):
        monday_night = self.profile(weekdays=[0], valid_from="2026-12-21", valid_to="2026-12-21")
        # Monday 22:00–Tuesday 06:00 is one tariff window; Tuesday morning
        # must still match Monday's weekday and validity date.
        self.assertTrue(profile_matches(monday_night, datetime(2026, 12, 22, 5, 30), "import"))
        self.assertFalse(profile_matches(monday_night, datetime(2026, 12, 22, 6, 1), "import"))
        tuesday_night = self.profile(weekdays=[1], valid_from="2026-12-22", valid_to="2026-12-22")
        self.assertFalse(profile_matches(tuesday_night, datetime(2026, 12, 22, 5, 30), "import"))

    def test_weekday_and_validity_are_respected(self):
        profile = self.profile(weekdays=[0], valid_to="2026-12-21")
        self.assertFalse(profile_matches(profile, datetime(2026, 12, 22, 23, 0), "import"))
        self.assertFalse(profile_matches(profile, datetime(2026, 12, 21, 23, 0), "feed_in"))

    def test_later_matching_profile_wins(self):
        night = self.profile()
        day = self.profile(id="day", name="Tag", price_eur_kwh=0.31, start_time="06:01", end_time="21:59")
        moment = datetime(2026, 12, 22, 12, 0)
        self.assertEqual(resolve_price([night, day], moment, "import")[0], 0.31)

    def test_rejects_mixed_timezone_awareness_in_interval(self):
        start = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
        end = datetime(2026, 12, 22, 11)
        with self.assertRaises(ValueError):
            calculate_interval_cost(start, end, 1.0, [])

    def test_rejects_tariff_version_with_invalid_effective_range(self):
        with self.assertRaises(ValueError):
            validate_tariff_profile(self.profile(
                effective_at="2026-12-23T00:00:00+00:00",
                effective_to="2026-12-22T00:00:00+00:00",
            ))

    def test_rejects_tariff_version_timezone_mismatch(self):
        with self.assertRaises(ValueError):
            resolve_price([self.profile(effective_at="2026-12-22T00:00:00")],
                          datetime(2026, 12, 22, 1, tzinfo=timezone.utc), "import")

    def test_interval_cost_is_split_by_time_and_price(self):
        profiles = [
            self.profile(id="cheap", price_eur_kwh=0.20, start_time="00:00", end_time="00:29"),
            self.profile(id="expensive", price_eur_kwh=0.40, start_time="00:30", end_time="23:59"),
        ]
        start = datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc)
        end = start + timedelta(hours=1)
        result = calculate_interval_cost(start, end, 2.0, profiles, max_step_minutes=30)
        self.assertAlmostEqual(result["cost_eur"], 0.60, places=5)
        self.assertEqual(result["quality"], "estimated_time_weighted")
        self.assertEqual(len(result["segments"]), 2)

    def test_cost_segments_are_split_at_midnight(self):
        start = datetime(2026, 12, 22, 23, 55, tzinfo=timezone.utc)
        end = datetime(2026, 12, 23, 0, 5, tzinfo=timezone.utc)
        result = calculate_interval_cost(start, end, 1.0, [], fallback_price=0.3)
        self.assertEqual(len(result["segments"]), 2)
        self.assertEqual(result["segments"][0]["end"], "2026-12-23T00:00:00+00:00")
        self.assertEqual(result["segments"][1]["start"], "2026-12-23T00:00:00+00:00")
        self.assertAlmostEqual(sum(segment["energy_kwh"] for segment in result["segments"]), 1.0)

    def test_interval_splits_exactly_at_tariff_version_change(self):
        profiles = [
            {"id": "base_import", "direction": "import", "price_eur_kwh": 0.2,
             "weekdays": list(range(7)), "start_time": "00:00", "end_time": "23:59",
             "enabled": True, "effective_at": "2026-12-22T00:00:00+00:00",
             "effective_to": "2026-12-22T00:30:00+00:00"},
            {"id": "base_import", "direction": "import", "price_eur_kwh": 0.4,
             "weekdays": list(range(7)), "start_time": "00:00", "end_time": "23:59",
             "enabled": True, "effective_at": "2026-12-22T00:30:00+00:00",
             "effective_to": None},
        ]
        start = datetime(2026, 12, 22, 0, 0, tzinfo=timezone.utc)
        result = calculate_interval_cost(start, start + timedelta(hours=1), 2.0, profiles, max_step_minutes=60)
        self.assertAlmostEqual(result["cost_eur"], 0.6)
        self.assertEqual(len(result["segments"]), 2)

    def test_rejects_negative_or_nan_prices(self):
        for price in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.profile(price_eur_kwh=price)


if __name__ == "__main__":
    unittest.main()
