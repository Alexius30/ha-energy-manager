"""Versioned declarative charging rules. Pure evaluation; no HA services."""
from datetime import datetime, timedelta, timezone
from math import isfinite
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

try:
    from .charging_simulation import simulate
    from .charging_limits import point_capabilities, require_setpoint
    from .rule_conditions import modules, boundaries, window_context, time_allowed, follow_up_check, nominal_pv_options
    from .tariff_forecast import build_tariff_forecast
    from .storage_protection import preview_from_config
    from .ev_state import effective_limits, point_state
    from .configuration_checks import configuration_checks
    from .entity_bindings import FIELDS, read_binding, field, amp_options
except ImportError:
    from charging_simulation import simulate
    from charging_limits import point_capabilities, require_setpoint
    from rule_conditions import modules, boundaries, window_context, time_allowed, follow_up_check, nominal_pv_options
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
    manual=raw.get("manual_program") is True
    if manual:
        clean={k:v for k,v in clean.items() if k=="soc"}
        raw={**raw,"automatic":False,"tariff":{},"pv":{},"follow_up":{}}
    tariff,pv,follow,control = modules(raw, clean, number)
    keep=raw.get("keep_on_restart",False)
    if type(keep) is not bool:raise ValueError("Neustartoption muss wahr/falsch sein.")
    return dict(keep_on_restart=keep,manual_program=manual,automatic=raw.get("automatic") is True,id=previous["id"] if previous else uuid4().hex, revision=previous["revision"]+1 if previous else 1,
                version=2, tariff=tariff, pv=pv, follow_up=follow, ha_control=control, name=name, charge_point_id=string("charge_point_id"), priority=int(priority) if priority is not None else None,
                conditions=clean, start_time=start, end_time=end, phase=phase, current_a=current,
                enabled=False, status="inactive")


def evaluate(rule, local_time, *, price=None, pv=None, soc=None, tariff_id=None, profile=None, future=False,pv_observation=None):
    """AND across enabled blocks; OR within the tariff allowlist."""
    target=rule["conditions"].get("soc")
    if target is not None and soc is not None and isfinite(soc) and soc>=target:
        return "outside","Ladeziel erreicht"
    start,end=rule["start_time"],rule["end_time"]
    if start and start==end:
        return "conditional","Beginn gleich Ende"
    tariff=rule["tariff"]
    if not time_allowed(local_time,start,end,profile if tariff["enabled"] else None):
        return "outside","Außerhalb des Zeitfensters"
    missing=[]
    if tariff["enabled"]:
        ids=tariff["zone_ids"]
        if ids==[] or ids is None and tariff["max_price"] is None: missing.append("Tarifauswahl")
        elif ids is not None and tariff_id not in ids: return "outside","Tarifzone nicht freigegeben"
        cap=tariff["max_price"]
        if cap is not None:
            if price is None or not isfinite(price): missing.append("Strompreis")
            elif price>cap: return "outside","Preisobergrenze überschritten"
    settings=rule["pv"]
    if settings["enabled"]:
        if any(settings.get(k) is None for k in ("start_w","stop_w","start_min","stop_min","grid_kw")) or settings["stop_w"]>settings["start_w"]:
            missing.append("PV-Konfiguration")
        elif future or pv is None or not isfinite(pv): missing.append("PV-Überschuss")
        elif pv_observation is not None:
            if not pv_observation["active"]: return "conditional",pv_observation["reason"]
        elif pv<settings["start_w"]: return "outside","PV-Startschwelle nicht erreicht"
        elif settings["start_min"]>0: missing.append("PV-Startdauer (noch nicht nachgewiesen)")
    target=rule["conditions"].get("soc")
    if target is not None:
        if soc is None or not isfinite(soc): missing.append("Fahrzeug-SoC")
        elif soc>=target: return "outside","Ladeziel erreicht"
    return ("conditional",", ".join(missing)+" · Prüfung erforderlich") if missing else ("eligible","Bedingungen erfüllt")

