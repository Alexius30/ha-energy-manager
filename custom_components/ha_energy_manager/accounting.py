"""Pure energy accounting helpers (no Home Assistant dependency)."""
from __future__ import annotations

from datetime import datetime
import math


METER_FIELDS = {
    "pv_energy_entity": "pv_production_kwh",
    "grid_import_energy_entity": "grid_import_kwh",
    "grid_export_energy_entity": "grid_export_kwh",
}


def normalize_measurement(value: float, unit: str, kind: str) -> tuple[float, str] | None:
    """Convert supported source units to canonical W or kWh."""
    normalized_unit = unit.strip().lower().replace(" ", "")
    if kind == "power":
        if normalized_unit in ("w", "watt"):
            return value, "W"
        if normalized_unit in ("kw", "kilowatt"):
            return value * 1000, "W"
        return None
    if kind == "energy":
        if normalized_unit in ("kwh", "kilowatthour", "kilowattstunden"):
            return value, "kWh"
        if normalized_unit in ("wh", "watthour", "wattstunden"):
            return value / 1000, "kWh"
    return None



def calculate_home_power(
    pv_power_w: float,
    grid_signed_w: float,
    battery_signed_w: float = 0.0,
) -> float | None:
    """Calculate house load using signed grid and battery power.

    Positive grid power means import; negative means export.
    Positive battery power means discharge; negative means charging.
    """
    values = (pv_power_w, grid_signed_w, battery_signed_w)
    if not all(math.isfinite(value) for value in values):
        return None
    return round(max(0.0, pv_power_w + grid_signed_w + battery_signed_w), 3)

def meter_increment(previous: float | None, current: float) -> tuple[float | None, str]:
    """Return a safe increment from a cumulative meter reading."""
    if not math.isfinite(current) or current < 0:
        return None, "invalid"
    if previous is None:
        return None, "baseline"
    if not math.isfinite(previous) or previous < 0:
        return None, "baseline"
    if current >= previous:
        return current - previous, "normal"
    return current, "reset_detected"


def update_daily_totals(
    stored_data: dict,
    readings: dict[str, float | None],
    timestamp: datetime,
) -> dict:
    """Aggregate changed cumulative readings without rewriting unchanged baselines.

    Only meter deltas are accumulated. An unchanged meter value leaves its
    baseline timestamp untouched, allowing the coordinator to avoid disk writes.
    """
    baselines = stored_data.setdefault("meter_baselines", {})
    daily = stored_data.setdefault("daily_totals", {})
    day_key = timestamp.date().isoformat()
    daily.setdefault(day_key, {
        "pv_production_kwh": 0.0,
        "grid_import_kwh": 0.0,
        "grid_export_kwh": 0.0,
        "quality_flags": [],
    })

    for source_key, current in readings.items():
        output_key = METER_FIELDS.get(source_key)
        if output_key is None and source_key.startswith("pv_energy_entity:"):
            output_key = "pv_production_kwh"
        if output_key is None and source_key.startswith("grid_import_energy_entity:"):
            output_key = "grid_import_kwh"
        if output_key is None and source_key.startswith("grid_export_energy_entity:"):
            output_key = "grid_export_kwh"
        if output_key is None:
            continue
        if current is None:
            continue
        try:
            current_value = float(current)
        except (TypeError, ValueError):
            continue
        previous_record = baselines.get(source_key)
        previous_value = previous_record.get("value") if isinstance(previous_record, dict) else None
        delta, quality = meter_increment(previous_value, current_value)
        previous_time = previous_record.get("timestamp") if isinstance(previous_record, dict) else None

        if quality == "invalid":
            continue
        if quality == "normal" and delta == 0:
            continue

        baselines[source_key] = {
            "value": current_value,
            "timestamp": timestamp.isoformat(),
        }
        if quality == "baseline":
            continue

        day = daily.setdefault(day_key, {
            "pv_production_kwh": 0.0,
            "grid_import_kwh": 0.0,
            "grid_export_kwh": 0.0,
            "quality_flags": [],
        })
        day[output_key] = round(float(day.get(output_key, 0.0)) + float(delta or 0.0), 6)
        if quality == "reset_detected":
            flag = f"{source_key}:meter_reset_detected"
            if flag not in day["quality_flags"]:
                day["quality_flags"].append(flag)
        if previous_time:
            try:
                previous_date = datetime.fromisoformat(previous_time).date()
                if previous_date != timestamp.date():
                    flag = f"{source_key}:sample_interval_crossed_day_boundary"
                    if flag not in day["quality_flags"]:
                        day["quality_flags"].append(flag)
            except (TypeError, ValueError):
                flag = f"{source_key}:previous_timestamp_invalid"
                if flag not in day["quality_flags"]:
                    day["quality_flags"].append(flag)

    return stored_data
