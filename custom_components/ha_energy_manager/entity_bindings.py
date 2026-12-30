"""Read-only, typed references to existing Home Assistant entities."""
from datetime import datetime, timezone
from math import isfinite
import re


def field(label, domains=("sensor",), unit=None, *, required=False, modes=(), control=False,
          minimum=None, maximum=None, max_age=None):
    return dict(label=label, domains=list(domains), unit=unit, required=required,
                modes=list(modes), control=control, minimum=minimum, maximum=maximum, max_age=None)


PHASE_MODES = ("automatic", "single_phase", "three_phase")
CHARGE_STATES = ("disconnected", "connected", "waiting", "charging", "paused", "completed", "error", "unavailable")
BOOL = ("yes", "no")
VEHICLE_FIELDS = {
    "start_charge": field("Renault · Ladevorgang starten (Pflicht bei Renault)", ("button",), control=True),
    "soc": field("Batterie-Ladezustand", unit="%", required=True, minimum=0, maximum=100, max_age=3600),
    "available_energy": field("Verfügbare Batterieenergie", unit="kWh", minimum=0, max_age=3600),
    "admissible_power": field("Zulässige Fahrzeug-Ladeleistung", unit="kW", minimum=0, max_age=3600),
    "range": field("Restreichweite", unit="km", minimum=0, max_age=3600),
    "power": field("Fahrzeug-Ladeleistung", unit="W", minimum=0),
    "status": field("Ladestatus", modes=CHARGE_STATES, max_age=3600),
    "charging": field("Fahrzeug lädt", ("binary_sensor", "sensor"), modes=BOOL, max_age=3600),
    "connected": field("Ladekabel verbunden", ("binary_sensor", "sensor"), modes=BOOL),
    "limit": field("Fahrzeug-Ladelimit", ("sensor", "number"), "%", minimum=0, maximum=100, max_age=3600),
    "remaining": field("Verbleibende Ladezeit", unit="min", minimum=0),
    "location": field("Fahrzeugstandort", ("device_tracker",), max_age=3600),
    "odometer": field("Kilometerstand", unit="km", minimum=0, max_age=3600),
    "temperature": field("Batterietemperatur", unit="°C", max_age=3600),
    "consumption": field("Durchschnittsverbrauch", unit="kWh/100 km", minimum=0, max_age=3600),
    "set_limit": field("Ladelimit einstellen", ("number",), "%", control=True, minimum=0, maximum=100),
}
POINT_FIELDS = {
    "power": field("Aktuelle Ladeleistung", unit="W", required=True, minimum=0),
    "energy_total": field("Gesamtenergiezähler", unit="kWh", minimum=0, max_age=None),
    "energy_session": field("Energie der aktuellen Sitzung", unit="kWh", minimum=0),
    "connected": field("Fahrzeug verbunden", ("binary_sensor", "sensor"), modes=BOOL),
    "status": field("Ladestatus", modes=CHARGE_STATES),
    "charging": field("Aktiver Ladevorgang", ("binary_sensor", "sensor"), modes=BOOL),
    "allowed": field("Ladefreigabestatus", ("binary_sensor", "sensor", "switch"), modes=BOOL),
    "available": field("Wallbox verfügbar", ("binary_sensor", "sensor"), modes=BOOL),
    "error": field("Fehler vorhanden", ("binary_sensor", "sensor"), modes=BOOL),
    "current_limit": field("Eingestellter Ladestrom", ("sensor", "number"), "A", minimum=0),
    "allowed_current": field("Erlaubter Ladestrom", unit="A", minimum=0),
    **{f"current_l{i}": field(f"Strom L{i}", unit="A", minimum=0) for i in range(1, 4)},
    **{f"voltage_l{i}": field(f"Spannung L{i}", unit="V", minimum=0) for i in range(1, 4)},
    "phase_mode": field("Eingestellter Phasenmodus", ("sensor", "select", "number", "switch"), modes=PHASE_MODES),
    "temperature": field("Temperatur", unit="°C"),
    "rfid": field("RFID / Fahrzeugkennung"),
    "enable": field("Laden freigeben / sperren", ("switch", "select"), modes=(*BOOL,"neutral"), control=True),
    "set_current": field("Ladestrom einstellen", ("number","select"), "A", control=True, minimum=0),
    "set_phase": field("Phasenmodus einstellen", ("select", "number", "switch"), modes=PHASE_MODES, control=True),
    "set_power": field("Ladeleistung begrenzen", ("number",), "W", control=True, minimum=0),
    "reset": field("Wallbox zurücksetzen", ("button",), control=True),
}
# Only these energy roles explicitly accept Wh as an alternative to kWh.
for role in ("energy_total", "energy_session"):
    POINT_FIELDS[role]["accepted_units"] = ["kWh", "Wh"]
