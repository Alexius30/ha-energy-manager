"""Supervised commissioning. An approval belongs to one exact configuration."""
import asyncio
import math
from copy import deepcopy
from time import monotonic, time
import json
import hashlib
from uuid import uuid4

from .charging_limits import point_capabilities, require_setpoint
from .charging_simulation import sequence, start_button
from .ev_state import point_state
from .rule_controls import calculate

from homeassistant.helpers import entity_registry as er


def require(condition, message):
    if not condition:
        raise ValueError(message)


class RuleUnavailable(ValueError):
    """No change to the tested hardware configuration."""


class ChargingController:
    wall_time = staticmethod(time)
    clock = staticmethod(monotonic)
    calculate = staticmethod(calculate)

    def registry(self):
        return er.async_get(self.hass)

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)

    async def wait_change(self):
        await asyncio.wait_for(self.changed.wait(),timeout=2)
        await self.sleep(.2)

    def __init__(self,hass,entry):
        self.hass,self.entry=hass,entry
        self.lock=asyncio.Lock()
        self.decisions={}
        self.failure_id=None
        self.approvals={}
        self.notify=lambda:None
        self.ticket=None
        self.interrupted=None
        self.owns_release=False
        self.release_generation=0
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
        self.phase=None

        self.heartbeat=self.clock()
        self.db=entry.get("journal")
        self.opts=self.db.settings if self.db else dict(release=60,cloud=600,start=300,command=60,phase=300,missing=60,interval=300)
        self.record=None
        self.confirmed=False
        self.last_phase=None
        self.pause=""
        self.pause_rule=self.pause_point=self.follow_from=None
        self.resume=None
        self.saved_session={}
        self.button=None
        self.reset_attempt()
        self.fingerprints={}
        self.source="Erstfreigabe"
        self.last_error=""
        self.missing_since=None
        self.cause=""

    def event(self,msg,level="INFO",cause=""):
        if not self.db:return ""
        if self.record:
            self.record["events"].append([self.wall_time(),msg,level])
            self.db.save(self.record)
        return self.db.event(msg,level,(self.record or {}).get("id",""),cause)

    def sample(self,finish=False):
        if not self.record:return
        r=self.record
        now=self.wall_time()
        if not finish and r["samples"] and now-r["samples"][-1][0]<60:return
        values=point_state(self.point,self.hass.states.get)["readings"]
        energy=values.get("energy_total",{}).get("value")
        previous=r.get("meter",r.get("base"))
        r.setdefault("kwh",0 if energy is not None else None)
        if previous is not None and energy is not None:
            delta=energy-previous
            if delta<0:
                r["incomplete"]=True
                self.event("Energiezähler zurückgesetzt","WARNING")
            elif delta:
                r["kwh"]=round((r["kwh"] or 0)+delta,4)
        else:
            delta=0
            if r["samples"]:r["incomplete"]=True
        try:
            from .journal import snapshot_sources,allocate_interval
            current=snapshot_sources(self.saved[1],self.hass.states.get,self.hass.config.time_zone,values["power"]["value"])
            if previous is not None and energy is not None and delta>0:
                if not r["samples"] or now-r["samples"][-1][0]>130:current_interval=None
                else:current_interval=current
                allocate_interval(r,delta,r.get("source_sample"),current_interval)
            r["source_sample"]=current
        except Exception:
            r["incomplete"]=True
        if energy is not None:r["meter"]=energy
        if r["samples"] and r["samples"][-1][1] and r["samples"][-1][1]>=self.opts.get("watts",300) and now-r["samples"][-1][0]<=130:
            r["active_seconds"]=r.get("active_seconds",0)+now-r["samples"][-1][0]
        r["samples"].append([now,values["power"]["value"],self.state()["soc"]])
        self.db.save(r)

    def finish(self,status):
        if self.record:
            self.sample(True)
            self.record.update(status=status,end=self.wall_time())
            self.event(status)
            self.record=None

    @staticmethod
    def automatic(rule):
        return rule.get("enabled") and rule.get("automatic") and not rule.get("manual_program")

    def signature(self,inputs):
        rule,_,point,car=inputs
        key=[point,car,rule["phase"],rule["current_a"],
             rule["pv"]["enabled"] and rule["pv"].get("dynamic_phase",False)]
        return "hw2:"+hashlib.sha256(json.dumps(key,sort_keys=True).encode()).hexdigest()

    def approved(self,rid):
        try:return self.fingerprints.get(rid)==self.signature(self.inputs(rid))
        except ValueError:return False

    async def conflict(self,point):
        if self.owner:
            return dict(id=self.owner,name=self.rule["name"],priority=self.rule["priority"],point=self.point["name"],running=True)
        if self.pause:return None
        from datetime import datetime
        data=self.entry["stored_data"]
        for rule in sorted(data["charging_rules"]["rules"],key=lambda r:r["priority"] or 101):
            if rule["charge_point_id"]!=point["id"] or not self.automatic(rule) or not self.approved(rule["id"]):continue
            plan=await calculate(self.hass,data,rule,self.entry["rule_tracker"].states)
            if not plan["ready"] or plan["live"]["reason"]=="Ladeziel erreicht":continue
            now=datetime.fromisoformat(plan["forecast"]["start"])
            if plan["live"]["status"]=="eligible" or any(
                w["status"]=="eligible" and 0<(datetime.fromisoformat(w["start"])-now).total_seconds()<=300
                for w in plan["simulation"]["windows"]):
                return dict(id=rule["id"],name=rule["name"],priority=rule["priority"],point=point["name"],running=False)
        return None

    async def persist(self):
        if self.db:
            await self.entry["approval_store"].async_save(dict(keys=self.fingerprints,pause=self.pause,pause_rule=self.pause_rule,pause_point=self.pause_point,settings=self.opts))

    def central(self,code,level="info",**details):
        if not getattr(self.db,"central",None):
            return
        from .log_adapter import report
        return report(self.hass,"charging."+code,level=level,**details)

    def decision_text(self,row):
        if self.owner:
            return ("Lädt" if self.confirmed else "Startet") if row["id"]==self.owner else "Aktiv · "+self.rule["name"]
        if not row.get("automatic"):return "Manueller Start"
        if not row["approved"]:return "Hardwarefreigabe fehlt"
        if self.testing or self.ticket:return "Hardwareprüfung läuft"
        if self.pause:return "Automatik pausiert · "+self.pause_reason()
        return self.decisions.get(row["id"],("", "Prüfung ausstehend"))[1]

    def pause_reason(self):
        return {"plug":"Abstecken erforderlich","unplugged":"Erneut anstecken",
                "window":"Nächstes Zeitfenster abwarten","disabled":"Manuell entsperren"}.get(self.pause,self.pause)

    def decision(self,rule,expected,actual,blocked=False):
        rid=rule["id"]
        subject=rule["name"]+" · "+rid
        message=("Blockiert · " if blocked else "")+f"Soll {expected} · Ist {actual}"
        previous=self.decisions.get(rid)
        if previous==(blocked,message):return
        self.decisions[rid]=(blocked,message)
        if not blocked:
            self.central("blocked","warning",subject=subject,resolved=True)
        self.central("blocked" if blocked else "state","warning" if blocked else "info",
                     subject=subject,expected=expected,actual=actual,category="decision")
        self.event(rule["name"]+" · "+message,"WARNING" if blocked else "INFO")

    async def reconcile(self):
        self.central("trace","debug",subject="Automatik",category="trace")
        if self.entry.get("shutting_down") or not self.entry.get("charging_ready",True):return
        rules=self.entry["stored_data"].get("charging_rules",{}).get("rules",[])
        if self.decisions:
            for removed in self.decisions.keys()-{r["id"] for r in rules}:
                del self.decisions[removed]
        if self.ticket and self.ticket[3]<=self.clock():self.ticket=None
        if self.testing or self.ticket or self.lock.locked():return
        for rule in rules:
            if self.automatic(rule) and rule["id"] not in self.fingerprints and rule["id"] not in self.approvals:
                self.decision(rule,"Hardwarefreigabe gültig","Freigabe fehlt",True)
        for rid,key in list(self.fingerprints.items()):
            try:inputs=self.inputs(rid)
            except ValueError:inputs=None
            if inputs and not key.startswith("hw2:"):
                rule,cfg,point,car=inputs
                legacy=[{k:v for k,v in rule.items() if k not in ("name","revision","priority")},point,car,
                        cfg.get("price") if rule["tariff"]["enabled"] else None,
                        [cfg.get(k) for k in ("grid","plants","battery")]+[cfg["ev"].get("storage_protection")] if rule["pv"]["enabled"] else None]
                if key==hashlib.sha256(json.dumps(legacy,sort_keys=True).encode()).hexdigest():
                    self.fingerprints[rid]=key=self.signature(inputs)
                    await self.persist()
            if inputs and self.signature(inputs)==key:
                if self.approvals.get(rid)!=inputs:
                    self.approvals[rid]=deepcopy(inputs)
            else:
                self.fingerprints.pop(rid,None)
                self.approvals.pop(rid,None)
                self.event("Freigabe ungültig · "+rid,"WARNING")
                await self.persist()
        if self.owner:
            if self.automatic(self.rule) and not self.cancelled and (not self.running or self.owns_release):
                for rid,inputs in sorted(self.approvals.items(),key=lambda x:x[1][0]["priority"] or 101):
                    if rid==self.follow_from or inputs[2]!=self.point:continue
                    if not self.automatic(inputs[0]) or (inputs[0]["priority"] or 101)>=(self.rule["priority"] or 101):continue
                    async with self.lock:
                        if not self.owner or self.cancelled:return
                        try:
                            if not await self.transfer(rid,"automatic"):continue
                            self.changed.set()
                            return
                        except ValueError as exc:
                            if str(exc)!=self.last_error:
                                self.last_error=str(exc)
                                self.event(str(exc),"WARNING")
            return
        if self.resume and self.resume not in self.approvals:
            self.resume=None
            self.record=None
            self.pause="plug"
            self.pause_point=(self.saved_session.get("rule") or {}).get("charge_point_id")
            await self.persist()
            return
        for rid,inputs in sorted(self.approvals.items(),key=lambda x:x[1][0]["priority"] or 101):
            rule,_,point,_=inputs
            if self.resume and rid!=self.resume:continue
            if not rule.get("enabled") or not self.resume and not self.automatic(rule):continue
            if self.pause=="window":
                if rid!=self.pause_rule:continue
                result=await self.calculate(self.hass,self.entry["stored_data"],rule,
                                            self.entry["rule_tracker"].states,live_only=True)
                if self.pause=="window" and self.pause_rule==rid and result["live"]["window_status"]=="outside":
                    self.pause=""
                    await self.persist()
                    self.notify()
                else:
                    self.decision(rule,"Neues Zeitfenster","Pause im bisherigen Fenster")
                return
            if self.pause in ("plug","unplugged") and self.pause_point and point["id"]!=self.pause_point:continue
            state=point_state(point,self.hass.states.get)
            if self.pause=="plug" and state["connected"] is False and not state["conflict"]:
                self.pause="unplugged"
                await self.persist()
            if self.resume and (proof:=self.saved_session.get("continuity")) and self.wall_time()-proof["at"]>600:
                self.resume=None
                self.pause="plug"
                self.pause_point=point["id"]
                self.decision(rule,"Sitzung binnen 10 min bestätigt","Zeit überschritten · Wallbox prüfen",True)
                if self.record:
                    self.record.update(end=self.wall_time(),status="Überwachung unterbrochen")
                    self.db.save(self.record)
                    self.record=None
                await self.persist()
                await self.checkpoint()
                return
            if self.resume and state["connected"] is False and not state["conflict"]:
                if self.record:
                    self.record.update(end=self.wall_time(),status="Abgebrochen")
                    self.event("Neustart · Fahrzeug getrennt")
                    self.record=None
                self.resume=None
                await self.checkpoint()
                return
            if not state["connected"]:
                self.decision(rule,"Wallbox verbunden",
                              "Widersprüchliche Signale" if state["conflict"] else
                              "Getrennt" if state["connected"] is False else "Status unbekannt",
                              state["connected"] is None)
                continue
            if self.pause=="unplugged":
                self.pause=""
                await self.persist()
            if self.pause:
                self.decision(rule,"Automatik freigegeben","Pause · "+self.pause_reason())
                return
            async with self.lock:
                if self.owner or self.testing or self.ticket:return
                try:
                    self.prepare(rid)
                    if self.resume and self.saved_session.get("rule"):
                        require(self.saved_session["rule"]["id"]==rid and self.saved_session["revision"]==rule["revision"],"Sitzung geändert · Neustart prüfen")
                        self.rule=self.saved_session["rule"]
                        if self.rule["phase"]:self.phase=self.point["bindings"]["set_phase"]["mapping"][self.rule["phase"]]
                        if self.record and not self.saved_session.get("loaded"):
                            self.saved_session["loaded"]=True
                            rows=await self.db.flush("SELECT data FROM charges WHERE id=?",(self.record["id"],))
                            if rows:self.record=json.loads(rows[0][0])
                            if self.record.get("end"):
                                self.resume=None
                                self.record=None
                                await self.checkpoint()
                                return
                    proof=self.saved_session.get("continuity") if self.resume else None
                    if proof:
                        if self.rule.get("keep_on_restart") and self.read("enable")=="On":
                            adopted=await self.adopt(proof)
                            if adopted is not False:return
                        self.resume=None
                        self.pause="plug"
                        self.pause_point=point["id"]
                        self.finish("Neustart · Zuordnung unklar")
                        self.decision(rule,"Fortlaufende eigene Sitzung","Keine sichere Zuordnung · Wallbox prüfen",True)
                        await self.persist()
                        await self.checkpoint()
                        return
                    result=await self.preview()
                    eligible=result["live"]["status"]=="eligible"
                    if self.resume and not self.automatic(rule) and self.idle():
                        self.resume=None
                        if self.record and self.db:
                            self.record.update(end=self.wall_time(),status="Unterbrochen")
                            self.db.save(self.record)
                        self.record=None
                        await self.checkpoint()
                        return
                    if not eligible and not self.resume:
                        reason=result["live"]["reason"]
                        expected,actual="Bedingungen erfüllt",reason
                        tariff=result["forecast"]["current"]["import"]
                        if reason=="Preisobergrenze überschritten":
                            expected=f"Preis ≤ {rule['tariff']['max_price']} €/kWh"
                            actual=f"{tariff['price_eur_kwh']} €/kWh"
                        elif reason=="Tarifzone nicht freigegeben":
                            expected="Tarifzone "+", ".join(rule["tariff"]["zone_ids"])
                            actual=str(tariff.get("name") or tariff.get("id"))
                        elif reason=="Außerhalb des Zeitfensters":
                            expected=f"{rule['start_time'] or 'Tarifbeginn'} – {rule['end_time'] or 'Tarifende'}"
                        self.decision(rule,expected,actual)
                        continue
                    if self.resume and (not eligible or not self.idle()):
                        self.resume=None
                        if self.record:
                            self.finish("Unterbrochen")
                        await self.checkpoint()
                        self.message="Neustart · Keine Übernahme einer unklaren Freigabe"
                        if not eligible:return
                    await self.prepare_idle()
                    if not self.idle():
                        # An On observed after a restart could be a new manual session.
                        if self.read("enable")=="On" or self.read("allowed")=="on":
                            self.decision(rule,"Freier Ladepunkt","Manuelle Freigabe geschützt")
                        else:
                            self.decision(rule,*self.idle_values(),blocked=True)
                        return
                    self.original={k:self.read(k) for k in ("set_phase","set_current") if k in self.ids}
                    if self.resume:self.original=self.saved_session.get("original",self.original)
                    if self.entry.get("shutting_down"):return
                    self.source="HA-Neustart" if self.resume else "Automatik"
                    await self.checkpoint(rid)
                    self.check()
                    self.resume=None
                    self.owner=rid
                    self.follow_from=None
                    self.decision(rule,"Automatikstart","Startprüfung bestanden")
                    self.event(self.source+" · "+rule["name"])
                    self.notify()
                    self.start_monitor()
                    return
                except Exception as exc:
                    self.decision(rule,"Startprüfung erfolgreich",str(exc) or type(exc).__name__,True)
                    if str(exc)!=self.last_error:
                        self.message=self.last_error=str(exc)
                        self.event(rule["name"]+" · "+str(exc),"WARNING")

    def continuity(self):
        """Read go-e session evidence. Total energy alone cannot identify a charge."""
        state=self.check()
        values=state["readings"]
        session=values["energy_session"]
        meter=session["entity_id"]
        if (session["quality"]!="valid" or session["value"]<=0 or
                not meter.endswith("_energy_charged") or meter.endswith("_total_energy_charged") or
                getattr(self.registry().async_get(meter),"device_id",None)!=self.device):
            return None
        for entity in (*self.ids.values(),meter):
            if self.hass.states.get(entity).attributes.get("restored"):return None
        if (self.read("enable")!="On" or self.read("allowed")!="on" or
                self.read("status")!="Charging" or values["power"]["value"]<self.opts.get("watts",300)
                or state["active_phases"] not in (1,3)):
            return None
        return dict(at=self.wall_time(),device=self.device,session=session["value"],
                    total=values["energy_total"]["value"],current=self.read("set_current"),
                    phase=self.read("set_phase") if "set_phase" in self.ids else None,
                    phases=state["active_phases"])

    async def shutdown(self,restart):
        """Called once for a planned restart, full shutdown or integration unload."""
        if self.entry.get("charging_stopped"):return
        self.entry["charging_stopped"]=True
        self.entry["shutting_down"]=True
        boot=self.entry.get("charging_start")
        if boot and not boot.done():
            boot.cancel()
            await asyncio.gather(boot,return_exceptions=True)
        async with self.lock:
            if not self.owner:return
            if (restart and self.rule.get("keep_on_restart") and self.running and self.confirmed
                    and self.owns_release and not self.cancelled and self.record and not self.pause
                    and self.entry.get("session_store")):
                try:
                    proof=self.continuity()
                    if proof and proof["current"]==self.applied and proof["phase"]==self.phase:
                        self.event("HA-Neustart · Freigabe bleibt bestehen")
                        await self.checkpoint(self.owner,proof)
                        await self.end_monitor()
                        return
                except Exception as exc:
                    self.event(f"Neustart · Soll Sitzung gesichert · Ist {exc}","WARNING")
                else:
                    self.event("Neustart · Soll bestätigte Sitzung mit Zähler · Ist Nachweis fehlt, kontrollierter Stopp","WARNING")
            await self.stop("Unterbrochen")

    async def adopt(self,proof):
        """Never send a command until the old session has been identified."""
        if proof.get("interrupted"):return False
        now=self.continuity()
        if not now:return None
        elapsed=now["at"]-proof["at"]
        if not 0<=elapsed<=600:return False
        if any(now[k]!=proof[k] for k in ("device","current","phase","phases")):return False
        if not self.record:return False
        if self.dynamic():self.phase=proof["phase"]
        if now["phase"]!=self.phase:return False
        delta=now["session"]-proof["session"]
        if delta<0 or delta>self.point["installation_max_power_kw"]*elapsed/3600*1.15+.05:return False
        if proof["total"] is not None:
            if now["total"] is None or abs(now["total"]-proof["total"]-delta)>.05:return False
        # A restored snapshot without further meter movement proves nothing.
        if not delta:
            self.message="Neustart · Warte auf aktuelle Sitzungsenergie"
            return None
        require_setpoint({**self.rule,"current_a":now["current"]},
                         {self.point["id"]:point_capabilities(self.point,self.saved[3],self.hass.states.get)})
        self.original=self.saved_session["original"]
        self.applied=now["current"]
        self.started=self.release_at=self.clock()
        self.owner=self.rid
        self.resume=None
        self.running=self.confirmed=self.owns_release=True
        self.source="HA-Neustart"
        self.event("HA-Neustart · Bestehende Ladung wieder überwacht")
        self.start_monitor()
        self.notify()
        await self.checkpoint(self.rid)
        return True

    async def checkpoint(self,rid=None,proof=None):
        store=self.entry.get("session_store")
        if store:
            await store.async_save({"continuity":proof,"id":rid,"revision":self.inputs(rid)[0]["revision"],"record":deepcopy(self.record),"rule":self.rule,"original":self.original} if rid else {})

    async def recover(self):
        marker=await self.entry["session_store"].async_load()
        if self.db:
            saved=await self.entry["approval_store"].async_load() or {}
            self.opts.update(saved.get("settings",{}))
            self.pause=saved.get("pause","")
            self.pause_rule=saved.get("pause_rule")
            self.pause_point=saved.get("pause_point")
            self.fingerprints=saved.get("keys",{})
            if marker and marker["id"] in self.fingerprints and not self.pause:
                self.saved_session=marker
                self.resume=marker["id"]
                self.record=marker.get("record")
                self.message="Neustart · Zustände werden geprüft"
                self.event(self.message)
                return
        if not marker:return
        # Never replay a command or trust an approval from another HA runtime.
        try:
            rule=self.inputs(marker["id"])[0]
            label=rule["name"] if rule["revision"]==marker["revision"] else "Regel inzwischen geändert"
        except (ValueError,KeyError):
            label="Zuordnung geändert"
        self.message=f"Unterbrochen · {label}. Wallbox direkt prüfen und ggf. stoppen. Vor Neustart erneut freigeben."

    def remaining(self,car,soc,power):
        if not self.running or not power or power<=0:return None
        try:
            target=self.rule["conditions"].get("soc") or car.get("standard_target")
            eta=(target-float(soc.state))*car["capacity_kwh"]*60000/(car.get("efficiency") or 90)/power
            if not math.isfinite(eta) or eta<=0:return None
        except (AttributeError,KeyError,ValueError,TypeError):return None
        eid=car["bindings"].get("remaining",{}).get("entity_id")
        if eid and self.confirmed and self.record:
            sensor=self.hass.states.get(eid)
            try:
                minutes=float(sensor.state)
                if sensor.attributes.get("unit_of_measurement")=="min" and sensor.last_changed.timestamp()>=self.record.get("attempt_at",self.record["start"]) and eta*.5<=minutes<=eta*2:
                    return f"{round(minutes)} min · Fahrzeug"
            except (ValueError,AttributeError,TypeError):pass
        return f"{math.ceil(eta)} min · berechnet"

    def state(self):
        extra={}
        if self.owner:
            _,_,point,car=self.saved
            readings=point_state(point,self.hass.states.get)["readings"]
            soc=self.hass.states.get(car["bindings"].get("soc",{}).get("entity_id",""))
            modes=point_capabilities(point,car,self.hass.states.get)["modes"]
            phase_options={k:v["currents"] for k,v in modes.items() if k and v["currents"]
                           and "set_phase" in self.ids 
                           and self.point["bindings"]["set_phase"]["mapping"].get(k)=={"automatic":"Auto","three_phase":"Force_3","single_phase":"Force_1"}.get(k)}
            extra=dict(remaining=self.remaining(car,soc,readings["power"]["value"]),attempt=getattr(self,"attempt",0),phase=self.rule["phase"],phase_options=phase_options,name=self.rule["name"],power=readings["power"]["value"],
                       amps=[readings[f"current_l{i}"]["value"] for i in range(1,4)],
                       soc=getattr(soc,"state",None),target=self.rule["conditions"].get("soc"),
                       current=self.rule["current_a"],currents=modes.get(self.rule["phase"],{}).get("currents",[]))
        approved=[rid for rid in self.fingerprints if self.approved(rid)]
        return dict(**extra,approved=approved,owner=self.owner,running=self.running,testing=self.testing,
                    pause=self.pause,confirmed=self.confirmed,elapsed=int(self.clock()-self.started) if self.running else 0,timeout=self.opts["start" if self.release_at is not None else "release"],message=self.message,log=self.log[-20:],overrides=self.overrides)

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
        actual=self.inputs(self.rid)
        if actual!=self.saved:
            require(self.signature(actual)==self.signature(self.saved),"Hardwarekonfiguration geändert.")
            raise RuleUnavailable("Konfiguration geändert. Regel neu auswerten.")
        rule,_,point,car=self.saved
        require_setpoint(self.rule,{point["id"]:point_capabilities(point,car,self.hass.states.get)})
        registry=self.registry()
        require(all(getattr(registry.async_get(e),"device_id",None)==self.device for e in self.ids.values()),
                "Gerätezuordnung geändert.")
        state=point_state(point,self.hass.states.get)
        require(state["connected"] and not state["conflict"] and not state["fault"] and state["available"],
                f"Soll verbunden und verfügbar, störungsfrei · Ist verbunden={state['connected']}, Konflikt={state['conflict']}, Fehler={state['fault']}, verfügbar={state['available']}")
        for role in self.ids:
            r=state["readings"][role]
            require(r["quality"]=="valid",f'{self.ids[role]} · Soll gültig ({r.get("unit") or role}) · Ist {r["quality"]} ({r.get("raw","–")})')
        require(state["readings"]["status"]["raw"] in ("Complete","WaitCar","Charging"),"Fahrzeugstatus nicht eindeutig.")
        require(self.ids["allowed"].startswith("binary_sensor.") and
                self.read("allowed")==("on" if state["readings"]["allowed"]["value"]=="yes" else "off"),
                "Freigabe-Rückmeldung falsch zugeordnet.")
        return state

    def prepare(self,rid,testing=False):
        self.saved=deepcopy(self.inputs(rid))
        self.rid=rid
        self.phase=None
        self.rule=deepcopy(self.saved[0])
        self.point,car=self.saved[2:]
        self.button=start_button(car)
        self.reset_attempt()
        if self.button is not None:
            self.validate_button()
        self.cancelled=False
        self.confirmed=False
        self.missing_since=None
        self.overrides={}
        self.cause=""
        require(testing or self.rule["enabled"],"Zuerst die Vorschau aktivieren.")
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
        registry=self.registry()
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
        if self.rule["pv"]["enabled"]:
            require(self.phase,"Für PV einen Phasenmodus wählen.")
            if self.dynamic():
                require(self.phase=="Auto","Für dynamische PV-Phasen Automatik wählen.")
                for mode,raw in (("single_phase","Force_1"),("three_phase","Force_3")):
                    require(b["set_phase"]["mapping"].get(mode)==raw and raw in self.options("set_phase"),
                            f"Phasenoption {raw} zuordnen.")
                    require_setpoint({**self.rule,"phase":mode},{self.point["id"]:point_capabilities(self.point,self.saved[3],self.hass.states.get)})
        require(self.rule["current_a"] is not None,"Stromvorgabe fehlt.")
        if testing:self.verify_target()
        self.check()

    def dynamic(self):
        return self.rule["pv"]["enabled"] and self.rule["pv"].get("dynamic_phase",False)

    def verify_target(self):
        follow=self.rule["follow_up"]
        if follow["enabled"]:
            target=follow["rule_id"]
            require(target in self.approvals and self.inputs(target)==self.approvals[target]
                    and self.automatic(self.approvals[target][0]) and self.approvals[target][2]==self.point and not self.approvals[target][0]["follow_up"]["enabled"],
                    "Zuerst die Folgeregel am selben Ladepunkt prüfen, freigeben und beenden.")

    def pv_setting(self,options):
        require(options,"Kein zulässiger PV-Sollwert.")
        best=max(options,key=lambda o:o["power_kw"])
        if self.dynamic():
            # Keep the existing mode for small gains. Never exceed the budget.
            if self.running:
                for option in options:
                    if self.phase==f"Force_{option['phases']}" and best["power_kw"]-option["power_kw"]<0.46-1e-8:
                        best=option
            return best["current_a"],f"Force_{best['phases']}"
        return best["current_a"],self.phase

    def options(self,key):
        return self.hass.states.get(self.ids[key]).attributes.get("options",[])

    def read(self,key):
        state=self.hass.states.get(self.ids[key])
        require(state is not None,f"{self.ids[key]} fehlt.")
        return float(state.state) if key=="set_current" else state.state

    def idle_values(self):
        state=point_state(self.point,self.hass.states.get)
        readings=state["readings"]
        currents="/".join(str(readings[f"current_l{i}"]["value"]) for i in (1,2,3))
        return ("Force State Off · Freigabe off · 0 W · L1/2/3 0/0/0 A · keine Ladung",
                f"Force State {self.read('enable')} · Freigabe {self.read('allowed')} · "
                f"{readings['power']['value']} W · L1/2/3 {currents} A · {self.read('status')}")

    def observe_release(self,entity,old,new):
        # A fresh On after a manual interruption is never our earlier release.
        if self.resume and new in ("Off","Neutral") and self.saved_session.get("continuity"):
            try:
                point=self.inputs(self.resume)[2]
                if point["bindings"]["enable"]["entity_id"]==entity:
                    self.saved_session["continuity"]["interrupted"]=True
            except (KeyError,ValueError):
                self.saved_session["continuity"]["interrupted"]=True
        if getattr(self,"ids",{}).get("enable")==entity and old=="On" and new!="On":
            self.release_generation+=1
            self.owns_release=False

    async def prepare_idle(self):
        if self.read("enable")=="Neutral" and self.idle("Neutral"):
            self.check()
            await self.write("enable","Off")

    def idle(self,mode="Off"):
        state=point_state(self.point,self.hass.states.get)
        readings=state["readings"]
        return (self.read("enable")==mode and readings["allowed"]["value"]=="no"
                and readings["power"]["value"]==0 and state["active_phases"]==0
                and all(readings[f"current_l{i}"]["value"]==0 for i in range(1,4))
                and not state["charging"])

    async def write(self,key,value):
        if key=="enable" and value=="Off" and not self.owns_release:
            require(self.idle() or self.idle("Neutral"),
                    "Manuelle Freigabe geschützt · Soll inaktiv · Ist "+self.idle_values()[1])
        live_adjustment=key=="set_current" and self.running and self.confirmed and value!=self.applied and self.read("enable")=="On"
        if live_adjustment:
            require(self.owns_release and self.owner and not self.cancelled and self.read("allowed")=="on" and self.read("enable")=="On","Keine Freigabe zur Stromanpassung")
            self.check()
            require_setpoint({**self.rule,"current_a":value},{self.point["id"]:point_capabilities(self.point,self.saved[3],self.hass.states.get)})
        elif key!="enable":
            require(self.idle(),"Wallbox nicht sicher gesperrt oder Stromfluss erkannt.")
        if key=="enable" and value=="On":
            require(self.owner and not self.testing and not self.cancelled,"Freigabe gesperrt.")
            self.check()
            require(self.idle(),"Sperrzustand vor Ladebeginn verloren.")
            require(self.read("set_current")==self.applied and
                    (not self.rule["phase"] or self.read("set_phase")==self.phase),"Sollwerte vor Start geändert.")
        generation=self.release_generation
        entity=self.ids[key]
        domain=entity.split(".")[0]
        service,field=("set_value","value") if domain=="number" else ("select_option","option")
        try:
            async with asyncio.timeout(self.opts["phase" if key=="set_phase" else "command"]):
                await self.hass.services.async_call(domain,service,{"entity_id":entity,field:value},blocking=True)
                while self.read(key)!=value or (key=="enable" and value=="Off" and not self.idle()):
                    if key=="enable" and value=="On" and self.cancelled:
                        raise ValueError("Freigabe abgebrochen.")
                    self.heartbeat=self.clock()
                    await self.sleep(.25)
        except TimeoutError as exc:
            observed=getattr(self.hass.states.get(entity),"state","unbekannt")
            raise TimeoutError(f"{entity} · Soll {value} · Ist {observed}. Keine Bestätigung. Wallbox direkt prüfen.") from exc
        if key=="enable":
            self.owns_release=value=="On" and generation==self.release_generation
            require(value!="On" or self.owns_release,"Manuelle Änderung während der Freigabe")
        label=self.hass.states.get(entity).attributes.get("friendly_name") or {"enable":"Ladefreigabe","set_phase":"Phasenmodus","set_current":"Stromvorgabe"}[key]
        self.central("command",category="command",subject=self.rule["name"]+" · "+entity,expected=value,actual=self.read(key))
        self.event(f"{label} ({entity}) · Soll {value} · Ist {self.read(key)}")

        self.log=self.log[-19:]
        label={"enable":"Ladefreigabe","set_phase":"Phasenmodus","set_current":"Ladestrom"}.get(key,key)
        self.log.append(f"{label} · {entity} · Soll {value} · Ist {self.read(key)}")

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

    def live_runtime(self):
        states=self.entry["rule_tracker"].states
        if self.running and self.owns_release and self.rule["tariff"]["enabled"]:
            return {**states,"active_tariff_rule":self.rid}
        return states

    async def preview(self):
        data={**self.entry["stored_data"],"app_config":self.saved[1]}
        result=await self.calculate(self.hass,data,self.rule,self.live_runtime(),live_only=True)
        self.check()
        if not result["ready"]:
            problems=[c for c in result["checks"] if c["status"]!="ready"]
            if self.running:
                problems=[c for c in problems if c["label"]!="Folgeregel"]
            if problems:
                raise RuleUnavailable(" · ".join(c["label"]+": "+c["detail"] for c in problems))
        return result

    def sequence(self):
        if self.button:
            self.validate_button()
        return sequence(self.rule,self.button)

    async def action(self,payload,user):
        op=payload["op"]
        if op not in ("status","history","logs","frontend_error","stop"):
            require(self.entry.get("charging_ready",True) and not self.entry.get("shutting_down"),"Ladesteuerung noch nicht bereit.")
        if op=="frontend_error":
            route=payload.get("route","")
            require(isinstance(route,str) and route.startswith("/api/ha_energy_manager/") and len(route)<100,"Ungültige Route")
            self.db.incident("Frontend "+route,"Frontend · Anfrage fehlgeschlagen · "+route,"ERROR")
            return True
        if op=="note":
            rows=await self.db.flush("SELECT data FROM charges WHERE id=?",(payload["id"],))
            require(rows,"Eintrag fehlt")
            item=json.loads(rows[0][0])
            require(item.get("end"),"Vorgang läuft noch")
            item["note"]=str(payload["note"])[:1000]
            self.db.save(item)
            self.db.event("Historie ergänzt",sid=item["id"])
            await self.db.flush()
            return True
        if op in ("history","logs"):return await self.db.page(payload)
        if op=="unpause":
            async with self.lock:
                require(not self.owner,"Ladevorgang läuft")
                self.pause=""
                await self.persist()
                self.event("Automatik manuell entsperrt")
                self.notify()
                return self.state()
        if op=="preferences":
            from .journal import LIMITS
            changes=payload.get("values",{})
            for k,v in changes.items():
                require(k in LIMITS and type(v) is int and LIMITS[k][0]<=v<=LIMITS[k][1],"Ungültiger Einstellwert")
            if changes:
                self.opts.update(changes)
                await self.persist()
                self.db.last_clean=0
                self.event("Überwachung geändert · "+str(changes))
            return self.opts
        if op=="status":return self.state()
        if op=="cancel":
            if getattr(self,"rid",None)==payload.get("id") and not self.owner and (self.testing or self.ticket or self.lock.locked()):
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
                    rule["pv"]["dynamic_phase"]=False
                    require_setpoint(rule,{point["id"]:point_capabilities(point,car,self.hass.states.get)})
                    if self.running:
                        await self.write("enable","Off")
                        self.running=False
                    self.phase=self.point["bindings"]["set_phase"]["mapping"][phase]
                self.rule=rule
                self.event(f"Manuell · {current} A · {phase} · Ziel {target}")
                await self.checkpoint(self.rid)
                self.changed.set()
                return self.state()
        if op=="stop":
            if not self.entry.get("shutting_down"):
                require(payload.get("pause","plug") in ("plug","window","disabled"),"Pausenart prüfen.")
                self.pause=payload.get("pause","plug")
                self.pause_rule=self.owner
                self.pause_point=self.point["id"] if self.owner else None
                self.notify()
                self.resume=None
            self.cancelled=True
            self.ticket=None
            async with self.lock:
                try:
                    await self.persist()
                finally:
                    if self.owner:await self.stop()
                return self.state()
        async with self.lock:

            rid=payload["id"]
            if op=="check":
                require(not self.ticket or self.ticket[3]<=self.clock() or self.ticket[1]==user and self.rid==rid,"Andere Prüfung läuft.")
                point=self.inputs(rid)[2]
                conflict=await self.conflict(point)
                if self.owner:require(self.point["id"]==point["id"],"Anderer Ladepunkt aktiv.")
                if conflict:
                    if payload.get("conflict")!=conflict or payload.get("choice") not in ("resume","stop"):
                        return {"conflict":conflict}
                    prior=self.owner
                    self.pause="disabled"
                    self.resume=None
                    await self.persist()
                    if prior:
                        await self.stop("Unterbrochen")
                    if payload["choice"]=="stop":return {"stopped":True}
                    self.interrupted=(prior,deepcopy(self.inputs(prior)) if prior else None)
                    self.event("Hardwareprüfung · unterbrochen · "+conflict["name"])
                else:self.interrupted=None
                self.ticket=None
                self.log=[]
                self.prepare(rid,testing=True)
                result=await self.preview()
                self.ticket=("test",user,uuid4().hex,self.clock()+300)
                return {**self.state(),"token":self.ticket[2],"checks":list({c["label"]:c for c in result["checks"]}.values()),"sequence":self.sequence(),"live":result["live"]}
            ticket=self.ticket
            require(ticket and ticket[:3]==(op,user,payload.get("token")) and ticket[3]>self.clock()
                    and rid==self.rid and payload.get("confirm") is True,"Prüfung erneut starten.")
            self.ticket=None
            state=self.check()
            require(not state["charging"] and state["active_phases"]==0 and state["readings"]["power"]["value"]==0,
                    "Es fließt bereits Strom. Test abgebrochen.")
            await self.preview()
            if op=="test":
                require(payload.get("exclusive") is True,"Andere Steuerungen zuerst deaktivieren.")
                require(self.idle() or self.idle("Neutral"),"Manuelle Freigabe geschützt")
                self.original={k:self.read(k) for k in ("set_phase","set_current") if k in self.ids}
                self.approvals.pop(rid,None)
                self.fingerprints.pop(rid,None)
                await self.persist()
                self.testing=True
                try:
                    try:
                        await self.write("enable","Off")
                        if self.dynamic():
                            for mode in ("Force_1","Force_3"):
                                self.check()
                                await self.write("set_phase",mode)
                        await self.settings(self.rule["current_a"])
                    finally:
                        await self.restore()
                    self.check()
                    self.ticket=("release",user,uuid4().hex,self.clock()+300)
                    return {**self.state(),"token":self.ticket[2],"sequence":self.sequence()}
                finally:
                    self.testing=False
            require(op=="release" and self.idle(),"Erneute Prüfung erforderlich.")
            self.verify_target()
            self.check()
            self.approvals[rid]=deepcopy(self.saved)
            self.fingerprints[rid]=self.signature(self.saved)
            await self.persist()
            self.message="Hardwarefreigabe gültig"
            self.event(self.message+" · "+self.rule["name"])
            self.notify()
            if self.interrupted:
                prior,snapshot=self.interrupted
                self.interrupted=None
                if prior:
                    require(self.inputs(prior)==snapshot,"Ursprüngliche Regel geändert · manuell prüfen.")
                    await self.transfer(prior,"resume")
                    self.start_monitor()
                self.pause=""
                await self.persist()
            return self.state()

    async def stop(self,status="Gestoppt"):
        self.cancelled=True
        if not self.owns_release and (self.running or not self.idle() and not self.idle("Neutral")):
            self.pause="plug"
            self.pause_point=self.point["id"]
            await self.persist()
            self.finish("Manuelle Freigabe geschützt")
            self.owner=None
            await self.end_monitor()
            self.running=self.confirmed=False
            self.message="Manuelle Freigabe geschützt"
            await self.checkpoint()
            self.notify()
            return
        try:
            await self.restore()
        except Exception as exc:
            self.approvals.clear()
            self.fingerprints.clear()
            self.central("stopped","fatal",cause=self.failure_id,subject=self.rule["name"]+" · "+self.rid,expected="Wallbox gesperrt, 0 W",actual=str(exc) or type(exc).__name__)
            self.event("Stopp nicht bestätigt · "+str(exc),"FATAL",getattr(self,"cause",""))
            await self.persist()
            self.message=f"STOPP NICHT BESTÄTIGT · Wallbox direkt prüfen! {exc}"
            raise ValueError(self.message) from exc
        self.central("stopped","fatal",cause=self.failure_id,subject=self.rule["name"]+" · "+self.rid,resolved=True)
        self.failure_id=None
        self.running=False
        self.confirmed=False
        if not self.entry.get("shutting_down"):self.finish(status)
        self.owner=None
        await self.end_monitor()
        self.notify()
        self.rule=deepcopy(self.saved[0])
        if not self.entry.get("shutting_down"):await self.checkpoint()
        self.message="Beendet · Sperre bestätigt"
        self.overrides={}

    async def trigger(self,rid,enabled,domain):
        """Re-use a tested revision only in the same HA runtime."""
        require(self.entry.get("charging_ready",True) and not self.entry.get("shutting_down"),"Ladesteuerung noch nicht bereit.")
        if not enabled and self.owner==rid:
            await self.action({"op":"stop"},None)
            return
        async with self.lock:
            if not enabled or self.owner==rid:return
            require(not self.owner or not self.cancelled,"Stopp läuft.")
            await self.transfer(rid,domain)
            self.pause=""
            await self.persist()
            self.start_monitor()

    async def transfer(self,rid,domain=None):
        require(not self.ticket and not self.testing,"Hardwareprüfung läuft.")
        require(self.approved(rid),"Regel erneut prüfen und freigeben.")
        approved=self.inputs(rid)
        if domain in (None,"automatic","fallback"):
            require(self.automatic(approved[0]),"Automatik deaktiviert.")
        if domain and domain!="fallback":
            require(domain in ("automatic","resume") or approved[0]["ha_control"] in (domain,"both"),"Bedienung deaktiviert.")
            if self.owner:
                require(approved[2]==self.point and (approved[0]["priority"] or 99999)<(self.rule["priority"] or 99999),
                        "Ladepunkt durch gleich oder höher priorisierte Regel belegt.")
        if not self.owner:
            self.cancelled=False
        candidate=type(self)(self.hass,self.entry)
        candidate.approvals=self.approvals
        before=self.owner
        try:
            candidate.prepare(rid)
            preview=await candidate.preview()
            live=preview["live"]
            if live["status"]!="eligible" and domain in (None,"automatic","fallback"):
                self.decision(candidate.rule,"Wechsel möglich",live["reason"])
                return False
            require(live["status"]=="eligible","Neue Regel ist derzeit nicht ladebereit.")
            current,phase=(candidate.pv_setting(live["pv_options"]) if candidate.rule["pv"]["enabled"]
                           else (candidate.rule["current_a"],candidate.phase))
        except ValueError as exc:
            if domain not in (None,"automatic","fallback"):raise
            self.decision(approved[0],"Wechsel möglich",str(exc),True)
            return False
        require(not self.cancelled and not self.entry.get("shutting_down")
                and (not self.running or self.owns_release),"Wechsel abgebrochen.")
        seamless=(before and self.running and self.confirmed and self.owns_release
                  and candidate.ids==self.ids and self.phase==phase and self.applied==current
                  and self.read("enable")=="On" and self.read("allowed")=="on"
                  and self.read("set_current")==current and (not phase or self.read("set_phase")==phase))
        if not seamless:
            if before:
                await self.restore()
                self.running=self.confirmed=False
                require(not self.cancelled,"Wechsel abgebrochen.")
            await candidate.prepare_idle()
            require(candidate.idle(),"Ladepunkt nicht sicher gesperrt.")
            candidate.check()
            require(not self.cancelled,"Wechsel abgebrochen.")
            self.finish("Gestoppt")
            self.original={k:candidate.read(k) for k in ("set_phase","set_current") if k in candidate.ids}
        elif self.record:
            self.event("Regelwechsel ohne Unterbrechung · "+candidate.rule["name"])
            self.record.update(name=candidate.rule["name"],target=candidate.rule["conditions"].get("soc"))
        for key in ("saved","rid","rule","point","device","ids","phase","button"):
            setattr(self,key,getattr(candidate,key))
        if seamless:self.phase=phase
        self.follow_from=before if domain is None else None
        self.approvals[rid]=candidate.saved
        self.overrides={}
        await self.checkpoint(rid)
        self.source=domain or "Folgeregel"
        self.owner=rid
        self.log=self.log[-19:]
        self.log.append("Regelwechsel · "+self.rule["name"])
        self.notify()
        return True

    def validate_button(self):
        car=self.saved[3]
        require(self.button.startswith("button.") and getattr(self.hass.states.get(self.button),"state","unavailable")!="unavailable",
                "Renault: verfügbaren Startbutton zuordnen.")
        entry=self.registry().async_get(self.button)
        require(entry and entry.device_id and entry.device_id in (car.get("ha_device_ids") or [car.get("ha_device_id")])
                and entry.platform=="renault" and str(getattr(entry,"translation_key",None) or "").lower() in ("start_charge","start_charging","charge_start")
                or entry and entry.device_id and entry.device_id in car.get("ha_device_ids",[]) and entry.platform=="renault"
                and self.button.endswith(("_ladevorgang_starten","_start_charge","_start_charging")),
                "Renault-Startaktion und Fahrzeugzuordnung prüfen.")

    def monitor_current(self, values, current, now):
        for i in range(1,4):
            key=f"current_l{i}"
            reading=values[key]
            if reading["quality"]!="valid":
                self.deviations.pop(key,None)
                continue
            actual=reading["value"]
            delta=round((actual-current)*1000,6)
            high=delta>0
            limit=self.opts.get("high_ma" if high else "low_ma",500)
            direction=1 if high else -1
            old=self.deviations.get(key)
            # Unused phases and vehicle throttling must never trigger a low-current stop.
            visible=(high or actual*1000>=self.opts.get("milliamps",500)) and abs(delta)*100>limit*self.opts.get("log_pct",50)
            if not high and self.running and not self.confirmed:visible=False
            if (self.running and now-getattr(self,"adjusted_at",float("-inf"))<min(3,self.opts.get("hold",60))
                    and abs(actual-self.adjusted_from)*1000<=limit and not old):
                visible=False
            if old and (not visible or old[0]!=direction):
                self.event(f"Behoben · {self.ids[key]} · {actual:g} A",cause=old[3])
                self.deviations.pop(key)
                old=None
            if not visible:continue
            outside=abs(delta)>limit
            since=old[2] if old and old[1]==outside else now
            cause=old[3] if old else ""
            hold=self.opts.get("hold",60)
            detail=(f"L{i} · {self.ids[key]} · Ist {actual:g} A · Soll {current:g} A · "
                    f"Grenze {current+direction*limit/1000:g} A · außerhalb um {max(0,abs(delta)-limit)/1000:g} A")
            if not old or old[1]!=outside:
                cause=self.event(detail+f" · 0/{hold} s · weiter überwachen","WARNING" if outside else "INFO",cause)
                self.deviations[key]=(direction,outside,since,cause)
            if outside and high and now-since>=hold:
                error=ValueError(detail+f" · {int(now-since)}/{hold} s · Stopp")
                error.cause=cause
                raise error

    def reset_attempt(self):
        self.deviations={}
        self.adjusted_at=float("-inf")
        self.attempt=0
        self.good_since=self.bad_since=None
        self.retry_event=""
        self.cloud_warned=False
        self.release_at=None

    async def request_start(self):
        self.validate_button()
        self.attempt+=1
        self.started=self.clock()
        if self.record:
            self.record["attempt"]=self.attempt
            self.record["attempt_at"]=self.wall_time()
            await self.checkpoint(self.rid)
        require(self.owns_release and not self.cancelled and self.owner and self.running and not self.testing and self.read("allowed")=="on"
                and self.read("enable")=="On" and self.check()["connected"],"Startfreigabe verloren")
        self.event(f"Renault-Startversuch {self.attempt}/2 · {self.button}")
        try:
            async with asyncio.timeout(self.opts["command"]):
                await self.hass.services.async_call("button","press",{"entity_id":self.button},blocking=False)
        except Exception as exc:
            self.event(f"Renault-Start nicht quittiert · {exc}","WARNING")
        self.started=self.clock()

    def start_monitor(self):
        # Called under the controller lock. A rule transfer reuses the same loop.
        if self.task is None or self.task.done():
            self.task=self.hass.async_create_background_task(
                self.monitor(), "Energy Manager charging monitor", eager_start=False
            )

    async def end_monitor(self):
        # The caller owns the lock, so another monitor cannot be issuing a command.
        task,self.task=self.task,None
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)

    async def monitor(self):
        task=asyncio.current_task()
        while self.task is task and self.owner:
            self.heartbeat=self.clock()
            self.changed.clear()
            async with self.lock:
                if self.task is not task or not self.owner:return
                try:
                    if self.running and not self.owns_release:
                        await self.stop("Manuell unterbrochen")
                        return
                    physical=point_state(self.point,self.hass.states.get)
                    if physical["connected"] is False and not physical["conflict"]:
                        self.event("Fahrzeug getrennt")
                        await self.stop("Abgebrochen")
                        return
                    if self.running and not physical["fault"] and not physical["conflict"]:
                        values=physical["readings"]
                        missing=[self.ids[k] for k in ("power","status","allowed","current_l1","current_l2","current_l3") if values[k]["quality"]!="valid"]
                        if missing:
                            self.monitor_current(values,self.applied,self.clock())
                            if self.missing_since is None:
                                self.missing_since=self.clock()
                                self.missing_event=self.event("Rückmeldung fehlt · "+", ".join(missing),"WARNING")
                            if self.clock()-self.missing_since<self.opts["missing"]:
                                result=await self.calculate(self.hass,self.entry["stored_data"],self.rule,
                                                            self.live_runtime(),live_only=True)
                                if (not self.inputs(self.rid)[0]["enabled"] or result["live"]["window_status"]!="eligible"
                                        or result["live"]["reason"]=="Ladeziel erreicht"):
                                    await self.stop("Beendet")
                                    return
                                await self.sleep(1)
                                continue
                            error=ValueError("Messwertausfall · "+", ".join(missing))
                            error.cause=self.missing_event
                            raise error
                        elif self.missing_since is not None:
                            self.event("Behoben · Messwerte verfügbar",cause=self.missing_event)
                            self.missing_since=None
                    current_rule=self.inputs(self.rid)[0]
                    if not current_rule["enabled"]:
                        await self.stop("Deaktiviert")
                        return
                    result=await self.preview()
                    live=result["live"]
                    if (self.automatic(self.rule) and live["reason"]!="Ladeziel erreicht" and not self.cancelled
                            and (result.get("follow_up") or {}).get("would_follow")):
                        try:
                            self.verify_target()
                        except ValueError as exc:
                            self.decision(self.rule,"Folgeregel bereit",str(exc),True)
                        else:
                            if await self.transfer(self.rule["follow_up"]["rule_id"]):
                                continue
                    self.message=live["reason"]
                    if not self.running:
                        require(self.idle(),"Ladesperre unerwartet aufgehoben.")
                    if not self.automatic(self.rule) and self.running and live["reason"] not in ("Ladeziel erreicht","Außerhalb des Zeitfensters") and live["status"]=="outside":
                        live={**live,"status":"eligible"}
                    if live["status"]!="eligible":
                        if self.running and self.automatic(self.rule) and live["reason"]!="Ladeziel erreicht":
                            for rid,inputs in sorted(self.approvals.items(),key=lambda x:x[1][0]["priority"] or 101):
                                if rid==self.owner or inputs[2]!=self.point or not self.automatic(inputs[0]):continue
                                if await self.transfer(rid,"fallback"):break
                            else:rid=None
                            if rid is not None:continue
                        self.event("Beendet · "+self.message)
                        await self.stop("Erfolgreich" if self.message=="Ladeziel erreicht" else "Beendet")
                        return
                    else:
                        current=self.rule["current_a"]
                        phase=self.phase
                        if self.running and not self.automatic(self.rule):
                            current=self.applied
                        elif self.rule["pv"]["enabled"]:
                            current,phase=self.pv_setting(live["pv_options"])
                        if self.running:
                            require(not self.rule["phase"] or self.read("set_phase")==self.phase,f"Phasenmodus extern geändert. Soll {self.phase} · Ist {self.read('set_phase')}")
                            require(self.read("enable")=="On" and self.read("set_current")==self.applied,
                                    f"Externe Änderung festgestellt. Soll On, {self.applied} A · Ist {self.read('enable')}, {self.read('set_current')} A")
                            if phase!=self.phase and self.db and self.last_phase and self.clock()-self.last_phase<self.opts["interval"]:
                                await self.write("enable","Off")
                                self.running=False
                                continue
                            if self.confirmed and phase==self.phase and current!=self.applied:
                                previous=self.applied
                                await self.write("set_current",current)
                                self.applied=current
                                self.adjusted_from=previous
                                self.adjusted_at=self.clock()
                                # Preserve a persistent high-current violation across setpoint changes.
                                self.deviations={k:v for k,v in self.deviations.items() if v[0]>0}
                                if self.record:
                                    self.record["applied"]=current
                                    await self.checkpoint(self.rid)
                            elif current!=self.applied or phase!=self.phase:
                                await self.write("enable","Off")
                                self.running=False
                        if not self.running:
                            if phase!=self.phase and self.db and self.last_phase and self.clock()-self.last_phase<self.opts["interval"]:
                                await self.sleep(min(2,self.opts["interval"]-(self.clock()-self.last_phase)))
                                continue
                            if self.db and not self.record:
                                self.record=dict(id=uuid4().hex,name=self.rule["name"],vehicle_id=self.saved[3]["id"],car=self.saved[3]["name"],point=self.point["name"],
                                    start=self.wall_time(),status="Startet",events=[],samples=[],source=self.source,current=current,target=self.rule["conditions"].get("soc"))
                                self.event(self.source+" · "+live["reason"])
                                if self.rule["tariff"]["enabled"]:
                                    tariff=result["forecast"]["current"]["import"]
                                    self.event(f"Tarif {tariff.get('name','')} · {tariff.get('price_eur_kwh')} €/kWh")
                                if self.rule["pv"]["enabled"]:self.event(f"PV-Budget {live['pv_w']} W")
                                if self.rule["start_time"] or self.rule["end_time"]:self.event(f"Zeitfenster {self.rule['start_time']} – {self.rule['end_time']}")
                                self.sample()
                            if phase!=self.phase:self.last_phase=self.clock()
                            self.phase=phase
                            await self.settings(current)
                            latest=await self.preview()
                            if latest["live"]["status"]!="eligible":
                                await self.stop("Bedingung geändert")
                                return
                            if self.rule["pv"]["enabled"] and (current,phase)!=self.pv_setting(latest["live"]["pv_options"]):
                                await self.sleep(.25)
                                continue
                            self.applied=current
                            if self.record:
                                self.record.update(applied=current,mode=phase)
                                await self.checkpoint(self.rid)
                            self.confirmed=False
                            self.reset_attempt()
                            if self.record:self.record["attempt"]=0
                            await self.write("enable","On")
                            self.running=True
                            self.applied=current
                            self.started=self.clock()
                            self.deviations.clear()
                        state=self.check()
                        self.monitor_current(state["readings"],current,self.clock())
                        expected={"Force_1":1,"Force_3":3}.get(self.phase)
                        now=self.clock()
                        values=state["readings"]
                        allowed=values["allowed"]["value"]=="yes"
                        power=values["power"]["value"]
                        amps=[values[f"current_l{i}"]["value"] for i in range(1,4)]
                        active=sum(a*1000>=self.opts.get("milliamps",500) for a in amps)
                        ok=allowed and power>=self.opts.get("watts",300) and active in ([expected] if expected else [1,3])
                        self.sample()
                        if not self.confirmed and self.release_at is None:
                            if not allowed:
                                require(now-self.started<self.opts.get("release",60),f"Wallboxfreigabe nicht bestätigt · Soll on · Ist {self.read('allowed')}")
                                await self.sleep(.2)
                                continue
                            self.release_at=self.started=now
                            self.event("Wallboxfreigabe bestätigt")
                        require(allowed,"Wallboxfreigabe verloren")
                        if self.button and not self.attempt and not self.confirmed and not ok and active==0 and power<self.opts.get("watts",300):
                            await self.request_start()
                            continue
                        if ok:
                            self.bad_since=None
                            self.good_since=self.good_since or now
                            if not self.confirmed and now-self.good_since>=self.opts.get("stable",10):
                                self.confirmed=True
                                if self.record:
                                    self.record.setdefault("began",self.wall_time())
                                    self.record["status"]="Lädt"
                                self.central("failure","error",subject=self.rule["name"]+" · "+self.rid,resolved=True)
                                self.decision(self.rule,"Ladebeginn bestätigt",f"{power} W · {amps} A")
                                self.event(("Behoben · " if self.retry_event else "")+"Ladebeginn bestätigt · "+str(power)+" W · "+str(amps)+" A",cause=self.retry_event)
                            if self.confirmed and self.button and not self.cloud_warned and now-self.release_at>=self.opts["cloud"]:
                                self.cloud_warned=True
                                sensor=self.saved[3]["bindings"].get("charging",{}).get("entity_id")
                                if sensor and getattr(self.hass.states.get(sensor),"state",None)!="on":
                                    self.event("Fahrzeugmeldung weicht vom Energiefluss ab","WARNING")
                        else:
                            self.good_since=None
                            self.bad_since=self.bad_since or now
                        if not self.confirmed and now-self.started>=self.opts["start"]:
                            if self.button and self.attempt==1 and not ok and active==0 and power<self.opts.get("watts",300):
                                self.retry_event=self.event("Erster Ladeversuch ohne Energiefluss","WARNING")
                                await self.request_start()
                                continue
                            if not ok:
                                raise ValueError(f"Ladestart nicht bestätigt · Soll ≥ {self.opts.get('watts',300)} W, {expected or '1/3'} Phasen · Ist Versuch {self.attempt} · {power} W · {amps} A")
                        if self.confirmed and not ok and now-self.bad_since>=self.opts.get("drop",30):
                            raise ValueError("Ladung nicht bestätigt · "+", ".join(f"{self.ids[k]}={self.read(k)}" for k in ("allowed","status","power","current_l1","current_l2","current_l3")))
                except Exception as exc:
                    if self.cancelled and not self.owner:return
                    self.failure_id=self.central("failure","error",subject=self.rule["name"]+" · "+self.rid,expected="Ladung gemäß Regel",actual=str(exc) or type(exc).__name__)
                    self.cause=self.event(str(exc),"ERROR",getattr(exc,"cause",getattr(self,"retry_event","")))
                    if not isinstance(exc,RuleUnavailable):
                        self.approvals.pop(self.rid,None)
                        self.fingerprints.pop(self.rid,None)
                        self.event("Regel gesperrt · Stopp angefordert","WARNING",self.cause)
                    try:
                        await self.stop("Fehler")
                        await self.persist()
                    except Exception:return
                    self.message=f"Gestoppt · {exc or 'Keine Rückmeldung der Wallbox'}"
                    return
            try:
                await self.wait_change()
            except TimeoutError:
                pass
