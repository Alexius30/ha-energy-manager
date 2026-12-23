from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"))
from tariff_forecast import build_tariff_forecast


class TariffForecastTests(unittest.TestCase):
    def config(self, **kw):
        return {"import_price": .28, "feedin_price": .07, "source": "manual",
                "tariff_profiles": [{"id": "night", "name": "Nacht", "direction": "import",
                                      "price_eur_kwh": .18, "weekdays": [0],
                                      "start_time": "20:00", "end_time": "06:00",
                                      "valid_from": "2026-12-21", "valid_to": "2026-12-21", "enabled": True}], **kw}

    def test_overnight_and_exact_boundaries(self):
        now = datetime(2026, 12, 21, 21, 14, 33, tzinfo=timezone.utc)
        data = build_tariff_forecast(self.config(), now, "Europe/Vienna")
        segments = data["lanes"]["import"]
        self.assertEqual(segments[0]["tariff"]["price_eur_kwh"], .18)
        self.assertEqual(segments[0]["end"], "2026-12-22T05:01:00+00:00")
        self.assertEqual(segments[1]["tariff"]["price_eur_kwh"], .28)
        self.assertEqual(datetime.fromisoformat(data["end"]) - now, timedelta(hours=48))
        self.assertEqual(segments[0]["start"], now.isoformat())
        self.assertEqual(segments[-1]["end"], data["end"])

    def test_dynamic_price_not_projected(self):
        now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        data = build_tariff_forecast(self.config(source="ha_entity"), now, "Europe/Vienna", .21)
        self.assertEqual(data["current"]["import"]["price_eur_kwh"], .21)
        self.assertIsNone(data["lanes"]["import"][0]["tariff"]["price_eur_kwh"])
        self.assertEqual(data["lanes"]["import"][1]["tariff"]["price_eur_kwh"], .18)
        self.assertEqual(data["current"]["feed_in"]["price_eur_kwh"], .07)
        self.assertEqual(build_tariff_forecast(self.config(source="ha_entity"), now, "Europe/Vienna", float("nan"))["current"]["import"]["price_eur_kwh"], .28)

    def test_last_zone_wins_and_disabled_ignored(self):
        config = self.config()
        config["tariff_profiles"] += [{**config["tariff_profiles"][0], "id": "override", "price_eur_kwh": .12},
                                      {**config["tariff_profiles"][0], "id": "off", "enabled": False}]
        data = build_tariff_forecast(config, datetime(2026, 12, 21, 20, tzinfo=timezone.utc), "Europe/Vienna")
        self.assertEqual(data["current"]["import"]["id"], "override")

    def test_dst_elapsed_time_and_contiguous_segments(self):
        for now in (datetime(2026, 3, 28, 22, tzinfo=timezone.utc), datetime(2026, 10, 24, 22, tzinfo=timezone.utc)):
            config = self.config()
            config["tariff_profiles"][0].update(weekdays=list(range(7)), valid_from=None, valid_to=None)
            data = build_tariff_forecast(config, now, "Europe/Vienna")
            self.assertEqual(datetime.fromisoformat(data["end"]) - now, timedelta(hours=48))
            for lane in data["lanes"].values():
                self.assertEqual(lane[0]["start"], data["start"])
                self.assertEqual(lane[-1]["end"], data["end"])
                self.assertTrue(all(a["end"] == b["start"] for a, b in zip(lane, lane[1:])))

    def test_effective_boundary_with_seconds(self):
        config = self.config()
        config["tariff_profiles"][0]["effective_at"] = "2026-12-21T20:00:15+00:00"
        data = build_tariff_forecast(config, datetime(2026, 12, 21, 20, tzinfo=timezone.utc), "Europe/Vienna")
        self.assertEqual(data["lanes"]["import"][0]["end"], "2026-12-21T20:00:15+00:00")
