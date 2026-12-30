"""Calendar oracles, startup barrier and hardware-free restart regression."""
import asyncio
import sys
import unittest
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace as NS
from unittest.mock import patch
from zoneinfo import ZoneInfo
from test_commission import load
import test_rule_lab
from charging_rules import validate_rule,preview_rule,anchor_window
from charging_schedule import after_start
from rule_conditions import _carry_until
from rule_lab import Lab

ZONE="Europe/Vienna"
START=datetime(2026,12,31,18,tzinfo=ZoneInfo(ZONE))

class Calendar(unittest.TestCase):
    def test_multiday_and_tariff_gap(self):
        rule=validate_rule(dict(start_time="22:00",tariff=dict(enabled=True,max_price=.2)))
        anchor_window(rule,None,START,ZONE)
        profiles=[dict(id="peak",name="Teuer",direction="import",price_eur_kwh=.4,
                       weekdays=[5],start_time="06:00",end_time="09:59")]
        config=dict(price=dict(source="manual",import_price=.15,tariff_profiles=profiles))
        forecast=preview_rule(rule,config,lambda _:None,ZONE,START)
        for minute in range(0,48*60,5):
            now=START+timedelta(minutes=minute)
            live=preview_rule(rule,config,lambda _:None,ZONE,now,live_only=True)
            expected="eligible" if 240<=minute<2160 else "outside"
            self.assertEqual(live["live"]["status"],expected,now)
            t=now.astimezone(timezone.utc).isoformat()
            w=next(w for w in forecast["windows"] if w["start"]<=t<w["end"])
            self.assertEqual(w["status"],expected,now)
        self.assertLessEqual(_carry_until.cache_info().currsize,64)

    def test_split_zone_then_all_day(self):
        profiles=[dict(id=i,name=i,direction="import",price_eur_kwh=.17,
                       weekdays=[d],start_time=s,end_time=e) for i,d,s,e in [
                      ("evening",3,"20:00","23:59"),("holiday",4,"00:00","23:59"),
                      ("night",5,"00:00","05:59")]]
        rule=validate_rule(dict(start_time="22:00",tariff=dict(enabled=True,zone_ids=[p["id"] for p in profiles])))
        config=dict(price=dict(source="manual",import_price=.4,tariff_profiles=profiles))
        for hours in (4,6,12,29,30,35):
            t=START+timedelta(hours=hours)
            self.assertEqual(preview_rule(rule,config,lambda _:None,ZONE,t,live_only=True)["live"]["status"],"eligible")
        self.assertEqual(preview_rule(rule,config,lambda _:None,ZONE,START+timedelta(hours=36),live_only=True)["live"]["status"],"outside")

    def test_keep_requires_boolean(self):
        self.assertFalse(validate_rule({})["keep_on_restart"])
        with self.assertRaises(ValueError):validate_rule(dict(keep_on_restart="true"))


class Restart(unittest.IsolatedAsyncioTestCase):
    def lab(self,keep=True):
        f=test_rule_lab.LabTests()
        f.setUp()
        rule=validate_rule(dict(f.rule,keep_on_restart=keep,priority=1))
        rule["enabled"]=True
        lab=Lab(load(),f.config,[rule],rule,f.attrs,ZONE,START.astimezone(timezone.utc)+timedelta(hours=4),{},[])
        self.addAsyncCleanup(lab.close)
        return lab

    async def active(self):
        lab=self.lab()
        lab.set(lab.ids["status"],"WaitCar")
        lab.set(lab.vehicle.get("connected"),"on")
        await lab.c.persist()
        await lab.tick()
        lab.flow(True)
        await lab.tick(1)
        await lab.tick(15)
        self.assertTrue(lab.c.confirmed)
        lab.meters(2)
        return lab

    async def test_real_stop_and_missing_counter(self):
        for restart in (True,False):
            lab=await self.active()
            if restart:lab.set(lab.ids["energy_session"],"unavailable")
            await lab.c.shutdown(restart)
            self.assertEqual(lab.c.read("enable"),"Off")
            self.assertIsNone(lab.c.task)

    async def test_stale_snapshot_then_reconnect(self):
        lab=await self.active()
        count=len(lab.commands)
        await lab.c.shutdown(True)
        lab.entry.pop("shutting_down")
        lab.entry.pop("charging_stopped")
        lab.c=lab.Controller(lab,lab.entry)
        lab.paused=False
        await lab.c.recover()
        lab.set(lab.ids["power"],"unavailable")
        await lab.tick(30)
        self.assertIsNone(lab.c.owner)
        lab.flow(True)
        await lab.tick(30)
        self.assertIsNone(lab.c.owner)
        lab.meters(2.08)
        await lab.tick(20)
        self.assertTrue(lab.c.confirmed)
        self.assertEqual(count,len(lab.commands))

    async def test_startup_barrier(self):
        lab=await self.active()
        await lab.c.shutdown(True)
        entry={**lab.entry,"shutting_down":False,"charging_stopped":False,"charging_ready":False}
        c=lab.Controller(lab,entry)
        lab.set(lab.ids["status"],"unavailable")
        lab.set(lab.ids["power"],"unavailable")
        calls=[]
        async def activate():
            calls.append("recover")
            await c.recover()
            entry["charging_ready"]=True
            await c.reconcile()
        handlers={}
        def listen(key,fn):
            handlers[key]=fn
            return lambda:handlers.pop(key)
        lab.bus=NS(async_listen_once=listen)
        lab.state="starting"
        with patch.dict(sys.modules,{"homeassistant.const":NS(EVENT_HOMEASSISTANT_STARTED="started"),
                "homeassistant.core":NS(callback=lambda f:f,CoreState=NS(running="running"))}):
            remove=after_start(lab,entry,activate)
            await asyncio.sleep(0)
            self.assertEqual(calls,[])
            handlers["started"]()
            handlers["started"]()
            self.assertEqual(calls,[])
            await asyncio.wait_for(entry["charging_start"],1)
            self.assertEqual(calls,["recover"])
            self.assertIsNone(c.owner)
            remove()
            self.assertFalse(handlers)

    async def test_lower_priority_takes_over_at_tariff_end(self):
        lab=await self.active()
        peer=validate_rule(dict(lab.rule,start_time="06:00",end_time="07:00",name="Morgen",priority=2))
        peer["enabled"]=True
        lab.rules.append(peer)
        lab.c.fingerprints[peer["id"]]=lab.c.signature(lab.c.inputs(peer["id"]))
        count=len(lab.commands)
        await lab.tick(8*3600-16)
        self.assertEqual(lab.c.owner,peer["id"])
        self.assertTrue(lab.c.confirmed)
        self.assertEqual(count,len(lab.commands))

    async def test_manual_change_during_recovery(self):
        lab=await self.active()
        await lab.c.shutdown(True)
        entry={**lab.entry,"shutting_down":False,"charging_stopped":False}
        lab.c=lab.Controller(lab,entry)
        lab.paused=False
        await lab.c.recover()
        count=len(lab.commands)
        lab.c.observe_release(lab.ids["enable"],"On","Off")
        lab.c.observe_release(lab.ids["enable"],"Off","On")
        lab.meters(2.1)
        await lab.tick(120)
        self.assertIsNone(lab.c.owner)
        self.assertEqual(count,len(lab.commands))
