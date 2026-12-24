"""One authoritative setpoint whitelist for editors, simulation and future commands."""
from math import floor, isfinite
try:
    from .ev_state import effective_limits
except ImportError:
    from ev_state import effective_limits

def rated_power_limits_kw(point, vehicle):
    """Configured AC nameplate limits (not a measured power budget)."""
    return [v for v in (point.get("max_power_kw"),(vehicle or {}).get("max_power_kw"),point.get("installation_max_power_kw"))
            if isinstance(v,(int,float)) and not isinstance(v,bool) and isfinite(v) and v>0]


def nominal_power_limit_kw(rating, phases):
    """11 kW is the rounded nameplate rating for 3 × 16 A at 230 V.

    Only this exact nominal rating receives the rounding adjustment.
    Current constraints and all other power limits remain unchanged.
    """
    return 3*230*16/1000 if phases==3 and rating==11 else rating


def point_capabilities(point, vehicle, get_state):
    bounds=effective_limits(point,get_state)
    supported={int(x) for x in str(point.get("phases") or "").split(",") if x in ("1","3")}
    if vehicle and vehicle.get("phases"):
        supported&={int(x) for x in vehicle["phases"].split(",") if x in ("1","3")}
    mapping=point.get("bindings",{}).get("set_phase",{}).get("mapping",{})
    modes={"":max(supported,default=0)}
    if "automatic" in mapping and point.get("auto_phase"): modes["automatic"]=max(supported,default=0)
    for name,n in (("single_phase",1),("three_phase",3)):
        if n in supported and name in mapping: modes[name]=n
    result={}
    if not bounds or not supported:return {"modes":result,"reason":"HA-Stromgrenzen oder unterstützte Phasen fehlen."}
    lo=max(bounds["min"],(vehicle or {}).get("min_current_a") or 0)
    hi=min(bounds["max"],(vehicle or {}).get("max_current_a") or bounds["max"],point.get("installation_max_current_a") or bounds["max"])
    powers=rated_power_limits_kw(point,vehicle)
    for mode,n in modes.items():
        if not n:continue
        cap=min([hi,*[nominal_power_limit_kw(p,n)*1000/(230*n) for p in powers]])
        if bounds["choices"]:
            values=[a for a in bounds["choices"] if lo<=a<=cap+1e-8]
        else:
            count=min(10000,max(0,floor((cap-bounds["min"])/bounds["step"]+1e-8)+1))
            values=[round(bounds["min"]+i*bounds["step"],8) for i in range(count) if bounds["min"]+i*bounds["step"]>=lo-1e-8]
        result[mode]={"currents":values,"nominal_phases":n,"max_power_kw":min(powers) if powers else None}
    return {"modes":result,"reason":"" if any(v["currents"] for v in result.values()) else "Keine zulässigen Stromwerte."}

def all_capabilities(config,get_state):
    ev=config.get("ev",{})
    cars={c["id"]:c for c in ev.get("vehicles",[]) if c.get("enabled",True)}
    return {p["id"]:point_capabilities(p,cars.get(p.get("selected_vehicle_id") or p.get("default_vehicle_id")),get_state)
            for p in ev.get("charge_points",[]) if p.get("enabled",True)}

def require_setpoint(rule, caps):
    point=caps.get(rule.get("charge_point_id"))
    mode=rule.get("phase","")
    current=rule.get("current_a")
    if mode and (not point or mode not in point["modes"]):
        raise ValueError("Phasenmodus nicht für den Ladepunkt freigegeben.")
    if current is None:return
    opts=(point or {}).get("modes",{}).get(mode,{}).get("currents",[])
    if not any(abs(current-v)<1e-8 for v in opts):
        raise ValueError("Ladestrom nicht zulässig. Ladepunkt, Fahrzeug-, Installations-, Leistungs- und HA-Grenzen prüfen.")
