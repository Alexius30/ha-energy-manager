import sys
import unittest
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).parents[1]/"custom_components"/"ha_energy_manager"))
from charging_rules import validate_rule, update_rules, evaluate, preview_rule

NOW=datetime(2026,12,24,20,30,tzinfo=timezone.utc)

class ChargingRulesTests(unittest.TestCase):
    def rule(self, **kw):
        return validate_rule({"name":"Nacht","start_time":"22:00","end_time":"06:00","conditions":{"price":.2},**kw})
    def test_inactive_and_revision_conflict(self):
        records={"revision":0,"rules":[]}
        result=update_rules(records,{"revision":0,"action":"save","rule":{"name":"Entwurf","enabled":True}})
        rule=result["rules"][0]
        self.assertFalse(rule["enabled"])
        self.assertEqual(rule["charge_point_id"],"")
        self.assertEqual(records["rules"],[])
        with self.assertRaises(ValueError):
            update_rules(result,{"revision":0,"action":"save","rule":rule})
        with self.assertRaisesRegex(ValueError,"gesperrt"):
            update_rules(result,{"revision":1,"action":"activate","rule":rule})
        updated=update_rules(result,{"revision":1,"action":"save","rule":{**rule,"name":"Fertig"}})
        self.assertEqual(updated["rules"][0]["revision"],2)
        self.assertFalse(updated["rules"][0]["enabled"])
        deleted=update_rules(updated,{"revision":2,"action":"delete","rule":rule})
        self.assertEqual(deleted["rules"],[])
    def test_combine_and_unknown(self):
        rule=self.rule(conditions={"price":.2,"pv":1400,"soc":80})
        t=NOW.replace(hour=23)
        self.assertEqual(evaluate(rule,t,price=.18,pv=1500,soc=60)[0],"eligible")
        self.assertEqual(evaluate(rule,t,price=.18,pv=1500,soc=80)[0],"outside")
        self.assertEqual(evaluate(rule,t,price=.18,pv=None,soc=60)[0],"conditional")
        self.assertEqual(evaluate(rule,t,price=.3,pv=None,soc=60)[0],"outside")
        self.assertEqual(evaluate(rule,NOW.replace(hour=6),price=.1,pv=1500,soc=40)[0],"outside")
    def test_validation(self):
        for bad in [{"conditions":{"pv":float("nan")}},{"current_a":True},{"priority":1.5},{"end_time":"24:00"},{"phase":"1"}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError): self.rule(**bad)
    def test_forecast_unknown_and_exact_night_boundaries(self):
        rule=self.rule()
        config={"price":{"source":"ha_entity","price_entity":"sensor.price","import_price":.2}}
        result=preview_rule(rule,config,lambda _:None,"Europe/Vienna",NOW)
        self.assertFalse(result["activation_allowed"])
        self.assertFalse(result["ready"])
        self.assertIsNone(result["energy_upper_kwh"])
        self.assertTrue(any(w["status"]=="conditional" for w in result["windows"]))
        self.assertFalse(any(w["status"]=="eligible" for w in result["windows"]))
        config["price"]["source"]="manual"
        result=preview_rule(rule,config,lambda _:None,"Europe/Vienna",NOW)
        eligible=[w for w in result["windows"] if w["status"]=="eligible"]
        self.assertEqual(eligible[0]["start"],"2026-12-24T21:00:00+00:00")
        self.assertEqual(eligible[0]["end"],"2026-12-25T05:00:00+00:00")
    def test_freshness_limits_and_services(self):
        def state(value, unit=None, **attrs):
            return SimpleNamespace(state=str(value),attributes={"unit_of_measurement":unit,**attrs},last_updated=NOW)
        # Readiness is evaluated against current system time; use real current timestamp.
        now=datetime.now(timezone.utc)
        states={"sensor.power":state(0,"W"),"binary_sensor.connected":state("on"),"switch.enable":state("off"),"number.current":state(6,"A",min=6,max=16,step=1)}
        for s in states.values(): s.last_updated=now
        point={"id":"p","name":"Wallbox","enabled":True,"min_current_a":6,"max_current_a":16,"current_step_a":1,"max_power_kw":11,"phases":"1",
               "bindings":{k:{"entity_id":v} for k,v in {"power":"sensor.power","connected":"binary_sensor.connected","enable":"switch.enable","set_current":"number.current"}.items()}}
        config={"ev":{"charge_points":[point]},"price":{"source":"manual","import_price":.2}}
        rule=validate_rule({"name":"Test","charge_point_id":"p","current_a":6})
        result=preview_rule(rule,config,states.get,"Europe/Vienna",now,lambda *_:True)
        self.assertTrue(result["ready"],result["checks"])
        self.assertAlmostEqual(result["power_kw"],1.38)
        self.assertFalse(result["activation_allowed"])
        bad=preview_rule(rule,config,states.get,"Europe/Vienna",now,lambda *_:False)
        self.assertFalse(bad["ready"])
        rule["current_a"]=6.5
        bad=preview_rule(rule,config,states.get,"Europe/Vienna",now)
        self.assertFalse(bad["ready"])

    def test_partial_draft_and_unique_priorities(self):
        from charging_rules import migrate_priorities
        first=update_rules({"revision":0,"rules":[]},{"revision":0,"action":"save","rule":{"name":"","start_time":"22:00"}})
        draft=first["rules"][0]
        self.assertEqual(draft["start_time"],"22:00")
        self.assertEqual(draft["end_time"],"")
        self.assertFalse(draft["enabled"])
        p=preview_rule(draft,{},lambda _:None,"Europe/Vienna",NOW)
        self.assertFalse(any(c["label"]=="Zeitfenster" and c["status"]=="missing" for c in p["checks"]))
        second=update_rules(first,{"revision":1,"action":"save","rule":{"name":"Sofort"}})
        self.assertNotEqual(second["rules"][0]["priority"],second["rules"][1]["priority"])
        with self.assertRaisesRegex(ValueError,"bereits vergeben"):
            update_rules(second,{"revision":2,"action":"save","rule":{"name":"Kollision","priority":draft["priority"]}})
        legacy={"revision":2,"rules":[{**r,"priority":50} for r in second["rules"]]}
        migrated=migrate_priorities(legacy)
        self.assertEqual([r["priority"] for r in migrated["rules"]],[50,51])
        self.assertEqual(migrate_priorities(migrated),migrated)

    def test_unconditional_preview_ignores_inputs(self):
        called=[]
        def get_state(entity):
            called.append(entity)
        config={"price":{"source":"ha_entity","price_entity":"sensor.price"},"plants":[{"id":"pv","name":"PV","power_entity":"sensor.pv"}],"grid":{"power_entity":"sensor.grid"}}
        result=preview_rule(validate_rule({"name":"Sofort","current_a":6}),config,get_state,"Europe/Vienna",NOW)
        self.assertEqual(called,[])
        self.assertFalse(result["uses_price"])
        self.assertFalse(result["uses_pv"])
        self.assertFalse(result["uses_time"])
        self.assertIsNone(result["grid_cost_upper_eur"])
        self.assertEqual(result["live"]["status"],"eligible")

    def test_goe_enum_status_and_current_selection(self):
        from entity_bindings import FIELDS, read_binding, amp_options
        now=datetime.now(timezone.utc)
        opts=["Idle","WaitCar","Charging","Complete","Error"]
        states={
            "sensor.go_echarger_car_state":SimpleNamespace(state="WaitCar",attributes={"options":opts},last_updated=now),
            "select.force":SimpleNamespace(state="Neutral",attributes={"options":["Neutral","Off","On"]},last_updated=now),
            "sensor.power":SimpleNamespace(state="0",attributes={"unit_of_measurement":"W"},last_updated=now),
            "select.amps":SimpleNamespace(state="6 A",attributes={"options":["6 A","7 A","8 A"]},last_updated=now),
            "sensor.error":SimpleNamespace(state="None",attributes={"options":["None","Overtemp","Phase"]},last_updated=now),
        }
        point={"id":"p","name":"go-e","enabled":True,"min_current_a":6,"max_current_a":8,"current_step_a":1,"max_power_kw":11,"phases":"1",
        "bindings":{"power":{"entity_id":"sensor.power"},"status":{"entity_id":"sensor.go_echarger_car_state","mapping":{"disconnected":"Idle","waiting":"WaitCar","charging":"Charging","completed":"Complete","error":"Error"}},"enable":{"entity_id":"select.force","mapping":{"yes":"On","no":"Off","neutral":"Neutral"}},"set_current":{"entity_id":"select.amps"},"error":{"entity_id":"sensor.error","mapping":{"no":"None"}}}}
        config={"ev":{"charge_points":[point]}}
        rule=validate_rule({"name":"Sofort","charge_point_id":"p","current_a":6})
        result=preview_rule(rule,config,states.get,"Europe/Vienna",now,lambda *_:True)
        self.assertTrue(result["ready"],result["checks"])
        self.assertEqual(read_binding(point["bindings"]["set_current"],FIELDS["charge_points"]["set_current"],states.get)["value"],6)
        self.assertEqual(amp_options(states["select.amps"]),{6:"6 A",7:"7 A",8:"8 A"})
        states["sensor.error"].state="Overtemp"
        self.assertFalse(preview_rule(rule,config,states.get,"Europe/Vienna",now)["ready"])
        point["bindings"]["status"]["mapping"]={"disconnected":"WaitCar","charging":"Charging","waiting":"Idle"}
        result=preview_rule(rule,config,states.get,"Europe/Vienna",now)
        self.assertTrue(any(c["label"]=="go-e Fahrzeugstatus" and c["status"]=="invalid" for c in result["checks"]))