for spec in (VEHICLE_FIELDS["status"], POINT_FIELDS["status"]):
    spec["multi_mapping"] = True
POINT_FIELDS["error"]["fault_enum"] = True
POINT_FIELDS["set_current"]["amp_select"] = True
FIELDS = {"vehicles": VEHICLE_FIELDS, "charge_points": POINT_FIELDS}
# Semantic role, independent of whether an incomplete configuration can be saved.
for kind, specs in FIELDS.items():
    for role, spec in specs.items():
        required_for = ({"soc":"Ziel-SoC"} if kind == "vehicles" else {
            "power":"Alle Laderegeln", "connected":"Alle Laderegeln (oder Ladestatus)",
            "status":"Verbindung / Fehler", "enable":"Alle Laderegeln", "set_current":"Alle Laderegeln",
            "set_phase":"Phasenwahl", "allowed":"Freigabe-Rückmeldung",
            "current_l1":"Phasenerkennung", "current_l2":"Phasenerkennung", "current_l3":"Phasenerkennung"
        }).get(role)
        if role=="start_charge": required_for="Renault"
        spec["required_for"] = required_for
        spec["category"] = ("control" if spec["control"] else "measurement" if required_for else "optional")



def state_options(state, domain):
    if domain in ("switch", "binary_sensor"):
        return ["on", "off"]
    return list(state.attributes.get("options") or []) if state else []


def numeric_value(value):
    if isinstance(value, bool):
        raise ValueError("Keine Zahl")
    result = float(value)
    if not isfinite(result):
        raise ValueError("Keine endliche Zahl")
    return result


def amp_options(state):
    """Only explicit ampere selections (or entity metadata A) are accepted."""
    if not state:
        return {}
    result = {}
    for option in state_options(state,"select"):
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*A",str(option),re.I)
        if not match and state.attributes.get("unit_of_measurement") != "A":
            return {}
        try:
            n = numeric_value(match.group(1) if match else option)
        except (ValueError,TypeError):
            return {}
        if n <= 0 or n in result: return {}
        result[n] = option
    return result


def unit_matches(state, spec, entity):
    if spec["unit"] is None: return True
    if spec.get("amp_select") and entity.startswith("select."):
        return bool(amp_options(state))
    return state.attributes.get("unit_of_measurement") in spec.get("accepted_units", [spec["unit"]])


