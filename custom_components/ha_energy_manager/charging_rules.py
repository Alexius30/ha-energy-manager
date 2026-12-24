"""Versioned declarative charging rules. Pure evaluation; no HA services."""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

try:
    from .tariff_forecast import build_tariff_forecast
    from .storage_protection import preview_from_config
    from .ev_state import effective_limits, point_state
    from .configuration_checks import configuration_checks
    from .entity_bindings import FIELDS, read_binding, field, amp_options
except ImportError:
    from tariff_forecast import build_tariff_forecast
    from storage_protection import preview_from_config
    from ev_state import effective_limits, point_state
    from configuration_checks import configuration_checks
    from entity_bindings import FIELDS, read_binding, field, amp_options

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
    conditions = raw.get("conditions", {})
    if not isinstance(conditions, dict) or set(conditions) - set(CONDITIONS):
        raise ValueError("Unbekannte Bedingung.")
    clean = {k: number(v, CONDITIONS[k][0], *CONDITIONS[k][2:]) for k, v in conditions.items()}
    start, end = string("start_time", 5), string("end_time", 5)
    if any(t and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t) for t in (start, end)):
        raise ValueError("Zeitformat: HH:MM.")
    phase = string("phase")
    if phase not in ("", "automatic", "single_phase", "three_phase"):
        raise ValueError("Unbekannter Phasenmodus.")
    priority = raw.get("priority")
    priority = number(priority, "Priorität", 1, 100) if priority is not None else None
    if priority is not None and int(priority) != priority:
        raise ValueError("Priorität muss ganzzahlig sein.")
    current = raw.get("current_a")
    if current is not None:
        current = number(current, "Ladestrom (A)", .1, 100)
    return dict(id=previous["id"] if previous else uuid4().hex, revision=previous["revision"]+1 if previous else 1,
                version=1, name=name, charge_point_id=string("charge_point_id"), priority=int(priority) if priority is not None else None,
                conditions=clean, start_time=start, end_time=end, phase=phase, current_a=current,
                enabled=False, status="inactive")


