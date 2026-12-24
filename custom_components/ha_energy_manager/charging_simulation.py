"""Read-only, deterministic charge trace and SOC-limited model. No HA commands."""
from datetime import datetime, timedelta
from math import isfinite

def simulate(rule, point, vehicle, physical, checks, live, windows, power_kw, soc_reading):
    soc=soc_reading.get("value") if soc_reading.get("quality")=="valid" else None
    target=rule["conditions"].get("soc")
    capacity=(vehicle or {}).get("capacity_kwh")
    efficiency=(vehicle or {}).get("efficiency") or 90
    trace=[{"label":"Regel angefordert","status":"ready","detail":rule["name"] or "Unbenannte Regel"}]
    bad=[c for c in checks if c["status"]!="ready"]
    trace += [{"label":c["label"],"status":"blocked","detail":c["detail"],"entity_id":c.get("entity_id"),"solution":c.get("solution")} for c in bad]
    readings={}
    for role in ("status","connected","power","allowed","set_current","set_phase","current_l1","current_l2","current_l3"):
        r=physical.get("readings",{}).get(role,{})
        if r.get("entity_id"): readings[role]={k:r.get(k) for k in ("entity_id","value","quality")}
    if soc_reading.get("entity_id"):readings["soc"]={k:soc_reading.get(k) for k in ("entity_id","value","quality")}
    connected=physical.get("connected") is True
    trace.append({"label":"Fahrzeug verbunden","status":"ready" if connected else "blocked","detail":"Verbunden" if connected else "Nicht verbunden oder nicht eindeutig; keine Freigabe."})
    trace.append({"label":"Regelbedingungen","status":"ready" if live[0]=="eligible" else "waiting","detail":live[1]})
    permitted=not bad and connected and live[0]=="eligible"
    if permitted:
        if rule["phase"]:trace.append({"label":"Phasenmodus anfordern","status":"planned","detail":rule["phase"]+" · Rückmeldung erforderlich","entity_id":(point or {}).get("bindings",{}).get("set_phase",{}).get("entity_id")})
        trace.append({"label":"Ladestrom einstellen","status":"planned","detail":f'{rule["current_a"]:g} A · Rückmeldung erforderlich',"entity_id":(point or {}).get("bindings",{}).get("set_current",{}).get("entity_id")})
        trace.append({"label":"Laden freigeben","status":"planned","detail":"Erst nach bestätigten Sollwerten und Sicherheitsprüfung.","entity_id":(point or {}).get("bindings",{}).get("enable",{}).get("entity_id")})
        trace.append({"label":"Laden beenden","status":"planned","detail":f"Bei {target:g} % oder manueller Stopp" if target is not None else "Bei Regelende, Fahrzeugende oder manuellem Stopp"})
    else:trace.append({"label":"Keine sofortige Ladefreigabe","status":"blocked","detail":"Fehler beheben bzw. auf erfüllte Bedingungen warten."})
    estimate=None
    modeled=[]
    if not bad and connected and not rule["pv"]["enabled"] and all(isinstance(v,(int,float)) and isfinite(v) for v in (soc,target,capacity,power_kw,efficiency)) and power_kw>0 and capacity>0 and 0<efficiency<=100:
        remaining=max(0,(target-soc)*capacity/100/(efficiency/100))
        required=remaining
        start=None
        finish=None
        for w in windows:
            l,r=(datetime.fromisoformat(w[k]) for k in ("start","end"))
            available=w["status"]=="eligible" or w["status"]=="conditional" and w["reason"]=="Fahrzeug-SoC · Prüfung erforderlich"
            if available and remaining>1e-8:
                start=start or l
                duration=min((r-l).total_seconds(),remaining/power_kw*3600)
                end=l+timedelta(seconds=duration)
                modeled.append({**w,"status":"eligible","end":end.isoformat(),"reason":"Modellierte Ladung bis Ziel-SoC"})
                remaining=max(0,remaining-duration/3600*power_kw)
                if remaining<=1e-8:finish=end
                if end<r:modeled.append({**w,"start":end.isoformat(),"status":"outside","reason":"Ziel-SoC im Modell erreicht"})
            else:modeled.append({**w,"status":"outside","reason":"Ziel-SoC im Modell erreicht"} if remaining<=1e-8 else w)
        estimate={"start":start.isoformat() if start else None,"finish":finish.isoformat() if finish else None,"energy_kwh":round(required,2),"duration_min":round(required/power_kw*60),"soc":soc,"target":target,"efficiency":efficiency,"capacity_kwh":capacity}
    return {"trace":trace,"readings":readings,"estimate":estimate,"windows":modeled or windows,"mode":"simulation","permitted":permitted}
