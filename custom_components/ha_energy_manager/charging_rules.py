"""Versioned declarative charging rules. Pure evaluation; no HA services."""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

try:
    from .tariff_forecast import build_tariff_forecast
    from .storage_protection import preview_from_config
    from .configuration_checks import configuration_checks
    from .entity_bindings import FIELDS, read_binding, field
except ImportError:
    from tariff_forecast import build_tariff_forecast
    from storage_protection import preview_from_config
    from configuration_checks import configuration_checks
    from entity_bindings import FIELDS, read_binding, field

MAX_RULES = 100
CONDITIONS = {
    "price": ("Preisobergrenze", "€/kWh", 0, 100),
    "pv": ("PV-Überschuss mindestens", "W", 0, 100000),
    "soc": ("Laden bis Fahrzeug-SoC", "%", 1, 100),
}
ACTIVATION_LOCK = "Live-Steuerung gesperrt: Hardware- und Sicherheitsprüfung noch nicht abgeschlossen."


def validate_rule(raw, previous=None):
    if not isinstance(raw, dict):
        raise ValueError("Ungültige Regel.")
    def string(key, maximum=64):
        v = raw.get(key, "")
        if not isinstance(v, str) or len(v) > maximum:
            raise ValueError(f"Ungültiges Feld: {key}")
        return v.strip()
    def number(value, label, lo, hi):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or not lo <= value <= hi:
            raise ValueError(f"{label}: erwartet {lo}–{hi}.")
        return value
    name = string("name")
    if not name:
        raise ValueError("Regelname erforderlich.")
    conditions = raw.get("conditions", {})
    if not isinstance(conditions, dict) or set(conditions) - set(CONDITIONS):
        raise ValueError("Unbekannte Bedingung.")
    clean = {k: number(v, CONDITIONS[k][0], *CONDITIONS[k][2:]) for k, v in conditions.items()}
    start, end = string("start_time", 5), string("end_time", 5)
    if bool(start) != bool(end) or any(t and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t) for t in (start, end)) or start and start == end:
        raise ValueError("Zeitfenster: zwei unterschiedliche Uhrzeiten oder beide leer.")
    phase = string("phase")
    if phase not in ("", "automatic", "single_phase", "three_phase"):
        raise ValueError("Unbekannter Phasenmodus.")
    priority = number(raw.get("priority", 50), "Priorität", 1, 100)
    if int(priority) != priority:
        raise ValueError("Priorität muss ganzzahlig sein.")
    current = raw.get("current_a")
    if current is not None:
        current = number(current, "Ladestrom (A)", .1, 100)
    return dict(id=previous["id"] if previous else uuid4().hex, revision=previous["revision"]+1 if previous else 1,
                version=1, name=name, charge_point_id=string("charge_point_id"), priority=int(priority),
                conditions=clean, start_time=start, end_time=end, phase=phase, current_a=current,
                enabled=False, status="inactive")


def evaluate(rule, local_time, *, price=None, pv=None, soc=None):
    """Pure AND conditions; missing input never triggers a rule."""
    t = local_time.strftime("%H:%M")
    start, end = rule["start_time"], rule["end_time"]
    if start and not (start <= t < end if start < end else t >= start or t < end):
        return "outside", "Außerhalb des Zeitfensters"
    missing = []
    for key, value in (("price", price), ("pv", pv), ("soc", soc)):
        limit = rule["conditions"].get(key)
        if limit is None:
            continue
        if value is None or not isfinite(value):
            missing.append(CONDITIONS[key][0])
        elif (key == "price" and value > limit) or (key == "pv" and value < limit) or (key == "soc" and value >= limit):
            return "outside", CONDITIONS[key][0] + " nicht erfüllt"
    return ("conditional", ", ".join(missing)+" unbekannt") if missing else ("eligible", "Bedingungen erfüllt")


