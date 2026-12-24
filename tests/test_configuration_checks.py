import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timezone
sys.path.insert(0,str(Path(__file__).parents[1]/"custom_components"/"ha_energy_manager"))
from configuration_checks import configuration_checks
from ev_model import validate_ev_config
from device_profiles import device_ids

class ConfigChecksTests(unittest.TestCase):
    def test_partial_is_saved_but_not_ready(self):
        config={"ev":validate_ev_config({"vehicles":[{"id":"car","name":"R4"}],"charge_points":[{"id":"point","name":"go-e"}]},lambda _:None)}
        result=configuration_checks(config,lambda _:None)
        self.assertFalse(result["implemented"])
        self.assertTrue(all(f["status"]=="missing" for f in result["programs"][0]["functions"]))
        self.assertEqual(next(g for g in result["groups"] if g["label"]=="Hausspeicher")["status"],"not_required")
    def test_offline_not_missing(self):
        config={"grid":{"power_entity":"sensor.grid","import_energy_entity":"sensor.import","export_energy_entity":"sensor.export"}}
        result=configuration_checks(config,lambda _:None)
        self.assertEqual(result["groups"][0]["status"],"offline")
    def test_device_ids_backward_compat(self):
        self.assertEqual(device_ids({"ha_device_id":"old"}),["old"])
        self.assertEqual(device_ids({"ha_device_ids":["a","b","a"]}),["a","b"])
        self.assertEqual(device_ids({},{"ha_device_ids":["a"]}),["a"])
