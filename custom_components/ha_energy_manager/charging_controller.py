"""Supervised commissioning. An approval belongs to one exact configuration."""
import asyncio
from copy import deepcopy
from time import monotonic
from uuid import uuid4

from .charging_limits import point_capabilities, require_setpoint
from .ev_state import point_state
from .rule_controls import calculate

from homeassistant.helpers import entity_registry as er


def require(condition, message):
    if not condition:
        raise ValueError(message)


class ChargingController:
    def __init__(self,hass,entry):
        self.hass,self.entry=hass,entry
        self.lock=asyncio.Lock()
        self.approved=None
        self.notify=lambda:None
        self.ticket=None
        self.owner=None
        self.cancelled=False
        self.testing=False
        self.log=[]
        self.message=""
        self.task=None
        self.changed=asyncio.Event()
        self.original={}
        self.overrides={}
        self.running=False

    def state(self):
        extra={}
        if self.owner:
            _,_,point,car=self.saved
            readings=point_state(point,self.hass.states.get)["readings"]
            soc=self.hass.states.get(car["bindings"].get("soc",{}).get("entity_id",""))
            modes=point_capabilities(point,car,self.hass.states.get)["modes"]
            phase_options={k:v["currents"] for k,v in modes.items() if k and v["currents"]
                           and "set_phase" in self.ids and (not self.rule["pv"]["enabled"] or k!="automatic")
                           and self.point["bindings"]["set_phase"]["mapping"].get(k)=={"automatic":"Auto","three_phase":"Force_3","single_phase":"Force_1"}.get(k)}
            extra=dict(phase=self.rule["phase"],phase_options=phase_options,name=self.rule["name"],power=readings["power"]["value"],
                       amps=[readings[f"current_l{i}"]["value"] for i in range(1,4)],
                       soc=getattr(soc,"state",None),target=self.rule["conditions"].get("soc"),
                       current=self.rule["current_a"],currents=modes.get(self.rule["phase"],{}).get("currents",[]))
        return dict(**extra,owner=self.owner,running=self.running,testing=self.testing,
                    message=self.message,log=self.log[-20:],overrides=self.overrides)

    def inputs(self,rid):
        data=self.entry["stored_data"]
        rule=next((r for r in data["charging_rules"]["rules"] if r["id"]==rid),None)
        require(rule,"Regel fehlt. Liste neu laden.")
        config=data["app_config"]
        ev=config["ev"]
        point=next((p for p in ev["charge_points"] if p["id"]==rule["charge_point_id"] and p["enabled"]),None)
        require(point,"Aktiven Ladepunkt zuordnen.")
        vid=point.get("selected_vehicle_id") or point.get("default_vehicle_id")
        car=next((v for v in ev["vehicles"] if v["id"]==vid and v["enabled"]),None)
        require(car,"Fahrzeug zuordnen.")
        return rule,config,point,car

    def check(self):
        require(not self.cancelled,"Abgebrochen.")
        require(self.inputs(self.rid)==self.saved,"Konfiguration geändert. Prüfung wiederholen.")
        rule,_,point,car=self.saved
        require_setpoint(self.rule,{point["id"]:point_capabilities(point,car,self.hass.states.get)})
        registry=er.async_get(self.hass)
        require(all(getattr(registry.async_get(e),"device_id",None)==self.device for e in self.ids.values()),
                "Gerätezuordnung geändert.")
        state=point_state(point,self.hass.states.get)
        require(state["connected"] and not state["conflict"] and not state["fault"] and state["available"],
                "Fahrzeugverbindung, Fehlerstatus oder Ladepunkt prüfen.")
        for role in self.ids:
            r=state["readings"][role]
            require(r["quality"]=="valid",f'{self.ids[role]} · {r["quality"]} · Zuordnung und Einheit prüfen.')
        require(state["readings"]["status"]["raw"] in ("Complete","WaitCar","Charging"),"Fahrzeugstatus nicht eindeutig.")
        require(self.ids["allowed"].startswith("binary_sensor.") and
                self.read("allowed")==("on" if state["readings"]["allowed"]["value"]=="yes" else "off"),
                "Freigabe-Rückmeldung falsch zugeordnet.")
        return state

    def prepare(self,rid):
        self.approved=None
        self.saved=deepcopy(self.inputs(rid))
        self.rid=rid
        self.rule,_,self.point,_=deepcopy(self.saved)
        self.cancelled=False
        self.overrides={}
        require(self.rule["enabled"],"Zuerst die Vorschau aktivieren.")
        require(self.point.get("installation_max_current_a") and self.point.get("installation_max_power_kw"),
                "Installationsgrenzen in A und kW eintragen.")
        b=self.point["bindings"]
        roles=["enable","allowed","power","status","current_l1","current_l2","current_l3","set_current"]
        if self.rule["phase"]: roles.append("set_phase")
        self.ids={k:b.get(k,{}).get("entity_id") for k in roles}
        missing=[k for k,v in self.ids.items() if not v]
        require(not missing,"In E-Auto zuordnen: "+", ".join(missing))
        require(len(set(self.ids.values()))==len(roles),"Doppelte Zuordnung am Ladepunkt.")
        for key,suffix in {"power":"power_total","status":"car_state","allowed":"allowed_to_charge",
                           **{f"current_l{i}":f"current_l{i}" for i in range(1,4)}}.items():
            require(self.ids[key].endswith("_"+suffix),f"{key} · go-e Signal {suffix} prüfen.")
        registry=er.async_get(self.hass)
        devices={getattr(registry.async_get(e),"device_id",None) for e in self.ids.values()}
        self.device=next(iter(devices))
        require(len(devices)==1 and None not in devices,"Alle Wallbox-Signale müssen vom selben HA-Gerät stammen.")
        require(self.ids["enable"].startswith("select.") and b["enable"]["mapping"].get("yes")=="On"
                and b["enable"]["mapping"].get("no")=="Off" and self.ids["enable"].endswith("_force_state"),
                "Force State eindeutig zuordnen: On = Freigabe, Off = gesperrt.")
        require(self.ids["set_current"].startswith("number.") and self.ids["set_current"].endswith("_set_max_ampere_limit"),
                "Maximale Stromvorgabe der go-e in A zuordnen.")
        if self.rule["phase"]:
            require(self.ids["set_phase"].startswith("select.") and self.ids["set_phase"].endswith("_phase_switch_mode"),
                    "Phasenmodus der Wallbox zuordnen.")
            self.phase=b["set_phase"]["mapping"][self.rule["phase"]]
            require(self.phase in self.options("set_phase") and self.phase=={"automatic":"Auto","three_phase":"Force_3","single_phase":"Force_1"}[self.rule["phase"]],
                    "Phasenoption nicht bestätigt. Auto, Force_1 oder Force_3 prüfen.")
        require({"On","Off"}<=set(self.options("enable")),"Force-State-Optionen prüfen.")
        require(not self.rule["pv"]["enabled"] or self.rule["phase"] in ("single_phase","three_phase"),"PV benötigt feste Phasenwahl.")
        require(self.rule["current_a"] is not None,"Stromvorgabe fehlt.")
        require(not self.rule["follow_up"]["enabled"],"Automatische Folgeregel noch nicht für den Hardwaretest unterstützt.")
        self.check()

    def options(self,key):
        return self.hass.states.get(self.ids[key]).attributes.get("options",[])

    def read(self,key):
        state=self.hass.states.get(self.ids[key])
        require(state is not None,f"{self.ids[key]} fehlt.")
        return float(state.state) if key=="set_current" else state.state

    def idle(self):
        state=point_state(self.point,self.hass.states.get)
        readings=state["readings"]
        return (self.read("enable")=="Off" and readings["allowed"]["value"]=="no"
                and readings["power"]["value"]==0 and state["active_phases"]==0
                and all(readings[f"current_l{i}"]["value"]==0 for i in range(1,4))
                and not state["charging"])

    async def write(self,key,value):
        if key!="enable":
            require(self.idle(),"Wallbox nicht sicher gesperrt oder Stromfluss erkannt.")
        if key=="enable" and value=="On":
            require(self.owner and not self.testing and not self.cancelled,"Freigabe gesperrt.")
            self.check()
            require(self.idle(),"Sperrzustand vor Ladebeginn verloren.")
            require(self.read("set_current")==self.applied and
                    (not self.rule["phase"] or self.read("set_phase")==self.phase),"Sollwerte vor Start geändert.")
        entity=self.ids[key]
        domain=entity.split(".")[0]
        service,field=("set_value","value") if domain=="number" else ("select_option","option")
        try:
            async with asyncio.timeout(12):
                await self.hass.services.async_call(domain,service,{"entity_id":entity,field:value},blocking=True)
                while self.read(key)!=value or (key=="enable" and value=="Off" and not self.idle()):
                    if key=="enable" and value=="On" and self.cancelled:
                        raise ValueError("Freigabe abgebrochen.")
                    await asyncio.sleep(.25)
        except TimeoutError as exc:
            observed=getattr(self.hass.states.get(entity),"state","unbekannt")
            raise TimeoutError(f"{entity} · Soll {value} · Ist {observed}. Keine Bestätigung. Wallbox direkt prüfen.") from exc
        self.log=self.log[-19:]
        self.log.append(f"{entity} · Soll {value} · Ist {self.read(key)}")

    async def restore(self):
        await self.write("enable","Off")
        for key,value in self.original.items():
            if self.read(key)!=value:
                if key=="set_current":
                    _,_,point,car=self.saved
                    require_setpoint({"charge_point_id":point["id"],"current_a":value,"phase":""},
                                     {point["id"]:point_capabilities(point,car,self.hass.states.get)})
                await self.write(key,value)
        require(self.idle(),"Sperre nach Rückstellung nicht bestätigt.")

    async def settings(self,current):
        self.check()
        if self.rule["phase"]:
            await self.write("set_phase",self.phase)
        self.check()
        await self.write("set_current",current)
        self.check()
        require(self.idle() and self.read("set_current")==current and
                (not self.rule["phase"] or self.read("set_phase")==self.phase),"Sollwerte nicht bestätigt.")

    async def preview(self):
        data={**self.entry["stored_data"],"app_config":self.saved[1]}
        result=await calculate(self.hass,data,self.rule,self.entry["rule_tracker"].states,live_only=True)
        self.check()
        require(result["ready"]," · ".join(c["label"]+": "+c["detail"] for c in result["checks"] if c["status"]!="ready"))
        return result

    async def action(self,payload,user):
        op=payload["op"]
        if op=="status":return self.state()
        if op=="cancel":
            if getattr(self,"rid",None)==payload.get("id") and (self.owner or self.testing or self.ticket or self.lock.locked()):
                self.cancelled=True
                self.ticket=None
                async with self.lock:
                    if self.owner:await self.stop()
            return self.state()
        if op=="adjust":
            async with self.lock:
                require(self.owner and self.owner==payload.get("id"),"Vorgang beendet.")
                rule=deepcopy(self.rule)
                current=payload["current"]
                require(type(current) in (float,int),"Stromvorgabe fehlt.")
                rule["current_a"]=current
                target=payload.get("target")
                if target is not None:
                    require(type(target) is int and 1<=target<=100,"Ungültiges Ziel.")
                    rule["conditions"]["soc"]=target
                _,_,point,car=self.saved
                phase=payload.get("phase",rule["phase"])
                require_setpoint({**rule,"phase":phase},{point["id"]:point_capabilities(point,car,self.hass.states.get)})
                if phase!=rule["phase"]:
                    require(phase in self.state()["phase_options"],"Phasenmodus nicht geprüft.")
                    rule["phase"]=phase
                    require_setpoint(rule,{point["id"]:point_capabilities(point,car,self.hass.states.get)})
                    if self.running:
                        await self.write("enable","Off")
                        self.running=False
                    self.phase=self.point["bindings"]["set_phase"]["mapping"][phase]
                self.rule=rule
                self.changed.set()
                return self.state()
        if op=="stop":
            self.cancelled=True
            self.ticket=None
            async with self.lock:
                if self.owner:await self.stop()
                return self.state()
        require(not self.lock.locked(),"Prüfung läuft bereits.")
        async with self.lock:
            require(not self.owner,"Ladepunkt bereits reserviert. Zuerst beenden.")
            rid=payload["id"]
            if op=="check":
                self.ticket=None
                self.log=[]
                self.prepare(rid)
                result=await self.preview()
                self.ticket=("test",user,uuid4().hex,monotonic()+300)
                return {**self.state(),"token":self.ticket[2],"checks":result["checks"],"live":result["live"]}
            ticket,self.ticket=self.ticket,None
            require(ticket and ticket[:3]==(op,user,payload.get("token")) and ticket[3]>monotonic()
                    and rid==self.rid and payload.get("confirm") is True,"Prüfung erneut starten.")
            state=self.check()
            require(not state["charging"] and state["active_phases"]==0 and state["readings"]["power"]["value"]==0,
                    "Es fließt bereits Strom. Test abgebrochen.")
            await self.preview()
            if op=="test":
                require(payload.get("exclusive") is True,"Andere Steuerungen zuerst deaktivieren.")
                self.original={k:self.read(k) for k in ("set_phase","set_current") if k in self.ids}
                self.testing=True
                try:
                    try:
                        await self.write("enable","Off")
                        await self.settings(self.rule["current_a"])
                    finally:
                        await self.restore()
                    self.check()
                    self.ticket=("release",user,uuid4().hex,monotonic()+300)
                    return {**self.state(),"token":self.ticket[2]}
                finally:
                    self.testing=False
            require(op=="release" and self.idle(),"Erneute Prüfung erforderlich.")
            require(not self.rule["pv"]["enabled"] or self.rule["phase"] in ("single_phase","three_phase"),"PV benötigt feste Phasenwahl.")
            self.approved=deepcopy(self.saved)
            self.owner=rid
            self.notify()
            self.message="Freigegeben · Bedingungen werden geprüft"
            self.task=self.hass.async_create_task(self.monitor())
            return self.state()

    async def stop(self):
        self.cancelled=True
        try:
            await self.restore()
        except Exception as exc:
            self.approved=None
            self.message=f"STOPP NICHT BESTÄTIGT · Wallbox direkt prüfen! {exc}"
            raise ValueError(self.message) from exc
        self.running=False
        self.owner=None
        self.notify()
        self.rule=deepcopy(self.saved[0])
        self.message="Beendet · Sperre bestätigt"
        self.overrides={}

    async def trigger(self,rid,enabled,domain):
        """Re-use a tested revision only in the same HA runtime."""
        if not enabled and self.owner==rid:
            await self.action({"op":"stop"},None)
            return
        async with self.lock:
            require(self.approved and self.approved[0]["id"]==rid and self.inputs(rid)==self.approved,
                    "Zuerst die aktuelle Regel im Energiemanagement prüfen und freigeben.")
            require(self.approved[0]["ha_control"] in (domain,"both"),"Bedienung deaktiviert.")
            if not enabled or self.owner==rid:return
            require(not self.owner and self.idle(),"Ladepunkt belegt oder nicht gesperrt.")
            self.cancelled=False
            self.rule=deepcopy(self.approved[0])
            if self.rule["phase"]:self.phase=self.point["bindings"]["set_phase"]["mapping"][self.rule["phase"]]
            self.check()
            await self.preview()
            self.owner=rid
            self.notify()
            self.task=self.hass.async_create_task(self.monitor())

    async def monitor(self):
        await asyncio.sleep(0)
        task=asyncio.current_task()
        while self.task is task and self.owner:
            self.changed.clear()
            async with self.lock:
                if self.task is not task or not self.owner:return
                try:
                    result=await self.preview()
                    live=result["live"]
                    self.message=live["reason"]
                    if not self.running:
                        require(self.idle(),"Ladesperre unerwartet aufgehoben.")
                    if live["status"]!="eligible":
                        if self.running:await self.restore()
                        self.running=False
                        if self.message=="Ladeziel erreicht":await self.stop()
                    else:
                        current=self.rule["current_a"]
                        if self.rule["pv"]["enabled"]:
                            options=live["pv_options"]
                            require(options and self.rule["phase"] in ("single_phase","three_phase"),"PV benötigt bestätigte feste Phasenwahl.")
                            current=options[0]["current_a"]
                        if self.running:
                            require(not self.rule["phase"] or self.read("set_phase")==self.phase,"Phasenmodus extern geändert.")
                            require(self.read("enable")=="On" and self.read("set_current")==self.applied,
                                    "Externe Änderung festgestellt.")
                            if current!=self.applied:
                                await self.write("enable","Off")
                                self.running=False
                        if not self.running:
                            await self.settings(current)
                            latest=await self.preview()
                            require(latest["live"]["status"]=="eligible","Bedingung geändert.")
                            if self.rule["pv"]["enabled"]:
                                require(latest["live"]["pv_options"]==live["pv_options"],"PV-Budget geändert.")
                            self.applied=current
                            await self.write("enable","On")
                            self.running=True
                            self.applied=current
                            self.started=monotonic()
                        state=self.check()
                        for i in range(1,4):
                            require(state["readings"][f"current_l{i}"]["value"]<=current,"Phasenstrom über Vorgabe.")
                        if monotonic()-self.started>30:
                            expected={"single_phase":1,"three_phase":3}.get(self.rule["phase"])
                            require(state["charging"] and state["readings"]["allowed"]["value"]=="yes"
                                    and state["active_phases"] in ([expected] if expected else [1,3]),
                                    "Ladung oder Phasenströme nicht bestätigt.")
                except Exception as exc:
                    self.approved=None
                    try:await self.stop()
                    except Exception:return
                    self.message=f"Gestoppt · {exc or 'Keine Rückmeldung der Wallbox'}"
                    return
            try:
                await asyncio.wait_for(self.changed.wait(),timeout=2)
                await asyncio.sleep(.2)
            except TimeoutError:
                pass