def preview_rule(rule, config, get_state, zone, now=None, has_service=None):
    now = now or datetime.now(timezone.utc)
    ev = config.get("ev", {})
    point = next((p for p in ev.get("charge_points", []) if p["id"] == rule["charge_point_id"] and p.get("enabled", True)), None)
    vehicle_id = (point.get("selected_vehicle_id") or point.get("default_vehicle_id")) if point else None
    vehicle = next((v for v in ev.get("vehicles", []) if v["id"] == vehicle_id and v.get("enabled", True)), None)
    report = configuration_checks(config, get_state, has_service)
    checks = []
    if not point:
        checks.append({"label":"Aktiver Ladepunkt", "status":"missing", "detail":"Ladepunkt auswählen"})
    else:
        programs = next((x["functions"] for x in report["programs"] if x.get("id") == point["id"]), [])
        names = {"Schnellladen"}
        for k, label in (("price","Tarifoptimiertes Laden"),("pv","PV-Überschussladen"),("soc","Laden bis Ziel-SoC")):
            if k in rule["conditions"]: names.add(label)
        if rule["phase"]: names.add("Automatische Phasenumschaltung")
        seen = set()
        for group in programs:
            if group["label"] in names:
                for check in group["checks"]:
                    key = (check["label"],check["detail"])
                    if key not in seen:
                        seen.add(key); checks.append(check)
    current = rule["current_a"]
    power = None
    if point and current is not None:
        lo, hi, step = (point.get(k) for k in ("min_current_a","max_current_a","current_step_a"))
        entity = point.get("bindings",{}).get("set_current",{}).get("entity_id")
        state = get_state(entity) if entity else None
        attrs = state.attributes if state else {}
        def fits(lo, hi, step):
            return all(isinstance(v,(float,int)) and not isinstance(v,bool) and isfinite(v) for v in (lo,hi,step)) and step > 0 and lo <= current <= hi and abs((current-lo)/step-round((current-lo)/step)) < 1e-6
        valid = fits(lo, hi, step) and fits(attrs.get("min"),attrs.get("max"),attrs.get("step"))
        if vehicle:
            vmin, vmax = vehicle.get("min_current_a"), vehicle.get("max_current_a")
            valid = valid and (vmin is None or vmin <= current) and (vmax is None or current <= vmax)
        checks.append({"label":"Ladestrom · Gerätegrenzen","status":"ready" if valid else "invalid","detail":f"{current:g} A"})
        phases = {"single_phase":1,"three_phase":3}.get(rule["phase"])
        if not rule["phase"] and point.get("phases") in ("1","3"):
            phases = int(point["phases"])
        if phases and (str(phases) not in (point.get("phases") or "") or vehicle and str(phases) not in (vehicle.get("phases") or "")):
            checks.append({"label":"Phasenwahl","status":"invalid","detail":"Nicht unterstützt"})
        elif phases and valid:
            power = current * 230 * phases / 1000
            limits = [p.get("max_power_kw") for p in (point,vehicle) if p]
            if any(not isinstance(v,(int,float)) or v <= 0 for v in limits) or any(power > v*1.01 for v in limits):
                checks.append({"label":"Nennleistung","status":"invalid","detail":"Leistungsgrenze fehlt oder überschritten"})
                power = None
            elif limits:
                power = min(power,*limits)
    else:
        checks.append({"label":"Ladestrom","status":"missing","detail":"Stromvorgabe eingeben"})
    if point and rule["phase"]:
        phase_mapping = point.get("bindings",{}).get("set_phase",{}).get("mapping",{})
        if rule["phase"] not in phase_mapping:
            checks.append({"label":"Gewählter Phasenmodus","status":"missing","detail":"Konkrete HA-Option zuordnen"})
    price_config = config.get("price", {})
    binding = read_binding({"entity_id":price_config.get("price_entity")},field("Preis",unit="€/kWh",minimum=0,maximum=100),get_state,now)
    live_price = binding["value"] if binding["quality"] == "valid" and binding["updated_at"] else None
    forecast = build_tariff_forecast(price_config, now, zone, live_price)
    if price_config.get("source") not in ("manual","ha_entity"):
        forecast["current"]["import"].update(price_eur_kwh=None,source="unknown")
        for segment in forecast["lanes"]["import"]:
            segment["tariff"].update(price_eur_kwh=None,source="unknown")
    budget = preview_from_config(config, get_state, now)
    soc = read_binding(vehicle.get("bindings",{}).get("soc",{}),FIELDS["vehicles"]["soc"],get_state,now) if vehicle else {}
    current_tariff = forecast["current"]["import"]
    current_price = current_tariff["price_eur_kwh"] if current_tariff["source"] != "fallback" else None
    live = evaluate(rule, now.astimezone(ZoneInfo(zone)), price=current_price, pv=budget["available_w"],
                    soc=soc.get("value") if soc.get("quality") == "valid" and soc.get("updated_at") else None)
    # Forecast never extrapolates reactive inputs. Split at minute and exact tariff boundaries.
    windows = []
    z = ZoneInfo(zone)
    for segment in forecast["lanes"]["import"]:
        left, end = (datetime.fromisoformat(segment[k]) for k in ("start","end"))
        price = segment["tariff"]["price_eur_kwh"]
        while left < end:
            right = min(end,left.replace(second=0,microsecond=0)+timedelta(minutes=1))
            status, reason = evaluate(rule,left.astimezone(z),price=price)
            if windows and (windows[-1]["status"],windows[-1]["reason"],windows[-1]["price"]) == (status,reason,price):
                windows[-1]["end"] = right.isoformat()
            else:
                windows.append(dict(start=left.isoformat(),end=right.isoformat(),status=status,reason=reason,price=price))
            left = right
    if "pv" in rule["conditions"] and budget["quality"] != "valid":
        checks.append({"label":"PV-Leistungsbudget","status":"offline","detail":"Vollständige aktuelle Messwerte fehlen"})
    if "pv" in rule["conditions"] and power is not None and live[0] == "eligible" and budget["available_w"] < power*1000:
        live = ("outside","PV-Überschuss reicht für den eingestellten Ladestrom nicht aus")
    ready = bool(checks) and all(c["status"]=="ready" for c in checks)
    eligible = [w for w in windows if w["status"]=="eligible"]
    hours = sum((datetime.fromisoformat(w["end"])-datetime.fromisoformat(w["start"])).total_seconds()/3600 for w in eligible)
    # Upper bound, not a charging forecast; no assumption about connection/SoC.
    energy = round(power*hours,2) if power is not None and ready else None
    cost = round(sum(power*(datetime.fromisoformat(w["end"])-datetime.fromisoformat(w["start"])).total_seconds()/3600*w["price"] for w in eligible),2) if energy is not None and all(w["price"] is not None for w in eligible) else None
    return dict(rule_name=rule["name"],point_name=point["name"] if point else None,action=dict(current_a=current,phase=rule["phase"]),forecast=forecast,windows=windows,checks=checks,ready=ready,live=dict(status=live[0],reason=live[1],pv_w=budget["available_w"]),
                power_kw=power,energy_upper_kwh=energy,grid_cost_upper_eur=cost,activation_allowed=False,activation_reason=ACTIVATION_LOCK)


def update_rules(records, payload):
    """Optimistic per-list revision; caller persists atomically under store lock."""
    if not isinstance(payload,dict) or payload.get("revision") != records["revision"]:
        raise ValueError("Regelliste geändert. Bitte neu laden.")
    rules = list(records["rules"])
    action = payload.get("action")
    raw = payload.get("rule")
    if not isinstance(raw,dict):
        raise ValueError("Regel fehlt.")
    old = next((r for r in rules if r["id"] == raw.get("id")),None)
    if action == "activate":
        raise ValueError(ACTIVATION_LOCK)
    if action == "delete" and old:
        rules.remove(old)
    elif action == "save":
        if raw.get("id") and old is None:
            raise ValueError("Regel nicht mehr vorhanden.")
        if not old and len(rules) >= MAX_RULES:
            raise ValueError("Regellimit erreicht.")
        new = validate_rule(raw,old)
        if old: rules[rules.index(old)] = new
        else: rules.append(new)
    else:
        raise ValueError("Unbekannte Aktion.")
    return {"revision":records["revision"]+1,"rules":rules}
