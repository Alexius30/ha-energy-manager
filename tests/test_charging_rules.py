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
