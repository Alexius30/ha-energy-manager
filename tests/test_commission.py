"""Run the actual controller with synthetic HA states and services."""
import asyncio
import importlib.util
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS, ModuleType
from pathlib import Path
import test_ev_state
from charging_rules import validate_rule,preview_rule
import charging_limits,ev_state,charging_simulation

async def calculate(hass,data,rule,runtime,live_only=False):
    return preview_rule(rule,data["app_config"],hass.states.get,"Europe/Vienna",has_service=lambda *_:True,records=data["charging_rules"]["rules"],runtime=runtime,live_only=live_only)

def load():
    package=ModuleType("mock_em")
    package.__path__=[]
    path=Path(__file__).parents[1]/"custom_components/ha_energy_manager/charging_controller.py"
    spec=importlib.util.spec_from_file_location("mock_em.controller",path)
    module=importlib.util.module_from_spec(spec)
    registry=NS(async_get=lambda hass:NS(async_get=lambda entity:NS(device_id="car",platform="renault",translation_key="start_charge") if entity.startswith("button.") else NS(device_id="go-e")))
    with patch.dict(sys.modules,{"mock_em":package,"mock_em.charging_limits":charging_limits,
          "mock_em.charging_simulation":charging_simulation,"mock_em.ev_state":ev_state,"mock_em.rule_controls":NS(calculate=calculate,signal=None),
          "homeassistant":ModuleType("homeassistant"),"homeassistant.helpers":NS(entity_registry=registry),
          "homeassistant.helpers.dispatcher":NS(async_dispatcher_send=None)}):
        spec.loader.exec_module(module)
    return module.ChargingController

def background(coro,name,*,eager_start=False):
    return asyncio.create_task(coro,name=name)


