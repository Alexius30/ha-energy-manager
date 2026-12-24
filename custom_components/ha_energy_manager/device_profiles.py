"""Shared configuration metadata and site profiles (no device operations)."""
try:
    from .entity_bindings import FIELDS, field
except ImportError:
    from entity_bindings import FIELDS, field

PROFILES = {
    **FIELDS,
    "pv": {"power_entity": field("PV-Erzeugungsleistung", unit="W"), "energy_entity": field("PV-Erzeugungszähler", unit="kWh")},
    "grid": {"power_entity": field("Netzleistung", unit="W"), "import_energy_entity": field("Netzbezug", unit="kWh"), "export_energy_entity": field("Netzeinspeisung", unit="kWh")},
    "battery": {"power_entity": field("Speicherleistung", unit="W"), "soc_entity": field("Speicher-Ladezustand", unit="%")},
    "price": {"price_entity": field("Strompreis", unit="€/kWh")},
}


def device_ids(value, previous=None):
    """Keep legacy device IDs, bound input sizes, and preserve omitted metadata."""
    previous = previous or {}
    ids = value.get("ha_device_ids", None)
    if ids is None:
        if "ha_device_id" in value:
            ids = [value["ha_device_id"]] if value["ha_device_id"] else []
        else:
            ids = previous.get("ha_device_ids", [previous["ha_device_id"]] if previous.get("ha_device_id") else [])
    if not isinstance(ids, list) or len(ids) > 10 or any(not isinstance(i, str) or not i or len(i) > 128 for i in ids):
        raise ValueError("Ungültige HA-Geräteauswahl.")
    return list(dict.fromkeys(ids))
