"""Read, validate, and normalize configured energy sensors."""
from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
import logging
import math

from homeassistant.util import dt as dt_util
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .accounting import normalize_measurement, update_daily_totals
from .const import (
    CONF_GRID_EXPORT_ENERGY, CONF_GRID_IMPORT_ENERGY, CONF_GRID_POWER,
    CONF_HOME_POWER, CONF_PV_ENERGY, CONF_PV_POWER, DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

SENSOR_DEFINITIONS = {
    CONF_PV_POWER: {"label": "PV-Leistung", "kind": "power", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_GRID_POWER: {"label": "Netzleistung", "kind": "power", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_HOME_POWER: {"label": "Hausverbrauch", "kind": "power", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_PV_ENERGY: {"label": "PV-Energie", "kind": "energy", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    CONF_GRID_IMPORT_ENERGY: {"label": "Netzbezug", "kind": "energy", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    CONF_GRID_EXPORT_ENERGY: {"label": "Netzeinspeisung", "kind": "energy", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
}


class EnergyDataCoordinator(DataUpdateCoordinator[dict]):
    """Coordinator for normalized Home Assistant energy sensor data."""

    def __init__(self, hass: HomeAssistant, entry, store, stored_data: dict) -> None:
        self.entry = entry
        self.store = store
        self.stored_data = stored_data
        self.entities = {**entry.data, **entry.options}
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=30))

    async def _async_update_data(self) -> dict:
        """Read current sensor states and return normalized values with quality."""
        result: dict = {}
        for key, definition in SENSOR_DEFINITIONS.items():
            entity_id = self.entities.get(key)
            if not entity_id:
                result[key] = {"entity_id": None, "value": None, "unit": definition["unit"], "quality": "not_configured", "message": "Kein Sensor ausgewählt"}
                continue
            state = self.hass.states.get(entity_id)
            if state is None or state.state in ("unknown", "unavailable"):
                result[key] = {"entity_id": entity_id, "value": None, "unit": definition["unit"], "quality": "unavailable", "message": "Sensorwert ist nicht verfügbar"}
                continue
            try:
                raw_value = float(state.state)
            except (TypeError, ValueError):
                raw_value = math.nan
            source_unit = state.attributes.get("unit_of_measurement", "")
            if not math.isfinite(raw_value):
                result[key] = {"entity_id": entity_id, "value": None, "unit": definition["unit"], "quality": "invalid_value", "message": "Sensor liefert keinen gültigen Zahlenwert", "source_unit": source_unit}
                continue
            normalized = normalize_measurement(raw_value, source_unit, definition["kind"])
            if normalized is None:
                result[key] = {"entity_id": entity_id, "value": None, "unit": definition["unit"], "quality": "unsupported_unit", "message": f"Einheit '{source_unit or 'nicht angegeben'}' wird nicht unterstützt", "source_unit": source_unit}
                continue
            value, unit = normalized
            result[key] = {"entity_id": entity_id, "value": value, "unit": unit, "quality": "valid", "message": "Wert erfolgreich eingelesen", "source_unit": source_unit}

        energy_readings = {
            key: result.get(key, {}).get("value")
            for key in (CONF_PV_ENERGY, CONF_GRID_IMPORT_ENERGY, CONF_GRID_EXPORT_ENERGY)
        }
        before = deepcopy(self.stored_data)
        update_daily_totals(self.stored_data, energy_readings, dt_util.now())
        if self.stored_data != before:
            self.store.async_delay_save(lambda: self.stored_data, 5)
        return result

    @callback
    def get_sensor(self, key: str) -> dict:
        """Return a normalized sensor result."""
        if self.data and key in self.data:
            return self.data[key]
        definition = SENSOR_DEFINITIONS[key]
        return {"entity_id": self.entities.get(key), "value": None, "unit": definition["unit"], "quality": "pending", "message": "Erste Sensorabfrage läuft"}