class Commission(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        f=test_ev_state.EVArchitectureTests()
        f.setUp()
        self.f=f
        f.point.update(default_vehicle_id="car",max_current_a=16,max_power_kw=11,installation_max_current_a=16,installation_max_power_kw=11)
        f.config["ev"]["vehicles"]=[{"id":"car","enabled":True,"name":"R4","bindings":{}}]
        self.rule=validate_rule(dict(name="Test",ha_control="both",charge_point_id="p",current_a=10,phase="three_phase"))
        self.rule["enabled"]=True
        data={"charging_rules":{"rules":[self.rule]},"app_config":f.config}
        self.calls=[]
        async def service(domain,service,payload,blocking):
            val=payload.get("option",payload.get("value"))
            self.calls.append(val)
            f.states[payload["entity_id"]].state=str(val)
        self.hass=NS(states=f.states,services=NS(async_call=service),async_create_task=asyncio.create_task,async_create_background_task=background)
        self.c=load()(self.hass,{"stored_data":data,"rule_tracker":NS(states={})})
    async def run_op(self,op,token=None):
        return await self.c.action(dict(op=op,id=self.rule["id"],token=token,exclusive=True,confirm=True),"admin")
    async def approve_only(self):
        check=await self.run_op("check")
        test=await self.run_op("test",check["token"])
        await self.run_op("release",test["token"])

    async def test_startup_does_not_wait_for_charging(self):
        startup=[]
        def tracked(coro):
            task=asyncio.create_task(coro)
            startup.append(task)
            return task
        self.hass.async_create_task=tracked
        self.rule["automatic"]=True
        await self.approve_only()
        self.f.set("status","WaitCar")
        self.f.set("enable","Neutral")
        await self.c.reconcile()
        await asyncio.sleep(.04)
        monitor=self.c.task
        self.assertTrue(self.c.running)
        self.assertFalse(monitor.done())
        self.assertFalse([task for task in startup if not task.done()])
        for _ in range(50):
            await self.c.reconcile()
        self.assertIs(self.c.task,monitor)
        self.assertEqual(self.calls.count("On"),1)
        self.c.entry["shutting_down"]=True
        await self.run_op("stop")
        self.assertTrue(monitor.done())
        self.assertIsNone(self.c.task)

    async def test_repeated_manual_cycles_release_monitor(self):
        await self.approve_only()
        baseline=asyncio.all_tasks()
        for _ in range(12):
            await self.c.trigger(self.rule["id"],True,"button")
            await asyncio.sleep(.01)
            task=self.c.task
            self.assertTrue(self.c.running)
            await self.run_op("stop")
            self.assertTrue(task.done())
            self.assertIsNone(self.c.task)
        self.assertFalse(asyncio.all_tasks()-baseline)
        self.assertLessEqual(len(self.c.log),20)

    async def test_waitcar_block_and_recovery(self):
        self.rule["automatic"]=True
        await self.approve_only()
        self.f.set("status","WaitCar")
        self.f.set("enable","Neutral")
        await self.c.reconcile()
        self.assertEqual(self.calls[-1],"Off")
        await asyncio.sleep(.05)
        self.assertTrue(self.c.running)
        await self.run_op("stop")

    async def test_manual_approval_survives_toggle(self):
        self.rule.update(manual_program=True,enabled=False)
        await self.approve_only()
        for enabled in (True,False,True):
            self.rule.update(enabled=enabled,revision=self.rule["revision"]+1)
            await self.c.reconcile()
            self.assertIn(self.rule["id"],self.c.state()["approved"])
            self.assertIsNone(self.c.owner)
        self.assertNotIn("On",self.calls)
        self.rule.update(current_a=12)
        await self.c.reconcile()
        self.assertFalse(self.c.state()["approved"])

    async def test_conflict_resume_and_stop(self):
        await self.commission()
        original=self.rule
        self.rule={**original,"priority":1,"id":"fast","name":"Sofort"}
        self.c.entry["stored_data"]["charging_rules"]["rules"].append(self.rule)
        for choice in ("resume","stop"):
            conflict=(await self.run_op("check"))["conflict"]
            self.assertEqual(self.c.owner,original["id"])
            result=await self.c.action(dict(op="check",id="fast",conflict=conflict,choice=choice),"admin")
            if choice=="resume":
                test=await self.run_op("test",result["token"])
                await self.run_op("release",test["token"])
                await asyncio.sleep(.05)
                self.assertEqual(self.c.owner,original["id"])
                self.assertTrue(self.c.running)
            else:
                self.assertTrue(result["stopped"])
                self.assertTrue(self.c.idle())

    async def test_planned_conflict_boundary(self):
        from unittest.mock import AsyncMock
        self.rule.update(automatic=True,priority=10)
        await self.approve_only()
        point=self.c.inputs(self.rule["id"])[2]
        for minute in (4,5,6):
            plan=dict(ready=True,live=dict(status="outside",reason="Zeit"),forecast=dict(start="2026-12-25T18:00:00"),
                      simulation=dict(windows=[dict(start=f"2026-12-25T18:0{minute}:00",status="eligible")]))
            with patch.dict(self.c.conflict.__globals__,calculate=AsyncMock(return_value=plan)):
                self.assertEqual(bool(await self.c.conflict(point)),minute<=5)

    def test_tolerance(self):
        c=self.c
        c.ids={f"current_l{i}":str(i) for i in range(1,4)}
        events=[]
        c.event=lambda *args,**kw:events.append(args) or str(len(events))
        def measure(t,a,b=0):
            c.monitor_current({k:dict(value=v,quality="valid") for k,v in zip(c.ids,[a,b,0])},16,t)
        measure(0,16.25)
        self.assertFalse(events)
        measure(1,16.3)
        measure(2,16.5)
        self.assertEqual(len(events),1)
        measure(3,16.6)
        measure(60,16.6,16.7)
        measure(62,16,16.7)
        measure(119,15,16.7)
        with self.assertRaisesRegex(ValueError,"L2") as caught:measure(120,15,16.7)
        self.assertEqual(caught.exception.cause,"3")

    async def test_real_sequence(self):
        a=await self.run_op("check")
        self.assertEqual(self.calls,[])
        b=await self.run_op("test",a["token"])
        self.assertNotIn("On",self.calls)
        self.assertEqual(self.calls,["Off","Force_3",10,"Off","Auto",16])
        await self.run_op("release",b["token"])
        self.assertIsNone(self.c.owner)
        await self.c.trigger(self.rule["id"],True,"button")
        await asyncio.sleep(.05)
        self.assertEqual(self.calls[-1],"On",self.c.message)
        await self.run_op("stop")
        self.assertTrue(self.c.idle())
        self.assertIsNone(self.c.owner)
    async def test_edit_invalidates_test(self):
        a=await self.run_op("check")
        b=await self.run_op("test",a["token"])
        self.rule["current_a"]=12
        with self.assertRaises(ValueError):await self.run_op("release",b["token"])
        self.assertIsNone(self.c.owner)
        self.assertNotIn("On",self.calls)
    async def test_no_bypass(self):
        with self.assertRaises(ValueError):await self.run_op("release","fake")
        self.assertEqual(self.calls,[])
    async def test_inverted_mapping(self):
        self.f.bindings["enable"]["mapping"].update(no="On",yes="Off")
        with self.assertRaises(ValueError):await self.run_op("check")
        self.assertEqual(self.calls,[])
    async def test_already_charging(self):
        a=await self.run_op("check")
        self.f.set("power",1200)
        with self.assertRaises(ValueError):await self.run_op("test",a["token"])
        self.assertEqual(self.calls,[])

    async def test_control_requires_release(self):
        with self.assertRaises(ValueError):await self.c.trigger(self.rule["id"],True,"button")
        self.assertFalse(self.calls)
        a=await self.run_op("check")
        b=await self.run_op("test",a["token"])
        await self.run_op("release",b["token"])
        self.assertIsNone(self.c.owner)
        await self.c.trigger(self.rule["id"],True,"button")
        await asyncio.sleep(.05)
        await self.c.trigger(self.rule["id"],False,"switch")
        self.assertTrue(self.c.idle())
        await self.c.trigger(self.rule["id"],True,"button")
        await asyncio.sleep(.05)
        self.assertEqual(self.calls[-1],"On")
        await self.run_op("stop")
    async def test_cancel_invalidates_ticket(self):
        a=await self.run_op("check")
        await self.run_op("cancel")
        with self.assertRaises(ValueError):await self.run_op("test",a["token"])
        self.assertFalse(self.calls)
    async def test_write_failure_restores_off(self):
        a=await self.run_op("check")
        old=self.hass.services.async_call
        async def fail(domain,service,payload,blocking):
            if payload.get("value")==10:raise TimeoutError()
            await old(domain,service,payload,blocking)
        self.hass.services.async_call=fail
        with self.assertRaises(TimeoutError):await self.run_op("test",a["token"])
        self.assertNotIn("On",self.calls)
        self.assertTrue(self.c.idle())
        self.assertIsNone(self.c.ticket)

    async def test_cancel_during_hardware_test(self):
        a=await self.run_op("check")
        old=self.hass.services.async_call
        started=asyncio.Event()
        async def hold(domain,service,payload,blocking):
            if payload.get("option")=="Force_3":
                started.set()
                await asyncio.sleep(.03)
            await old(domain,service,payload,blocking)
        self.hass.services.async_call=hold
        trial=asyncio.create_task(self.run_op("test",a["token"]))
        await asyncio.wait_for(started.wait(),1)
        await self.run_op("cancel")
        with self.assertRaises(ValueError):await trial
        self.assertNotIn("On",self.calls)
        self.assertTrue(self.c.idle())
    async def test_session_changes_do_not_mutate_rule(self):
        a=await self.run_op("check")
        b=await self.run_op("test",a["token"])
        await self.run_op("release",b["token"])
        self.assertIsNone(self.c.owner)
        await self.c.trigger(self.rule["id"],True,"button")
        await asyncio.sleep(.05)
        await self.c.action({"op":"adjust","id":self.rule["id"],"current":8,"phase":"single_phase"},"admin")
        await asyncio.sleep(.32)
        self.assertEqual(self.c.read("set_phase"),"Force_1")
        self.assertEqual(self.c.read("set_current"),8)
        self.assertEqual(self.rule["current_a"],10)
        await self.run_op("stop")
        self.assertEqual(self.c.read("set_phase"),"Auto")
        self.assertEqual(self.c.read("set_current"),16)

    async def commission(self):
        a=await self.run_op("check")
        b=await self.run_op("test",a["token"])
        await self.run_op("release",b["token"])
        self.assertIsNone(self.c.owner)
        await self.c.trigger(self.rule["id"],True,"button")
        await asyncio.sleep(.04)

    async def test_manual_replacement_before_monitor_tick(self):
        await self.commission()
        self.assertTrue(self.c.owns_release)
        self.calls.clear()
        entity=self.c.ids["enable"]
        self.c.observe_release(entity,"On","Off")
        self.c.observe_release(entity,"Off","On")
        await self.c.stop()
        self.assertEqual(self.calls,[])
        self.assertIsNone(self.c.owner)

    async def test_pv_change_measured_budget(self):
        self.rule["automatic"]=True
        self.f.config.update(plants=[dict(name="PV",power_entity="sensor.pv")],grid=dict(power_entity="sensor.grid"))
        for k,w in (("pv",6000),("grid",-2000)):
            self.f.states["sensor."+k]=NS(state=str(w),attributes={"unit_of_measurement":"W"})
        self.rule.update(phase="automatic")
        self.rule["pv"].update(enabled=True,dynamic_phase=True,start_w=700,stop_w=500)
        await self.commission()
        self.assertEqual(self.calls[-3:],["Force_1",8,"On"],self.c.message)
        self.f.states["sensor.grid"].state="-5000"
        self.c.changed.set()
        await asyncio.sleep(.32)
        self.assertEqual(self.calls[-4:],["Off","Force_3",7,"On"],self.c.message)
        await self.run_op("stop")

    async def test_follow_requires_approved_revision(self):
        self.rule["automatic"]=True
        original=self.rule
        other={**original,"id":"second","priority":2}
        self.c.entry["stored_data"]["charging_rules"]["rules"].append(other)
        original["follow_up"]=dict(enabled=True,time="00:00",minimum_soc=50,rule_id="second")
        self.f.config["ev"]["vehicles"][0]["bindings"]["soc"]={"entity_id":"sensor.r4_batterie"}
        self.f.states["sensor.r4_batterie"]=NS(state="30",attributes={"unit_of_measurement":"%"})
        with self.assertRaisesRegex(ValueError,"Folgeregel"):await self.run_op("check")
        self.rule=other
        await self.commission()
        await self.run_op("stop")
        self.rule=original
        await self.commission()
        self.assertEqual(self.c.owner,"second",self.c.message)
        await self.run_op("stop")
        other["revision"]+=1
        with self.assertRaisesRegex(ValueError,"Folgeregel"):await self.run_op("check")

    async def test_priority_and_stop(self):
        first=self.rule
        first["priority"]=1
        other={**first,"id":"second","priority":2}
        self.c.entry["stored_data"]["charging_rules"]["rules"].append(other)
        await self.commission()
        await self.run_op("stop")
        self.rule=other
        await self.commission()
        await self.c.trigger(first["id"],True,"button")
        await asyncio.sleep(.04)
        self.assertEqual(self.c.owner,first["id"])
        with self.assertRaises(ValueError):await self.c.trigger("second",True,"button")
        await self.run_op("stop")
        self.assertTrue(self.c.idle())

    async def test_checkpoint_does_not_authorize_restart(self):
        from unittest.mock import AsyncMock
        store=NS(async_save=AsyncMock(),async_load=AsyncMock())
        self.c.entry["session_store"]=store
        await self.commission()
        store.async_load.return_value=store.async_save.call_args.args[0]
        await self.run_op("stop")
        store.async_save.assert_awaited_with({})
        recovered=load()(self.hass,self.c.entry)
        self.calls.clear()
        await recovered.recover()
        self.assertIn("Unterbrochen",recovered.message)
        with self.assertRaises(ValueError):await recovered.trigger(self.rule["id"],True,"button")
        self.assertFalse(self.calls)

    def test_energy_window(self):
        from storage_protection import BufferLedger
        ledger=BufferLedger()
        ledger.observe(0,500)
        self.assertEqual(ledger.observe(72,0)["rolling_energy_kwh"],.01)
        self.assertEqual(ledger.observe(74,400)["elapsed_s"],0)
        self.assertEqual(ledger.observe(164,0)["rolling_energy_kwh"],.02)
        self.assertEqual(ledger.observe(3766,0)["rolling_energy_kwh"],0)

    def test_auto_reserves_three_phases_and_dynamic_holds_small_gains(self):
        from rule_conditions import nominal_pv_options
        rule={**self.rule,"phase":"automatic","pv":{"enabled":True}}
        bounds={"min":6,"max":16,"step":1,"choices":[]}
        self.assertEqual(nominal_pv_options(self.f.point,None,rule,2000,bounds,1),[])
        rule["pv"]["dynamic_phase"]=True
        self.c.rule=rule
        self.c.running=True
        self.c.phase="Force_1"
        self.assertEqual(self.c.pv_setting(nominal_pv_options(self.f.point,None,rule,2000,bounds,3)),(8,"Force_1"))
        self.assertEqual(self.c.pv_setting([dict(phases=1,power_kw=3.68,current_a=16),
                                             dict(phases=3,power_kw=3.9,current_a=6)]),(16,"Force_1"))

    async def test_unavailable_dynamic_option_blocks_before_test(self):
        self.rule.update(phase="automatic")
        self.rule["pv"].update(enabled=True,dynamic_phase=True)
        self.f.states[self.f.bindings["set_phase"]["entity_id"]].attributes["options"].remove("Force_3")
        with self.assertRaisesRegex(ValueError,"Force_3"):await self.run_op("check")
        self.assertFalse(self.calls)

    async def test_two_renault_attempts(self):
        from time import monotonic
        button="button.r4_ladevorgang_starten"
        self.f.config["ev"]["vehicles"][0].update(manufacturer="Renault",ha_device_ids=["car"],bindings={"start_charge":{"entity_id":button}})
        self.f.states[button]=NS(state="unknown",attributes={})
        original=self.hass.services.async_call
        presses=[]
        async def service(domain,action,payload,blocking):
            if domain=="button":
                presses.append(payload["entity_id"])
                return
            if payload.get("option")=="Off":self.f.set("allowed","off")
            await original(domain,action,payload,blocking)
        self.hass.services.async_call=service
        check=await self.run_op("check")
        self.assertIn(button,str(check["sequence"]))
        self.assertEqual(sum(c["label"]=="Ladestrom · Gerätegrenzen" for c in check["checks"]),1)
        await self.commission()
        self.assertEqual(presses,[])
        self.f.set("allowed","on")
        for count in (1,2,2):
            self.c.changed.set()
            await asyncio.sleep(.35)
            self.assertEqual(presses,[button]*count,self.c.message)
            self.c.started=monotonic()-301
        self.assertFalse(self.c.running)
        self.assertEqual(self.c.read("enable"),"Off")

    async def test_delayed_confirmation(self):
        from time import monotonic
        await self.commission()
        self.f.set("allowed","on")
        self.c.changed.set()
        await asyncio.sleep(.3)
        self.c.started=monotonic()-240
        self.c.changed.set()
        await asyncio.sleep(.3)
        self.assertTrue(self.c.running)
        self.c.started=monotonic()-301
        original=self.hass.services.async_call
        async def service(domain,action,payload,blocking):
            if payload.get("option")=="Off":self.f.set("allowed","off")
            await original(domain,action,payload,blocking)
        self.hass.services.async_call=service
        self.c.changed.set()
        await asyncio.sleep(.3)
        self.assertFalse(self.c.running)
        self.assertIn("nicht bestätigt",self.c.message)

    async def test_journal_and_plug(self):
        import tempfile
        from journal import Journal
        from unittest.mock import AsyncMock
        with tempfile.TemporaryDirectory() as d:
            self.hass.async_add_executor_job=asyncio.to_thread
            db=Journal(self.hass,d+"/test.db")
            self.c.entry.update(journal=db,approval_store=NS(async_save=AsyncMock(),async_load=AsyncMock()))
            self.c=load()(self.hass,self.c.entry)
            self.rule["automatic"]=True
            await self.commission()
            await self.run_op("stop")
            await self.c.reconcile()
            self.assertIsNone(self.c.owner)
            self.f.set("status","Idle")
            await self.c.reconcile()
            self.f.set("status","WaitCar")
            await self.c.reconcile()
            await asyncio.sleep(.05)
            self.assertTrue(self.c.running,self.c.message)
            await self.run_op("stop")
            logs=await db.page({"op":"logs","search":self.rule["name"]})
            self.assertTrue(any(row[6]==self.rule["name"] for row in logs))
            rows=await db.page({"op":"history"})
            self.assertEqual(len(rows),2)
            self.assertEqual(rows[0]["status"],"Gestoppt")
            await db.worker

    async def test_restart_protect_unverified_on(self):
        self.rule["automatic"]=True
        import tempfile
        from journal import Journal
        from unittest.mock import AsyncMock
        with tempfile.TemporaryDirectory() as d:
            self.hass.async_add_executor_job=asyncio.to_thread
            db=Journal(self.hass,d+"/test.db")
            store=NS(async_save=AsyncMock(),async_load=AsyncMock())
            approvals=NS(async_save=AsyncMock(),async_load=AsyncMock())
            self.c.entry.update(journal=db,approval_store=approvals,session_store=store)
            self.c=load()(self.hass,self.c.entry)
            await self.commission()
            self.c.task.cancel()
            await asyncio.gather(self.c.task,return_exceptions=True)
            store.async_load.return_value=store.async_save.call_args.args[0]
            approvals.async_load.return_value=approvals.async_save.call_args.args[0]
            self.c=load()(self.hass,self.c.entry)
            self.calls.clear()
            await self.c.recover()
            await self.c.reconcile()
            await asyncio.sleep(.05)
            self.assertFalse(self.c.running,self.c.message)
            self.assertIsNone(self.c.owner)
            self.assertEqual(self.calls,[])
            await self.run_op("stop")
            await db.worker

    def test_energy_source_priority_and_unknown(self):
        from journal import source_mix,allocate_interval
        # PV first covers household, then vehicle. Battery discharge stays separate.
        self.assertEqual(source_mix(2000,3000,1000,0),dict(pv=.5,battery=0,grid=.5))
        self.assertEqual(source_mix(2000,1000,1000,2000),dict(pv=0,battery=.5,grid=.5))
        self.assertIsNone(source_mix(2000,0,500,0))
        r={}
        a={"mix":dict(pv=1,battery=0,grid=0),"pv":.1,"import":.3}
        b={"mix":dict(pv=0,battery=0,grid=1),"pv":.1,"import":.2}
        allocate_interval(r,2,a,b)
        self.assertEqual(r["energy"],dict(pv=1,battery=0,grid=1))
        self.assertAlmostEqual(r["cost"],.3)
        allocate_interval(r,1,None,b)
        self.assertEqual(r["unknown_kwh"],1)

class AdaptiveTests(unittest.TestCase):
    def test_deadlines(self):
        from charging_schedule import delay
        from datetime import datetime,timezone
        rule=dict(start_time="22:00",tariff={"enabled":True})
        for at,expected in [("20:00:00",600),("20:45:00",60),("20:58:30",10),("20:59:58",2)]:
            now=datetime.fromisoformat("2026-12-27T"+at).replace(tzinfo=timezone.utc)
            self.assertEqual(delay(now,[rule],{},"Europe/Vienna"),expected)

    def test_exact_tariff_revision(self):
        from charging_schedule import delay
        from datetime import datetime
        now=datetime.fromisoformat("2026-12-27T18:14:29+01:00")
        price={"tariff_profiles":[dict(direction="import",effective_at="2026-12-27T18:14:32+01:00")]}
        self.assertEqual(delay(now,[{"tariff":{"enabled":True}}],price,"Europe/Vienna"),3)

class ScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_coalesce_and_recheck_during_run(self):
        from charging_schedule import Schedule
        calls=[]
        async def check(_):
            calls.append(1)
            if len(calls)==1:
                schedule.wake()
                schedule.wake()
        controller=NS(ticket=None,testing=False,owner=None,resume=None,lock=asyncio.Lock())
        hass=NS(loop=asyncio.get_running_loop(),async_create_task=asyncio.create_task,async_create_background_task=background,config=NS(time_zone="Europe/Vienna"))
        schedule=Schedule(hass,dict(controller=controller,stored_data={"app_config":{}}),check)
        for _ in range(10):schedule.wake()
        await asyncio.sleep(.55)
        schedule.stop()
        self.assertEqual(len(calls),2)
        self.assertTrue(schedule.timer.cancelled())
