"""Canonical, extensible energy data model and accounting primitives.

This module is deliberately Home Assistant independent. Every configured source,
measured interval and financial valuation uses the same schema so additional
meters and assets can be added without changing the accounting engine.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from math import isfinite
from typing import Any

ENERGY_MODEL_VERSION = 1
FLOW_TYPES = {
    "pv_generation", "grid_import", "grid_export",
    "home_consumption", "battery_charge", "battery_discharge", "pv_self_consumption",
}
FLOW_FIELDS = {flow: flow + "_kwh" for flow in FLOW_TYPES}
QUALITY_LEVELS = {"measured", "estimated", "incomplete"}
DIRECTIONS = {"import", "feed_in"}


def _iso(value: datetime | str) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    parsed = datetime.fromisoformat(value)
    return parsed.isoformat()


def make_energy_source(
    source_id: str, entity_id: str | None, asset_id: str,
    measurement_type: str, unit: str, role: str, *,
    enabled: bool = True, metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return one validated, stable source definition."""
    if not source_id or len(source_id) > 128:
        raise ValueError("source_id muss 1 bis 128 Zeichen lang sein.")
    if not asset_id or len(asset_id) > 128:
        raise ValueError("asset_id muss 1 bis 128 Zeichen lang sein.")
    if measurement_type not in {"power", "energy", "state_of_charge"}:
        raise ValueError("Nicht unterstützter measurement_type.")
    expected = {"power": "W", "energy": "kWh", "state_of_charge": "%"}[measurement_type]
    if unit != expected:
        raise ValueError(f"{measurement_type} benötigt die kanonische Einheit {expected}.")
    if not role or len(role) > 64:
        raise ValueError("role muss 1 bis 64 Zeichen lang sein.")
    return {
        "source_id": source_id, "entity_id": entity_id, "asset_id": asset_id,
        "measurement_type": measurement_type, "unit": unit, "role": role,
        "enabled": bool(enabled), "metadata": deepcopy(metadata or {}),
    }


