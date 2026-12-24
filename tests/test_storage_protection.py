import sys
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"))
from storage_protection import available_ev_power, validate_protection, preview_from_config

class ProtectionTests(unittest.TestCase):
    def budget(self, mode="buffer", **kwargs):
        return available_ev_power({"mode":mode}, **{"pv_w":2000,"total_load_w":3000,"ev_load_w":1800,
            "battery_signed_w":800,"battery_soc":70,"elapsed_s":40,"rolling_energy_kwh":0,"horizon_s":30,**kwargs})
    def test_household_priority_and_modes(self):
        self.assertEqual(self.budget("exclude")["available_w"],800)
        self.assertEqual(self.budget("use")["available_w"],1600)
        self.assertEqual(self.budget()["available_w"],1300)
        self.assertEqual(self.budget(pv_w=200,battery_signed_w=800)["available_w"],0)
        self.assertEqual(self.budget("exclude",battery_signed_w=-500)["available_w"],300)
    def test_buffer_limits(self):
        for params in ({"battery_soc":20},{"elapsed_s":100},{"rolling_energy_kwh":0.02},{"elapsed_s":None},{"ev_load_w":0}):
            self.assertEqual(self.budget(**params)["battery_w"],0)
        self.assertAlmostEqual(self.budget(rolling_energy_kwh=.019)["battery_w"],120)
        self.assertEqual(self.budget(ev_load_w=4000)["quality"],"incomplete")
        self.assertEqual(self.budget(pv_w=float("nan"))["quality"],"incomplete")
        with self.assertRaises(ValueError): validate_protection({"buffer_power_w":1001})
        with self.assertRaises(ValueError): validate_protection({"minimum_soc":True})
    def test_preview_unchanged_input_and_sign(self):
        now=datetime.now(timezone.utc)
        states={key:SimpleNamespace(state=str(value),attributes={"unit_of_measurement":"W"},last_updated=now)
                for key,value in {"pv":2000,"grid":0,"battery":-1000,"ev":1800}.items()}
        config={"plants":[{"power_entity":"pv"}],"grid":{"power_entity":"grid"},"battery":{"power_entity":"battery","power_sign":"charge_positive"},
                "ev":{"charge_points":[{"bindings":{"power":{"entity_id":"ev"}}}]}}
        self.assertEqual(preview_from_config(config,states.get,now)["available_w"],800)
        states["ev"].last_updated=now-timedelta(seconds=301)
        self.assertEqual(preview_from_config(config,states.get,now)["quality"],"valid")
        states["ev"].state="unavailable"
        self.assertEqual(preview_from_config(config,states.get,now)["quality"],"incomplete")
