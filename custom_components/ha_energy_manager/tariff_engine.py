"""Pure tariff and interval-cost helpers for HA Energy Manager.

The helpers intentionally do not access Home Assistant or the integration Store.
Energy deltas spanning tariff boundaries are allocated by elapsed time and marked
estimated because cumulative meters cannot reveal the exact intra-interval load.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from math import isfinite
from typing import Any

MAX_PRICE_EUR_KWH = 100.0


def validate_tariff_profile(profile: object) -> dict[str, Any]:
    """Validate and normalize one tariff profile."""
    if not isinstance(profile, dict):
        raise ValueError("Tarifprofil muss ein Objekt sein.")
    name = str(profile.get("name", "")).strip()
    if not name or len(name) > 80:
        raise ValueError("Tarifname muss 1 bis 80 Zeichen lang sein.")
    direction = profile.get("direction", "import")
    if direction not in {"import", "feed_in"}:
        raise ValueError("Tarifrichtung muss import oder feed_in sein.")
    try:
        price = float(profile.get("price_eur_kwh"))
    except (TypeError, ValueError):
        raise ValueError("Preis muss eine Zahl in €/kWh sein.") from None
    if not isfinite(price) or not 0 <= price <= MAX_PRICE_EUR_KWH:
        raise ValueError("Preis muss zwischen 0 und 100 €/kWh liegen.")
    weekdays = profile.get("weekdays", list(range(7)))
    if not isinstance(weekdays, list) or not weekdays or any(type(day) is not int or day not in range(7) for day in weekdays):
        raise ValueError("Wochentage müssen eine nicht leere Liste mit 0=Montag bis 6=Sonntag sein.")
    start = profile.get("start_time", "00:00")
    end = profile.get("end_time", "23:59")
    try:
        time.fromisoformat(start)
        time.fromisoformat(end)
    except (TypeError, ValueError):
        raise ValueError("Start- und Endzeit müssen HH:MM sein.") from None
    if len(start) != 5 or len(end) != 5:
        raise ValueError("Start- und Endzeit müssen im Format HH:MM angegeben werden.")
    valid_from = profile.get("valid_from")
    valid_to = profile.get("valid_to")
    try:
        if valid_from:
            date.fromisoformat(valid_from)
        if valid_to:
            date.fromisoformat(valid_to)
        if valid_from and valid_to and valid_to < valid_from:
            raise ValueError("Tarifende liegt vor Tarifbeginn.")
    except (TypeError, ValueError) as err:
        if str(err) == "Tarifende liegt vor Tarifbeginn.":
            raise
        raise ValueError("Tarifgültigkeit muss ISO-Datum YYYY-MM-DD sein.") from None
    effective_at = profile.get("effective_at")
    effective_to = profile.get("effective_to")
    try:
        effective_start = datetime.fromisoformat(effective_at) if effective_at else None
        effective_end = datetime.fromisoformat(effective_to) if effective_to else None
        if effective_start and effective_end and effective_end <= effective_start:
            raise ValueError("Tarifversion endet vor ihrem Beginn.")
    except (TypeError, ValueError) as err:
        if str(err) == "Tarifversion endet vor ihrem Beginn.":
            raise
        raise ValueError("Tarifversion effective_at/effective_to müssen ISO-Zeitstempel sein.") from None
    if effective_start and effective_end and ((effective_start.tzinfo is None) != (effective_end.tzinfo is None)):
        raise ValueError("Tarifversion effective_at/effective_to müssen dieselbe Zeitzonenart verwenden.")
    return {
        "id": str(profile.get("id") or ""),
        "name": name, "direction": direction, "price_eur_kwh": round(price, 6),
        "weekdays": sorted(set(weekdays)), "start_time": start, "end_time": end,
        "valid_from": valid_from or None, "valid_to": valid_to or None,
        "effective_at": effective_at or None, "effective_to": effective_to or None,
        "enabled": profile.get("enabled", True) is True,
    }


def profile_matches(profile: dict[str, Any], moment: datetime, direction: str) -> bool:
    """Return whether a normalized profile applies at local moment.

    For the after-midnight part of an overnight tariff, weekday and validity
    belong to the day on which the tariff window started, not the current day.
    """
    if not profile.get("enabled", True) or profile.get("direction") != direction:
        return False
    effective_at = profile.get("effective_at")
    effective_to = profile.get("effective_to")
    try:
        if effective_at and moment < datetime.fromisoformat(effective_at):
            return False
        if effective_to and moment >= datetime.fromisoformat(effective_to):
            return False
    except TypeError as err:
        raise ValueError("Tarifzeitstempel und Abfragezeitpunkt verwenden inkompatible Zeitzonen.") from err
    current = moment.strftime("%H:%M")
    start = profile.get("start_time", "00:00")
    end = profile.get("end_time", "23:59")
    if start <= end:
        tariff_day = moment.date()
        time_matches = start <= current <= end
    elif current >= start:
        tariff_day = moment.date()
        time_matches = True
    elif current <= end:
        tariff_day = moment.date() - timedelta(days=1)
        time_matches = True
    else:
        time_matches = False
        tariff_day = moment.date()
    if not time_matches:
        return False
    day = tariff_day.isoformat()
    if profile.get("valid_from") and day < profile["valid_from"]:
        return False
    if profile.get("valid_to") and day > profile["valid_to"]:
        return False
    return tariff_day.weekday() in profile.get("weekdays", range(7))


def resolve_price(profiles: list[dict[str, Any]], moment: datetime, direction: str, fallback: float = 0.0) -> tuple[float, str | None]:
    """Resolve matching price; latest list entry wins for overlapping profiles."""
    for profile in reversed(profiles):
        if profile_matches(profile, moment, direction):
            return float(profile["price_eur_kwh"]), profile.get("id")
    return float(fallback), None


def calculate_interval_cost(
    start: datetime,
    end: datetime,
    energy_kwh: float,
    profiles: list[dict[str, Any]],
    direction: str = "import",
    fallback_price: float = 0.0,
    max_step_minutes: int = 5,
) -> dict[str, Any]:
    """Allocate meter delta over tariff changes by elapsed-time weighting.

    The result is estimated whenever the interval spans more than one sample
    point; tariff-boundary allocation cannot be exact without interval meters.
    """
    if (start.tzinfo is None) != (end.tzinfo is None):
        raise ValueError("Start und Ende müssen beide Zeitzonen besitzen oder beide ohne Zeitzone sein.")
    try:
        if end <= start:
            raise ValueError("Endzeit muss nach Startzeit liegen.")
    except TypeError as err:
        raise ValueError("Start und Ende verwenden inkompatible Zeitzonen.") from err
    if not isfinite(energy_kwh) or energy_kwh < 0:
        raise ValueError("Energie muss ein endlicher, nicht negativer kWh-Wert sein.")
    if direction not in {"import", "feed_in"}:
        raise ValueError("Ungültige Tarifrichtung.")
    total_seconds = (end - start).total_seconds()
    step = timedelta(minutes=max(1, max_step_minutes))
    cursor = start
    cost = 0.0
    weighted_price = 0.0
    segments = []
    effective_boundaries = []
    for profile in profiles:
        for field in ("effective_at", "effective_to"):
            value = profile.get(field)
            if value:
                boundary = datetime.fromisoformat(value)
                if start < boundary < end:
                    effective_boundaries.append(boundary)
    while cursor < end:
        next_midnight = datetime.combine(cursor.date() + timedelta(days=1), time.min, tzinfo=cursor.tzinfo)
        next_effective = min((value for value in effective_boundaries if value > cursor), default=end)
        next_point = min(end, cursor + step, next_midnight, next_effective)
        seconds = (next_point - cursor).total_seconds()
        portion = energy_kwh * seconds / total_seconds
        price, profile_id = resolve_price(profiles, cursor, direction, fallback_price)
        segment_cost = portion * price
        cost += segment_cost
        weighted_price += portion * price
        segments.append({
            "start": cursor.isoformat(), "end": next_point.isoformat(),
            "energy_kwh": round(portion, 9), "price_eur_kwh": price,
            "cost_eur": round(segment_cost, 9), "tariff_id": profile_id,
        })
        cursor = next_point
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "energy_kwh": round(energy_kwh, 9), "direction": direction,
        "cost_eur": round(cost, 6),
        "weighted_price_eur_kwh": round(weighted_price / energy_kwh, 6) if energy_kwh else 0.0,
        "quality": "estimated_time_weighted",
        "segments": segments,
    }
