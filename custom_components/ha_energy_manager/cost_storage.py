from __future__ import annotations

from datetime import datetime
from copy import deepcopy
from typing import Any
from math import isfinite

try:
    from .tariff_engine import calculate_interval_cost
except ImportError:  # standalone pure-helper tests
    from tariff_engine import calculate_interval_cost


def append_cost_interval(
    stored_data: dict[str, Any], start: datetime, end: datetime,
    import_delta_kwh: float, export_delta_kwh: float,
    tariff_profiles: list[dict], import_fallback: float = 0.0,
    feed_in_fallback: float = 0.0,
    record_suffix: str = "combined",
) -> dict[str, Any]:
    """Append one import/export meter interval and refresh day aggregates.

    Callers must provide monotonic, already reset-checked meter deltas. A deep
    copy is returned so a caller can persist it transactionally before commit.
    Day totals are accumulated from tariff segments, not by spreading the
    interval's total cost uniformly over dates.
    """
    if end <= start:
        raise ValueError("Endzeit muss nach Startzeit liegen.")
    candidate = deepcopy(stored_data)
    imports = calculate_interval_cost(
        start, end, import_delta_kwh, tariff_profiles, "import", import_fallback
    )
    exports = calculate_interval_cost(
        start, end, export_delta_kwh, tariff_profiles, "feed_in", feed_in_fallback
    )
    record = {
        "id": f"{start.isoformat()}__{end.isoformat()}__{record_suffix}",
        "start": start.isoformat(), "end": end.isoformat(),
        "import_kwh": imports["energy_kwh"], "import_cost_eur": imports["cost_eur"],
        "export_kwh": exports["energy_kwh"], "export_revenue_eur": exports["cost_eur"],
        "net_cost_eur": round(imports["cost_eur"] - exports["cost_eur"], 6),
        "quality": "estimated_time_weighted",
        "import_calculation": imports, "export_calculation": exports,
    }
    intervals = candidate.setdefault("cost_intervals", [])
    if any(item.get("id") == record["id"] for item in intervals if isinstance(item, dict)):
        return candidate
    intervals.append(record)

    daily_parts: dict[str, dict[str, float]] = {}
    for calculation, energy_key, cost_key in (
        (imports, "grid_import_kwh", "grid_import_cost_eur"),
        (exports, "grid_export_kwh", "feed_in_revenue_eur"),
    ):
        for segment in calculation.get("segments", []):
            segment_start = datetime.fromisoformat(segment["start"])
            day = segment_start.date().isoformat()
            part = daily_parts.setdefault(day, {
                "grid_import_kwh": 0.0, "grid_import_cost_eur": 0.0,
                "grid_export_kwh": 0.0, "feed_in_revenue_eur": 0.0,
            })
            part[energy_key] += float(segment.get("energy_kwh", 0.0))
            part[cost_key] += float(segment.get("cost_eur", 0.0))

    daily = candidate.setdefault("daily_costs", {})
    for day, part in daily_parts.items():
        summary = daily.setdefault(day, {
            "grid_import_kwh": 0.0, "grid_import_cost_eur": 0.0,
            "grid_export_kwh": 0.0, "feed_in_revenue_eur": 0.0,
            "net_energy_cost_eur": 0.0, "quality_flags": [],
        })
        for field in ("grid_import_kwh", "grid_export_kwh"):
            summary[field] = round(float(summary.get(field, 0.0)) + part[field], 9)
        for field in ("grid_import_cost_eur", "feed_in_revenue_eur"):
            summary[field] = round(float(summary.get(field, 0.0)) + part[field], 6)
        summary["net_energy_cost_eur"] = round(
            summary["grid_import_cost_eur"] - summary["feed_in_revenue_eur"], 6
        )
        if record["quality"] not in summary["quality_flags"]:
            summary["quality_flags"].append(record["quality"])
    return candidate


def reconcile_invoice(invoice: dict[str, Any], calculated_cost_eur: float) -> dict[str, Any]:
    """Normalize a bill reconciliation without silently altering old intervals."""
    try:
        actual = float(invoice.get("actual_cost_eur", 0))
        calculated = float(calculated_cost_eur)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Rechnungs- und Berechnungsbetrag müssen numerisch sein.") from None
    if not isfinite(actual) or actual < 0:
        raise ValueError("Rechnungsbetrag muss endlich und darf nicht negativ sein.")
    if not isfinite(calculated):
        raise ValueError("Berechneter Rechnungsbetrag muss endlich sein.")
    return {
        "id": str(invoice.get("id") or ""),
        "period_start": invoice.get("period_start"),
        "period_end": invoice.get("period_end"),
        "actual_cost_eur": round(actual, 2),
        "calculated_cost_eur": round(calculated, 2),
        "difference_eur": round(actual - calculated, 2),
        "note": str(invoice.get("note", ""))[:1000],
        "created_at": invoice.get("created_at"),
        "correction_method": invoice.get("correction_method", "manual_reference"),
    }
