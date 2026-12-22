"""Read, validate, and normalize configured energy sensors."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
import logging
import math

from homeassistant.util import dt as dt_util
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .accounting import calculate_home_power, meter_increment, update_daily_totals
from .cost_storage import append_cost_interval
from .const import (
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_POWER_SIGN,
    CONF_BATTERY_SOC_ENTITY,
    CONF_GRID_EXPORT_ENERGY,
    CONF_GRID_IMPORT_ENERGY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_SIGN,
    CONF_HOME_POWER,
    CONF_PV_ENERGY,
    CONF_PV_ENERGY_ENTITIES,
    CONF_PV_POWER,
    CONF_PV_POWER_ENTITIES,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

SENSOR_DEFINITIONS = {
    CONF_PV_POWER_ENTITIES: {"label": "PV-Gesamtleistung", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_GRID_POWER: {"label": "Netzleistung", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_BATTERY_POWER_ENTITY: {"label": "Speicherleistung", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_HOME_POWER: {"label": "Hausverbrauch (berechnet)", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_BATTERY_SOC_ENTITY: {"label": "Speicher-Ladezustand", "unit": "%", "device_class": "battery", "state_class": "measurement"},
    CONF_PV_ENERGY_ENTITIES: {"label": "PV-Energie", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    CONF_GRID_IMPORT_ENERGY: {"label": "Netzbezug", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    CONF_GRID_EXPORT_ENERGY: {"label": "Netzeinspeisung", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
}


class EnergyDataCoordinator(DataUpdateCoordinator[dict]):
    """Coordinator for normalized Home Assistant energy sensor data."""

    def __init__(self, hass: HomeAssistant, entry, store, stored_data: dict, storage_lock) -> None:
        self.entry = entry
        self.store = store
        self.stored_data = stored_data
        self.storage_lock = storage_lock
        self.entities = {**entry.data, **entry.options}
        if CONF_PV_POWER_ENTITIES not in self.entities:
            legacy = self.entities.get(CONF_PV_POWER)
            self.entities[CONF_PV_POWER_ENTITIES] = [legacy] if legacy else []
        if CONF_PV_ENERGY_ENTITIES not in self.entities:
            legacy = self.entities.get(CONF_PV_ENERGY)
            self.entities[CONF_PV_ENERGY_ENTITIES] = [legacy] if legacy else []
        self.entities[CONF_PV_POWER_ENTITIES] = self._as_list(self.entities.get(CONF_PV_POWER_ENTITIES))
        self.entities[CONF_PV_ENERGY_ENTITIES] = self._as_list(self.entities.get(CONF_PV_ENERGY_ENTITIES))
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=30))

    @staticmethod
    def _as_list(value) -> list[str]:
        if not value:
            return []
        if isinstance(value, str):
            return [value]
        return [item for item in value if isinstance(item, str)]

    def _read_one(self, entity_id: str | None, expected_unit: str) -> dict:
        if not entity_id:
            return {"entity_id": None, "value": None, "unit": expected_unit, "quality": "not_configured", "message": "Kein Sensor ausgewählt"}
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return {"entity_id": entity_id, "value": None, "unit": expected_unit, "quality": "unavailable", "message": "Sensorwert ist nicht verfügbar"}
        source_unit = state.attributes.get("unit_of_measurement", "")
        if source_unit != expected_unit:
            return {"entity_id": entity_id, "value": None, "unit": expected_unit, "quality": "unsupported_unit", "message": f"Erwartet wird {expected_unit}, Sensor liefert {source_unit or 'keine Einheit'}", "source_unit": source_unit}
        try:
            raw_value = float(state.state)
        except (TypeError, ValueError):
            raw_value = math.nan
        if not math.isfinite(raw_value):
            return {"entity_id": entity_id, "value": None, "unit": expected_unit, "quality": "invalid_value", "message": "Sensor liefert keinen gültigen Zahlenwert", "source_unit": source_unit}
        return {"entity_id": entity_id, "value": raw_value, "unit": expected_unit, "quality": "valid", "message": "Wert erfolgreich eingelesen", "source_unit": source_unit}

    def _read_many(self, entity_ids: list[str], expected_unit: str) -> dict:
        if not entity_ids:
            return {"entity_id": [], "value": None, "unit": expected_unit, "quality": "not_configured", "message": "Kein Sensor ausgewählt"}
        readings = [self._read_one(entity_id, expected_unit) for entity_id in entity_ids]
        invalid = [item for item in readings if item["quality"] != "valid"]
        if invalid:
            return {
                "entity_id": entity_ids, "value": None, "unit": expected_unit,
                "quality": invalid[0]["quality"],
                "message": "Nicht alle zugeordneten Sensoren liefern gültige Werte: " + "; ".join(item["message"] for item in invalid),
                "sources": readings,
            }
        return {
            "entity_id": entity_ids,
            "value": round(sum(item["value"] for item in readings), 3),
            "unit": expected_unit, "quality": "valid",
            "message": f"{len(readings)} Sensor(en) erfolgreich summiert",
            "sources": readings,
        }

    async def _async_update_data(self) -> dict:
        """Read source entities and calculate the house load from the energy balance."""
        result = {
            CONF_PV_POWER_ENTITIES: self._read_many(self.entities.get(CONF_PV_POWER_ENTITIES, []), "W"),
            CONF_GRID_POWER: self._read_one(self.entities.get(CONF_GRID_POWER), "W"),
            CONF_BATTERY_POWER_ENTITY: self._read_one(self.entities.get(CONF_BATTERY_POWER_ENTITY), "W"),
            CONF_BATTERY_SOC_ENTITY: self._read_one(self.entities.get(CONF_BATTERY_SOC_ENTITY), "%"),
            CONF_PV_ENERGY_ENTITIES: self._read_many(self.entities.get(CONF_PV_ENERGY_ENTITIES, []), "kWh"),
            CONF_GRID_IMPORT_ENERGY: self._read_one(self.entities.get(CONF_GRID_IMPORT_ENERGY), "kWh"),
            CONF_GRID_EXPORT_ENERGY: self._read_one(self.entities.get(CONF_GRID_EXPORT_ENERGY), "kWh"),
        }

        pv = result[CONF_PV_POWER_ENTITIES]
        grid = result[CONF_GRID_POWER]
        battery = result[CONF_BATTERY_POWER_ENTITY]
        battery_configured = bool(self.entities.get(CONF_BATTERY_POWER_ENTITY))
        if pv["quality"] == "valid" and grid["quality"] == "valid" and (
            not battery_configured or battery["quality"] == "valid"
        ):
            grid_value = grid["value"]
            if self.entities.get(CONF_GRID_POWER_SIGN, "import_positive") == "export_positive":
                grid_value = -grid_value
            battery_value = battery["value"] if battery_configured else 0.0
            if battery_configured and self.entities.get(CONF_BATTERY_POWER_SIGN, "discharge_positive") == "charge_positive":
                battery_value = -battery_value
            home_value = calculate_home_power(pv["value"], grid_value, battery_value)
            result[CONF_HOME_POWER] = {
                "entity_id": None, "value": home_value,
                "unit": "W", "quality": "valid",
                "message": "Berechnet: PV + Netzleistung + Speicherleistung",
                "calculation": "PV + grid_signed + battery_signed",
            }
        else:
            result[CONF_HOME_POWER] = {
                "entity_id": None, "value": None, "unit": "W",
                "quality": "incomplete_sources",
                "message": "Für den Hausverbrauch werden gültige PV- und Netzleistungssensoren benötigt; ein konfigurierter Speicher muss ebenfalls verfügbar sein.",
            }

        pv_energy = result[CONF_PV_ENERGY_ENTITIES]
        energy_readings = {
            CONF_GRID_IMPORT_ENERGY: result[CONF_GRID_IMPORT_ENERGY].get("value") if result[CONF_GRID_IMPORT_ENERGY].get("quality") == "valid" else None,
            CONF_GRID_EXPORT_ENERGY: result[CONF_GRID_EXPORT_ENERGY].get("value") if result[CONF_GRID_EXPORT_ENERGY].get("quality") == "valid" else None,
        }
        # Keep a separate baseline for each PV meter so one meter reset does
        # not corrupt the delta of the other plants.
        for source in pv_energy.get("sources", []):
            if source.get("quality") == "valid":
                energy_readings[f"pv_energy_entity:{source['entity_id']}"] = source["value"]
        # Persist a private candidate under one lock. A failed disk write must
        # never leave the in-memory store ahead of the durable copy.
        async with self.storage_lock:
            candidate = deepcopy(self.stored_data)
            timestamp = dt_util.now()
            old_baselines = candidate.get("meter_baselines", {})
            import_current = energy_readings.get(CONF_GRID_IMPORT_ENERGY)
            export_current = energy_readings.get(CONF_GRID_EXPORT_ENERGY)
            import_previous = old_baselines.get(CONF_GRID_IMPORT_ENERGY, {})
            export_previous = old_baselines.get(CONF_GRID_EXPORT_ENERGY, {})
            import_delta, import_quality = meter_increment(import_previous.get("value"), import_current) if import_current is not None else (None, "invalid")
            export_delta, export_quality = meter_increment(export_previous.get("value"), export_current) if export_current is not None else (None, "invalid")
            price_config = candidate.get("app_config", {}).get("price", {})
            import_fallback = float(price_config.get("import_price", 0))
            feed_in_fallback = float(price_config.get("feedin_price", 0))
            if price_config.get("source") == "ha_entity":
                price_state = self.hass.states.get(price_config.get("price_entity"))
                if price_state and price_state.attributes.get("unit_of_measurement") == "€/kWh":
                    try:
                        sensor_price = float(price_state.state)
                        if math.isfinite(sensor_price) and 0 <= sensor_price <= 100:
                            import_fallback = sensor_price
                    except (TypeError, ValueError):
                        pass
            if import_quality == "normal" and import_delta is not None and import_delta > 0 and import_previous.get("timestamp"):
                try:
                    import_start = datetime.fromisoformat(import_previous["timestamp"])
                    if import_start < timestamp:
                        candidate = append_cost_interval(
                            candidate, import_start, timestamp, import_delta, 0.0,
                            price_config.get("tariff_profiles", []),
                            float(price_config.get("import_price", 0)),
                            float(price_config.get("feedin_price", 0)), "import",
                        )
                except (TypeError, ValueError):
                    _LOGGER.warning("Unable to calculate import tariff cost for invalid meter interval")
            if export_quality == "normal" and export_delta is not None and export_delta > 0 and export_previous.get("timestamp"):
                try:
                    export_start = datetime.fromisoformat(export_previous["timestamp"])
                    if export_start < timestamp:
                        candidate = append_cost_interval(
                            candidate, export_start, timestamp, 0.0, export_delta,
                            price_config.get("tariff_profiles", []),
                            float(price_config.get("import_price", 0)),
                            float(price_config.get("feedin_price", 0)), "export",
                        )
                except (TypeError, ValueError):
                    _LOGGER.warning("Unable to calculate feed-in revenue for invalid meter interval")
            update_daily_totals(candidate, energy_readings, timestamp)
            if candidate != self.stored_data:
                try:
                    await self.store.async_save(candidate)
                except Exception:
                    _LOGGER.exception("Unable to persist energy accounting data; keeping the previous durable state")
                else:
                    self.stored_data.clear()
                    self.stored_data.update(candidate)
        return result

    def get_sensor(self, key: str) -> dict:
        """Return a normalized sensor result."""
        if self.data and key in self.data:
            return self.data[key]
        definition = SENSOR_DEFINITIONS[key]
        return {
            "entity_id": self.entities.get(key), "value": None,
            "unit": definition["unit"], "quality": "pending",
            "message": "Erste Sensorabfrage läuft",
        }
