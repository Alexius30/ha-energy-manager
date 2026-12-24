import sys
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).parents[1]/"custom_components"/"ha_energy_manager"))
from ev_state import point_state, effective_limits, ev_snapshot, referenced_entities
from ev_model import migrate_ev_config, validate_ev_config
from entity_bindings import FIELDS, read_binding, validate_binding
from configuration_checks import configuration_checks
from charging_rules import preview_rule, validate_rule

class EVArchitectureTests(unittest.TestCase):
    def setUp(self):
        # Representative user-reported entities, anonymized device IDs.
        self.states={}
        self.bindings={}
        def add(role,suffix,value,unit=None,domain="sensor",mapping=None,**attrs):
            entity=f"{domain}.go_echarger_demo_{suffix}"
            self.states[entity]=SimpleNamespace(state=str(value),attributes={"unit_of_measurement":unit,**attrs},last_updated=datetime.now(timezone.utc)-timedelta(days=7))
            self.bindings[role]={"entity_id":entity,"mapping":mapping or {}}
        add("power","power_total",0,"W")
        add("status","car_state","Complete",options=["Unknown","Idle","Charging","WaitCar","Complete","Error"],mapping={"disconnected":"Idle","waiting":"WaitCar","charging":"Charging","completed":"Complete","error":"Error","unavailable":"Unknown"})
        add("allowed","allowed_to_charge","off",domain="binary_sensor")
        add("enable","force_state","Neutral",domain="select",options=["Neutral","Off","On"],mapping={"yes":"On","no":"Off","neutral":"Neutral"})
        add("set_current","set_max_ampere_limit",16,"A",domain="number",min=6,max=16,step=1)
        add("set_phase","phase_switch_mode","Auto",domain="select",options=["Auto","Force_1","Force_3"],mapping={"automatic":"Auto","single_phase":"Force_1","three_phase":"Force_3"})
        add("error","error_state","unknown")
        add("energy_total","total_energy_charged",71200,"Wh")
        add("energy_session","energy_charged",8500.5,"Wh")
        for i in range(1,4):add(f"current_l{i}",f"current_l{i}",0,"A")
        self.point={"id":"p","name":"Gemini Flex","bindings":self.bindings,"enabled":True,"phases":"1,3","auto_phase":True}
        self.config={"ev":{"charge_points":[self.point]}}
    def set(self,role,value):
        self.states[self.bindings[role]["entity_id"]].state=str(value)
    def test_exact_goe_capabilities(self):
        p=point_state(self.point,self.states.get)
        self.assertTrue(p["connected"])
        self.assertFalse(p["charging"])
        self.assertEqual(p["active_phases"],0)
        self.assertEqual(p["readings"]["energy_total"]["value"],71.2)
        self.assertAlmostEqual(p["readings"]["energy_session"]["value"],8.5005)
        self.assertEqual(p["readings"]["error"]["quality"],"unknown")
        self.assertEqual(p["limits"]["min"],6)
        result=preview_rule(validate_rule({"name":"Sofort","charge_point_id":"p","current_a":16,"phase":"automatic"}),self.config,self.states.get,"Europe/Vienna",has_service=lambda *_:True)
        self.assertTrue(result["ready"],result["checks"])
        self.assertFalse(result["activation_allowed"])
        self.set("status","Error")
        self.assertFalse(preview_rule(validate_rule({"name":"Sofort","charge_point_id":"p","current_a":16}),self.config,self.states.get,"Europe/Vienna")["ready"])
    def test_phase_count_not_mode_and_hysteresis(self):
        for values, expected in [([0,0,0],[]),([0,8,0],["L2"]),([0,8,9],["L2","L3"]),([6,8,9],["L1","L2","L3"])]:
            for i,v in enumerate(values,1):self.set(f"current_l{i}",v)
            p=point_state(self.point,self.states.get)
            self.assertEqual(p["active_lines"],expected)
        self.set("current_l1",.3)
        p=point_state(self.point,self.states.get,p)
        self.assertIn("L1",p["active_lines"])
        self.set("current_l1",.2)
        self.assertNotIn("L1",point_state(self.point,self.states.get,p)["active_lines"])
        self.set("current_l2","unavailable")
        self.assertIsNone(point_state(self.point,self.states.get,p)["active_phases"])
        self.set("current_l2",8)
        self.bindings["current_l3"]=self.bindings["current_l2"]
        self.assertIsNone(point_state(self.point,self.states.get)["active_phases"])
    def test_unknown_status_and_conflict(self):
        self.set("status","Unknown")
        self.assertIsNone(point_state(self.point,self.states.get)["connected"])
        self.set("status","Idle")
        self.set("power",1800)
        self.assertTrue(point_state(self.point,self.states.get)["conflict"])
    def test_migration_and_manual_capacity(self):
        car={"id":"car","name":"R4","capacity_kwh":52,"bindings":{"capacity":{"entity_id":"sensor.old_capacity"}}}
        ev={"vehicles":[car],"charge_points":[{**self.point,"bindings":{**self.bindings,"active_phases":{"entity_id":"sensor.old_phases"}}}]}
        clean=migrate_ev_config(ev)
        self.assertEqual(clean["vehicles"][0]["capacity_kwh"],52)
        self.assertEqual(clean["vehicles"][0]["retired_bindings"]["capacity"]["entity_id"],"sensor.old_capacity")
        self.assertEqual(clean["charge_points"][0]["id"],"p")
        self.assertNotIn("active_phases",clean["charge_points"][0]["bindings"])
        self.assertEqual(clean,migrate_ev_config(clean))
        self.assertEqual(validate_ev_config(clean,self.states.get,previous=clean)["charge_points"][0]["retired_bindings"]["active_phases"]["entity_id"],"sensor.old_phases")
        self.assertNotIn("sensor.old_phases",referenced_entities(clean))
    def test_many_raw_values_and_renault(self):
        state=SimpleNamespace(state="charge_ended",attributes={"options":["charge_ended","charge_completed","charge_in_progress"]})
        spec=FIELDS["vehicles"]["status"]
        b=validate_binding({"entity_id":"sensor.r4_ladezustand","mapping":{"completed":["charge_ended","charge_completed"],"charging":"charge_in_progress"}},spec,lambda _:state)
        self.assertEqual(read_binding(b,spec,lambda _:state)["value"],"completed")
        state.state="charge_completed"
        self.assertEqual(read_binding(b,spec,lambda _:state)["value"],"completed")
        with self.assertRaises(ValueError):
            validate_binding({"entity_id":"sensor.r4_ladezustand","mapping":{"completed":["charge_ended"],"charging":"charge_ended"}},spec,lambda _:state)
    def test_limits_optional_but_invalid_override_blocks(self):
        self.assertEqual(effective_limits(self.point,self.states.get)["max"],16)
        self.point["max_current_a"]=20
        self.assertIsNone(effective_limits(self.point,self.states.get))
        # Invalid technical override is saved as draft, not executed.
        self.assertEqual(validate_ev_config(self.config["ev"],self.states.get)["charge_points"][0]["max_current_a"],20)