def validate_binding(binding, spec, get_state, *, previous=None, forbidden=frozenset(), allow_incomplete=False):
    if not isinstance(binding, dict):
        raise ValueError("Ungültige Entitätszuordnung.")
    entity = binding.get("entity_id") or ""
    if not entity:
        if spec["required"] and not allow_incomplete:
            raise ValueError(f"{spec['label']}: Entität erforderlich.")
        return {"entity_id": "", "mapping": {}}
    if not isinstance(entity, str) or not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", entity) or entity.split(".")[0] not in spec["domains"] or entity in forbidden:
        raise ValueError(f"{spec['label']}: Nicht erlaubte Entität.")
    state = get_state(entity)
    unchanged = isinstance(previous, dict) and previous.get("entity_id") == entity
    if state is None and not unchanged:
        raise ValueError(f"{spec['label']}: Entität nicht vorhanden.")
    if state is not None and spec["unit"] is not None and not unit_matches(state,spec,entity):
        if not unchanged:
            raise ValueError(f"{spec['label']}: Einheit {spec['unit']} erforderlich.")
    mapping = binding.get("mapping", {})
    if not isinstance(mapping, dict) or set(mapping) - set(spec["modes"]):
        raise ValueError(f"{spec['label']}: Ungültige Statuszuordnung.")
    mapping = {key: value for key, value in mapping.items() if value != ""}
    if spec.get("multi_mapping"):
        if any(not isinstance(v,(str,list)) or isinstance(v,list) and len(v)>64 for v in mapping.values()):
            raise ValueError(f"{spec['label']}: Ungültige Statuswerte.")
        raw_values = [value for v in mapping.values() for value in (v if isinstance(v,list) else [v])]
    else:
        raw_values = list(mapping.values())
    if any(not isinstance(value, str) or not value or len(value) > 128 for value in raw_values) or len(set(raw_values)) != len(raw_values):
        raise ValueError(f"{spec['label']}: Statuswerte müssen eindeutig sein.")
    domain = entity.split(".")[0]
    options = state_options(state, domain)
    if options and any(value not in options for value in raw_values) and not (unchanged and mapping == previous.get("mapping")):
        raise ValueError(f"{spec['label']}: Option nicht verfügbar.")
    if domain == "number" and spec["modes"]:
        if len({numeric_value(v) for v in mapping.values()}) != len(mapping):
            raise ValueError(f"{spec['label']}: Numerische Statuswerte müssen eindeutig sein.")
        for value in mapping.values():
            number = numeric_value(value)
            if state:
                lo, hi = state.attributes.get("min"), state.attributes.get("max")
                if lo is not None and number < float(lo) or hi is not None and number > float(hi):
                    raise ValueError(f"{spec['label']}: Modus außerhalb des Wertebereichs.")
                step = state.attributes.get("step")
                if lo is not None and step and abs((number-float(lo))/float(step)-round((number-float(lo))/float(step))) > 1e-6:
                    raise ValueError(f"{spec['label']}: Ungültige Schrittweite.")
    if spec["control"] and spec["modes"] and domain == "switch" and not mapping:
        if set(BOOL).issubset(spec["modes"]):
            mapping = {"yes": "on", "no": "off"}
    if spec["control"] and spec["modes"] and not mapping and not allow_incomplete:
        raise ValueError(f"{spec['label']}: Betriebsmodi zuordnen.")
    return {"entity_id": entity, "mapping": mapping}


def read_binding(binding, spec, get_state, now=None):
    """State, quality and timestamps, no HA entity publication or service calls."""
    entity = binding.get("entity_id")
    state = get_state(entity) if entity else None
    result = dict(entity_id=entity, value=None, unit=spec["unit"], quality="not_configured" if not entity else "unavailable", updated_at=None)
    if not state:
        return result
    if state.attributes.get("restored") is True:
        return {**result,"quality":"unavailable","raw":"restored"}
    if state.state in ("unknown", "unavailable"):
        return {**result, "quality": state.state, "raw": state.state}
    stamp = getattr(state, "last_reported", None) or getattr(state, "last_updated", None)
    if stamp:
        result["updated_at"] = stamp.isoformat()
    raw = state.state
    if spec["unit"] and not unit_matches(state,spec,entity):
        return {**result, "quality": "unsupported_unit"}
    if spec["unit"]:
        try:
            value = next(k for k,v in amp_options(state).items() if v == raw) if spec.get("amp_select") and entity.startswith("select.") else numeric_value(raw)
        except (TypeError, ValueError, StopIteration):
            return {**result, "quality": "invalid_value"}
        if spec.get("accepted_units") and state.attributes.get("unit_of_measurement") == "Wh":
            value /= 1000
        if spec["minimum"] is not None and value < spec["minimum"] or spec["maximum"] is not None and value > spec["maximum"]:
            return {**result, "quality": "invalid_value"}
    elif spec["modes"]:
        mapping = binding.get("mapping", {})
        if set(BOOL).issubset(spec["modes"]) and not mapping and entity.split(".")[0] in ("switch", "binary_sensor"):
            mapping = {"yes": "on", "no": "off"}
        try:
            value = next((mode for mode, option in mapping.items() if raw in (option if isinstance(option,list) else [option]) or (entity.startswith("number.") and numeric_value(option) == numeric_value(raw))), None)
        except (ValueError, TypeError):
            value = None
        if value is None and spec.get("fault_enum") and mapping.get("no"):
            value = "yes" # Any other advertised option is conservatively considered a fault.
        if value is None:
            return {**result, "raw": raw, "quality": "unmapped"}
    else:
        value = raw
    return {**result, "value": value, "raw": raw, "quality": "valid"}
