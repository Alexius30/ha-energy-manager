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
import charging_limits,ev_state

async def calculate(hass,data,rule,runtime,live_only=False):
    return preview_rule(rule,data["app_config"],hass.states.get,"Europe/Vienna",has_service=lambda *_:True,runtime=runtime,live_only=live_only)

def load():
    package=ModuleType("mock_em")
    package.__path__=[]
    path=Path(__file__).parents[1]/"custom_components/ha_energy_manager/charging_controller.py"
    spec=importlib.util.spec_from_file_location("mock_em.controller",path)
    module=importlib.util.module_from_spec(spec)
    registry=NS(async_get=lambda hass:NS(async_get=lambda entity:NS(device_id="go-e")))
    with patch.dict(sys.modules,{"mock_em":package,"mock_em.charging_limits":charging_limits,
          "mock_em.ev_state":ev_state,"mock_em.rule_controls":NS(calculate=calculate,signal=None),
          "homeassistant":ModuleType("homeassistant"),"homeassistant.helpers":NS(entity_registry=registry),
          "homeassistant.helpers.dispatcher":NS(async_dispatcher_send=None)}):
        spec.loader.exec_module(module)
    return module.ChargingController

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
        self.hass=NS(states=f.states,services=NS(async_call=service),async_create_task=asyncio.create_task)
        self.c=load()(self.hass,{"stored_data":data,"rule_tracker":NS(states={})})
    async def run_op(self,op,token=None):
        return await self.c.action(dict(op=op,id=self.rule["id"],token=token,exclusive=True,confirm=True),"admin")
    async def test_real_sequence(self):
        a=await self.run_op("check")
        self.assertEqual(self.calls,[])
        b=await self.run_op("test",a["token"])
        self.assertNotIn("On",self.calls)
        self.assertEqual(self.calls,["Off","Force_3",10,"Off","Auto",16])
        await self.run_op("release",b["token"])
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
        await asyncio.sleep(.05)
        await self.c.action({"op":"adjust","id":self.rule["id"],"current":8,"phase":"single_phase"},"admin")
        await asyncio.sleep(.32)
        self.assertEqual(self.c.read("set_phase"),"Force_1")
        self.assertEqual(self.c.read("set_current"),8)
        self.assertEqual(self.rule["current_a"],10)
        await self.run_op("stop")
        self.assertEqual(self.c.read("set_phase"),"Auto")
        self.assertEqual(self.c.read("set_current"),16)
