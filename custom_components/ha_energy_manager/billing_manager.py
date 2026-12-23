from __future__ import annotations

from datetime import date
from typing import Any

try:
    from .energy_model import summarize_period
except ImportError:
    from energy_model import summarize_period


def calculate_period_cost(stored_data: dict[str, Any], start_date: str, end_date: str, monthly_fee: float = 0.0) -> dict[str, Any]:
    """Sum daily tariff costs/revenues and prorate fixed monthly charges."""
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except (TypeError, ValueError):
        raise ValueError("Rechnungszeitraum muss YYYY-MM-DD sein.") from None
    if end < start:
        raise ValueError("Rechnungsende liegt vor Rechnungsbeginn.")
    if stored_data.get("energy_model_version", 0) >= 1:
        report = summarize_period(stored_data, start_date, end_date)
        energy = report["energy_kwh"]
        finance = report["financial_eur"]
        import_cost = float(finance.get("grid_import_cost_eur", 0))
        revenue = float(finance.get("feed_in_revenue_eur", 0))
        import_kwh = float(energy.get("grid_import_kwh", 0))
        fixed_cost = 0.0
        cursor = start
        while cursor <= end:
            next_month = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
            days_in_month = (next_month - date(cursor.year, cursor.month, 1)).days
            fixed_cost += float(monthly_fee) / days_in_month
            cursor = date.fromordinal(cursor.toordinal() + 1)
        fixed_cost = round(fixed_cost, 2)
        return {
            "period_start": start_date, "period_end": end_date,
            "grid_import_cost_eur": round(import_cost, 2),
            "feed_in_revenue_eur": round(revenue, 2),
            "avoided_grid_cost_eur": round(float(finance.get("avoided_grid_cost_eur", 0)), 2),
            "fixed_cost_eur": fixed_cost,
            "calculated_total_eur": round(import_cost - revenue + fixed_cost, 2),
            "grid_import_kwh": round(import_kwh, 3),
            "grid_export_kwh": round(float(energy.get("grid_export_kwh", 0)), 3),
            "pv_generation_kwh": round(float(energy.get("pv_generation_kwh", 0)), 3),
            "pv_self_consumption_kwh": round(float(energy.get("pv_self_consumption_kwh", 0)), 3),
            "home_consumption_kwh": round(float(energy.get("home_consumption_kwh", 0)), 3),
            "effective_price_eur_kwh": round((import_cost + fixed_cost) / import_kwh, 6) if import_kwh > 0 else None,
            "quality_flags": report["quality_flags"],
            "energy_model_version": stored_data.get("energy_model_version"),
        }
    daily = stored_data.get("daily_costs", {})
    import_cost = 0.0
    revenue = 0.0
    import_kwh = 0.0
    flags = set()
    days = (end - start).days + 1
    for day_key in (key for key in daily if start_date <= key <= end_date):
        record = daily[day_key]
        import_cost += float(record.get("grid_import_cost_eur", 0))
        revenue += float(record.get("feed_in_revenue_eur", 0))
        import_kwh += float(record.get("grid_import_kwh", 0))
        flags.update(record.get("quality_flags", []))
    fixed_cost = 0.0
    cursor = start
    while cursor <= end:
        days_in_month = (date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1) - date(cursor.year, cursor.month, 1)).days
        fixed_cost += monthly_fee / days_in_month
        cursor = date.fromordinal(cursor.toordinal() + 1)
    total = import_cost - revenue + fixed_cost
    return {
        "period_start": start_date, "period_end": end_date,
        "grid_import_cost_eur": round(import_cost, 2),
        "feed_in_revenue_eur": round(revenue, 2),
        "fixed_cost_eur": round(fixed_cost, 2),
        "calculated_total_eur": round(total, 2),
        "grid_import_kwh": round(import_kwh, 3),
        "effective_price_eur_kwh": round(total / import_kwh, 6) if import_kwh > 0 else None,
        "quality_flags": sorted(flags),
    }


def create_invoice_record(invoice: dict[str, Any], calculation: dict[str, Any]) -> dict[str, Any]:
    """Create a transparent invoice comparison record."""
    try:
        actual = round(float(invoice.get("actual_total_eur")), 2)
    except (TypeError, ValueError):
        raise ValueError("Tatsächlicher Rechnungsbetrag muss eine Zahl sein.") from None
    if actual < 0:
        raise ValueError("Rechnungsbetrag darf nicht negativ sein.")
    invoice_id = str(invoice.get("id", "")).strip()
    if not invoice_id or len(invoice_id) > 80:
        raise ValueError("Rechnungs-ID muss 1 bis 80 Zeichen lang sein.")
    return {
        "id": invoice_id,
        "period_start": calculation["period_start"],
        "period_end": calculation["period_end"],
        "actual_total_eur": actual,
        "calculated_total_eur": calculation["calculated_total_eur"],
        "difference_eur": round(actual - calculation["calculated_total_eur"], 2),
        "calculation_details": calculation,
        "note": str(invoice.get("note", ""))[:1000],
        "created_at": invoice.get("created_at"),
        "reconciliation_status": "compared_not_auto_corrected",
    }
