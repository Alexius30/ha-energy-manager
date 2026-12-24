"""Event-driven PV observation for enabled rule previews, never an actuator."""
import asyncio
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from .rule_conditions import pv_transition
from .storage_protection import preview_from_config
from .ev_state import effective_limits

class RulePreviewTracker:
    def __init__(self,hass,data):
        self.hass=hass
        self.data=data
        self.states={}
        self._unsub=None
        self._timer=None

    @callback
    def stop(self):
        if self._unsub: self._unsub(); self._unsub=None
        if self._timer: self._timer.cancel(); self._timer=None
        self.states={}

    @callback
    def configure(self):
        self.stop()
        config=self.data.get("app_config",{})
        if not self.rules(): return
        ids={p.get("power_entity") for p in config.get("plants",[])}
        ids.update(config.get("grid",{}).get(k) for k in ("power_entity",))
        ids.update(config.get("battery",{}).get(k) for k in ("power_entity","soc_entity"))
        for point in config.get("ev",{}).get("charge_points",[]):
            ids.update(point.get("bindings",{}).get(k,{}).get("entity_id") for k in ("power","set_current"))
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
        for rule in self.rules():
            pv=rule["pv"]
            candidate=config if pv["protection"]=="inherit" else {**config,"ev":{**ev,"storage_protection":{**ev.get("storage_protection",{}),"mode":"exclude"}}}
            budget=preview_from_config(candidate,self.hass.states.get,point_id=rule["charge_point_id"])
            point=points.get(rule["charge_point_id"])
            # Conservative nominal calculation. Never infer actual active phases;
            # automatic mode has no guaranteed power until separately validated.
            phases={"single_phase":1,"three_phase":3}.get(rule["phase"])
            if point and not rule["phase"] and point.get("phases") in ("1","3"):
                phases=int(point["phases"])
            bounds=effective_limits(point,self.hass.states.get) if point else None
            minimum=bounds.get("min") if bounds else None
            current=rule.get("current_a")
            feasible=(budget["quality"]=="valid" and phases is not None and minimum is not None and current is not None and current>=minimum and pv["grid_kw"] is not None and budget["available_w"]+pv["grid_kw"]*1000>=current*230*phases)
            old=self.states.get(rule["id"])
            result=pv_transition(pv,budget.get("pv_w"),now,old,feasible)
            if result["deadline"] is not None: deadlines.append(result["deadline"])
            self.states[rule["id"]]=result
        if deadlines:
            self._timer=asyncio.get_running_loop().call_later(max(.01,min(deadlines)-now),self.refresh)
