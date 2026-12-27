"""Event-driven PV observation for enabled rule previews, never an actuator."""
import asyncio
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from .rule_conditions import pv_transition, nominal_pv_options
from .storage_protection import preview_from_config, BufferLedger
from .ev_state import point_state

class RulePreviewTracker:
    def __init__(self,hass,data):
        self.hass=hass
        self.data=data
        self.ledger=BufferLedger()
        self._source=None
        self.states={}
        self._unsub=None
        self._timer=None

    @callback
    def stop(self):
        if self._unsub: self._unsub(); self._unsub=None
        if self._timer: self._timer.cancel(); self._timer=None
        self.states={}
        self._source=None

    @callback
    def configure(self):
        config=self.data.get("app_config",{})
        records=self.data.get("charging_rules")
        if self._source and self._source[0] is config and self._source[1] is records:
            self.refresh()
            return
        self.stop()
        self._source=(config,records)
        if not self.rules(): return
        ids={p.get("power_entity") for p in config.get("plants",[])}
        ids.update(config.get("grid",{}).get(k) for k in ("power_entity",))
        ids.update(config.get("battery",{}).get(k) for k in ("power_entity","soc_entity"))
        for point in config.get("ev",{}).get("charge_points",[]):
            ids.update(point.get("bindings",{}).get(k,{}).get("entity_id") for k in ("power","set_current","current_l1","current_l2","current_l3"))
        ids.discard(None); ids.discard("")
        if ids:
            self._unsub=async_track_state_change_event(self.hass,ids,self.changed)
        self.refresh()

    def rules(self):
        return [r for r in self.data.get("charging_rules",{}).get("rules",[]) if r.get("enabled") and r.get("pv",{}).get("enabled")]

    @callback
    def changed(self,event):
        self.refresh()

    @callback
    def refresh(self):
        if self._timer: self._timer.cancel(); self._timer=None
        now=asyncio.get_running_loop().time()
        config=self.data.get("app_config",{})
        ev=config.get("ev",{})
        points={p["id"]:p for p in ev.get("charge_points",[]) if p.get("enabled",True)}
        deadlines=[]
        budgets={}
        accounting={}
        def observe(watts):
            accounting.update(self.ledger.observe(now,watts))
            return accounting
        physical_states={}
        states={}
        def get_state(entity):
            if entity not in states: states[entity]=self.hass.states.get(entity)
            return states[entity]
        for rule in self.rules():
            pv=rule["pv"]
            candidate=config if pv["protection"]=="inherit" else {**config,"ev":{**ev,"storage_protection":{**ev.get("storage_protection",{}),"mode":"exclude"}}}
            budget_key=(pv["protection"],rule["charge_point_id"])
            if budget_key not in budgets: budgets[budget_key]=preview_from_config(candidate,get_state,point_id=rule["charge_point_id"],observe=observe)
            budget=budgets[budget_key]
            point=points.get(rule["charge_point_id"])
            vehicle_id=(point.get("selected_vehicle_id") or point.get("default_vehicle_id")) if point else None
            vehicle=next((v for v in ev.get("vehicles",[]) if v["id"]==vehicle_id and v.get("enabled",True)),None)
            if rule["charge_point_id"] not in physical_states: physical_states[rule["charge_point_id"]]=point_state(point,get_state) if point else {}
            physical=physical_states[rule["charge_point_id"]]
            options=nominal_pv_options(point,vehicle,rule,budget["available_w"]+pv["grid_kw"]*1000,physical.get("limits"),physical.get("active_phases")) if budget["quality"]=="valid" and pv["grid_kw"] is not None else []
            feasible=bool(options)
            old=self.states.get(rule["id"])
            result=pv_transition(pv,budget.get("pv_w"),now,old,feasible)
            if budget["quality"]=="valid" and self.ledger.watts:
                result["accounting"]=dict(accounting)
                deadlines.append(now+2)
            if result["deadline"] is not None: deadlines.append(result["deadline"])
            self.states[rule["id"]]=result
            if old is None or old["active"]!=result["active"] or old["reason"]!=result["reason"]:
                if hasattr(self,"on_transition"):
                    self.on_transition()
        if deadlines:
            self._timer=asyncio.get_running_loop().call_later(max(.01,min(deadlines)-now),self.refresh)
