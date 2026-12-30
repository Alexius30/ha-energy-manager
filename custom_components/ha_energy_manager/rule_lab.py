"""Offline scenario runner. Only data enters the private event loop."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

if __package__:
    from .charging_rules import preview_rule, update_rules
    from .rule_conditions import pv_transition
    from .journal import DEFAULTS
else:
    from charging_rules import preview_rule, update_rules
    from rule_conditions import pv_transition
    from journal import DEFAULTS


class Memory:
    value = None

    async def async_save(self, value):
        self.value = deepcopy(value)

    async def async_load(self):
        return deepcopy(self.value)


def virtual_controller(base):
    class VirtualController(base):
        def wall_time(self):
            return self.hass.when.timestamp()

        def clock(self):
            return self.hass.elapsed

        def registry(self):
            return self.hass

        async def calculate(self, hass, data, rule, runtime, **kwargs):
            result = hass.preview(rule,runtime)
            hass.log("Regelprüfung", rule["name"], result["live"]["reason"])
            return result

        async def wait_change(self):
            await self.hass.pause()

        async def sleep(self, seconds):
            if seconds:
                await self.hass.pause()
            else:
                await asyncio.sleep(0)

        def sample(self, finish=False):
            # No production accounting, SQLite or history in this runtime.
            pass

    return VirtualController


class Lab:
    def __init__(self, base, config, rules, selected, attrs, zone, when, settings, steps):
        self.config, self.rules, self.rule = config, rules, selected
        self.zone, self.when, self.steps = zone, when, steps
        self.end=None
        self.elapsed = 1
        self.Controller = virtual_controller(base)
        self.states = {}
        self.services = self
        self.settings = {**DEFAULTS, **settings}
        self.entry = dict(stored_data=dict(app_config=config,charging_rules=dict(rules=rules)),
                          journal=self,session_store=Memory(),approval_store=Memory(),
                          rule_tracker=SimpleNamespace(states={}))
        self.gate = asyncio.Event()
        self.paused = False
        self.commands = []
        self.delay_release=False
        self.sun = 0
        self.runtime = {}
        ev = config["ev"]
        self.point = next(p for p in ev["charge_points"] if p["id"]==selected["charge_point_id"] and p["enabled"])
        vid = self.point.get("selected_vehicle_id") or self.point.get("default_vehicle_id")
        self.car = next(v for v in ev["vehicles"] if v["id"]==vid and v["enabled"])
        self.ids = {k:b.get("entity_id") for k,b in self.point["bindings"].items()}
        self.vehicle = {k:b.get("entity_id") for k,b in self.car["bindings"].items()}
        self.attrs = attrs
        self.log("Simulierte Regeln",*[r["name"] for r in rules])
        self.log("Modell", self.point["name"], self.car["name"], "230 V je Phase · virtuelle Hardwarefreigabe")
        for role,value in dict(enable="Off",allowed="off",status="Idle",connected="off",
                               available="on",error="off",set_phase="Auto",set_current=selected["current_a"],
                               power=0,current_l1=0,current_l2=0,current_l3=0).items():
            self.set(self.ids.get(role),value)
        self.target = selected["conditions"].get("soc")
        self.soc = max(0,(self.target or 80)-11)
        for role,value in dict(soc=self.soc,charging="off",start_charge="unknown",connected="off").items():
            self.set(self.vehicle.get(role),value)
        battery=config.get("battery",{})
        self.set(battery.get("power_entity"),0,"W")
        self.set(battery.get("soc_entity"),60,"%")
        self.set(config.get("price",{}).get("price_entity"),selected["tariff"]["max_price"] or 0,"€/kWh")
        self.solar(0)
        self.c = self.Controller(self,self.entry)
        for rule in rules:
            if rule["enabled"]:
                rid=rule["id"]
                self.c.fingerprints[rid]=self.c.signature(self.c.inputs(rid))
        self.runtime=self.entry["rule_tracker"].states

    def log(self,*parts):
        self.steps.append([self.when.astimezone(ZoneInfo(self.zone)).isoformat(), *map(str,parts)])

    def event(self,msg,level,*args):
        self.log(level,msg)
        return str(len(self.steps))

    def save(self,record):
        pass

    async def flush(self,*args):
        return []

    def async_get(self,entity):
        if entity==self.vehicle.get("start_charge"):
            return SimpleNamespace(device_id=(self.car.get("ha_device_ids") or [self.car.get("ha_device_id")])[0],
                                   platform="renault",translation_key="start_charge")
        return SimpleNamespace(device_id="virtual-go-e")

    def async_create_background_task(self,coro,name,*,eager_start=False):
        return asyncio.create_task(coro,name=name)

    def set(self,entity,value,unit=None):
        if not entity:
            return
        old=self.states.get(entity)
        if old and old.state==str(value):
            return
        attrs=self.attrs.get(entity,{"unit_of_measurement":unit})
        self.log("Sensor",entity,old.state if old else "–","→",value,attrs.get("unit_of_measurement") or "")
        self.states[entity]=SimpleNamespace(state=str(value),attributes=attrs,last_updated=self.when,last_changed=self.when)

    def solar(self,watts):
        self.sun=watts
        for i,p in enumerate(self.config.get("plants",[])):
            self.set(p.get("power_entity"),watts if not i else 0,"W")
        grid=self.config.get("grid",{})
        power=float(self.states[self.ids["power"]].state)
        self.set(grid.get("power_entity"),(power-watts)*(-1 if grid.get("power_sign")=="export_positive" else 1),"W")

    def flow(self,on):
        phase=self.states.get(self.ids.get("set_phase"))
        count=1 if (phase and phase.state=="Force_1") or self.point.get("phases")=="1" else 3
        amps=float(self.states[self.ids["set_current"]].state) if on else 0
        for n in (1,2,3):
            self.set(self.ids.get(f"current_l{n}"),amps if n<=count else 0)
        self.set(self.ids["power"],230*count*amps)
        self.set(self.ids["status"],"Charging" if on else "WaitCar")
        self.set(self.vehicle.get("charging"),"on" if on else "off")
        self.solar(self.sun)

    async def async_call(self,domain,service,data,**kwargs):
        entity=data["entity_id"]
        value=data.get("option",data.get("value"))
        if entity not in self.states:
            raise ValueError("Unbekanntes virtuelles Gerät")
        self.log("Befehl",domain+"."+service,entity,value if value is not None else "Start")
        self.commands.append((entity,value))
        if domain=="button":
            return
        self.set(entity,value)
        if entity==self.ids["enable"]:
            if value!="On" or not self.delay_release:
                self.set(self.ids["allowed"],"on" if value=="On" else "off")
            if value=="Off":
                self.flow(False)

    def preview(self,r,runtime=None):
        return preview_rule(r,self.config,self.states.get,self.zone,self.when,lambda *_:True,
                            self.rules,runtime=runtime if runtime is not None else self.c.live_runtime(),live_only=True)

    async def pause(self):
        self.paused=True
        await self.gate.wait()
        self.gate.clear()
        self.paused=False

    async def tick(self,seconds=0,update=None):
        self.elapsed+=seconds
        self.when+=timedelta(seconds=seconds)
        if update:
            update()
        self.log("Auslöser",f"+{seconds} s","Regelabgleich")
        for r in self.rules:
            if r["pv"]["enabled"]:
                key=r["id"]
                self.runtime[key]=pv_transition(r["pv"],self.sun,self.elapsed,self.runtime.get(key))
                self.log("PV",r["name"],self.runtime[key]["reason"])
        await self.c.reconcile()
        if self.paused:
            self.gate.set()
        for _ in range(24):
            await asyncio.sleep(0)
            task=self.c.task
            if not task or self.paused:
                break
            if task.done():
                await task
                break
        else:
            raise ValueError("Keine stabile Rückmeldung innerhalb des Testschritts")
        self.log("Status",self.c.owner or "frei",self.c.message,
                 "bestätigt" if self.c.confirmed else "läuft" if self.c.running else "gestoppt")

    def expect(self,label,expected,actual):
        self.log("Prüfung",label,f"Soll {expected}",f"Ist {actual}")
        if expected!=actual:
            raise ValueError(f"{label} · Soll {expected} · Ist {actual}")

    async def close(self):
        if self.c.task:
            self.c.task.cancel()
            await asyncio.gather(self.c.task,return_exceptions=True)
            self.log("Testende","Überwachung beendet")

    def meters(self,energy):
        for role,kwh in (("energy_session",energy),("energy_total",70+energy)):
            entity=self.ids.get(role)
            if entity:
                unit=self.attrs.get(entity,{}).get("unit_of_measurement","kWh")
                self.set(entity,kwh*1000 if unit=="Wh" else kwh,unit)

    async def restart(self,kind):
        self.meters(2)
        self.log("HA-Neustart","Geplantes Herunterfahren")
        count=len(self.commands)
        await self.c.shutdown(True)
        keep=self.rule.get("keep_on_restart",False)
        self.expect("Freigabe im Neustart","On" if keep else "Off",self.c.read("enable"))
        if keep:self.expect("Keine Unterbrechung",count,len(self.commands))
        seconds=720 if kind=="Langer Ausfall" else 120
        self.when+=timedelta(seconds=seconds)
        self.elapsed+=seconds
        self.log("HA gestartet",f"Nach {seconds} Sekunden")
        self.meters(2+float(self.c.read("power"))*seconds/3600000)
        if kind=="Ziel beim Neustart":self.set(self.vehicle["soc"],self.target)
        if kind=="Manueller Wechsel":self.meters(.01)
        self.entry={k:v for k,v in self.entry.items() if k not in ("shutting_down","charging_stopped")}
        self.c=self.Controller(self,self.entry)
        self.paused=False
        await self.c.recover()
        await self.tick()
        if kind in ("Langer Ausfall","Manueller Wechsel"):
            self.expect("Keine Übernahme",None,self.c.owner)
            self.expect("Keine Hardwarebefehle",count,len(self.commands))
        elif kind=="Ziel beim Neustart" or self.end and self.when>=self.end:
            self.expect("Ladeende nach Wiederanlauf","Off",self.c.read("enable"))
        else:
            self.expect("Ursprüngliche Regel",self.rule["id"],self.c.owner)
            self.expect("Freigabe nach Wiederanlauf","On",self.c.read("enable"))
            if keep:
                self.expect("Ohne erneute Freigabe",count,len(self.commands))
                self.expect("Überwachung aktiv",True,self.c.confirmed)

    async def scenario(self,kind):
        r=self.rule
        rid=r["id"]
        self.delay_release=kind=="Verzögerte Freigabe"
        await self.c.persist()
        await self.tick()
        self.expect("Ohne Fahrzeug",None,self.c.owner)
        self.set(self.ids["status"],"WaitCar")
        self.set(self.ids.get("connected"),"on")
        if kind=="Verzögerte Fahrzeugmeldung":
            self.set(self.vehicle.get("soc"),"unavailable")
            await self.tick()
            self.expect("Fehlender Ladestand",None,self.c.owner)
            await self.tick(123)
            self.set(self.vehicle.get("soc"),self.soc)
        self.set(self.vehicle.get("connected"),"on")
        if kind=="Manuelle Freigabe":
            self.set(self.ids["enable"],"On")
        if kind=="Neutral":
            self.set(self.ids["enable"],"Neutral")
        if r["pv"]["enabled"]:
            self.solar(6000 if kind=="PV-Stromanpassung" and r["phase"]!="single_phase" else 3900)
            await self.tick()
            await self.tick(60*(r["pv"]["start_min"] or 0))
        else:
            await self.tick()
        if kind=="Zeit- und Tarifgrenze" and self.opening:
            self.expect("Vor Fensterbeginn",None,self.c.owner)
            await self.tick(1)
        if kind=="Prioritäten":
            eligible=[x for x in self.rules if self.c.automatic(x) and self.preview(x)["live"]["status"]=="eligible"]
            if not eligible:
                raise ValueError("Keine ausführbare Automatik im Testfenster")
            rid=min(eligible,key=lambda x:x["priority"])["id"]
            self.log("Priorität","Kandidaten",*[x["name"] for x in eligible])
        if kind=="Manuelle Freigabe":
            self.expect("Manueller Start geschützt",0,len(self.commands))
            self.set(self.ids["allowed"],"on")
            self.flow(True)
            await self.tick(60)
            self.expect("Keine Übernahme",None,self.c.owner)
            self.expect("Keine Steuerbefehle",0,len(self.commands))
            return
        if kind=="Neutral":
            self.expect("Sicher sperren",(self.ids["enable"],"Off"),next(iter(self.commands),None))
        if not r["automatic"]:
            self.expect("Kein Automatikstart",None,self.c.owner)
            if r["ha_control"]:
                await self.c.trigger(rid,True,"switch" if r["ha_control"]=="switch" else "button")
                await self.tick()
            else:
                self.log("Hinweis","Keine manuelle HA-Bedienung konfiguriert")
                return
        if not self.c.owner:
            self.log("Diagnose",self.c.decisions.get(rid),self.c.message)
            raise ValueError(f"Soll Start {r['name']} · Ist {self.c.decisions.get(rid,('',self.c.message))[1]}")
        self.expect("Aktive Regel",rid,self.c.owner)
        self.expect("Wallboxfreigabe","On",self.c.read("enable"))
        if self.delay_release:
            self.expect("Rückmeldung ausstehend","off",self.c.read("allowed"))
            self.expect("Kein voreiliger Renault-Start",0,self.commands.count((self.c.button,None)))
            await self.tick(3,lambda:self.set(self.ids["allowed"],"on"))
        if self.c.button:
            self.expect("Renault-Start nach Freigabe",1,self.commands.count((self.c.button,None)))
        if kind=="Startausfall":
            await self.tick(self.settings["start"]+1)
            if self.c.button:
                await self.tick(self.settings["start"]+1)
                self.expect("Renault-Versuche",2,self.commands.count((self.c.button,None)))
            self.expect("Fehlstart gesperrt","Off",self.c.read("enable"))
            return
        await self.tick(3)
        self.flow(True)
        if kind=="Neutral":
            self.set(self.ids["current_l1"],1)
            await self.tick(1)
            self.flow(True)
        await self.tick(1)
        await self.tick(self.settings["stable"]+1)
        self.expect("Ladefluss bestätigt",True,self.c.confirmed)
        if kind in ("Geplanter Neustart","Ziel beim Neustart","Manueller Wechsel","Langer Ausfall","Tarifende beim Neustart"):
            if kind=="Tarifende beim Neustart":
                await self.tick(max(0,(self.end-self.when).total_seconds()-60))
            await self.restart(kind)
            return
        if kind=="Folgeregel":
            follow=r["follow_up"]
            target=next((x for x in self.rules if x["id"]==follow["rule_id"]),None)
            if not target or not self.c.automatic(target):
                raise ValueError("Soll aktive automatische Folgeregel · Ist nicht verfügbar")
            local=self.when.astimezone(ZoneInfo(self.zone))
            h,m=map(int,follow["time"].split(":"))
            due=local.replace(hour=h,minute=m,second=0,microsecond=0,fold=0)
            if due<=local:due+=timedelta(days=1)
            due=due.astimezone(timezone.utc)
            if self.end and due>self.end:
                raise ValueError("Soll Folgeprüfung im Ladefenster · Ist "+due.isoformat())
            self.set(self.vehicle["soc"],max(0,follow["minimum_soc"]-1))
            await self.tick((due-self.when).total_seconds()-1)
            self.expect("Vor Prüfzeit",rid,self.c.owner)
            await self.tick(1)
            ready=self.preview(target)["live"]["status"]
            if ready=="eligible":
                self.expect("Übernahme zur Prüfzeit",target["id"],self.c.owner)
                await self.tick(1)
                self.expect("Kein Rückwechsel",target["id"],self.c.owner)
            else:
                self.expect("Folgeregel gesperrt",rid if self.preview(r)["live"]["status"]=="eligible" else None,self.c.owner)
                self.expect("Hardwarefreigabe bleibt",True,self.c.approved(rid))
            return
        if kind=="Fensterpause":
            await self.c.action({"op":"stop","pause":"window"},None)
            await self.close()
            self.c=self.Controller(self,self.entry)
            self.paused=False
            await self.c.recover()
            count=len(self.commands)
            await self.tick(1)
            self.expect("Pause nach Neustart","window",self.c.pause)
            self.expect("Kein Neustart im selben Fenster",count,len(self.commands))
            await self.tick(max(0,(self.end-self.when).total_seconds()))
            self.expect("Fenster beendet","",self.c.pause)
            return
        if kind=="PV-Stromanpassung":
            initial=self.c.applied
            count=len(self.commands)
            phases=sum(float(self.c.read("current_l"+str(i)))>0 for i in (1,2,3))
            if initial<=6:
                self.solar(230*phases*(initial+1)+5)
                await self.tick(1)
                self.flow(True)
                await self.tick(4)
            before=self.c.applied
            self.solar(max(0,230*phases*(before-1)+5-1000*r["pv"]["grid_kw"]))
            await self.tick(1)
            self.flow(True)
            await self.tick(4)
            self.expect("Ladestrom reduziert",True,self.c.applied<before)
            self.expect("Nur Stromvorgaben",True,all(k==self.ids["set_current"] for k,_ in self.commands[count:]))
            self.expect("Durchgehend bestätigt",True,self.c.confirmed)
            await self.c.action({"op":"stop"},None)
            return
        if kind=="Neustart":
            await self.close()
            self.log("HA-Neustart","Sitzung aus RAM laden")
            self.c=self.Controller(self,self.entry)
            self.paused=False
            count=len(self.commands)
            await self.c.recover()
            await self.tick(5)
            self.expect("Unklare Freigabe geschützt",None,self.c.owner)
            self.expect("Zusätzliche Befehle",0,len(self.commands)-count)
            return
        if kind=="Zeit- und Tarifgrenze":
            tz=ZoneInfo(self.zone)
            midnight=(self.when.astimezone(tz)+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
            limit=self.end or self.when+timedelta(days=3)
            marks={limit-timedelta(seconds=1)}
            while midnight<limit:
                marks.update(midnight.astimezone(timezone.utc)+timedelta(seconds=i) for i in (-1,0,1))
                midnight+=timedelta(days=1)
            count=len(self.commands)
            for at in sorted(marks):
                if self.when<at<limit:
                    await self.tick((at-self.when).total_seconds())
                    self.expect("Durchgehend laden "+at.astimezone(tz).isoformat(),True,self.c.confirmed)
                    self.expect("Keine Schaltbefehle",count,len(self.commands))
            if self.end is None:
                self.expect("Freigabe nach drei Tagen","On",self.c.read("enable"))
                return
            await self.tick(max(0,(self.end-self.when).total_seconds()))
        elif kind=="Überstrom":
            self.set(self.ids["current_l1"],self.c.applied+self.settings["high_ma"]/1000+0.2)
            await self.tick(1)
            self.expect("Toleranzzeit aktiv",True,self.c.running)
            await self.tick(self.settings["hold"]+1)
        elif kind=="Messausfall":
            self.set(self.ids["current_l2"],"unavailable")
            await self.tick(1)
            await self.tick(self.settings["missing"]+1)
        elif kind=="Phasenwechsel":
            self.expect("Start einphasig","Force_1",self.c.read("set_phase"))
            index=len(self.commands)
            self.log("Grenztest","Künstlicher Überschuss 6.000 W, unabhängig vom Anlagenertrag")
            self.solar(6000)
            await self.tick(self.settings["interval"]+1)
            changes=self.commands[index:]
            self.log("Schaltfolge",changes)
            self.expect("Vor Phasenwechsel gesperrt",(self.ids["enable"],"Off"),changes[0] if changes else None)
            self.expect("Dreiphasig","Force_3",self.c.read("set_phase"))
            self.expect("Wieder freigegeben","On",self.c.read("enable"))
            self.flow(True)
            await self.tick(1)
            await self.tick(self.settings["stable"]+1)
            self.expect("Dreiphasiger Ladefluss",True,self.c.confirmed)
            self.log("Bedienung","Manueller Stopp")
            await self.c.action({"op":"stop"},None)
        elif kind=="PV-Abfall":
            self.solar(0)
            await self.tick(1)
            await self.tick(60*r["pv"]["stop_min"]+1)
        elif kind=="Ladeziel":
            from math import ceil
            capacity=self.car.get("capacity_kwh")
            if not capacity:
                raise ValueError("Soll Batteriekapazität in kWh · Ist nicht konfiguriert")
            efficiency=self.car.get("efficiency") or 90
            self.log("Lademodell",f"{capacity} kWh · Wirkungsgrad {efficiency} %")
            while self.soc < self.target:
                watts=float(self.c.read("power"))
                if not self.c.running or watts<=0:
                    raise ValueError(f"Soll {self.target} % · Ist {self.soc} % · Ladefenster oder Leistung prüfen")
                gain=min(1,self.target-self.soc)
                duration=ceil(gain*capacity*3600000/(efficiency*watts))
                if self.end and self.when+timedelta(seconds=duration)>=self.end:
                    await self.tick((self.end-self.when).total_seconds())
                    raise ValueError(f"Soll {self.target} % · Ist {self.soc} % vor Fensterende · Ladedauer prüfen")
                self.soc+=gain
                await self.tick(duration,lambda:self.set(self.vehicle["soc"],self.soc))
            self.expect("Abschaltgrund","Ladeziel erreicht",self.c.message if self.c.running else
                        "Ladeziel erreicht" if any("Beendet · Ladeziel erreicht" in row for row in self.steps) else self.c.message)
        else:
            self.log("Bedienung","Manueller Stopp")
            await self.c.action({"op":"stop"},None)
            await self.tick(1)
        self.expect("Sperre","Off",self.c.read("enable"))
        if kind in ("Messausfall","Überstrom"):
            self.expect("Hardwarefreigabe entzogen",False,self.c.approved(rid))
        self.expect("Kein Stromfluss",0,float(self.c.read("power")))


def window(rule,price,zone,anchor):
    """Choose a real configured opening within a week, including overnight zones."""
    if __package__:
        from .tariff_engine import resolve_price
        from .rule_conditions import time_allowed, window_context, boundaries
    else:
        from tariff_engine import resolve_price
        from rule_conditions import time_allowed, window_context, boundaries
    profiles=price.get("tariff_profiles",[])
    tariff=rule["tariff"]
    cap=tariff["max_price"]
    base=(cap or 0) if price.get("source")=="ha_entity" else price.get("import_price",0)
    tz=ZoneInfo(zone)
    start=anchor.astimezone(tz).replace(hour=0,minute=0,second=0,microsecond=0).astimezone(timezone.utc)
    context=window_context(rule,price)
    def allowed(t):
        local=t.astimezone(tz)
        profile=None
        if tariff["enabled"]:
            value,key=resolve_price(profiles,local,"import",base)
            ids=tariff["zone_ids"]
            if ids is not None and (key or "base_import") not in ids or cap is not None and value>cap:
                return False
            profile=context(local,key)
        return time_allowed(local,rule["start_time"],rule["end_time"],profile)
    ordered=boundaries(start,start+timedelta(days=8),tz,(rule["start_time"],rule["end_time"]),
                       profiles if tariff["enabled"] else ())
    openings=[t for t in ordered if allowed(t) and not allowed(t-timedelta(seconds=1))]
    at=next(iter(openings),start)
    end=next((t for t in ordered if t>at and not allowed(t)),None)
    return at,bool(openings),end


async def suite(base,config,records,payload,attrs,zone,anchor,settings):
    saved=update_rules(records,{**payload,"action":"save"},instant=anchor,zone=zone)["rules"]
    key=payload["rule"].get("id") or saved[-1]["id"]
    rule=next(r for r in saved if r["id"]==key)
    if not payload["rule"].get("id"):
        rule["id"]="draft"
    rule["enabled"]=True
    rules=[rule]+[r for r in saved if r is not rule and r["enabled"] and
                  r["charge_point_id"]==rule["charge_point_id"] and (payload.get("combined") or
                  rule["follow_up"]["enabled"] and r["id"]==rule["follow_up"]["rule_id"])]
    start,opening,end=window(rule,config.get("price",{}),zone,anchor)
    kinds=["Start und manueller Stopp" if rule["automatic"] or rule["ha_control"] else "Automatik deaktiviert"]
    if rule["automatic"]:
        kinds+=["Neutral","Manuelle Freigabe","Verzögerte Freigabe","Startausfall","Messausfall","Überstrom","Neustart"]
        kinds.append("Geplanter Neustart")
        if rule.get("keep_on_restart"):
            kinds.extend(["Langer Ausfall","Manueller Wechsel"])
            if rule["conditions"].get("soc"):kinds.append("Ziel beim Neustart")
            if end and opening:kinds.append("Tarifende beim Neustart")
        if rule["conditions"].get("soc"):
            kinds.extend(["Ladeziel","Verzögerte Fahrzeugmeldung"])
        if rule["pv"]["enabled"]:
            kinds.append("PV-Abfall")
            if (rule["current_a"] or 0)>6 and not rule["pv"]["dynamic_phase"] and rule["pv"]["grid_kw"]==0:
                kinds.append("PV-Stromanpassung")
            if rule["pv"]["dynamic_phase"] and rule["current_a"] and rule["current_a"]<=10:
                kinds.append("Phasenwechsel")
        if opening or rule["tariff"]["enabled"] and rule["start_time"] and not end:
            kinds.append("Zeit- und Tarifgrenze")
            if end:kinds.append("Fensterpause")
        if rule["follow_up"]["enabled"]:
            kinds.append("Folgeregel")
        if payload.get("combined") and len(rules)>1:
            kinds.append("Prioritäten")
    results=[]
    for kind in kinds:
        steps=[]
        result=dict(name=kind,steps=steps,ok=False)
        results.append(result)
        lab=None
        try:
            active=rules if kind=="Prioritäten" else [rule]
            if rule["follow_up"]["enabled"] and kind!="Prioritäten":
                active=[rule]+[x for x in rules if x["id"]==rule["follow_up"]["rule_id"]]
            before=opening and kind=="Zeit- und Tarifgrenze"
            offset=1+60*(rule["pv"]["start_min"] or 0) if rule["pv"]["enabled"] else 1
            lab=Lab(base,config,active,rule,attrs,zone,start-timedelta(seconds=offset if before else 0),settings,steps)
            lab.opening=opening
            lab.end=end
            await lab.scenario(kind)
            result["ok"]=True
        except Exception as exc:
            detail=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
            if isinstance(exc,(StopIteration,KeyError)) or isinstance(exc.__cause__,StopIteration):
                detail="Soll aktiver Ladepunkt mit Fahrzeug und Sensoren · Ist Zuordnung fehlt: "+str(exc)
            result["reason"]=detail or "Gerät oder Zuordnung fehlt"
            tip={
                "Ladeziel":"Kapazität, Zeitfenster und erreichbare Leistung vergleichen.",
                "Prioritäten":"Prioritäten und gleichzeitig erlaubte Tarifzonen prüfen.",
                "Zeit- und Tarifgrenze":"Start, Ende, Wochentage und Tarifzone vergleichen.",
                "PV-Abfall":"Stoppgrenze, Haltezeit und zulässigen Netzbezug prüfen.",
                "Phasenwechsel":"Freigegebene Phasen und Mindestleistung prüfen.",
                "Verzögerte Fahrzeugmeldung":"SoC-Zuordnung und Aktualisierungszeit kontrollieren.",
            }.get(kind,"Erste abweichende Rückmeldung und Gerätezuordnung prüfen.")
            result["reason"]+=" · "+tip
            steps.append([(lab.when if lab else start).isoformat(),"Abbruch",result["reason"]])
        finally:
            if lab:
                await lab.close()
        issues=[row for row in steps if row[1].upper() in ("WARNING","WARN","ERROR","CRITICAL","FATAL")]
        if issues:
            result["ok"]=False
            result["reason"]=result.get("reason") or " · ".join(issues[0][1:])
            if kind in ("Startausfall","Messausfall","Überstrom","Verzögerte Fahrzeugmeldung","Langer Ausfall","Manueller Wechsel") and not any(row[1]=="Abbruch" for row in steps):
                result["injected"]=True
    return dict(version=1,zone=zone,anchor=anchor.isoformat(),rules=rules,settings={**DEFAULTS,**settings},
                model="Virtuelle go-e · 230 V · Start 11 Prozentpunkte unter Ziel · PV-Test 3900 W · Batterie 0 W",
                tariffs=config.get("price",{}).get("tariff_profiles",[]) if rule["tariff"]["enabled"] else [],
                scope="Ladepunkt" if payload.get("combined") else "Einzelregel",results=results)


def run(base,config,records,payload,attrs,zone,anchor,settings):
    try:
        return asyncio.run(suite(base,config,records,payload,attrs,zone,anchor,settings))
    except (ValueError,TypeError,KeyError) as exc:
        reason="Soll gültiger Entwurf · Ist "+(str(exc) or type(exc).__name__)
        return dict(version=1,zone=zone,anchor=anchor.isoformat(),scope="Vorprüfung",
                    rules=[dict(name="Entwurf")],results=[dict(name="Eingaben",ok=False,
                    reason=reason,steps=[[anchor.isoformat(),"Validierung",reason]])])