def evaluate(rule, local_time, *, price=None, pv=None, soc=None):
    """Pure AND conditions; missing input never triggers a rule."""
    t = local_time.strftime("%H:%M")
    start, end = rule["start_time"], rule["end_time"]
    if bool(start) != bool(end) or start and start == end:
        return "conditional", "Zeitfenster unvollständig oder Beginn gleich Ende"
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
    # Unused economic/PV conditions must not cause reads or checks on those inputs.
    relevant = {**config}
    if "price" not in rule["conditions"]: relevant["price"] = {}
    if "pv" not in rule["conditions"]: relevant.update(grid={},battery={},plants=[])
    report = configuration_checks(relevant, get_state, has_service)
    checks = []
    if not rule["name"]:
        checks.append({"label":"Regelname","status":"missing","detail":"Name fehlt","solution":"Eindeutigen Namen im Regeleditor eintragen."})
    if bool(rule["start_time"]) != bool(rule["end_time"]) or rule["start_time"] and rule["start_time"] == rule["end_time"]:
        checks.append({"label":"Zeitfenster","status":"missing","detail":"Beginn und Ende müssen unterschiedlich und beide angegeben sein.","solution":"Zweite Uhrzeit ergänzen oder beide Felder leeren."})
    if not point:
        checks.append({"label":"Aktiver Ladepunkt", "status":"missing", "detail":"Kein aktiver Ladepunkt ausgewählt","solution":"Im Regeleditor einen aktivierten Ladepunkt auswählen."})
    else:
        point_report = next((x for x in report["programs"] if x.get("id") == point["id"]), {})
        programs = point_report.get("functions",[])
        names = {"Schnellladen"}
        for k, label in (("price","Tarifoptimiertes Laden"),("pv","PV-Überschussladen"),("soc","Laden bis Ziel-SoC")):
            if k in rule["conditions"]: names.add(label)
        if rule["phase"]:
            checks.append(point_report.get("phase_modes",{}).get(rule["phase"],{"label":"Phasenmodus","status":"invalid","detail":"Gewählter Modus wird vom Ladepunkt nicht unterstützt","solution":"Technische Eigenschaften und Phasenmodus in E-Auto prüfen."}))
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
        bounds=effective_limits(point,get_state)
        lo, hi, step = (bounds[k] for k in ("min","max","step")) if bounds else (None,None,None)
        entity = point.get("bindings",{}).get("set_current",{}).get("entity_id")
        state = get_state(entity) if entity else None
        attrs = state.attributes if state else {}
        def fits(lo, hi, step):
            return all(isinstance(v,(float,int)) and not isinstance(v,bool) and isfinite(v) for v in (lo,hi,step)) and step > 0 and lo <= current <= hi and abs((current-lo)/step-round((current-lo)/step)) < 1e-6
        valid = bool(bounds and (current in bounds["choices"] if entity and entity.startswith("select.") else fits(lo,hi,step) and fits(attrs.get("min"),attrs.get("max"),attrs.get("step"))))
        if vehicle:
            vmin, vmax = vehicle.get("min_current_a"), vehicle.get("max_current_a")
            valid = valid and (vmin is None or vmin <= current) and (vmax is None or current <= vmax)
        checks.append({"label":"Ladestrom · Gerätegrenzen","status":"ready" if valid else "invalid","detail":f"{current:g} A · Wallbox: {lo}–{hi} A, Schritt {step} A; HA: {attrs.get('min')}–{attrs.get('max')} A, Schritt {attrs.get('step')} A","solution":("Zulässige Auswahl: "+", ".join(str(v) for v in amp_options(state).values()) if entity and entity.startswith("select.") else "Ladestrom innerhalb der Geräte- und HA-Grenzen einstellen; bei fehlenden Grenzen Herstellerdaten in E-Auto → Technische Eigenschaften ergänzen.") if not valid else ""})
        phases = {"single_phase":1,"three_phase":3}.get(rule["phase"])
        if not rule["phase"] and point.get("phases") in ("1","3"):
            phases = int(point["phases"])
        if phases and (point.get("phases") and str(phases) not in point["phases"] or vehicle and vehicle.get("phases") and str(phases) not in vehicle["phases"]):
            checks.append({"label":"Phasenwahl","status":"invalid","detail":"Gewählte Phase wird nicht unterstützt","solution":"Unterstützte Phasen in E-Auto prüfen oder Modus unverändert lassen."})
        elif phases and valid:
            power = current * 230 * phases / 1000
            limits = ([point["max_power_kw"]] if point.get("max_power_kw") else []) + ([vehicle["max_power_kw"]] if vehicle and vehicle.get("max_power_kw") else [])
            if any(not isinstance(v,(int,float)) or v <= 0 for v in limits) or any(power > v*1.01 for v in limits):
                checks.append({"label":"Nennleistung","status":"invalid","detail":"Leistungsgrenze überschritten","solution":"Maximale AC-Leistung in den technischen Eigenschaften ergänzen oder Ladestrom senken."})
                power = None
            elif limits:
                power = min(power,*limits)
    else:
        checks.append({"label":"Ladestrom","status":"missing","detail":"Stromvorgabe fehlt","solution":"Gewünschten Ladestrom in A im Regeleditor eintragen."})
    if point and rule["phase"]:
        phase_mapping = point.get("bindings",{}).get("set_phase",{}).get("mapping",{})
        if rule["phase"] not in phase_mapping:
            checks.append({"label":"Gewählter Phasenmodus","status":"missing","detail":"Konkrete HA-Option fehlt","solution":"Phasenmodus einstellen und vorhandene Auswahl (z.B. Auto) zuordnen."})
    uses_price = "price" in rule["conditions"]
    uses_pv = "pv" in rule["conditions"]
    uses_time = bool(rule["start_time"] or rule["end_time"])
    price_config = config.get("price", {}) if uses_price else {}
    binding = read_binding({"entity_id":price_config.get("price_entity")},field("Preis",unit="€/kWh",minimum=0,maximum=100),get_state,now)
    live_price = binding["value"] if binding["quality"] == "valid" else None
    forecast = build_tariff_forecast(price_config, now, zone, live_price) if uses_price else {
        "start":now.isoformat(), "end":(now+timedelta(hours=48)).isoformat(), "time_zone":zone,
        "current":{"import":{"price_eur_kwh":None,"source":"not_required"}},
        "lanes":{"import":[{"start":now.isoformat(),"end":(now+timedelta(hours=48)).isoformat(),
                            "tariff":{"price_eur_kwh":None,"source":"not_required"}}]}}

    if price_config.get("source") not in ("manual","ha_entity"):
        forecast["current"]["import"].update(price_eur_kwh=None,source="unknown")
        for segment in forecast["lanes"]["import"]:
            segment["tariff"].update(price_eur_kwh=None,source="unknown")
    budget = preview_from_config(config, get_state, now) if uses_pv else {"quality":"not_required","available_w":None}
    soc = read_binding(vehicle.get("bindings",{}).get("soc",{}),FIELDS["vehicles"]["soc"],get_state,now) if vehicle and "soc" in rule["conditions"] else {}
    current_tariff = forecast["current"]["import"]
    current_price = current_tariff["price_eur_kwh"] if current_tariff["source"] != "fallback" else None
    live = evaluate(rule, now.astimezone(ZoneInfo(zone)), price=current_price, pv=budget["available_w"],
                    soc=soc.get("value") if soc.get("quality") == "valid" else None)
    # Forecast never extrapolates reactive inputs. Split at minute and exact tariff boundaries.
    windows = []
    z = ZoneInfo(zone)
    for segment in forecast["lanes"]["import"]:
        left, end = (datetime.fromisoformat(segment[k]) for k in ("start","end"))
        price = segment["tariff"]["price_eur_kwh"]
        while left < end:
            right = min(end,left.replace(second=0,microsecond=0)+timedelta(minutes=1)) if uses_time else end
            status, reason = evaluate(rule,left.astimezone(z),price=price)
            if windows and (windows[-1]["status"],windows[-1]["reason"],windows[-1]["price"]) == (status,reason,price):
                windows[-1]["end"] = right.isoformat()
            else:
                windows.append(dict(start=left.isoformat(),end=right.isoformat(),status=status,reason=reason,price=price))
            left = right
    if "pv" in rule["conditions"] and budget["quality"] != "valid":
        checks.append({"label":"PV-Leistungsbudget","status":"offline","detail":"Vollständige aktuelle Messwerte fehlen","solution":"Netz-, PV-, Speicher- und Ladepunkt-Leistung in der Konfigurationsprüfung überprüfen."})
    if "pv" in rule["conditions"] and power is not None and live[0] == "eligible" and budget["available_w"] < power*1000:
        live = ("outside","PV-Überschuss reicht für den eingestellten Ladestrom nicht aus")
    ready = bool(checks) and all(c["status"]=="ready" for c in checks)
    physical = point_state(point,get_state) if point else {}
    connection = physical.get("connected")
    # Keep condition and readiness semantics separate; a fulfilled condition
    # never implies that a disconnected vehicle is actually able to charge.
    live_effect = ("Konfiguration unvollständig oder fehlerhaft" if not ready else
                   "Fahrzeug nicht verbunden · keine Ladung" if connection is False else
                   "Verbindung nicht eindeutig · keine Freigabe" if connection is None else
                   "Würde Laden freigeben (nur Vorschau)" if live[0]=="eligible" else
                   "Würde keine Freigabe auslösen")

    eligible = [w for w in windows if w["status"]=="eligible"]
    hours = sum((datetime.fromisoformat(w["end"])-datetime.fromisoformat(w["start"])).total_seconds()/3600 for w in eligible)
    # Upper bound, not a charging forecast; no assumption about connection/SoC.
    energy = round(power*hours,2) if (uses_time or uses_price) and power is not None and ready else None
    cost = round(sum(power*(datetime.fromisoformat(w["end"])-datetime.fromisoformat(w["start"])).total_seconds()/3600*w["price"] for w in eligible),2) if uses_price and energy is not None and all(w["price"] is not None for w in eligible) else None
    return dict(uses_price=uses_price,uses_pv=uses_pv,uses_time=uses_time,uses_soc="soc" in rule["conditions"],rule_name=rule["name"] or "Unbenannte Regel",point_name=point["name"] if point else None,action=dict(current_a=current,phase=rule["phase"]),forecast=forecast,windows=windows,checks=checks,ready=ready,live=dict(status=live[0],reason=live[1],effect=live_effect,pv_w=budget["available_w"]),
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
        occupied = {r["priority"] for r in rules if r is not old}
        if new["priority"] is None:
            new["priority"] = old["priority"] if old and old["priority"] not in occupied else next(n for n in range(1,MAX_RULES+1) if n not in occupied)
        elif new["priority"] in occupied:
            owner = next(r for r in rules if r is not old and r["priority"] == new["priority"])
            raise ValueError(f"Priorität {new['priority']} bereits vergeben an {owner['name'] or 'Unbenannte Regel'}. Bitte freie Priorität auswählen.")
        if old: rules[rules.index(old)] = new
        else: rules.append(new)
    else:
        raise ValueError("Unbekannte Aktion.")
    return {**records,"revision":records["revision"]+1,"rules":rules}


def migrate_priorities(records):
    """Preserve first assignment, reserve unique existing priorities, move only duplicates."""
    used = set()
    reserved = {r["priority"] for r in records["rules"] if r.get("priority") is not None}
    rules, changes = [], []
    for rule in records["rules"]:
        old = rule.get("priority")
        if old is None or old in used:
            new = next(n for n in [*range((old or 0)+1,MAX_RULES+1),*range(1,(old or 0)+1)] if n not in reserved and n not in used)
            changes.append(f"{rule['name'] or 'Unbenannte Regel'}: {old} → {new}")
            rule = {**rule,"priority":new,"revision":rule["revision"]+1}
        used.add(rule["priority"])
        rules.append(rule)
    if not changes:
        return records
    return {**records,"rules":rules,"revision":records["revision"]+1,"priority_notice":"Doppelte bisherige Prioritäten bereinigt: "+ "; ".join(changes)}
