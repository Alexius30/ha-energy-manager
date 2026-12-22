"""Authenticated download endpoint for energy data backups."""
from __future__ import annotations

from datetime import datetime, timezone

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .xlsx_export import build_energy_export


class EnergyExportView(HomeAssistantView):
    """Serve the stored energy data as an authenticated XLSX download."""

    url = "/api/ha_energy_manager/export"
    name = "api:ha_energy_manager:export"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        """Return the current persisted data as an Excel workbook."""
        entries = self.hass.data.get(DOMAIN, {})
        entry_data = next(
            (value for key, value in entries.items() if isinstance(value, dict) and "stored_data" in value),
            None,
        )
        if entry_data is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement-Daten sind nicht geladen.")

        exported_at = datetime.now(timezone.utc)
        payload = build_energy_export(entry_data["stored_data"], exported_at)
        filename = f"ha-energy-manager-backup-{exported_at:%Y%m%d-%H%M%S}.xlsx"
        return web.Response(
            body=payload,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
