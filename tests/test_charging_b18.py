"""Fixed expectations independent of the window search in the rule editor."""
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from unittest.mock import patch
from test_commission import load
import test_rule_lab
from charging_rules import preview_rule, validate_rule
from rule_conditions import time_allowed,follow_up_check
from rule_lab import Lab

ZONE="Europe/Vienna"

class Boundaries(unittest.TestCase):
    def test_winter_and_summer_clock(self):
        for month,day,hour,minute in [(10,25,0,45),(10,25,1,5),(3,29,1,0)]:
            now=datetime(2026,month,day,hour,minute,tzinfo=timezone.utc).astimezone(ZoneInfo(ZONE))
            self.assertTrue(time_allowed(now,"02:30","06:00"))
            self.assertFalse(time_allowed(now,"22:00","02:30"))

    def test_price_and_date(self):
        price=dict(source="manual",import_price=.31,tariff_profiles=[
            dict(id="night",direction="import",name="Nacht",start_time="20:00",end_time="05:59",
                 weekdays=[3],price_eur_kwh=.15)])
        r=validate_rule(dict(start_time="22:00",tariff=dict(enabled=True,max_price=.2)))
        for when,expected in [("2026-12-31T21:59","outside"),("2026-12-31T22:00","eligible"),
                              ("2027-01-01T00:00","eligible"),("2027-01-01T06:00","outside")]:
            now=datetime.fromisoformat(when).replace(tzinfo=ZoneInfo(ZONE))
            with patch("tariff_forecast.resolve_price",wraps=__import__("tariff_engine").resolve_price) as resolve:
                result=preview_rule(r,dict(price=price),lambda _:None,ZONE,now,live_only=True)
                self.assertEqual(resolve.call_count,1)
                self.assertEqual(result["live"]["status"],expected)

    def test_follow_day(self):
        rule=dict(id="a",charge_point_id="p",start_time="22:00",end_time="06:00",
                  follow_up=dict(enabled=True,time="02:00",minimum_soc=70,rule_id="b"))
        target=dict(id="b",charge_point_id="p",name="B")
        for when,expected in [("2026-12-31T22:00",False),("2027-01-01T01:59",False),
                              ("2027-01-01T02:00",True)]:
            self.assertEqual(follow_up_check(rule,[target],69,datetime.fromisoformat(when))["would_follow"],expected)


class Transfers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        fixture=test_rule_lab.LabTests()
        fixture.setUp()
        self.first=validate_rule(dict(fixture.rule,id="night",priority=10))
        self.peer=validate_rule(dict(fixture.rule,id="peer",name="Vorrang",priority=1,start_time="23:00"))
        self.first["follow_up"]=dict(enabled=True,time="22:01",minimum_soc=75,rule_id=self.peer["id"])
        for r in [self.first,self.peer]:r["enabled"]=True
        self.lab=lab=Lab(load(),fixture.config,[self.first,self.peer],self.first,fixture.attrs,ZONE,
                         datetime(2026,12,31,21,tzinfo=timezone.utc),{},[])
        self.addAsyncCleanup(lab.close)
        lab.set(lab.ids["status"],"WaitCar")
        lab.set(lab.ids.get("connected"),"on")
        lab.set(lab.vehicle.get("connected"),"on")
        await lab.tick()
        lab.flow(True)
        await lab.tick(2)
        await lab.tick(15)
        self.assertTrue(lab.c.confirmed)
        self.count=len(lab.commands)

    async def test_higher_priority_no_switch(self):
        lab=self.lab
        await lab.tick(3600)
        self.assertEqual(lab.c.owner,self.peer["id"])
        self.assertEqual(len(lab.commands),self.count)
        self.assertTrue(lab.c.confirmed)

    async def test_pause_scoped(self):
        lab=self.lab
        await lab.c.action(dict(op="stop",pause="window"),None)
        await lab.tick(10)
        await lab.tick(3600)
        self.assertEqual(lab.c.pause,"window")
        self.assertIsNone(lab.c.owner)

    async def test_missing_phase_and_soc(self):
        lab=self.lab
        lab.set(lab.ids["current_l1"],"unavailable")
        lab.set(lab.vehicle["soc"],80)
        await lab.tick(1)
        self.assertEqual(lab.c.read("enable"),"Off")
        self.assertIsNone(lab.c.owner)

    async def test_unavailable_follow_no_approval_loss(self):
        lab=self.lab
        await lab.tick(61)
        self.assertEqual(lab.c.owner,self.first["id"])
        self.assertTrue(lab.c.approved(self.first["id"]))
        self.assertEqual(len(lab.commands),self.count)

    async def test_repeated_out_of_window(self):
        lab=self.lab
        task=lab.c.task
        for _ in range(30):
            await lab.tick(1)
        self.assertIs(lab.c.task,task)
        self.assertEqual(len(lab.commands),self.count)
        self.assertFalse(any(s[1]=="WARNING" for s in lab.steps))

class Transitions(unittest.TestCase):
    def test_missing_hour_timer(self):
        from charging_schedule import delay
        now=datetime.fromisoformat("2026-03-29T01:59:58+01:00")
        self.assertEqual(delay(now,[dict(start_time="02:30")],{},ZONE),2)
