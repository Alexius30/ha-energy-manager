import sys
import unittest
from pathlib import Path
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).parents[1]/"custom_components"/"ha_energy_manager"))
from charging_rules import validate_rule, evaluate, preview_all, update_rules, migrate_rule_modules, preview_rule
from rule_conditions import pv_transition, follow_up_check, nominal_pv_options

ZONE="Europe/Vienna"
NOW=datetime(2026,12,24,20,tzinfo=timezone.utc)

class RuleModuleTests(unittest.TestCase):
    def config(self):
        return {"price":{"source":"manual","import_price":.3,"tariff_profiles":[
            {"id":"night","name":"Nacht","direction":"import","price_eur_kwh":.15,"start_time":"20:00","end_time":"05:59","weekdays":list(range(7)),"enabled":True},
            {"id":"peak","name":"Teuer","direction":"import","price_eur_kwh":.4,"start_time":"23:00","end_time":"23:59","weekdays":list(range(7)),"enabled":True}]}}
    def test_selected_zones_overnight_and_winning_tariff(self):
        rule=validate_rule({"name":"Nacht","start_time":"22:00","tariff":{"enabled":True,"zone_ids":["night"]}})
        p=preview_rule(rule,self.config(),lambda _:None,ZONE,NOW)
        eligible=[w for w in p["windows"] if w["status"]=="eligible"]
        self.assertEqual((eligible[0]["start"],eligible[0]["end"]),("2026-12-24T21:00:00+00:00","2026-12-24T22:00:00+00:00"))
        self.assertEqual((eligible[1]["start"],eligible[1]["end"]),("2026-12-24T23:00:00+00:00","2026-12-25T05:00:00+00:00"))
        rule["start_time"]="";rule["end_time"]="03:30"
        p=preview_rule(rule,self.config(),lambda _:None,ZONE,NOW)
        self.assertTrue(any(w["end"]=="2026-12-25T02:30:00+00:00" for w in p["windows"] if w["status"]=="eligible"))
    def test_dst_actual_elapsed_time(self):
        cfg=self.config()
        cfg["price"]["tariff_profiles"].pop()
        rule=validate_rule({"start_time":"22:00","tariff":{"enabled":True,"zone_ids":["night"]}})
        p=preview_rule(rule,cfg,lambda _:None,ZONE,datetime(2026,3,28,21,tzinfo=timezone.utc))
        eligible=next(w for w in p["windows"] if w["status"]=="eligible")
        self.assertEqual(eligible["end"],"2026-03-29T04:00:00+00:00")
        self.assertEqual((datetime.fromisoformat(eligible["end"])-datetime.fromisoformat(eligible["start"])).total_seconds(),7*3600)
    def test_disabled_modules_and_empty_allowlist(self):
        r=validate_rule({"tariff":{"enabled":False,"zone_ids":["night"],"max_price":.1},"pv":{"enabled":False,"start_w":5000}})
        self.assertEqual(evaluate(r,NOW)[0],"eligible")
        r["tariff"]["enabled"]=True;r["tariff"]["zone_ids"]=[]
        self.assertEqual(evaluate(r,NOW)[0],"conditional")
        r["tariff"]["zone_ids"]=["night"]
        self.assertEqual(evaluate(r,NOW,tariff_id="peak",price=.01)[0],"outside")
        self.assertEqual(evaluate(r,NOW,tariff_id="night",price=.11)[0],"outside")
        self.assertEqual(evaluate(r,NOW,tariff_id="night",price=.09)[0],"eligible")
    def test_pv_hysteresis_unchanged_data_and_invalid(self):
        p={"start_w":1400,"stop_w":800,"start_min":5,"stop_min":2,"grid_kw":0}
        s=pv_transition(p,1500,100)
        self.assertEqual(s["deadline"],400)
        self.assertFalse(pv_transition(p,1500,399,s)["active"])
        s=pv_transition(p,1500,400,s)
        self.assertTrue(s["active"])
        s=pv_transition(p,500,450,s)
        self.assertEqual(s["deadline"],570)
        self.assertTrue(pv_transition(p,900,520,s)["active"])
        self.assertFalse(pv_transition(p,500,570,s)["active"])
        self.assertFalse(pv_transition(p,None,490,s)["active"])
    def test_migration_controls_and_followup(self):
        old={"version":1,"id":"old","revision":1,"name":"PV","priority":1,"conditions":{"pv":1400,"price":.2},"enabled":False}
        records=migrate_rule_modules({"revision":1,"rules":[old]})
        r=records["rules"][0]
        self.assertEqual(r["id"],"old");self.assertEqual(r["pv"]["start_w"],1400)
        self.assertEqual(r["tariff"]["max_price"],.2);self.assertEqual(r["version"],2)
        r["ha_control"]="both"
        updated=update_rules(records,{"revision":2,"action":"set_preview_enabled","rule":{"id":"old","enabled":True}})
        self.assertTrue(updated["rules"][0]["enabled"])
        self.assertEqual(updated["rules"][0]["status"],"preview")
        target=validate_rule({"name":"Andere","charge_point_id":"p"})
        r["charge_point_id"]="p"
        r["follow_up"]={"enabled":True,"rule_id":target["id"],"time":"20:00","minimum_soc":50}
        self.assertTrue(follow_up_check(r,[r,target],49,NOW)["would_follow"])
        self.assertFalse(follow_up_check(r,[r,target],50,NOW)["would_follow"])
        self.assertEqual(follow_up_check(r,[r],49,NOW)["status"],"missing")
    def test_joint_plan_shared_timeline(self):
        a=validate_rule({"name":"Nacht","priority":2,"tariff":{"enabled":True,"zone_ids":["night"]}})
        b=validate_rule({"name":"Sofort","priority":1})
        c=validate_rule({"name":"PV","priority":3,"pv":{"enabled":True,"start_w":1400,"stop_w":1000,"start_min":5,"stop_min":5,"grid_kw":0}})
        plan=preview_all([a,b,c],self.config(),lambda _:None,ZONE,NOW)
        self.assertEqual([r["name"] for r in plan["rules"]],["Sofort","Nacht","PV"])
        self.assertEqual(plan["rules"][0]["hours"]["eligible"],48)
        self.assertEqual(plan["rules"][2]["hours"]["conditional"],48)
        self.assertAlmostEqual(plan["rules"][1]["price_stats"]["average"],.15)
        self.assertEqual(plan["forecast"]["start"],plan["start"])

    def test_pv_dynamic_current_and_nominal_phase_candidates(self):
        point={"phases":"1,3","max_power_kw":11}
        bounds={"min":6,"max":16,"step":1,"choices":[]}
        r={"current_a":16,"phase":"automatic"}
        self.assertEqual(nominal_pv_options(point,None,r,1500,bounds),[{"phases":1,"current_a":6,"power_kw":1.38}])
        self.assertEqual(nominal_pv_options(point,None,r,1500,bounds,3),[])
        self.assertEqual(nominal_pv_options(point,None,r,4000,bounds)[0]["current_a"],16)
        self.assertEqual(nominal_pv_options(point,None,r,4800,bounds)[1]["current_a"],6)