def preview_rule(rule, config, get_state, zone, now=None, has_service=None, records=None, shared_forecast=None, runtime=None, live_only=False):
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rule = {**rule, **{k:v for k,v in validate_rule(rule).items() if k in ("tariff","pv","follow_up","ha_control")}}
    uses_price=rule["tariff"]["enabled"]
    uses_pv=rule["pv"]["enabled"]
    ev = config.get("ev", {})
    point = next((p for p in ev.get("charge_points", []) if p["id"] == rule["charge_point_id"] and p.get("enabled", True)), None)
    vehicle_id = (point.get("selected_vehicle_id") or point.get("default_vehicle_id")) if point else None
    vehicle = next((v for v in ev.get("vehicles", []) if v["id"] == vehicle_id and v.get("enabled", True)), None)
    # Unused economic/PV conditions must not cause reads or checks on those inputs.
    relevant = {**config}
    if not uses_price: relevant["price"] = {}
    if not uses_pv: relevant.update(grid={},battery={},plants=[])
    report = configuration_checks(relevant, get_state, has_service)
    checks = []
    if not rule["name"]:
        checks.append({"label":"Regelname","status":"missing","detail":"Name fehlt","solution":"Eindeutigen Namen im Regeleditor eintragen."})
    if rule["start_time"] and rule["start_time"] == rule["end_time"]:
        checks.append({"label":"Zeitfenster","status":"missing","detail":"Beginn und Ende dürfen nicht gleich sein.","solution":"Eine Grenze entfernen oder unterschiedliche Uhrzeiten wählen."})
    if not point:
        checks.append({"label":"Aktiver Ladepunkt", "status":"missing", "detail":"Kein aktiver Ladepunkt ausgewählt","solution":"Im Regeleditor einen aktivierten Ladepunkt auswählen."})
    else:
        point_report = next((x for x in report["programs"] if x.get("id") == point["id"]), {})
        programs = point_report.get("functions",[])
        names = {"Schnellladen"}
        for k, label in (("price","Tarifoptimiertes Laden"),("pv","PV-Überschussladen"),("soc","Laden bis Ziel-SoC")):
            if (k=="price" and uses_price and (config.get("price",{}).get("source") not in ("manual","ha_entity") or rule["tariff"]["max_price"] is not None and (rule["tariff"]["zone_ids"] is None or "base_import" in rule["tariff"]["zone_ids"]))) or (k=="pv" and uses_pv) or (k=="soc" and (k in rule["conditions"] or rule["follow_up"]["enabled"])): names.add(label)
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
        try: require_setpoint(rule,{point["id"]:point_capabilities(point,vehicle,get_state)})
        except ValueError: valid=False
        checks.append({"label":"Ladestrom · Gerätegrenzen","status":"ready" if valid else "invalid","detail":f"{current:g} A · Wallbox: {lo}–{hi} A, Schritt {step} A; HA: {attrs.get('min')}–{attrs.get('max')} A, Schritt {attrs.get('step')} A","solution":("Zulässige Auswahl: "+", ".join(str(v) for v in amp_options(state).values()) if entity and entity.startswith("select.") else "Ladestrom innerhalb der Geräte- und HA-Grenzen einstellen; bei fehlenden Grenzen Herstellerdaten in E-Auto → Technische Eigenschaften ergänzen.") if not valid else ""})
        phases = {"single_phase":1,"three_phase":3}.get(rule["phase"])
        if not rule["phase"] and point.get("phases") in ("1","3"):
            phases = int(point["phases"])
        if phases and (point.get("phases") and str(phases) not in point["phases"] or vehicle and vehicle.get("phases") and str(phases) not in vehicle["phases"]):
            checks.append({"label":"Phasenwahl","status":"invalid","detail":"Gewählte Phase wird nicht unterstützt","solution":"Unterstützte Phasen in E-Auto prüfen oder Modus unverändert lassen."})
        elif phases and valid:
            power = current * 230 * phases / 1000
            # require_setpoint already applies the shared nameplate and current limits.
            # Report calculated AC power, not a value clipped to the rounded nameplate.
    else:
        checks.append({"label":"Ladestrom","status":"missing","detail":"Stromvorgabe fehlt","solution":"Gewünschten Ladestrom in A im Regeleditor eintragen."})
    if point and rule["phase"]:
        phase_mapping = point.get("bindings",{}).get("set_phase",{}).get("mapping",{})
        if rule["phase"] not in phase_mapping:
            checks.append({"label":"Gewählter Phasenmodus","status":"missing","detail":"Konkrete HA-Option fehlt","solution":"Phasenmodus einstellen und vorhandene Auswahl (z.B. Auto) zuordnen."})
    uses_time = bool(rule["start_time"] or rule["end_time"])
    price_config = config.get("price", {}) if uses_price else {}
    binding = read_binding({"entity_id":price_config.get("price_entity")},field("Preis",unit="€/kWh",minimum=0,maximum=100),get_state,now)
    live_price = binding["value"] if binding["quality"] == "valid" else None
    forecast = (shared_forecast or build_tariff_forecast(price_config, now, zone, live_price, live_only=live_only)) if uses_price else {
        "start":now.isoformat(), "end":(now+timedelta(hours=48)).isoformat(), "time_zone":zone,
        "current":{"import":{"price_eur_kwh":None,"source":"not_required"}},
        "lanes":{"import":[{"start":now.isoformat(),"end":(now+timedelta(hours=48)).isoformat(),
                            "tariff":{"price_eur_kwh":None,"source":"not_required"}}]}}

    if uses_price and price_config.get("source") not in ("manual","ha_entity"):
        forecast["current"]["import"].update(price_eur_kwh=None,source="unknown")
        for segment in forecast["lanes"]["import"]:
            segment["tariff"].update(price_eur_kwh=None,source="unknown")
    price_profiles={p["id"]:p for p in price_config.get("tariff_profiles",[]) if p.get("direction")=="import"}
    selected=rule["tariff"]["zone_ids"]
    if uses_price and (selected==[] or selected is None and rule["tariff"]["max_price"] is None or selected is not None and any(i!="base_import" and (i not in price_profiles or not price_profiles[i].get("enabled",True)) for i in selected)):
        checks.append({"label":"Tarifauswahl","status":"missing","detail":"Tarifauswahl fehlt oder enthält nicht verfügbare Zonen.","solution":"Aktive Bezugstarife auswählen oder Preisobergrenze festlegen."})
    if uses_pv and (any(rule["pv"][k] is None for k in ("start_w","stop_w","start_min","stop_min","grid_kw")) or rule["pv"]["stop_w"]>rule["pv"]["start_w"]):
        checks.append({"label":"PV-Hysterese","status":"missing","detail":"PV-Grenzen unvollständig oder Stoppschwelle größer als Startschwelle.","solution":"Alle PV-Grenzen setzen; Stopp ≤ Start."})
    budget_config=config if rule["pv"]["protection"]=="inherit" else {**config,"ev":{**ev,"storage_protection":{**ev.get("storage_protection",{}),"mode":"exclude"}}}
    budget = preview_from_config(budget_config, get_state, now,rule["charge_point_id"],accounting=(runtime or {}).get(rule["id"],{}).get("accounting")) if uses_pv else {"quality":"not_required","available_w":None}
    soc = read_binding(vehicle.get("bindings",{}).get("soc",{}),FIELDS["vehicles"]["soc"],get_state,now) if vehicle and ("soc" in rule["conditions"] or rule["follow_up"]["enabled"]) else {}
    current_tariff = forecast["current"]["import"]
    current_price = current_tariff["price_eur_kwh"] if current_tariff["source"] != "fallback" else None
    local=now.astimezone(ZoneInfo(zone))
    context=window_context(rule,price_config)
    profile=context(local,current_tariff.get("id"))
    # A running session proves that the start gate was passed. Live prices
    # still have to qualify. Never invent a future sensor reading.
    if (price_config.get("source")=="ha_entity" and rule["start_time"] and not rule["end_time"]
            and (runtime or {}).get("active_tariff_rule")==rule["id"]):
        profile={"carry":True,"start_time":rule["start_time"]}
    window_rule={**rule,"conditions":{},"pv":{"enabled":False}}
    window_status=evaluate(window_rule,local,price=current_price,tariff_id=current_tariff.get("id"),profile=profile)[0]
    live = evaluate(rule, local, price=current_price, pv=budget.get("pv_w"), tariff_id=current_tariff.get("id"), profile=profile,pv_observation=(runtime or {}).get(rule["id"]),
                    soc=soc.get("value") if soc.get("quality") == "valid" else None)
    follow=follow_up_check(rule,records or [],soc.get("value") if soc.get("quality")=="valid" else None,local,profile)
    if follow and follow["status"]!="ready": checks.append({"label":"Folgeregel","status":follow["status"],"detail":follow["detail"],"solution":"Andere passende Laderegel und Mindest-SoC wählen."})
    # Forecast never extrapolates reactive inputs. Split at minute and exact tariff boundaries.
    windows = []
    z = ZoneInfo(zone)
    if uses_time and not live_only:
        from bisect import bisect_right
        edges=boundaries(now,now+timedelta(hours=48),z,(rule["start_time"],rule["end_time"]),price_profiles.values())
    for segment in ([] if live_only else forecast["lanes"]["import"]):
        left, end = (datetime.fromisoformat(segment[k]) for k in ("start","end"))
        price = segment["tariff"]["price_eur_kwh"]
        while left < end:
            right = min(end,edges[bisect_right(edges,left)]) if uses_time else end
            moment=left.astimezone(z)
            key=segment["tariff"].get("id")
            window=context(moment,key)
            if (price_config.get("source")=="ha_entity" and key=="base_import" and price is None
                    and rule["tariff"]["max_price"] is not None and rule["start_time"] and not rule["end_time"]
                    and (moment.date()>local.date() or (runtime or {}).get("active_tariff_rule")==rule["id"])):
                window={"carry":True}
            status,reason=evaluate(rule,moment,price=price,tariff_id=key,profile=window,future=True)
            if windows and (windows[-1]["status"],windows[-1]["reason"],windows[-1]["price"],windows[-1]["tariff_id"]) == (status,reason,price,segment["tariff"].get("id")):
                windows[-1]["end"] = right.isoformat()
            else:
                windows.append(dict(start=left.isoformat(),end=right.isoformat(),status=status,reason=reason,tariff_id=segment["tariff"].get("id"),tariff=segment["tariff"].get("name"),price=price))
            left = right
    if uses_pv and rule["pv"]["dynamic_phase"] and rule["phase"]!="automatic":
        checks.append(dict(label="PV-Phasenwahl",status="invalid",detail="Automatik auswählen oder dynamischen Wechsel deaktivieren.",solution="Phasenmodus ändern."))
    if uses_pv and budget["quality"] != "valid":
        checks.append({"label":"PV-Leistungsbudget","status":"offline","detail":"Vollständige aktuelle Messwerte fehlen","solution":"Netz-, PV-, Speicher- und Ladepunkt-Leistung in der Konfigurationsprüfung überprüfen."})
    physical = point_state(point,get_state) if point else {}
    options=[]
    if uses_pv and point and budget["available_w"] is not None and rule["pv"]["grid_kw"] is not None:
        options=nominal_pv_options(point,vehicle,rule,budget["available_w"]+rule["pv"]["grid_kw"]*1000,physical.get("limits"),physical.get("active_phases"))
        if not options and live[0]=="eligible": live=("outside","Kein zulässiger Ladestrom im PV- und Netzbudget")
    if vehicle and "renault" in vehicle.get("manufacturer","").lower():
        button=vehicle.get("bindings",{}).get("start_charge",{}).get("entity_id","")
        if not button.startswith("button.") or (not live_only and getattr(get_state(button),"state","unavailable")=="unavailable"):
            checks.append(dict(label="Renault-Startbutton",status="missing",detail="Startaktion fehlt",solution="Ladevorgang starten zuordnen"))
    ready = bool(checks) and all(c["status"]=="ready" for c in checks)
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
    simulation=simulate(rule,point,vehicle,physical,checks,live,windows,power,soc)
    return dict(car=(vehicle or {}).get("name"),simulation=simulation,follow_up=follow, uses_price=uses_price,uses_pv=uses_pv,uses_time=uses_time,uses_soc="soc" in rule["conditions"],rule_name=rule["name"] or "Unbenannte Regel",point_name=point["name"] if point else None,action=dict(current_a=current,phase=rule["phase"]),forecast=forecast,windows=windows,checks=checks,ready=ready,live=dict(window_status=window_status,status=live[0],reason=live[1],effect=live_effect,pv_w=budget["available_w"],pv_options=options,pv_observation=(runtime or {}).get(rule["id"])),
                power_kw=power,energy_upper_kwh=energy,grid_cost_upper_eur=cost,activation_allowed=False,activation_reason=ACTIVATION_LOCK)


