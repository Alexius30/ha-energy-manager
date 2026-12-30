import unittest
from copy import deepcopy
from datetime import datetime,timezone
from test_commission import load
import test_ev_state
from rule_lab import run


class LabTests(unittest.TestCase):
    def setUp(self):
        f=test_ev_state.EVArchitectureTests()
        f.setUp()
        f.point.update(default_vehicle_id="car",max_current_a=16,max_power_kw=11,
                       installation_max_current_a=16,installation_max_power_kw=11)
        f.config["ev"]["vehicles"]=[dict(id="car",enabled=True,name="R4",manufacturer="Renault",
            ha_device_ids=["car"],capacity_kwh=52,bindings={"soc":{"entity_id":"sensor.soc"},
            "start_charge":{"entity_id":"button.r4_start_charge"}})]
        self.config=f.config
        self.attrs={k:s.attributes for k,s in f.states.items()}
        self.attrs["sensor.soc"]={"unit_of_measurement":"%"}
        self.rule=dict(name="Nacht",automatic=True,charge_point_id="p",phase="three_phase",
                       current_a=6,start_time="22:00",end_time="06:00",conditions={"soc":80})

    def simulate(self,peers=None):
        original=deepcopy(self.config)
        result=run(load(),self.config,dict(rules=peers or [],revision=1),
                   dict(revision=1,rule=self.rule,combined=True),self.attrs,"Europe/Vienna",
                   datetime(2026,12,27,18,tzinfo=timezone.utc),{})
        self.assertEqual(self.config,original)
        for test in result["results"]:
            if self.config["ev"]["vehicles"]:
                issues=any(row[1] in ("WARNING","ERROR","FATAL") for row in test["steps"])
                self.assertEqual(not issues,test["ok"],test["name"])
                self.assertEqual(bool(test.get("injected")),issues,test["name"])
        return result["results"]

    def test_night(self):
        cases=self.simulate()
        self.assertEqual(len(cases),13)
        self.assertEqual({t["name"] for t in cases if not t["ok"]},{"Überstrom","Messausfall","Startausfall","Verzögerte Fahrzeugmeldung"})

    def test_pv(self):
        self.config.update(plants=[dict(name="PV",power_entity="sensor.pv")],grid=dict(power_entity="sensor.grid"))
        self.rule.update(phase="automatic",pv=dict(enabled=True,dynamic_phase=True,start_w=700,stop_w=500,start_min=5,stop_min=5,grid_kw=0))
        self.simulate()

    def test_priority(self):
        from charging_rules import validate_rule
        self.rule["priority"]=10
        peer=validate_rule(dict(self.rule,name="Vorrang",priority=1))
        peer["enabled"]=True
        cases=self.simulate([peer])
        self.assertTrue(cases[-1]["ok"])
        self.assertIn(peer["id"],str(cases[-1]["steps"]))

    def test_tariff(self):
        self.config["price"]=dict(source="manual",import_price=.40,tariff_profiles=[
            dict(id="night",direction="import",name="Nacht",start_time="22:00",end_time="05:59",
                 weekdays=list(range(7)),price_eur_kwh=.18,enabled=True)])
        self.rule.update(start_time="",end_time="",tariff=dict(enabled=True,zone_ids=["night"]))
        self.simulate()

    def test_manual(self):
        self.rule.update(automatic=False,ha_control="button")
        cases=self.simulate()
        self.assertTrue(cases[0]["ok"])
        self.assertIn("button.press",str(cases[0]["steps"]))

    def test_disabled_no_actuation(self):
        self.rule.update(automatic=False)
        cases=self.simulate()
        self.assertTrue(cases[0]["ok"])
        self.assertNotIn("Befehl",str(cases))

    def test_incomplete_mapping_reported(self):
        self.config["ev"]["vehicles"]=[]
        cases=self.simulate()
        self.assertTrue(all(not t["ok"] and t["steps"] for t in cases))

    def test_bad_input_has_report(self):
        self.rule["current_a"]=-1
        self.config["ev"]["vehicles"]=[]
        report=self.simulate()
        self.assertIn("Soll gültiger Entwurf",report[0]["reason"])

    def test_repeated_runs_have_identical_steps(self):
        self.assertEqual(self.simulate(),self.simulate())

    def test_friday_to_weekend(self):
        self.config["price"]=dict(source="manual",import_price=.40,tariff_profiles=[
            dict(id="fri",name="Freitag",direction="import",start_time="20:00",end_time="05:59",
                 weekdays=[4],price_eur_kwh=.18),
            dict(id="sat",name="Samstag",direction="import",start_time="00:00",end_time="23:59",
                 weekdays=[5],price_eur_kwh=.18)])
        self.rule.update(end_time="",tariff=dict(enabled=True,zone_ids=["fri","sat"]))
        steps=next(x["steps"] for x in self.simulate() if x["name"]=="Zeit- und Tarifgrenze")
        for t in ("23:59:59","00:00:00","00:00:01"):
            self.assertTrue(any(t in x[0] and "Durchgehend" in x[2] for x in steps if x[1]=="Prüfung"))
        self.assertIn("2027-01-03T00:00:00",steps[-1][0])

    def test_live_reduction(self):
        self.config.update(plants=[dict(name="PV",power_entity="sensor.pv")],grid=dict(power_entity="sensor.grid"))
        self.rule.update(current_a=10,phase="single_phase",pv=dict(enabled=True,start_w=700,stop_w=500,
                        start_min=0,stop_min=0,grid_kw=0))
        cases=self.simulate()
        self.assertTrue(next(t["ok"] for t in cases if t["name"]=="PV-Stromanpassung"))

    def test_follow_after_midnight(self):
        from charging_rules import validate_rule
        self.rule["priority"]=1
        peer=validate_rule(dict(self.rule,name="Reserve",priority=10,start_time="02:00"))
        peer["enabled"]=True
        self.rule["follow_up"]=dict(enabled=True,time="02:00",minimum_soc=70,rule_id=peer["id"])
        cases=self.simulate([peer])
        follow=next(t for t in cases if t["name"]=="Folgeregel")
        self.assertIn("02:00:00",str(follow["steps"]))
        self.assertTrue(follow["ok"])

    def test_restart_with_evidence(self):
        self.rule.update(keep_on_restart=True)
        cases={case["name"]:case for case in self.simulate()}
        for name in ("Geplanter Neustart","Ziel beim Neustart","Tarifende beim Neustart"):
            self.assertTrue(cases[name]["ok"],cases[name].get("reason"))
        for name in ("Langer Ausfall","Manueller Wechsel"):
            self.assertTrue(cases[name].get("injected"))

    def test_always_cheap_without_end(self):
        self.config["price"]=dict(source="manual",import_price=.15,tariff_profiles=[])
        self.rule.update(end_time="",tariff=dict(enabled=True,zone_ids=["base_import"]))
        steps=next(x["steps"] for x in self.simulate() if x["name"]=="Zeit- und Tarifgrenze")
        self.assertTrue(any("Freigabe nach drei Tagen" in row for row in steps))
        self.assertEqual(sum(x[1]=="Prüfung" and "00:00:00" in x[0] and "Durchgehend" in x[2] for x in steps),3)
