import sys
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "ha_energy_manager"))
from ev_model import validate_ev_config, assign_vehicle
from entity_bindings import FIELDS, read_binding, validate_binding
from energy_model import sync_energy_sources

class EVTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.states = {
            "sensor.soc": SimpleNamespace(state="45", attributes={"unit_of_measurement":"%"}, last_updated=self.now),
            "sensor.power": SimpleNamespace(state="1800", attributes={"unit_of_measurement":"W"}, last_updated=self.now),
            "select.phase": SimpleNamespace(state="Auto", attributes={"options":["Auto","Force_1","Force_3"]}, last_updated=self.now),
            "number.amps": SimpleNamespace(state="8", attributes={"unit_of_measurement":"A","min":6,"max":16,"step":1}, last_updated=self.now),
            "number.phase": SimpleNamespace(state="1.0", attributes={"min":0,"max":2,"step":1}, last_updated=self.now),
        }
        def base(id): return dict(id=id,name=id,max_power_kw=11,min_current_a=6,max_current_a=16,phases="1,3",enabled=True)
        self.config = {"vehicles":[{**base("car"),"capacity_kwh":52,"bindings":{"soc":{"entity_id":"sensor.soc"}}}],
                       "charge_points":[{**base("wall"),"auto_phase":True,"default_vehicle_id":"car","bindings":{
                           "power":{"entity_id":"sensor.power"},
                           "set_phase":{"entity_id":"select.phase","mapping":{"automatic":"Auto","single_phase":"Force_1","three_phase":"Force_3"}},
                           "set_current":{"entity_id":"number.amps"}}}]}
    def clean(self, **kw): return validate_ev_config(self.config,self.states.get,**kw)
    def test_auto_mode_and_no_measurement_allocation(self):
        clean=self.clean(); point=clean["charge_points"][0]
        self.assertEqual(point["bindings"]["set_phase"]["mapping"]["automatic"],"Auto")
        self.assertEqual(read_binding(point["bindings"]["set_phase"],FIELDS["charge_points"]["set_phase"],self.states.get)["value"],"automatic")
        data=sync_energy_sources({},{"ev":clean},self.now)
        self.assertEqual(len(data["energy_consumers"]),1)
        self.assertEqual(data["energy_intervals"],[])
        self.assertEqual(data["energy_allocations"],[])
        self.assertTrue(any(x["asset_type"]=="electric_vehicle" for x in data["energy_assets"]))
        self.assertEqual(data,sync_energy_sources(data,{"ev":clean},self.now+timedelta(seconds=30)))
    def test_units_and_required_soc(self):
        self.config["vehicles"][0]["bindings"]["soc"]["entity_id"]="sensor.power"
        with self.assertRaises(ValueError): self.clean()
        self.config["vehicles"][0]["bindings"]={}
        self.assertEqual(self.clean()["vehicles"][0]["bindings"]["soc"]["entity_id"], "")
    def test_existing_unavailable_and_unchanged(self):
        saved=self.clean(); del self.states["sensor.soc"]
        self.assertEqual(validate_ev_config(saved,self.states.get,previous=saved),saved)
        with self.assertRaises(ValueError): validate_ev_config(saved,self.states.get)
        old=SimpleNamespace(state="45",attributes={"unit_of_measurement":"%"},last_updated=self.now-timedelta(hours=2))
        r=read_binding({"entity_id":"sensor.soc"},FIELDS["vehicles"]["soc"],lambda _:old,self.now)
        self.assertEqual((r["quality"],r["value"]),("valid",45))
    def test_invalid_mapping_and_reference(self):
        mapping=self.config["charge_points"][0]["bindings"]["set_phase"]["mapping"]
        mapping["three_phase"]="Auto"
        with self.assertRaises(ValueError): self.clean()
        mapping["three_phase"]="Force_3"
        self.config["charge_points"][0]["default_vehicle_id"]="missing"
        with self.assertRaises(ValueError): self.clean()
    def test_numeric_modes(self):
        spec=FIELDS["charge_points"]["set_phase"]
        b=validate_binding({"entity_id":"number.phase","mapping":{"single_phase":"1","automatic":"0","three_phase":"2"}},spec,self.states.get)
        self.assertEqual(read_binding(b,spec,self.states.get)["value"],"single_phase")
        with self.assertRaises(ValueError):
            validate_binding({"entity_id":"number.phase","mapping":{"single_phase":"1","automatic":"1.0"}},spec,self.states.get)
    def test_assignment_isolated(self):
        clean=self.clean(); updated=assign_vehicle(clean,"wall","car")
        self.assertEqual(updated["charge_points"][0]["selected_vehicle_id"],"car")
        self.assertEqual(clean["charge_points"][0]["selected_vehicle_id"],"")
        self.assertEqual(updated["vehicles"],clean["vehicles"])
        with self.assertRaises(ValueError): assign_vehicle(clean,"wall","missing")
    def test_exclude_mirrors(self):
        with self.assertRaises(ValueError): self.clean(forbidden={"sensor.soc"})
    def test_deactivation_preserves_source_history(self):
        clean=self.clean(); data=sync_energy_sources({},{"ev":clean},self.now)
        clean["charge_points"][0]["enabled"]=False
        retired=sync_energy_sources(data,{"ev":clean},self.now+timedelta(seconds=30))
        self.assertTrue(any(x["asset_id"]=="charge_point:wall" and not x["enabled"] for x in retired["energy_assets"]))
        self.assertFalse(retired["energy_consumers"][0]["enabled"])

    def test_partial_roundtrip(self):
        import json
        self.config = {"vehicles":[{"id":"car","name":"R4","bindings":{"soc":{"entity_id":"sensor.soc"}}}],
                       "charge_points":[{"id":"wall","name":"go-e","bindings":{"set_phase":{"entity_id":"select.phase","mapping":{}}}}]}
        saved=self.clean()
        self.assertIsNone(saved["vehicles"][0]["max_power_kw"])
        self.assertIsNone(saved["vehicles"][0]["capacity_kwh"])
        self.assertEqual(saved["charge_points"][0]["phases"],"")
        self.assertEqual(saved["charge_points"][0]["bindings"]["set_phase"]["entity_id"],"select.phase")
        restored=json.loads(json.dumps(saved))
        self.assertEqual(validate_ev_config(restored,lambda _:None,previous=restored),saved)
