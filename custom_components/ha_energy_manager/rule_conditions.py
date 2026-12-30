"""Reusable, independently optional rule conditions; no device commands."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
from math import isfinite
try:
    from .tariff_engine import resolve_price
    from .charging_limits import rated_power_limits_kw, nominal_power_limit_kw
except ImportError:
    from tariff_engine import resolve_price
    from charging_limits import rated_power_limits_kw, nominal_power_limit_kw

def modules(raw, conditions, number):
    def group(key):
        value = raw.get(key, {})
        if not isinstance(value, dict):
            raise ValueError(f"{key}: ungültige Einstellungen")
        return value
    def enabled(g, default=False):
        v = g.get("enabled", default)
        if type(v) is not bool:
            raise ValueError("Aktivierung muss wahr/falsch sein.")
        return v
    def optional(g, key, lo, hi):
        v = g.get(key)
        return None if v is None else number(v, key, lo, hi)
    t = group("tariff")
    ids = t.get("zone_ids")  # None = price-only / no restriction; [] = incomplete allowlist
    if ids is not None and (not isinstance(ids,list) or len(ids)>200 or any(not isinstance(i,str) or len(i)>128 or not i for i in ids)):
        raise ValueError("Ungültige Tarifauswahl.")
    tariff = {"enabled":enabled(t,"price" in conditions), "zone_ids":list(dict.fromkeys(ids)) if ids is not None else None,
              "max_price":optional(t,"max_price",0,100) if "max_price" in t else conditions.get("price")}
    p = group("pv")
    protection = p.get("protection","inherit")
    if protection not in ("inherit","exclude"):
        raise ValueError("Unbekannter Speicherschutz.")
    pv = {"enabled":enabled(p,"pv" in conditions),
          "dynamic_phase":enabled({"enabled":p.get("dynamic_phase",False)}),
          "start_w":optional(p,"start_w",0,100000) if "start_w" in p else conditions.get("pv"),
          "stop_w":optional(p,"stop_w",0,100000) if "stop_w" in p else conditions.get("pv"),
          "start_min":optional(p,"start_min",0,180) if "start_min" in p else 0,
          "stop_min":optional(p,"stop_min",0,180) if "stop_min" in p else 0,
          "grid_kw":optional(p,"grid_kw",0,100) if "grid_kw" in p else 0,
          "protection":protection}
    f = group("follow_up")
    target = f.get("rule_id","")
    at = f.get("time","")
    import re
    if not isinstance(target,str) or len(target)>64 or not isinstance(at,str) or at and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",at):
        raise ValueError("Ungültige Folgeregel oder Uhrzeit.")
    follow = {"enabled":enabled(f),"rule_id":target,"time":at,"minimum_soc":optional(f,"minimum_soc",1,100)}
    controls = raw.get("ha_control","")
    if controls not in ("","button","switch","both"):
        raise ValueError("Ungültige HA-Bedienung.")
    return tariff,pv,follow,controls

def boundaries(start, end, zone, times, profiles=()):
    """UTC instants where a local rule or the winning tariff can change."""
    edges={start,end}
    times=set(times)|{"00:00"}
    for p in profiles:
        if p.get("direction")!="import" or not p.get("enabled",True):continue
        times.add(p.get("start_time"))
        h,m=map(int,p.get("end_time","23:59").split(":"))
        times.add(f"{(h+(m==59))%24:02}:{(m+1)%60:02}")
        for key in ("effective_at","effective_to"):
            if p.get(key):
                edges.add(datetime.fromisoformat(p[key]).astimezone(timezone.utc))
    day=start.astimezone(zone).date()
    while day<=end.astimezone(zone).date():
        midnight=datetime(day.year,day.month,day.day,tzinfo=zone)
        tomorrow=midnight+timedelta(days=1)
        for v in filter(None,times):
            h,m=map(int,v.split(":"))
            for fold in (0,1):
                edges.add(midnight.replace(hour=h,minute=m,fold=fold).astimezone(timezone.utc))
        if tomorrow.utcoffset()!=midnight.utcoffset():
            left,right=midnight.astimezone(timezone.utc),tomorrow.astimezone(timezone.utc)
            while right-left>timedelta(minutes=1):
                mid=left+timedelta(minutes=int((right-left).total_seconds()//120))
                if mid.astimezone(zone).utcoffset()==midnight.utcoffset():left=mid
                else:right=mid
            edges.add(right)
        day=tomorrow.date()
    return sorted(t for t in edges if start<=t<=end)


@lru_cache(maxsize=64)
def _carry_until(day,zone,start,ids,cap,base,encoded):
    """First tariff gap across midnight after yesterday’s start, independent of zone names."""
    profiles=json.loads(encoded)
    midnight=datetime(day.year,day.month,day.day,tzinfo=zone)
    h,m=map(int,start.split(":"))
    left=midnight.astimezone(timezone.utc)-timedelta(microseconds=1)
    right=midnight.replace(hour=h,minute=m).astimezone(timezone.utc)
    for at in boundaries(left,right,zone,(),profiles):
        value,key=resolve_price(profiles,at.astimezone(zone),"import",base or 0)
        if ids is not None and (key or "base_import") not in ids:return at
        if cap is not None and (key is None and base is None or value>cap):return at
    return right


def window_context(rule,price):
    """Resolve once per preview. Unknown sensor prices never authorize a carry."""
    tariff=rule["tariff"]
    start=rule["start_time"]
    profiles=price.get("tariff_profiles",[])
    by_id={p["id"]:p for p in profiles if p.get("direction")=="import"}
    carry=bool(tariff["enabled"] and start and not rule["end_time"])
    if carry:
        base=price.get("import_price") if price.get("source")=="manual" else None
        ids=tariff["zone_ids"]
        key=(start,None if ids is None else tuple(ids),tariff["max_price"],base,json.dumps(list(by_id.values()),sort_keys=True))
    def context(moment,zone_id):
        if not tariff["enabled"]:return None
        active=by_id.get(zone_id)
        if carry and not reached(moment,start):
            if rule.get("window_since")==moment.date().isoformat() and not (
                    active and active.get("start_time","00:00")>active.get("end_time","23:59")):
                return active
            until=_carry_until(moment.date(),moment.tzinfo,*key)
            if moment.astimezone(timezone.utc)<until:
                return {"carry":True,"start_time":start}
        return active
    return context


def reached(moment,value):
    """First occurrence on a repeated hour, first valid minute after a gap."""
    if moment.strftime("%H:%M")>=value:
        return True
    if not moment.fold or moment.tzinfo is None:
        return False
    h,m=map(int,value.split(":"))
    return moment.timestamp()>=moment.replace(hour=h,minute=m,second=0,microsecond=0,fold=0).timestamp()


def time_allowed(moment,start,end,profile=None):
    """Rule boundaries are half-open. Tariff end retains its inclusive minute."""
    if (profile or {}).get("carry"):return True
    if start and end:
        if start==end:return False
        after,before=reached(moment,start),not reached(moment,end)
        return after and before if start<end else after or before
    if not (start or end):return True
    pstart,pend=(profile or {}).get("start_time","00:00"),(profile or {}).get("end_time","23:59")
    if pstart>pend:
        morning=moment.strftime("%H:%M")<=pend
        if start:
            if start<=pend:return morning and reached(moment,start)
            if morning:return True
        if end and morning and end>=pstart:return False
        if end and end<pstart and not morning:return True
    return reached(moment,start) if start else not reached(moment,end)


def pv_transition(settings, available_w, now_s, state=None, feasible=True):
    """Pure hysteresis; caller holds per-rule state and schedules next deadline.
    Unknown input cancels pending qualification; cannot request continued charging.
    """
    state=state or {}
    active=bool(state.get("active"))
    if available_w is None or not isfinite(available_w) or any(settings.get(k) is None for k in ("start_w","stop_w","start_min","stop_min","grid_kw")):
        return {"active":False,"since":None,"deadline":None,"reason":"PV-Eingaben fehlen"}
    if not feasible:
        return {"active":False,"since":None,"deadline":None,"reason":"Leistungsbudget reicht nicht"}
    qualifies=available_w<settings["stop_w"] if active else available_w>=settings["start_w"]
    if not qualifies:
        return {"active":active,"since":None,"deadline":None,"reason":"PV-Hysterese"}
    since=state.get("since")
    if since is None or since>now_s: since=now_s
    deadline=since+60*settings["stop_min" if active else "start_min"]
    if now_s>=deadline:
        return {"active":not active,"since":None,"deadline":None,"reason":"PV-Zeitbedingung erfüllt"}
    return {"active":active,"since":since,"deadline":deadline,"reason":"PV-Zeitbedingung läuft"}

def follow_up_check(rule, rules, soc=None, moment=None,profile=None):
    f=rule.get("follow_up",{})
    if not f.get("enabled"): return None
    target=next((x for x in rules if x["id"]==f.get("rule_id")),None)
    if not target or target["id"]==rule.get("id") or not rule.get("charge_point_id") or target["charge_point_id"]!=rule["charge_point_id"]:
        return {"status":"missing","detail":"Andere Regel desselben Ladepunkts auswählen."}
    # Refuse chains/cycles in this initial model, no implicit activation.
    if target.get("follow_up",{}).get("enabled"):
        return {"status":"invalid","detail":"Folgeregel darf selbst keine Folgeregel enthalten."}
    if not f.get("time") or f.get("minimum_soc") is None:
        return {"status":"missing","detail":"Prüfzeit und Mindestladestand fehlen."}
    eligible=False
    if moment is not None and soc is not None and soc<f["minimum_soc"]:
        anchor=rule.get("start_time") or (profile or {}).get("start_time") or "00:00"
        day=moment.date()-timedelta(days=int(not reached(moment,anchor)))
        due=day+timedelta(days=int(f["time"]<anchor))
        eligible=moment.date()>due or moment.date()==due and reached(moment,f["time"])
    return {"status":"ready","detail":"Folgeregel unter eigenen Bedingungen prüfen" if eligible else "Mindestladestand zum Prüfzeitpunkt kontrollieren",
            "would_follow":bool(eligible),"target":target["name"]}

def nominal_pv_options(point, vehicle, rule, budget_w, bounds, measured_phases=None):
    """Theoretical permissible setpoints; never infer active phases from mode.
    A PV rule's configured current is the upper limit, not a fixed demand.
    """
    if not point or not bounds or budget_w is None or rule.get("current_a") is None:
        return []
    fixed={"single_phase":1,"three_phase":3}.get(rule.get("phase"))
    supported={int(s) for s in str(point.get("phases") or "").split(",") if s in ("1","3")}
    if vehicle and vehicle.get("phases"):
        supported&={int(s) for s in str(vehicle["phases"]).split(",") if s in ("1","3")}
    phases={fixed} & supported if fixed else ({measured_phases} & supported if measured_phases not in (None,0) else supported)
    if rule.get("pv",{}).get("enabled") and rule.get("phase")=="automatic":
        phases=supported if rule["pv"].get("dynamic_phase") else {max(supported,default=0)} & supported
    minimum=max(bounds["min"],(vehicle or {}).get("min_current_a") or 0)
    maximum=min(bounds["max"],point.get("installation_max_current_a") or bounds["max"],rule["current_a"],(vehicle or {}).get("max_current_a") or bounds["max"])
    result=[]
    for phase in sorted(phases):
        power=min([budget_w,*[nominal_power_limit_kw(p,phase)*1000 for p in rated_power_limits_kw(point,vehicle)]])
        upper=min(maximum,power/(230*phase))
        if bounds["choices"]:
            choices=[v for v in bounds["choices"] if minimum<=v<=upper+1e-9]
            current=max(choices,default=None)
        else:
            from math import floor
            current=round(bounds["min"]+floor((upper-bounds["min"])/bounds["step"]+1e-9)*bounds["step"],6)
        if current is not None and minimum<=current<=maximum:
            result.append({"phases":phase,"current_a":current,"power_kw":round(current*230*phase/1000,3)})
    return result
