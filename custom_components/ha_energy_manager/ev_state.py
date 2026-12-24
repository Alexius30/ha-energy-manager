"""Pure EV state and capability model. No actuator, sensor or persistence."""
from math import isfinite
try:
    from .entity_bindings import FIELDS, read_binding, amp_options
except ImportError:
    from entity_bindings import FIELDS, read_binding, amp_options

# Hysteresis prevents noise near zero from causing phase changes.
PHASE_ON_A = 0.5
PHASE_OFF_A = 0.2
CONNECTED = {"connected", "waiting", "charging", "paused", "completed"}

def effective_limits(point, get_state):
    """Use actual HA actuator constraints, optionally narrowed by manual limits."""
    entity = point.get("bindings", {}).get("set_current", {}).get("entity_id")
    state = get_state(entity) if entity else None
    attrs = state.attributes if state else {}
    choices = sorted(amp_options(state)) if entity and entity.startswith("select.") else []
    def finite(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v)
    lo, hi, step = (attrs.get(k) for k in ("min","max","step"))
    if choices:
        lo, hi = choices[0], choices[-1]
        step = min((b-a for a,b in zip(choices,choices[1:])), default=1)
    if not all(finite(v) for v in (lo,hi,step)) or not 0 < lo <= hi or step <= 0:
        return None
    manual_lo, manual_hi, manual_step = (point.get(k) for k in ("min_current_a","max_current_a","current_step_a"))
    if manual_lo is not None and (not finite(manual_lo) or manual_lo < lo or manual_lo > hi):
        return None
    if manual_hi is not None and (not finite(manual_hi) or manual_hi > hi or manual_hi < lo):
        return None
    if manual_step is not None and (not finite(manual_step) or manual_step <= 0 or not choices and abs(manual_step/step-round(manual_step/step))>1e-6):
        return None
    lower, upper = manual_lo if manual_lo is not None else lo, manual_hi if manual_hi is not None else hi
    if lower > upper or not choices and abs((lower-lo)/step-round((lower-lo)/step))>1e-6:
        return None
    permitted = [v for v in choices if lower <= v <= upper and (manual_step is None or abs((v-lower)/manual_step-round((v-lower)/manual_step))<1e-6)]
    if choices and not permitted:
        return None
    return {"min":lower,"max":upper,"step":manual_step if manual_step is not None else step,"choices":permitted,"ha_min":lo,"ha_max":hi,"ha_step":step}

def point_state(point, get_state, previous=None):
    bindings = point.get("bindings", {})
    readings = {role:read_binding(bindings.get(role,{}),spec,get_state) for role,spec in FIELDS["charge_points"].items()}
    def value(role):
        r=readings[role]
        return r["value"] if r["quality"]=="valid" else None
    status=value("status")
    binary=value("connected")
    connection = True if status in CONNECTED else False if status=="disconnected" else None
    fallback = binary=="yes" if binary in ("yes","no") else None
    conflict = connection is not None and fallback is not None and connection != fallback
    # A configured primary status that is unavailable/unmapped cannot be
    # masked by a secondary binary reading.
    if connection is None and not bindings.get("status",{}).get("entity_id"):
        connection=fallback
    if conflict:
        connection=None
    fault = True if status=="error" or value("error")=="yes" else False if value("error")=="no" else None
    available = False if fault or status=="unavailable" or value("available")=="no" else None
    if available is None and connection is not None and value("power") is not None:
        available=True
    currents = [value(f"current_l{i}") for i in range(1,4)]
    ids = [readings[f"current_l{i}"]["entity_id"] for i in range(1,4)]
    active = None
    if all(v is not None for v in currents) and len(set(ids))==3:
        old = (previous.get("active_lines") or []) if previous and previous.get("phase_sources")==ids else []
        active = [f"L{i}" for i,v in enumerate(currents,1) if v >= PHASE_ON_A or f"L{i}" in old and v > PHASE_OFF_A]
    power = value("power")
    charging = status=="charging" if status in CONNECTED or status=="disconnected" else None
    if power is not None and power>=100:
        charging=True
    if power is not None and power>=100 and connection is False:
        conflict=True
        connection=None
        available=None
    return {"readings":readings,"connected":connection,"charging":charging,
            "available":available,"fault":fault,"conflict":conflict,
            "active_lines":active,"active_phases":len(active) if active is not None else None,
            "phase_sources":ids,"limits":effective_limits(point,get_state)}

def ev_snapshot(ev, get_state, previous=None):
    cache={}
    def cached(entity):
        if entity not in cache:
            cache[entity]=get_state(entity)
        return cache[entity]
    previous=previous or {}
    return {
        "vehicles":{d["id"]:{role:read_binding(d.get("bindings",{}).get(role,{}),spec,cached) for role,spec in FIELDS["vehicles"].items()} for d in ev.get("vehicles",[]) if d.get("enabled",True)},
        "charge_points":{d["id"]:point_state(d,cached,previous.get("charge_points",{}).get(d["id"])) for d in ev.get("charge_points",[]) if d.get("enabled",True)}
    }

def referenced_entities(ev):
    return {b["entity_id"] for kind,fields in FIELDS.items() for d in ev.get(kind,[]) if d.get("enabled",True)
            for role,b in d.get("bindings",{}).items() if role in fields and b.get("entity_id")}