def anchor_window(rule,previous,instant,zone):
    """A new start-only rule cannot inherit a whole cheap day before its first start."""
    if rule["start_time"] and not rule["end_time"] and rule["tariff"]["enabled"]:
        same=previous and all(previous.get(k)==rule[k] for k in ("start_time","end_time","tariff"))
        if same and previous.get("window_since"):
            rule["window_since"]=previous["window_since"]
        elif not same:
            rule["window_since"]=instant.astimezone(ZoneInfo(zone)).date().isoformat()
    return rule


def update_rules(records, payload, *, instant=None, zone=None):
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
    if action == "set_preview_enabled" and old:
        if type(raw.get("enabled")) is not bool:
            raise ValueError("Ungültiger Regelstatus.")
        new={**old,"enabled":raw["enabled"],"status":"preview" if raw["enabled"] else "inactive","revision":old["revision"]+1}
        rules[rules.index(old)]=new
        return {**records,"revision":records["revision"]+1,"rules":rules}
    if action == "delete" and old:
        rules.remove(old)
    elif action == "save":
        if raw.get("id") and old is None:
            raise ValueError("Regel nicht mehr vorhanden.")
        if not old and len(rules) >= MAX_RULES:
            raise ValueError("Regellimit erreicht.")
        new = validate_rule(raw,old)
        if instant and zone:anchor_window(new,old,instant,zone)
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


