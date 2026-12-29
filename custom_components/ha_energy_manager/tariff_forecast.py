"""Read-only tariff schedule for visualizations and future planning consumers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any
from zoneinfo import ZoneInfo

try:
    from .tariff_engine import resolve_price
except ImportError:
    from tariff_engine import resolve_price

HORIZON_HOURS = 48


def build_tariff_forecast(
    price: dict[str, Any],
    now: datetime,
    time_zone: str,
    live_import_price: float | None = None,
    hours: int = HORIZON_HOURS,
    *, live_only: bool = False,
) -> dict[str, Any]:
    """Resolve saved rules on an elapsed-time axis (including DST transitions).

    Unknown future price-sensor values are represented by None, never by
    carrying the live price forward. Scheduled zones override the base price.
    Segment intervals are half-open; the existing tariff engine's inclusive
    HH:MM end rule remains unchanged. This function never stores valuations.
    """
    if now.tzinfo is None or not 1 <= hours <= 48:
        raise ValueError("Vorschau benötigt einen Zeitzonen-Zeitpunkt und 1–48 Stunden.")
    start = now.astimezone(timezone.utc)
    end = start + timedelta(hours=hours)
    zone = ZoneInfo(time_zone)
    profiles = price.get("tariff_profiles", [])
    by_id = {p["id"]: p for p in profiles}
    dynamic = price.get("source") == "ha_entity"
    if live_import_price is not None and not (isfinite(live_import_price) and 0 <= live_import_price <= 100):
        live_import_price = None

    def resolve(direction: str, instant: datetime, future: bool) -> dict:
        base = float(price.get("import_price" if direction == "import" else "feedin_price", 0))
        sensor = dynamic and direction == "import"
        value, profile_id = resolve_price(profiles, instant.astimezone(zone), direction, base)
        if profile_id is not None:
            return {"id": profile_id, "name": by_id[profile_id]["name"], "price_eur_kwh": value, "source": "zone"}
        if sensor:
            return {
                "id": "base_import",
                "name": "Preissensor" if future or live_import_price is not None else "Grundtarif (Fallback)",
                "price_eur_kwh": None if future else live_import_price if live_import_price is not None else base,
                "source": "unknown" if future else "sensor" if live_import_price is not None else "fallback",
            }
        return {"id": "base_" + direction, "name": "Grundtarif", "price_eur_kwh": value, "source": "base"}

    if live_only:
        return {"current":{"import":resolve("import",start,False)}, "lanes":{"import":[]}}

    # Include absolute minute boundaries and effective-dated rule changes,
    # even when the latter occur between minutes.
    boundaries = {start, end}
    cursor = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
    while cursor < end:
        boundaries.add(cursor)
        cursor += timedelta(minutes=1)
    for profile in profiles:
        for field in ("effective_at", "effective_to"):
            if profile.get(field):
                boundary = datetime.fromisoformat(profile[field])
                if boundary.tzinfo is None:
                    raise ValueError("Tarifzeitstempel benötigt eine Zeitzone.")
                boundary = boundary.astimezone(timezone.utc)
                if start < boundary < end:
                    boundaries.add(boundary)
    times = sorted(boundaries)
    lanes = {}
    current = {}
    for direction in ("import", "feed_in"):
        current[direction] = resolve(direction, start, False)
        segments = []
        for left, right in zip(times, times[1:]):
            tariff = resolve(direction, left, True)
            if segments and segments[-1]["tariff"] == tariff:
                segments[-1]["end"] = right.isoformat()
            else:
                segments.append({"start": left.isoformat(), "end": right.isoformat(), "tariff": tariff})
        lanes[direction] = segments
    return {"start": start.isoformat(), "end": end.isoformat(), "time_zone": time_zone,
            "current": current, "lanes": lanes}
