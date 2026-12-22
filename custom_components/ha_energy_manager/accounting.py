"""Pure energy accounting helpers (no Home Assistant dependency)."""
from __future__ import annotations

import math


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


def meter_increment(previous: float | None, current: float) -> tuple[float | None, str]:
    """Return a safe increment from a cumulative meter reading.

    A first reading establishes a baseline and is not counted. If the meter
    decreases, treat it as a reset: count the post-reset reading and flag it.
    A non-zero reset cannot be reconstructed, so callers must expose the flag.
    """
    if not math.isfinite(current) or current < 0:
        return None, "invalid"
    if previous is None:
        return None, "baseline"
    if not math.isfinite(previous) or previous < 0:
        return None, "baseline"
    if current >= previous:
        return current - previous, "normal"
    return current, "reset_detected"