def migrate_rule_modules(records):
    rules=[]
    for rule in records["rules"]:
        if rule.get("version")==1:
            clean=validate_rule(rule,rule)
            rules.append({**clean,"revision":rule["revision"]+1})
        else: rules.append(rule)
    return {**records,"rules":rules,"revision":records["revision"]+1} if rules!=records["rules"] else records


def preview_all(records, config, get_state, zone, now=None, has_service=None,runtime=None):
    """One clock, one tariff forecast; no per-rule future PV assumptions."""
    now=(now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    price=config.get("price",{})
    needs_price=any(validate_rule(r)["tariff"]["enabled"] for r in records)
    f=build_tariff_forecast(price,now,zone) if needs_price else None
    if f:
        # Current live reading is not available in a future schedule; each rule
        # calculates current price separately below.
        binding=read_binding({"entity_id":price.get("price_entity")},field("Preis",unit="€/kWh",minimum=0,maximum=100),get_state,now)
        if price.get("source")=="ha_entity" and f["current"]["import"]["source"]=="fallback" and binding["quality"]=="valid":
            f["current"]["import"].update(price_eur_kwh=binding["value"],source="sensor")
    rows=[]
    for rule in sorted(records,key=lambda r:r["priority"]):
        p=preview_rule(rule,config,get_state,zone,now,has_service,records,f,runtime)
        durations={status:round(sum((datetime.fromisoformat(w["end"])-datetime.fromisoformat(w["start"])).total_seconds()/3600 for w in p["windows"] if w["status"]==status),2) for status in ("eligible","conditional","outside")}
        known=[w for w in p["windows"] if w["status"]!="outside" and w["price"] is not None]
        price_hours=[((datetime.fromisoformat(w["end"])-datetime.fromisoformat(w["start"])).total_seconds()/3600,w["price"]) for w in known]
        duration=sum(h for h,_ in price_hours)
        stats={"min":min((v for _,v in price_hours),default=None),"max":max((v for _,v in price_hours),default=None),"average":sum(h*v for h,v in price_hours)/duration if duration else None}
        rows.append({"automatic":rule.get("automatic",False),"action":p["action"],"power_kw":p["power_kw"],"car":p.get("car"),"simulation":p["simulation"],"uses_price":p["uses_price"],"uses_time":p["uses_time"],"uses_pv":p["uses_pv"],"price_stats":stats,"id":rule["id"],"name":p["rule_name"],"point":p["point_name"],"priority":rule["priority"],"enabled":rule.get("enabled",False),"ready":p["ready"],"windows":p["windows"],"hours":durations,"live":p["live"],"energy_upper_kwh":p["energy_upper_kwh"],"grid_cost_upper_eur":p["grid_cost_upper_eur"]})
    return {"start":now.isoformat(),"end":(now+timedelta(hours=48)).isoformat(),"time_zone":zone,"forecast":f,"rules":rows}
