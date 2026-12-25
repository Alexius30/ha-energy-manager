"""EV configuration; no charging scheduler, services, or history collection."""
from dataclasses import dataclass
from datetime import datetime
import re
try:
    from .device_profiles import device_ids
    from .storage_protection import validate_protection
    from .entity_bindings import FIELDS, numeric_value, validate_binding
except ImportError:  # standalone tests
    from device_profiles import device_ids
    from storage_protection import validate_protection
    from entity_bindings import FIELDS, numeric_value, validate_binding

MAX_DEVICES = 20
RETIRED_ROLES = {"vehicles": {"capacity"}, "charge_points": {"active_phases"}}

def migrate_ev_config(ev):
    """Archive retired bindings; do not infer capacity or change confirmed mappings."""
    from copy import deepcopy
    ev = deepcopy(ev)
    for kind, retired in RETIRED_ROLES.items():
        items=ev.get(kind, [])
        if not isinstance(items,list):
            continue
        for device in items:
            if not isinstance(device,dict):
                continue
            bindings = device.get("bindings", {})
            if not isinstance(bindings,dict):
                continue
            for role in retired & bindings.keys():
                binding=bindings.pop(role)
                if not isinstance(binding,dict):
                    raise ValueError("Ungültige bisherige Entitätszuordnung.")
                if binding.get("entity_id"):
                    archive=device.setdefault("retired_bindings", {})
                    if not isinstance(archive,dict):
                        raise ValueError("Ungültiges Archiv bisheriger Entitätszuordnungen.")
                    archive[role]=binding
    return ev



def _text(value, label, required=False, limit=128):
    if not isinstance(value, str) or len(value) > limit or required and not value.strip():
        raise ValueError(f"{label}: Ungültiger Text.")
    return value.strip()


def _number(value, label, lo, hi):
    try:
        n = numeric_value(value)
    except (ValueError, TypeError):
        raise ValueError(f"{label}: Gültige Zahl erforderlich.") from None
    if not lo <= n <= hi:
        raise ValueError(f"{label}: Erlaubter Bereich {lo}–{hi}.")
    return n


def _optional_number(value, label, lo, hi):
    return None if value in (None, "") else _number(value, label, lo, hi)


def _boolean(value, label):
    if not isinstance(value, bool):
        raise ValueError(f"{label}: Ja oder Nein erforderlich.")
    return value


