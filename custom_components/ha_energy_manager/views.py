"""Authenticated data and backup endpoints for HA Energy Manager."""
from __future__ import annotations

from datetime import datetime, timezone
import json

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .xlsx_export import build_energy_export


def _stored_entry(hass: HomeAssistant) -> dict | None:
    entries = hass.data.get(DOMAIN, {})
    return next(
        (value for key, value in entries.items() if isinstance(value, dict) and "stored_data" in value),
        None,
    )


def _data_summary(data: dict) -> dict:
    """Return compact counts and serialized storage size."""
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    daily = data.get("daily_totals", {})
    baselines = data.get("meter_baselines", {})
    tariffs = data.get("tariff_history", [])
    feed_in = data.get("feed_in_history", [])
    invoices = data.get("invoices", [])
    return {
        "storage_bytes": len(encoded),
        "storage_kib": round(len(encoded) / 1024, 2),
        "daily_count": len(daily) if isinstance(daily, dict) else 0,
        "baseline_count": len(baselines) if isinstance(baselines, dict) else 0,
        "tariff_count": len(tariffs) if isinstance(tariffs, list) else 0,
        "feed_in_count": len(feed_in) if isinstance(feed_in, list) else 0,
        "invoice_count": len(invoices) if isinstance(invoices, list) else 0,
    }


class EnergyDataView(HomeAssistantView):
    """Expose the current integration-owned data to its authenticated UI."""

    url = "/api/ha_energy_manager/data"
    name = "api:ha_energy_manager:data"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement-Daten sind nicht geladen.")
        data = entry["stored_data"]
        return self.json({
            "summary": _data_summary(data),
            "data": data,
        })


class EnergyExportView(HomeAssistantView):
    """Serve the stored energy data as an authenticated XLSX download."""

    url = "/api/ha_energy_manager/export"
    name = "api:ha_energy_manager:export"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        """Return the current persisted data as an Excel workbook."""
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement-Daten sind nicht geladen.")
        exported_at = datetime.now(timezone.utc)
        payload = build_energy_export(entry["stored_data"], exported_at)
        filename = f"ha-energy-manager-backup-{exported_at:%Y%m%d-%H%M%S}.xlsx"
        return web.Response(
            body=payload,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
