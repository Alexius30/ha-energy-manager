"""Site-wide, read-only EV power budget. No scheduler or device commands."""
from math import isfinite

DEFAULT_PROTECTION = {
    "mode": "buffer",
    "buffer_power_w": 500,
    "buffer_duration_s": 120,
    "buffer_energy_kwh": 0.02,
    "minimum_soc": 20,
}
# Rolling budget is shared across all charge points, not per car.
BUFFER_WINDOW_S = 3600


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def validate_protection(value):
    if not isinstance(value, dict):
        raise ValueError("Ungültige Speicherschutz-Einstellungen.")
    result = {**DEFAULT_PROTECTION, **value}
    if result["mode"] not in ("exclude", "buffer", "use"):
        raise ValueError("Ungültiger Speicherschutz-Modus.")
    for key, lo, hi in (("buffer_power_w", 0, 1000), ("buffer_duration_s", 0, 300),
                        ("buffer_energy_kwh", 0, 0.1), ("minimum_soc", 0, 100)):
        n = result[key]
        if not _finite(n) or not lo <= n <= hi:
            raise ValueError(f"Speicherschutz: {key} muss zwischen {lo} und {hi} liegen.")
    return {key: result[key] for key in DEFAULT_PROTECTION}


def available_ev_power(policy, *, pv_w, total_load_w, ev_load_w, battery_signed_w,
                       battery_soc=None, elapsed_s=None, rolling_energy_kwh=None,
                       horizon_s=None):
    """Return a total site budget (not additional power).

    total_load includes all charge points, battery positive = discharge.
    Callers must supply fresh simultaneous measurements and, for buffering,
    the ongoing deficit duration and aggregate actual battery-to-EV energy
    in the last BUFFER_WINDOW_S seconds. Missing accounting disables buffering.
    A buffer never starts charging and never funds sustained load or grid imports.
    The future controller must re-evaluate after at most horizon_s.
    """
    p = validate_protection(policy)
    values = (pv_w, total_load_w, ev_load_w, battery_signed_w)
    if not all(_finite(v) for v in values) or min(pv_w, total_load_w, ev_load_w) < 0 or ev_load_w > total_load_w:
        return {"quality": "incomplete", "pv_w": None, "battery_w": 0, "available_w": None}
    household = total_load_w - ev_load_w
    pv = max(0, pv_w - household - max(0, -battery_signed_w))
    # Household has priority; only surplus *measured* discharge could reach EVs.
    battery = max(0, battery_signed_w - max(0, household - pv_w))
    allowance = 0
    if p["mode"] == "use" and _finite(battery_soc) and p["minimum_soc"] < battery_soc <= 100:
        allowance = battery
    elif p["mode"] == "buffer" and all(_finite(v) for v in (battery_soc, elapsed_s, rolling_energy_kwh, horizon_s)):
        if (p["minimum_soc"] < battery_soc <= 100 and 0 <= elapsed_s
                and 0 < horizon_s <= p["buffer_duration_s"] - elapsed_s
                and 0 <= rolling_energy_kwh < p["buffer_energy_kwh"] and ev_load_w > pv):
            allowance = min(battery, ev_load_w - pv, p["buffer_power_w"],
                            (p["buffer_energy_kwh"] - rolling_energy_kwh) * 3600000 / horizon_s)
    return {"quality": "valid", "pv_w": pv, "battery_w": allowance, "available_w": pv + allowance}


class BufferLedger:
    """Integrate observed battery contribution using monotonic time, shared per site."""
    def __init__(self):
        self.samples={}
        self.last=self.since=None
        self.watts=0

    def observe(self,now,watts):
        if self.last is not None and self.watts>0:
            # One bucket per second, retained conservatively through its end.
            key=int(now)
            self.samples[key]=self.samples.get(key,0)+self.watts*(now-self.last)/3600000
        self.last=now
        self.watts=watts
        if not watts:
            self.since=None
        elif self.since is None:
            self.since=now
        while self.samples and next(iter(self.samples))+1<=now-BUFFER_WINDOW_S:
            del self.samples[next(iter(self.samples))]
        return dict(elapsed_s=now-self.since if watts else 0,
                    rolling_energy_kwh=sum(self.samples.values()),horizon_s=3)


def preview_from_config(config, get_state, now=None, point_id=None, accounting=None, observe=None):
    """Read current site inputs directly; no stored samples or new entities."""
    from datetime import datetime, timezone
    try:
        from .entity_bindings import read_binding, field
    except ImportError:
        from entity_bindings import read_binding, field
    now = now or datetime.now(timezone.utc)
    policy = validate_protection(config.get("ev", {}).get("storage_protection", {}))
    cache = {}

    def power(entity):
        if not entity:
            return None
        if entity not in cache:
            cache[entity] = read_binding({"entity_id": entity}, field("Leistung", unit="W"), get_state, now)
        r = cache[entity]
        return r["value"] if r["quality"] == "valid" else None

    pv_values = [power(p.get("power_entity")) for p in config.get("plants", [])]
    points = [p for p in config.get("ev", {}).get("charge_points", []) if p.get("enabled", True)]
    ev_values = [power(p.get("bindings", {}).get("power", {}).get("entity_id")) for p in points]
    grid = config.get("grid", {})
    battery = config.get("battery", {})
    grid_w = power(grid.get("power_entity"))
    battery_w = power(battery.get("power_entity")) if battery.get("power_entity") else 0
    if not pv_values or not points or any(v is None for v in pv_values + ev_values + [grid_w, battery_w]):
        return available_ev_power(policy, pv_w=None, total_load_w=None, ev_load_w=None, battery_signed_w=None)
    if any(v < 0 for v in pv_values + ev_values) or (battery.get("soc_entity") and not battery.get("power_entity")):
        return available_ev_power(policy, pv_w=None, total_load_w=None, ev_load_w=None, battery_signed_w=None)
    if grid.get("power_sign") == "export_positive":
        grid_w = -grid_w
    if battery.get("power_sign") == "charge_positive":
        battery_w = -battery_w
    soc = read_binding({"entity_id":battery.get("soc_entity")},field("SoC", unit="%",minimum=0,maximum=100),get_state,now) if battery.get("soc_entity") else {}
    pv_w = sum(pv_values)
    if observe:
        household=pv_w+grid_w+battery_w-sum(ev_values)
        accounting=observe(min(sum(ev_values),max(0,battery_w-max(0,household-pv_w))))
    result=available_ev_power(policy, pv_w=pv_w, total_load_w=pv_w + grid_w + battery_w,
                              ev_load_w=sum(ev_values), battery_signed_w=battery_w,battery_soc=soc.get("value") if soc.get("quality")=="valid" else None, **(accounting or {}))
    if point_id and result["quality"]=="valid":
        other=sum(v for p,v in zip(points,ev_values) if p["id"]!=point_id)
        result["available_w"]=max(0,result["available_w"]-other)
        result["pv_w"]=max(0,result["pv_w"]-other)
    return result