def validate_ev_config(config, get_state, *, previous=None, forbidden=frozenset()):
    """Validate device identities, exact units, mapping, references and technical limits."""
    if not isinstance(config, dict):
        raise ValueError("Ungültige E-Auto-Konfiguration.")
    previous = previous or {}
    if not isinstance(previous, dict):
        raise ValueError("Ungültige bisherige E-Auto-Konfiguration.")
    clean = {"storage_protection": validate_protection(config.get("storage_protection", previous.get("storage_protection", {})))}
    config = migrate_ev_config(config)
    previous = migrate_ev_config(previous)
    seen = set()
    for kind, fields in FIELDS.items():
        items = config.get(kind, [])
        if not isinstance(items, list) or len(items) > MAX_DEVICES:
            raise ValueError(f"Höchstens {MAX_DEVICES} Fahrzeuge bzw. Ladepunkte.")
        old_items = previous.get(kind, [])
        if not isinstance(old_items, list) or any(not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in old_items):
            raise ValueError("Ungültige bisherige Geräteliste.")
        old = {item["id"]: item for item in old_items}
        clean[kind] = []
        for obj in items:
            if not isinstance(obj, dict):
                raise ValueError("Ungültiger Gerätedatensatz.")
            identity = obj.get("id")
            if not isinstance(identity, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", identity) or identity in seen:
                raise ValueError("Geräte benötigen eindeutige IDs.")
            seen.add(identity)
            device = {"id": identity, "name": _text(obj.get("name", ""), "Name", limit=64) or ("Neues E-Auto" if kind == "vehicles" else "Neuer Ladepunkt"),
                      "manufacturer": _text(obj.get("manufacturer", ""), "Hersteller"),
                      "ha_device_id": _text(obj.get("ha_device_id", old.get(identity, {}).get("ha_device_id", "")), "HA-Gerät", limit=128),
                      "model": _text(obj.get("model", ""), "Modell"),
                      "enabled": _boolean(obj.get("enabled", True), "Aktiv"),
                      "max_power_kw": _optional_number(obj.get("max_power_kw"), "Maximale AC-Leistung (kW)", 0.1, 100),
                      "min_current_a": _optional_number(obj.get("min_current_a"), "Minimaler Ladestrom (A)", 0.1, 100),
                      "max_current_a": _optional_number(obj.get("max_current_a"), "Maximaler Ladestrom (A)", 0.1, 100)}
            archived = old.get(identity, {}).get("retired_bindings", {})
            supplied = obj.get("retired_bindings", {})
            if not isinstance(supplied,dict) or not isinstance(archived,dict) or set(supplied)-RETIRED_ROLES[kind] or set(archived)-RETIRED_ROLES[kind]:
                raise ValueError("Ungültiges Archiv bisheriger Entitätszuordnungen.")
            if archived or supplied:
                device["retired_bindings"] = {**supplied, **archived}
            device["ha_device_ids"] = device_ids(obj, old.get(identity, {}))
            device["ha_device_id"] = next(iter(device["ha_device_ids"]), "")
            if device["min_current_a"] is not None and device["max_current_a"] is not None and device["min_current_a"] > device["max_current_a"]:
                raise ValueError("Minimaler Ladestrom darf nicht größer als der maximale sein.")
            phases = obj.get("phases") or ""
            if phases not in ("", "1", "3", "1,3"):
                raise ValueError("Unterstützte AC-Ladephasen auswählen.")
            device["phases"] = phases
            bindings = obj.get("bindings", {})
            if not isinstance(bindings, dict) or set(bindings) - set(fields):
                raise ValueError("Ungültige Messwert- oder Steuerungszuordnung.")
            device["bindings"] = {
                role: validate_binding(bindings.get(role, {}), spec, get_state,
                                       previous=old.get(identity, {}).get("bindings", {}).get(role),
                                       forbidden=forbidden, allow_incomplete=True)
                for role, spec in fields.items()
            }
            if kind == "vehicles":
                device["inherit_limits"] = _boolean(obj.get("inherit_limits",False),"Wallboxgrenzen")
                if device["inherit_limits"]:
                    device.update(max_power_kw=None,min_current_a=None,max_current_a=None,phases="")
                cap = obj.get("capacity_kwh")
                device["capacity_kwh"] = None if cap in (None, "") else _number(cap, "Batteriekapazität (kWh)", 0.1, 300)
                device["standard_target"] = _optional_number(obj.get("standard_target", 80), "Standard-Ladeziel (%)", 0, 100)
                device["year"] = None if obj.get("year") in (None, "") else _number(obj["year"], "Baujahr", 1900, 2200)
                device["efficiency"] = None if obj.get("efficiency") in (None, "") else _number(obj["efficiency"], "Ladeeffizienz (%)", 1, 100)
                device["image"] = _text(obj.get("image", ""), "Bildpfad", limit=512)
                if device["image"] and not device["image"].startswith("/local/"):
                    raise ValueError("Fahrzeugbild muss unter /local/ liegen.")
            else:
                device["location"] = _text(obj.get("location", ""), "Standort")
                device["auto_phase"] = _boolean(obj.get("auto_phase", False), "Wallbox-Automatik")
                device["installation_max_current_a"] = _optional_number(obj.get("installation_max_current_a"), "Installationsgrenze je Phase (A)", 0.1, 100)
                device["installation_max_power_kw"] = _optional_number(obj.get("installation_max_power_kw"), "Installationsgrenze (kW)", 0.1, 100)
                device["current_step_a"] = _optional_number(obj.get("current_step_a"), "Stromschrittweite (A)", 0.01, 100)
                for name in ("default_vehicle_id", "selected_vehicle_id"):
                    device[name] = _text(obj.get(name, ""), "Fahrzeugzuordnung", limit=64)
            # A primary control is unique. Read-only aliases (e.g. select mode)
            # are valid, but independent controls must not compete.
            controls = [device["bindings"][k]["entity_id"] for k, spec in fields.items() if spec["control"] and device["bindings"][k]["entity_id"]]
            if len(controls) != len(set(controls)):
                raise ValueError("Eine Steuerungsentität darf nicht mehrere Funktionen steuern.")
            clean[kind].append(device)
    vehicles = {v["id"]: v for v in clean["vehicles"]}
    exclusive = set()
    for point in clean["charge_points"]:
        for key in ("default_vehicle_id", "selected_vehicle_id"):
            vid = point[key]
            if vid and vid not in vehicles:
                raise ValueError("Zugeordnetes Fahrzeug existiert nicht.")
            if vid and not vehicles[vid]["enabled"]:
                point[key] = ""
        vid = point["selected_vehicle_id"]
        if vid and point["enabled"]:
            if vid in exclusive:
                raise ValueError("Ein Fahrzeug kann nicht gleichzeitig zwei Ladepunkten manuell zugeordnet sein.")
            exclusive.add(vid)
    # A physical meter may be read repeatedly, but never assigned to multiple
    # independently counted devices. Control targets also have a single owner.
    for collection, role in (("vehicles", "soc"), ("charge_points", "power"), ("charge_points", "energy_total"), ("charge_points", "energy_session")):
        ids = [d["bindings"][role]["entity_id"] for d in clean[collection] if d["enabled"] and d["bindings"][role]["entity_id"]]
        if len(set(ids)) != len(ids):
            raise ValueError("Messquelle mehrfach als eigenständiges Gerät zugeordnet.")
    meters = [d["bindings"][role]["entity_id"] for d in clean["charge_points"] if d["enabled"]
              for role in ("energy_total", "energy_session") if d["bindings"][role]["entity_id"]]
    if len(set(meters)) != len(meters):
        raise ValueError("Gesamtenergie- und Sitzungszähler müssen getrennte Messquellen sein.")
    controls = [b["entity_id"] for kind, fields in FIELDS.items() for d in clean[kind] if d["enabled"]
                for key, b in d["bindings"].items() if fields[key]["control"] and b["entity_id"]]
    if len(set(controls)) != len(controls):
        raise ValueError("Steuerungsentität mehreren Geräten zugeordnet.")
    return clean


def assign_vehicle(config, point_id, vehicle_id):
    """Change only the assignment, without touching unrelated settings or live devices."""
    from copy import deepcopy
    if not isinstance(point_id, str) or not isinstance(vehicle_id, str):
        raise ValueError("Ungültige Fahrzeugzuordnung.")
    updated = deepcopy(config)
    point = next((p for p in updated.get("charge_points", []) if p["id"] == point_id and p["enabled"]), None)
    if point is None:
        raise ValueError("Aktiver Ladepunkt nicht gefunden.")
    if vehicle_id and not any(v["id"] == vehicle_id and v["enabled"] for v in updated.get("vehicles", [])):
        raise ValueError("Aktives Fahrzeug nicht gefunden.")
    if vehicle_id and any(p["id"] != point_id and p["enabled"] and p.get("selected_vehicle_id") == vehicle_id for p in updated["charge_points"]):
        raise ValueError("Fahrzeug bereits manuell einem anderen Ladepunkt zugeordnet.")
    point["selected_vehicle_id"] = vehicle_id
    return updated


@dataclass(frozen=True)
class ChargingSession:
    """Future history contract only; no session collector is started."""
    id: str
    charge_point_id: str
    vehicle_id: str | None
    connected_at: datetime
    disconnected_at: datetime | None = None
    start_soc: float | None = None
    end_soc: float | None = None
    interval_ids: tuple[str, ...] = ()
    # Energy and monetary sums will reference canonical intervals, not a second ledger.


@dataclass(frozen=True)
class ChargingSegment:
    session_id: str
    start: datetime
    end: datetime
    interval_ids: tuple[str, ...] = ()
    program_id: str | None = None