def sources_from_config(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the canonical source registry from the currently supported setup UI."""
    sources: list[dict[str, Any]] = []
    for plant in config.get("plants", []):
        asset_id = f"pv:{plant['id']}"
        if plant.get("power_entity"):
            sources.append(make_energy_source(
                f"{asset_id}:power", plant["power_entity"], asset_id,
                "power", "W", "pv_power",
            ))
        if plant.get("energy_entity"):
            sources.append(make_energy_source(
                f"{asset_id}:energy", plant["energy_entity"], asset_id,
                "energy", "kWh", "pv_generation",
            ))
    grid = config.get("grid", {})
    for field, source_id, measurement, unit, role in (
        ("power_entity", "grid:power", "power", "W", "grid_power"),
        ("import_energy_entity", "grid:import", "energy", "kWh", "grid_import"),
        ("export_energy_entity", "grid:export", "energy", "kWh", "grid_export"),
    ):
        if grid.get(field):
            sources.append(make_energy_source(source_id, grid[field], "house:grid", measurement, unit, role))
    battery = config.get("battery", {})
    for field, source_id, measurement, unit, role in (
        ("power_entity", "battery:power", "power", "W", "battery_power"),
        ("soc_entity", "battery:soc", "state_of_charge", "%", "battery_state_of_charge"),
    ):
        if battery.get(field):
            sources.append(make_energy_source(source_id, battery[field], "house:battery", measurement, unit, role))
    if grid.get("export_energy_entity"):
        sources.append(make_energy_source(
            "derived:pv_self_consumption", None, "house:pv", "energy", "kWh", "pv_self_consumption",
        ))
    if grid.get("power_entity") and config.get("plants"):
        sources.append(make_energy_source(
            "derived:home_consumption", None, "house", "energy", "kWh", "home_consumption",
        ))
    if battery.get("power_entity"):
        sources.extend([
            make_energy_source("battery:charge", None, "house:battery", "energy", "kWh", "battery_charge"),
            make_energy_source("battery:discharge", None, "house:battery", "energy", "kWh", "battery_discharge"),
        ])
    # EV sources are registered but never sampled into the accounting ledger
    # until session collection is explicitly implemented.
    ev = config.get("ev", {})
    for kind, prefix, roles in (
        ("vehicles", "vehicle", (("soc", "state_of_charge", "%"), ("power", "power", "W"))),
        ("charge_points", "charge_point", (("power", "power", "W"), ("energy_total", "energy", "kWh"), ("energy_session", "energy", "kWh"))),
    ):
        for device in ev.get(kind, []):
            if not device.get("enabled", True):
                continue
            asset_id = f"{prefix}:{device['id']}"
            for field, measurement, unit in roles:
                entity = device.get("bindings", {}).get(field, {}).get("entity_id")
                if entity:
                    sources.append(make_energy_source(f"{asset_id}:{field}", entity, asset_id,
                                                      measurement, unit, f"ev_{prefix}_{field}"))
    return sources


def make_energy_consumer(
    consumer_id: str, asset_id: str, name: str, category: str, *,
    enabled: bool = True, metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Define a generic metered or allocated consumer without adding device logic."""
    if not consumer_id or len(consumer_id) > 128:
        raise ValueError("consumer_id muss 1 bis 128 Zeichen lang sein.")
    if not asset_id or not name or not category:
        raise ValueError("asset_id, name und category sind erforderlich.")
    return {
        "consumer_id": consumer_id, "asset_id": asset_id, "name": name,
        "category": category, "enabled": bool(enabled),
        "metadata": deepcopy(metadata or {}),
    }


def make_energy_allocation(
    interval_id: str, consumer_id: str, energy_kwh: float, *,
    allocation_method: str, quality: str = "estimated",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Allocate part of an upstream interval without creating extra site energy."""
    amount = float(energy_kwh)
    if not interval_id or not consumer_id or not allocation_method:
        raise ValueError("Intervall, Verbraucher und Zuordnungsmethode sind erforderlich.")
    if not isfinite(amount) or amount < 0:
        raise ValueError("Zuordnungsenergie muss endlich und nicht negativ sein.")
    if quality not in QUALITY_LEVELS:
        raise ValueError("Unbekannte Datenqualitätsstufe.")
    identity = "|".join((interval_id, consumer_id, str(round(amount, 9)), allocation_method))
    return {
        "id": sha256(identity.encode("utf-8")).hexdigest(),
        "interval_id": interval_id, "consumer_id": consumer_id,
        "energy_kwh": round(amount, 9), "unit": "kWh",
        "allocation_method": allocation_method, "quality": quality,
        "metadata": deepcopy(metadata or {}),
    }


def make_energy_interval(
    source_id: str, asset_id: str, flow_type: str,
    start: datetime | str, end: datetime | str, energy_kwh: float, *,
    quality: str = "measured", provenance: str = "home_assistant_meter",
    source_version_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a canonical energy interval with deterministic identity."""
    if flow_type not in FLOW_TYPES:
        raise ValueError("Unbekannter Energiefluss.")
    if quality not in QUALITY_LEVELS:
        raise ValueError("Unbekannte Datenqualitätsstufe.")
    start_iso, end_iso = _iso(start), _iso(end)
    start_dt, end_dt = datetime.fromisoformat(start_iso), datetime.fromisoformat(end_iso)
    if (start_dt.tzinfo is None) != (end_dt.tzinfo is None):
        raise ValueError("Intervallbeginn und -ende müssen beide Zeitzonen besitzen oder beide ohne Zeitzone sein.")
    try:
        if end_dt <= start_dt:
            raise ValueError("Intervallende muss nach Intervallbeginn liegen.")
    except TypeError as err:
        raise ValueError("Intervallbeginn und -ende verwenden inkompatible Zeitzonen.") from err
    amount = float(energy_kwh)
    if not isfinite(amount) or amount < 0:
        raise ValueError("Intervallenergie muss endlich und nicht negativ sein.")
    identity = "|".join((source_id, source_version_id or "unversioned", flow_type, start_iso, end_iso))
    return {
        "id": sha256(identity.encode("utf-8")).hexdigest(),
        "schema_version": ENERGY_MODEL_VERSION,
        "source_id": source_id, "source_version_id": source_version_id,
        "asset_id": asset_id, "flow_type": flow_type,
        "start": start_iso, "end": end_iso, "energy_kwh": round(amount, 9),
        "unit": "kWh", "quality": quality, "provenance": provenance,
        "metadata": deepcopy(metadata or {}),
    }


def integrate_power_interval(
    source_id: str, asset_id: str, flow_type: str,
    previous_time: datetime, current_time: datetime,
    previous_power_w: float, current_power_w: float, *,
    max_gap_seconds: int = 300, source_version_id: str | None = None,
) -> dict[str, Any] | None:
    """Integrate two power samples by trapezoidal rule; reject stale gaps."""
    if current_time <= previous_time:
        return None
    seconds = (current_time - previous_time).total_seconds()
    if seconds > max_gap_seconds or seconds <= 0:
        return None
    previous, current = float(previous_power_w), float(current_power_w)
    if not isfinite(previous) or not isfinite(current) or previous < 0 or current < 0:
        return None
    energy = ((previous + current) / 2.0) * seconds / 3_600_000
    if energy <= 0:
        return None
    return make_energy_interval(
        source_id, asset_id, flow_type, previous_time, current_time, energy,
        quality="estimated", provenance="trapezoidal_power_integration",
        source_version_id=source_version_id,
        metadata={"sample_seconds": round(seconds, 3)},
    )


def make_energy_valuation(
    interval_id: str, segment_start: datetime | str, segment_end: datetime | str,
    direction: str, energy_kwh: float, price_eur_kwh: float, *,
    tariff_id: str | None = None, tariff_version_id: str | None = None,
    valuation_type: str | None = None, quality: str = "estimated",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a frozen cost/revenue valuation; later tariff edits cannot alter it."""
    if direction not in DIRECTIONS:
        raise ValueError("Ungültige Tarifrichtung.")
    energy, price = float(energy_kwh), float(price_eur_kwh)
    if not isfinite(energy) or energy < 0 or not isfinite(price) or price < 0:
        raise ValueError("Energie und Preis müssen endlich und nicht negativ sein.")
    if quality not in QUALITY_LEVELS:
        raise ValueError("Unbekannte Datenqualitätsstufe.")
    start_iso, end_iso = _iso(segment_start), _iso(segment_end)
    start_dt, end_dt = datetime.fromisoformat(start_iso), datetime.fromisoformat(end_iso)
    if (start_dt.tzinfo is None) != (end_dt.tzinfo is None):
        raise ValueError("Bewertungsbeginn und -ende müssen beide Zeitzonen besitzen oder beide ohne Zeitzone sein.")
    try:
        if end_dt <= start_dt:
            raise ValueError("Bewertungsende muss nach Bewertungsbeginn liegen.")
    except TypeError as err:
        raise ValueError("Bewertungsbeginn und -ende verwenden inkompatible Zeitzonen.") from err
    kind = valuation_type or ("cost" if direction == "import" else "revenue")
    if kind not in {"cost", "revenue", "avoided_cost"}:
        raise ValueError("Ungültiger Bewertungstyp.")
    amount = round(energy * price, 9)
    identity = "|".join((interval_id, start_iso, end_iso, kind, tariff_version_id or tariff_id or "base"))
    return {
        "id": sha256(identity.encode("utf-8")).hexdigest(),
        "schema_version": ENERGY_MODEL_VERSION, "interval_id": interval_id,
        "start": start_iso, "end": end_iso, "direction": direction,
        "energy_kwh": round(energy, 9), "price_eur_kwh": round(price, 9),
        "amount_eur": amount, "currency": "EUR",
        "tariff_id": tariff_id, "tariff_version_id": tariff_version_id,
        "valuation_type": kind, "quality": quality,
        "metadata": deepcopy(metadata or {}),
    }


def ensure_energy_schema(data: dict[str, Any]) -> dict[str, Any]:
    """Add the canonical schema containers without discarding legacy records."""
    candidate = deepcopy(data)
    candidate.setdefault("energy_model_version", 0)
    for key, default in (
        ("energy_sources", []), ("energy_assets", []), ("energy_consumers", []),
        ("energy_allocations", []), ("energy_intervals", []),
        ("energy_valuations", []), ("daily_energy", {}),
        ("daily_financials", {}), ("tariff_versions", []),
        ("billing_periods", []), ("energy_power_samples", {}), ("energy_meter_baselines", {}), ("energy_interval_buffers", {}), ("energy_processed_interval_ids", []),
    ):
        candidate.setdefault(key, deepcopy(default))
    for key, expected in (
        ("energy_sources", list), ("energy_assets", list), ("energy_consumers", list),
        ("energy_allocations", list), ("energy_intervals", list),
        ("energy_valuations", list), ("daily_energy", dict),
        ("daily_financials", dict), ("tariff_versions", list),
        ("billing_periods", list), ("energy_power_samples", dict), ("energy_meter_baselines", dict), ("energy_interval_buffers", dict), ("energy_processed_interval_ids", list),
    ):
        if not isinstance(candidate.get(key), expected):
            raise ValueError(f"Datenspeicher-Feld '{key}' besitzt einen ungültigen Typ.")
    for key in ("energy_sources", "energy_assets", "energy_consumers", "energy_allocations", "energy_intervals", "energy_valuations", "tariff_versions"):
        if any(not isinstance(item, dict) for item in candidate[key]):
            raise ValueError(f"Datensätze in '{key}' müssen Objekte sein.")
    for row in candidate["daily_energy"].values():
        if isinstance(row, dict):
            row.setdefault("observed_flows", [])
            row.setdefault("quality_flags", [])
            row.setdefault("pv_self_consumption_kwh", None)
    for row in candidate["daily_financials"].values():
        if isinstance(row, dict):
            row.setdefault("observed_valuations", [])
            row.setdefault("quality_flags", [])
    return candidate


def sync_energy_sources(
    data: dict[str, Any], config: dict[str, Any],
    effective_at: datetime | str | None = None,
) -> dict[str, Any]:
    """Version source assignments; retired entity mappings remain auditable."""
    candidate = ensure_energy_schema(data)
    effective = _iso(effective_at or datetime.now().astimezone())
    desired = sources_from_config(config)
    active = {
        item.get("source_id"): item for item in candidate["energy_sources"]
        if item.get("enabled", True) and item.get("valid_to") is None
    }
    desired_ids = {item["source_id"] for item in desired}
    retained = []
    for old in candidate["energy_sources"]:
        if old.get("enabled", True) and old.get("valid_to") is None and old.get("source_id") not in desired_ids:
            retired = deepcopy(old)
            retired["enabled"] = False
            retired["valid_to"] = effective
            retained.append(retired)
        else:
            retained.append(old)
    current_sources = []
    for source in desired:
        old = active.get(source["source_id"])
        if old and old.get("entity_id") == source.get("entity_id") and old.get("asset_id") == source.get("asset_id"):
            current_sources.append(old)
            continue
        if old:
            retired = deepcopy(old)
            retired["enabled"] = False
            retired["valid_to"] = effective
            retained = [item for item in retained if item.get("source_version_id") != old.get("source_version_id")]
            retained.append(retired)
        version_identity = "|".join((source["source_id"], str(source.get("entity_id")), effective))
        source["source_version_id"] = sha256(version_identity.encode("utf-8")).hexdigest()
        source["valid_from"] = effective
        source["valid_to"] = None
        current_sources.append(source)
    candidate["energy_sources"] = retained + [
        item for item in current_sources if item not in retained
    ]
    assets = {"house": {"asset_id": "house", "asset_type": "site", "name": config.get("display_name", "Haus")}}
    for source in current_sources:
        asset_id = source["asset_id"]
        if asset_id == "house:grid":
            assets[asset_id] = {"asset_id": asset_id, "asset_type": "grid_connection", "name": "Netzanschluss"}
        elif asset_id == "house:battery":
            assets[asset_id] = {"asset_id": asset_id, "asset_type": "storage", "name": "Hausbatterie"}
        elif asset_id == "house:pv":
            assets[asset_id] = {"asset_id": asset_id, "asset_type": "energy_aggregate", "name": "PV-Eigenverbrauch"}
        elif asset_id.startswith("pv:"):
            plant_id = asset_id.split(":", 1)[1]
            plant = next((item for item in config.get("plants", []) if item.get("id") == plant_id), {})
            assets[asset_id] = {"asset_id": asset_id, "asset_type": "generation", "name": plant.get("name", plant_id)}
    # Preserve stable device identity even without optional energy meters.
    for kind, prefix, asset_type in (
        ("vehicles", "vehicle", "electric_vehicle"),
        ("charge_points", "charge_point", "charge_point"),
    ):
        for device in config.get("ev", {}).get(kind, []):
            if device.get("enabled", True):
                asset_id = f"{prefix}:{device['id']}"
                assets[asset_id] = {"asset_id": asset_id, "asset_type": asset_type, "name": device["name"]}
    previous_assets = candidate["energy_assets"]
    current_assets = []
    for asset_id, asset in assets.items():
        previous = next((item for item in reversed(previous_assets) if item.get("asset_id") == asset_id and item.get("enabled", True) and item.get("valid_to") is None), None)
        current = deepcopy(previous) if previous else deepcopy(asset)
        current.update(asset)
        current.setdefault("valid_from", effective)
        current["valid_to"] = None
        current["enabled"] = True
        current_assets.append(current)
    retired_assets = []
    active_ids = set(assets)
    for old_asset in previous_assets:
        if not old_asset.get("enabled", True) or old_asset.get("valid_to") is not None:
            retired_assets.append(old_asset)
        elif old_asset.get("asset_id") not in active_ids:
            retired = deepcopy(old_asset)
            retired["enabled"] = False
            retired["valid_to"] = effective
            retired_assets.append(retired)
    candidate["energy_assets"] = retired_assets + current_assets
    # Consumers identify metered AC loads; a vehicle attached to a charge
    # point is not a second separately counted grid consumer.
    consumers = {item["consumer_id"]: item for item in candidate["energy_consumers"]}
    active_consumers = set()
    for point in config.get("ev", {}).get("charge_points", []):
        if point.get("enabled", True):
            asset_id = f"charge_point:{point['id']}"
            consumer_id = f"consumer:{asset_id}"
            active_consumers.add(consumer_id)
            consumers[consumer_id] = make_energy_consumer(consumer_id, asset_id, point["name"], "ev_charging")
    for identity, item in consumers.items():
        if item.get("category") == "ev_charging" and identity not in active_consumers:
            item["enabled"] = False
    candidate["energy_consumers"] = list(consumers.values())
    # No allocations or new site-flow records are generated in this phase.
    return candidate


def _add_daily_energy(daily: dict[str, Any], interval: dict[str, Any]) -> None:
    start = datetime.fromisoformat(interval["start"])
    end = datetime.fromisoformat(interval["end"])
    total_seconds = (end - start).total_seconds()
    daily_quality = interval["quality"]
    if (total_seconds > 300 or start.date() != end.date()) and daily_quality == "measured":
        daily_quality = "estimated"
    cursor = start
    while cursor < end:
        midnight = datetime.combine(cursor.date() + timedelta(days=1), datetime.min.time(), tzinfo=cursor.tzinfo)
        stop = min(end, midnight)
        fraction = (stop - cursor).total_seconds() / total_seconds
        day_key = cursor.date().isoformat()
        row = daily.setdefault(day_key, {
            "pv_generation_kwh": 0.0, "grid_import_kwh": 0.0,
            "grid_export_kwh": 0.0, "home_consumption_kwh": 0.0,
            "battery_charge_kwh": 0.0, "battery_discharge_kwh": 0.0,
            "pv_self_consumption_kwh": None, "observed_flows": [], "quality_flags": [],
        })
        flow_type = interval["flow_type"]
        field = FLOW_FIELDS.get(flow_type)
        if flow_type not in row["observed_flows"]:
            row["observed_flows"].append(flow_type)
        if field in row:
            current = row.get(field)
            if field == "pv_self_consumption_kwh" and current is None:
                current = 0.0
            row[field] = round(float(current or 0) + interval["energy_kwh"] * fraction, 9)
        if daily_quality != "measured" and daily_quality not in row["quality_flags"]:
            row["quality_flags"].append(daily_quality)
        cursor = stop


def _add_daily_valuation(daily: dict[str, Any], valuation: dict[str, Any]) -> None:
    """Add an immutable valuation amount to the affected local calendar days."""
    start = datetime.fromisoformat(valuation["start"])
    end = datetime.fromisoformat(valuation["end"])
    seconds = (end - start).total_seconds()
    if seconds <= 0:
        return
    daily_quality = valuation.get("quality", "estimated")
    if (seconds > 300 or start.date() != end.date()) and daily_quality == "measured":
        daily_quality = "estimated"
    field = {
        "cost": "grid_import_cost_eur",
        "revenue": "feed_in_revenue_eur",
        "avoided_cost": "avoided_grid_cost_eur",
    }.get(valuation["valuation_type"])
    if field is None:
        raise ValueError("Unbekannter Bewertungstyp.")
    cursor = start
    while cursor < end:
        midnight = datetime.combine(cursor.date() + timedelta(days=1), time.min, tzinfo=cursor.tzinfo)
        stop = min(end, midnight)
        fraction = (stop - cursor).total_seconds() / seconds
        row = daily.setdefault(cursor.date().isoformat(), {
            "grid_import_cost_eur": 0.0, "feed_in_revenue_eur": 0.0,
            "avoided_grid_cost_eur": 0.0, "net_energy_cost_eur": 0.0,
            "observed_valuations": [], "quality_flags": [],
        })
        row[field] = round(float(row.get(field, 0)) + float(valuation["amount_eur"]) * fraction, 9)
        if valuation["valuation_type"] not in row["observed_valuations"]:
            row["observed_valuations"].append(valuation["valuation_type"])
        if daily_quality != "measured" and daily_quality not in row["quality_flags"]:
            row["quality_flags"].append(daily_quality)
        row["net_energy_cost_eur"] = round(
            float(row.get("grid_import_cost_eur", 0)) - float(row.get("feed_in_revenue_eur", 0)), 9
        )
        cursor = stop


def _refresh_daily_derived(data: dict[str, Any]) -> None:
    """Refresh net cash costs without rewriting historic energy quantities."""
    for row in data["daily_financials"].values():
        cost = float(row.get("grid_import_cost_eur", 0))
        revenue = float(row.get("feed_in_revenue_eur", 0))
        row["net_energy_cost_eur"] = round(cost - revenue, 9)


def mark_daily_flow_observed(data: dict[str, Any], day: date, flow_type: str) -> dict[str, Any]:
    """Record a valid source even when its energy delta is exactly zero."""
    candidate = ensure_energy_schema(data)
    row = candidate["daily_energy"].setdefault(day.isoformat(), {
        "pv_generation_kwh": 0.0, "grid_import_kwh": 0.0,
        "grid_export_kwh": 0.0, "home_consumption_kwh": 0.0,
        "battery_charge_kwh": 0.0, "battery_discharge_kwh": 0.0,
        "pv_self_consumption_kwh": None, "observed_flows": [], "quality_flags": [],
    })
    if flow_type not in row["observed_flows"]:
        row["observed_flows"].append(flow_type)
    return candidate


def mark_daily_quality(data: dict[str, Any], day: date, flag: str) -> dict[str, Any]:
    """Attach an explicit incomplete/estimated-data marker to a daily rollup."""
    candidate = ensure_energy_schema(data)
    row = candidate["daily_energy"].setdefault(day.isoformat(), {
        "pv_generation_kwh": 0.0, "grid_import_kwh": 0.0,
        "grid_export_kwh": 0.0, "home_consumption_kwh": 0.0,
        "battery_charge_kwh": 0.0, "battery_discharge_kwh": 0.0,
        "pv_self_consumption_kwh": None, "observed_flows": [], "quality_flags": [],
    })
    if flag not in row["quality_flags"]:
        row["quality_flags"].append(flag)
    return candidate


def append_energy_interval(
    data: dict[str, Any], interval: dict[str, Any],
    valuations: list[dict[str, Any]] | None = None,
    history_provider: Any | None = None,
) -> dict[str, Any]:
    """Aggregate a raw interval, update daily rollups, and buffer its history."""
    candidate = ensure_energy_schema(data)
    processed = candidate.get("energy_processed_interval_ids", [])
    buffered = any(
        interval["id"] in item.get("input_interval_ids", [])
        for item in candidate.get("energy_interval_buffers", {}).values()
    )
    already_exists = interval["id"] in processed or buffered or any(
        item.get("id") == interval["id"] for item in candidate["energy_intervals"]
    )
    repository = history_provider
    if repository is None:
        try:
            from .history_provider import HomeAssistantStoreHistoryProvider
        except ImportError:
            from history_provider import HomeAssistantStoreHistoryProvider
        repository = HomeAssistantStoreHistoryProvider()
    candidate = repository.append_records(candidate, deepcopy(interval), deepcopy(valuations or []))
    if already_exists:
        return candidate
    _add_daily_energy(candidate["daily_energy"], interval)
    for valuation in valuations or []:
        _add_daily_valuation(candidate["daily_financials"], valuation)
    _refresh_daily_derived(candidate)
    return candidate


def flush_completed_intervals(
    data: dict[str, Any], now: datetime, history_provider: Any | None = None,
) -> dict[str, Any]:
    """Freeze completed five-minute history buckets in the active provider."""
    candidate = ensure_energy_schema(data)
    repository = history_provider
    if repository is None:
        try:
            from .history_provider import HomeAssistantStoreHistoryProvider
        except ImportError:
            from history_provider import HomeAssistantStoreHistoryProvider
        repository = HomeAssistantStoreHistoryProvider()
    return repository.flush_completed(candidate, now)


def create_tariff_version(
    tariff: dict[str, Any], effective_at: datetime | str, *,
    version_id: str | None = None,
) -> dict[str, Any]:
    """Freeze a tariff rule and price as a versioned historical object."""
    effective = _iso(effective_at)
    # Include the complete tariff rule in the identity. Price-only identities
    # collide when a schedule/name/validity/source changes at the same effective
    # timestamp while keeping the same price, which would break auditability.
    identity_payload = json.dumps(
        {"tariff": tariff, "effective_at": effective},
        sort_keys=True, separators=(",", ":"), default=str,
    )
    identity = version_id or sha256(identity_payload.encode("utf-8")).hexdigest()
    return {
        "tariff_version_id": identity, "tariff_id": str(tariff.get("id", "base")),
        "name": str(tariff.get("name", "Grundtarif")),
        "direction": tariff.get("direction", "import"),
        "price_eur_kwh": float(tariff.get("price_eur_kwh", 0)),
        "valid_from": tariff.get("valid_from"),
        "valid_to": tariff.get("valid_to"),
        "effective_at": effective, "effective_to": None,
        "start_time": tariff.get("start_time"), "end_time": tariff.get("end_time"),
        "weekdays": list(tariff.get("weekdays", range(7))),
        "enabled": tariff.get("enabled", True),
        "is_base": bool(tariff.get("is_base", False)),
        "source": tariff.get("source", "manual"),
        "source_entity_id": tariff.get("source_entity_id"),
        "schema_version": ENERGY_MODEL_VERSION,
    }


def pv_meter_intervals_aligned(
    pv_bounds: list[tuple[datetime, datetime]],
    expected_meter_count: int,
    export_previous_time: str | None,
    export_quality: str,
) -> bool:
    """Require every configured PV meter and export meter to cover one identical interval.

    Partial plant readings must never be treated as total PV generation for
    self-consumption or avoided-cost calculations.
    """
    if expected_meter_count <= 0 or len(pv_bounds) != expected_meter_count:
        return False
    if export_quality != "normal" or not export_previous_time:
        return False
    first = pv_bounds[0]
    if any(bounds != first for bounds in pv_bounds):
        return False
    try:
        return datetime.fromisoformat(export_previous_time) == first[0]
    except (TypeError, ValueError):
        return False


def summarize_period(data: dict[str, Any], start_date: str, end_date: str) -> dict[str, Any]:
    """Aggregate canonical energy and financial records for an inclusive date range."""
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if end < start:
        raise ValueError("Zeitraumende liegt vor dem Beginn.")
    energy_totals: dict[str, float] = {}
    finance_totals: dict[str, float] = {}
    flags: set[str] = set()
    observed_flows: set[str] = set()
    observed_valuations: set[str] = set()
    flow_day_counts: dict[str, int] = {}
    days_with_data: set[str] = set()
    expected_days = (end - start).days + 1
    self_consumption_complete = True
    has_export_meter = any(item.get("role") == "grid_export" for item in data.get("energy_sources", []))
    cursor = start
    while cursor <= end:
        key = cursor.isoformat()
        daily_energy = data.get("daily_energy", {}).get(key, {})
        if daily_energy:
            days_with_data.add(key)
        day_flows = set(daily_energy.get("observed_flows", []))
        for flow in day_flows:
            observed_flows.add(flow)
            flow_day_counts[flow] = flow_day_counts.get(flow, 0) + 1
        if has_export_meter and "pv_self_consumption_incomplete" in daily_energy.get("quality_flags", []):
            self_consumption_complete = False
        if has_export_meter and "pv_generation" in day_flows and float(daily_energy.get("pv_generation_kwh", 0) or 0) > 0 and not isinstance(daily_energy.get("pv_self_consumption_kwh"), (int, float)):
            self_consumption_complete = False
            flags.add("pv_self_consumption_incomplete")
        for flow, field in FLOW_FIELDS.items():
            value = daily_energy.get(field)
            if flow in day_flows and isinstance(value, (int, float)):
                energy_totals[field] = energy_totals.get(field, 0.0) + float(value)
        flags.update(daily_energy.get("quality_flags", []))
        daily_finance = data.get("daily_financials", {}).get(key, {})
        day_valuations = set(daily_finance.get("observed_valuations", []))
        for kind, field in (
            ("cost", "grid_import_cost_eur"),
            ("revenue", "feed_in_revenue_eur"),
            ("avoided_cost", "avoided_grid_cost_eur"),
        ):
            value = daily_finance.get(field)
            if kind in day_valuations and isinstance(value, (int, float)):
                finance_totals[field] = finance_totals.get(field, 0.0) + float(value)
        if day_valuations.intersection({"cost", "revenue"}):
            finance_totals["net_energy_cost_eur"] = finance_totals.get("net_energy_cost_eur", 0.0) + float(daily_finance.get("net_energy_cost_eur", 0))
        observed_valuations.update(day_valuations)
        flags.update(daily_finance.get("quality_flags", []))
        cursor += timedelta(days=1)
    pv_self = energy_totals.get("pv_self_consumption_kwh", 0.0)
    import_energy = energy_totals.get("grid_import_kwh", 0.0)
    export_energy = energy_totals.get("grid_export_kwh", 0.0)
    for flow, count in flow_day_counts.items():
        if count < expected_days:
            flags.add("flow_coverage_incomplete:" + flow)
    if not self_consumption_complete:
        energy_totals.pop("pv_self_consumption_kwh", None)
    return {
        "period_start": start_date, "period_end": end_date,
        "energy_kwh": {key: round(value, 6) for key, value in energy_totals.items()},
        "observed_flows": sorted(observed_flows),
        "observed_valuations": sorted(observed_valuations),
        "flow_coverage": {flow: {"days_with_data": count, "days_with_any_data": len(days_with_data), "days_expected": expected_days, "coverage_ratio": round(count / expected_days, 9)} for flow, count in flow_day_counts.items()},
        "financial_eur": {key: round(value, 6) for key, value in finance_totals.items()},
        "pv_self_consumption_ratio": round(pv_self / energy_totals["pv_generation_kwh"], 6)
        if has_export_meter and "pv_self_consumption" in observed_flows and self_consumption_complete and "pv_self_consumption_kwh" in energy_totals
        and energy_totals.get("pv_generation_kwh", 0) > 0 else None,
        "grid_import_effective_price_eur_kwh": round(
            finance_totals.get("grid_import_cost_eur", 0) / import_energy, 6
        ) if import_energy > 0 else None,
        "net_energy_cost_eur": round(
            finance_totals.get("grid_import_cost_eur", 0) - finance_totals.get("feed_in_revenue_eur", 0), 6
        ),
        "quality_flags": sorted(flags),
    }

def migrate_legacy_energy_data(data: dict[str, Any]) -> dict[str, Any]:
    """One-time, additive migration from the pre-unified ledger.

    Existing daily totals/costs remain authoritative for their historical days.
    Legacy interval details are normalized into the canonical record shapes but
    are not re-aggregated, which prevents double-counting those daily totals.
    """
    candidate = ensure_energy_schema(data)
    if candidate.get("energy_model_version", 0) >= ENERGY_MODEL_VERSION:
        return candidate
    for day, old in candidate.get("daily_totals", {}).items():
        row = candidate["daily_energy"].setdefault(day, {
            "pv_generation_kwh": 0.0, "grid_import_kwh": 0.0,
            "grid_export_kwh": 0.0, "home_consumption_kwh": 0.0,
            "battery_charge_kwh": 0.0, "battery_discharge_kwh": 0.0,
            "pv_self_consumption_kwh": None, "observed_flows": [], "quality_flags": [],
        })
        for source, target, flow in (
            ("pv_production_kwh", "pv_generation_kwh", "pv_generation"),
            ("grid_import_kwh", "grid_import_kwh", "grid_import"),
            ("grid_export_kwh", "grid_export_kwh", "grid_export"),
        ):
            if source in old:
                row[target] = float(old[source])
                if flow not in row["observed_flows"]:
                    row["observed_flows"].append(flow)
        row["quality_flags"] = sorted(set(row.get("quality_flags", [])) | set(old.get("quality_flags", [])))
    for day, old in candidate.get("daily_costs", {}).items():
        row = candidate["daily_financials"].setdefault(day, {
            "grid_import_cost_eur": 0.0, "feed_in_revenue_eur": 0.0,
            "avoided_grid_cost_eur": 0.0, "net_energy_cost_eur": 0.0,
            "observed_valuations": [], "quality_flags": [],
        })
        row["grid_import_cost_eur"] = float(old.get("grid_import_cost_eur", 0.0))
        row["feed_in_revenue_eur"] = float(old.get("feed_in_revenue_eur", 0.0))
        row["net_energy_cost_eur"] = float(old.get(
            "net_energy_cost_eur",
            row["grid_import_cost_eur"] - row["feed_in_revenue_eur"],
        ))
        if "grid_import_cost_eur" in old and "cost" not in row["observed_valuations"]:
            row["observed_valuations"].append("cost")
        if "feed_in_revenue_eur" in old and "revenue" not in row["observed_valuations"]:
            row["observed_valuations"].append("revenue")
        row["quality_flags"] = sorted(set(row.get("quality_flags", [])) | set(old.get("quality_flags", [])))
    known_tariff_versions = {item.get("tariff_version_id") for item in candidate["tariff_versions"]}
    for legacy_tariff in candidate.get("price_history", []):
        if not isinstance(legacy_tariff, dict):
            continue
        recorded = legacy_tariff.get("recorded_at")
        if not recorded:
            continue
        try:
            datetime.fromisoformat(recorded)
            price = float(legacy_tariff.get("price_eur_kwh", 0))
            effective_to = legacy_tariff.get("valid_to")
            if effective_to:
                datetime.fromisoformat(effective_to)
            direction = legacy_tariff.get("direction", "import")
            if direction not in DIRECTIONS or not isfinite(price) or price < 0:
                continue
        except (TypeError, ValueError):
            continue
        legacy_id = "legacy:" + str(legacy_tariff.get("id") or recorded + ":" + str(legacy_tariff.get("tariff_id")))
        if legacy_id in known_tariff_versions:
            continue
        profile_valid_from = legacy_tariff.get("valid_from")
        if not isinstance(profile_valid_from, str) or len(profile_valid_from) != 10:
            profile_valid_from = None
        candidate["tariff_versions"].append({
            "tariff_version_id": legacy_id,
            "tariff_id": str(legacy_tariff.get("tariff_id") or legacy_tariff.get("id") or "legacy"),
            "name": legacy_tariff.get("name") or "Historischer Tarif",
            "direction": direction,
            "price_eur_kwh": price,
            "valid_from": profile_valid_from, "valid_to": None,
            "effective_at": recorded, "effective_to": effective_to,
            "start_time": legacy_tariff.get("start_time"),
            "end_time": legacy_tariff.get("end_time"),
            "weekdays": list(legacy_tariff.get("weekdays", range(7))),
            "enabled": legacy_tariff.get("enabled", True),
            "is_base": bool(legacy_tariff.get("is_base", False)),
            "source": "legacy_price_history",
            "schema_version": ENERGY_MODEL_VERSION,
        })
        known_tariff_versions.add(legacy_id)
    known_intervals = {item.get("id") for item in candidate["energy_intervals"]}
    known_valuations = {item.get("id") for item in candidate["energy_valuations"]}
    for legacy in candidate.get("cost_intervals", []):
        try:
            start, end = legacy["start"], legacy["end"]
            for direction, flow, amount_key, calc_key in (
                ("import", "grid_import", "import_kwh", "import_calculation"),
                ("feed_in", "grid_export", "export_kwh", "export_calculation"),
            ):
                amount = float(legacy.get(amount_key, 0.0))
                if amount <= 0:
                    continue
                interval = make_energy_interval(
                    "legacy:grid:" + direction, "house:grid", flow,
                    start, end, amount, quality="estimated",
                    provenance="migrated_legacy_cost_interval",
                    source_version_id="legacy:" + str(legacy.get("id")),
                    metadata={"legacy_interval_id": legacy.get("id")},
                )
                if interval["id"] not in known_intervals:
                    candidate["energy_intervals"].append(interval)
                    known_intervals.add(interval["id"])
                calculation = legacy.get(calc_key) or {}
                if not isinstance(calculation, dict):
                    continue
                for segment in calculation.get("segments", []):
                    if not isinstance(segment, dict):
                        continue
                    valuation = make_energy_valuation(
                        interval["id"], segment["start"], segment["end"],
                        direction, float(segment.get("energy_kwh", 0)),
                        float(segment.get("price_eur_kwh", 0)),
                        tariff_id=segment.get("tariff_id"),
                        tariff_version_id="legacy:" + str(segment.get("tariff_id") or "base"),
                        quality="estimated",
                        metadata={"legacy_interval_id": legacy.get("id")},
                    )
                    if valuation["id"] not in known_valuations:
                        candidate["energy_valuations"].append(valuation)
                        known_valuations.add(valuation["id"])
        except (KeyError, TypeError, ValueError):
            # Preserve the original legacy record; invalid legacy data must not
            # prevent the rest of the user's history from being migrated.
            continue
    _refresh_daily_derived(candidate)
    candidate["energy_model_version"] = ENERGY_MODEL_VERSION
    return candidate

def append_meter_interval(
    data: dict[str, Any], source_id: str, asset_id: str, flow_type: str,
    start: datetime, end: datetime, energy_kwh: float, *,
    direction: str, tariff_profiles: list[dict[str, Any]],
    fallback_price: float, tariff_versions: list[dict[str, Any]] | None = None,
    interval_quality: str = "measured", valuation_quality: str = "estimated",
    provenance: str = "home_assistant_cumulative_meter",
    valuation_type: str | None = None,
    source_version_id: str | None = None,
) -> dict[str, Any]:
    """Create one canonical interval and immutable per-price-segment valuations."""
    try:
        from .tariff_engine import calculate_interval_cost
    except ImportError:
        from tariff_engine import calculate_interval_cost
    interval = make_energy_interval(
        source_id, asset_id, flow_type, start, end, energy_kwh,
        quality=interval_quality, provenance=provenance,
        source_version_id=source_version_id,
    )
    versions = tariff_versions or []
    version_profiles = [
        {
            "id": item.get("tariff_id"), "name": item.get("name"),
            "direction": item.get("direction"),
            "price_eur_kwh": item.get("price_eur_kwh", fallback_price),
            "weekdays": item.get("weekdays", list(range(7))),
            "start_time": item.get("start_time") or "00:00",
            "end_time": item.get("end_time") or "23:59",
            "valid_from": item.get("valid_from"), "valid_to": item.get("valid_to"),
            "enabled": item.get("enabled", True),
            "effective_at": item.get("effective_at"), "effective_to": item.get("effective_to"),
        }
        for item in versions
    ]
    calculation_profiles = version_profiles or tariff_profiles
    calculation = calculate_interval_cost(
        start, end, energy_kwh, calculation_profiles, direction, fallback_price,
    )
    valuations = []
    for segment in calculation.get("segments", []):
        tariff_id = segment.get("tariff_id") or ("base_import" if direction == "import" else "base_feed_in")
        segment_start = datetime.fromisoformat(segment["start"])
        candidates = [
            item for item in versions
            if item.get("tariff_id") == tariff_id
            and item.get("direction") == direction
            and datetime.fromisoformat(item.get("effective_at", "1970-01-01T00:00:00+00:00")) <= segment_start
            and (not item.get("effective_to") or segment_start < datetime.fromisoformat(item["effective_to"]))
        ]
        version = candidates[-1] if candidates else None
        valuations.append(make_energy_valuation(
            interval["id"], segment["start"], segment["end"], direction,
            float(segment.get("energy_kwh", 0)), float(segment.get("price_eur_kwh", fallback_price)),
            tariff_id=tariff_id,
            tariff_version_id=version.get("tariff_version_id") if version else "unversioned:" + tariff_id,
            quality="incomplete" if versions and version is None else valuation_quality,
            valuation_type=valuation_type,
            metadata={"source_provenance": provenance},
        ))
    return append_energy_interval(data, interval, valuations)

def sync_tariff_versions(
    data: dict[str, Any], price_config: dict[str, Any],
    effective_at: datetime | str, *, live_import_price: float | None = None,
) -> dict[str, Any]:
    """Append immutable tariff versions and close superseded versions."""
    candidate = ensure_energy_schema(data)
    effective = _iso(effective_at)
    if live_import_price is None and price_config.get("source") == "ha_entity":
        previous_live = next((
            item for item in reversed(candidate["tariff_versions"])
            if item.get("tariff_id") == "base_import"
            and item.get("direction") == "import"
            and item.get("source") == "ha_entity"
            and item.get("source_entity_id") == price_config.get("price_entity")
            and item.get("effective_to") is None
        ), None)
        if previous_live:
            live_import_price = float(previous_live.get("price_eur_kwh", price_config.get("import_price", 0)))
    snapshots = [
        {"id": "base_import", "name": "Grundtarif Netzbezug", "direction": "import",
         "price_eur_kwh": live_import_price if live_import_price is not None else price_config.get("import_price", 0),
         "is_base": True, "source": price_config.get("source", "manual"),
         "source_entity_id": price_config.get("price_entity") if price_config.get("source") == "ha_entity" else None},
        {"id": "base_feed_in", "name": "Grundtarif Einspeisung", "direction": "feed_in",
         "price_eur_kwh": price_config.get("feedin_price", 0),
         "is_base": True, "source": "manual", "source_entity_id": None},
    ]
    for profile in price_config.get("tariff_profiles", []):
        snapshots.append({**profile, "source": "manual"})
    desired = {}
    for item in snapshots:
        version = create_tariff_version(item, effective)
        key = (version["tariff_id"], version["direction"])
        desired[key] = version
    active = {}
    for version in candidate["tariff_versions"]:
        if version.get("effective_to") is None:
            active[(version.get("tariff_id"), version.get("direction"))] = version
    for key, old in active.items():
        new = desired.get(key)
        comparable = ("price_eur_kwh", "name", "start_time", "end_time", "weekdays", "enabled", "valid_from", "valid_to", "source", "source_entity_id")
        if new is None or any(old.get(field) != new.get(field) for field in comparable):
            old["effective_to"] = effective
    for key, version in desired.items():
        old = active.get(key)
        comparable = ("price_eur_kwh", "name", "start_time", "end_time", "weekdays", "enabled", "valid_from", "valid_to", "source", "source_entity_id", "is_base")
        if old is None or any(old.get(field) != version.get(field) for field in comparable):
            candidate["tariff_versions"].append(version)
    return candidate


def record_live_import_price(
    data: dict[str, Any], price_eur_kwh: float, effective_at: datetime | str,
) -> dict[str, Any]:
    """Version a changing HA price sensor only when its value actually changes."""
    price = float(price_eur_kwh)
    if not isfinite(price) or price < 0:
        return ensure_energy_schema(data)
    config = deepcopy(data.get("app_config", {}).get("price", {}))
    config["source"] = "ha_entity"
    config["import_price"] = price
    return sync_tariff_versions(data, config, effective_at, live_import_price=price)

def ensure_closed_period_snapshots(
    data: dict[str, Any], today: date, created_at: datetime | str,
) -> dict[str, Any]:
    """Freeze missing completed month/year reports without overwriting prior snapshots."""
    candidate = ensure_energy_schema(data)
    day_keys = set(candidate.get("daily_energy", {})) | set(candidate.get("daily_financials", {}))
    if not day_keys:
        return candidate
    try:
        first_day = min(date.fromisoformat(key) for key in day_keys)
    except ValueError:
        return candidate
    existing = {item.get("period_id") for item in candidate["billing_periods"]}
    current_month_start = date(today.year, today.month, 1)
    last_closed_day = current_month_start - timedelta(days=1)
    cursor = date(first_day.year, first_day.month, 1)
    while cursor <= last_closed_day:
        next_month = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        period_end = next_month - timedelta(days=1)
        period_id = f"month:{cursor:%Y-%m}"
        if period_id not in existing:
            has_data = any(cursor.isoformat() <= key <= period_end.isoformat() for key in day_keys)
            if has_data:
                report = summarize_period(candidate, cursor.isoformat(), period_end.isoformat())
                candidate["billing_periods"].append({
                    "period_id": period_id, "period_type": "month",
                    "period_start": cursor.isoformat(), "period_end": period_end.isoformat(),
                    "created_at": _iso(created_at), "locked": True,
                    "snapshot_source": "canonical_energy_valuations",
                    "energy_model_version": ENERGY_MODEL_VERSION, "report": report,
                })
                existing.add(period_id)
        cursor = next_month
    first_year = first_day.year
    for year in range(first_year, today.year):
        period_id = f"year:{year}"
        if period_id in existing:
            continue
        period_start, period_end = date(year, 1, 1), date(year, 12, 31)
        has_data = any(period_start.isoformat() <= key <= period_end.isoformat() for key in day_keys)
        if has_data:
            report = summarize_period(candidate, period_start.isoformat(), period_end.isoformat())
            candidate["billing_periods"].append({
                "period_id": period_id, "period_type": "year",
                "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
                "created_at": _iso(created_at), "locked": True,
                "snapshot_source": "canonical_energy_valuations",
                "energy_model_version": ENERGY_MODEL_VERSION, "report": report,
            })
            existing.add(period_id)
    return candidate
