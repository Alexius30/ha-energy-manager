"""Sensors for HA Energy Manager."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_HOME_POWER, DOMAIN
from .coordinator import EnergyDataCoordinator, SENSOR_DEFINITIONS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Set up status and all normalized measurement entities.

    All measurement entities are created once so they are available when the
    user later assigns sensors from the dashboard without reloading HA.
    """
    coordinator: EnergyDataCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    configured = [
        HaEnergyManagerValueSensor(coordinator, entry, key, definition)
        for key, definition in SENSOR_DEFINITIONS.items()
    ]
    daily_metrics = [
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "home_consumption_kwh", "Hausverbrauch heute", "kWh", "daily_energy"),
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "pv_generation_kwh", "PV-Erzeugung heute", "kWh", "daily_energy"),
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "grid_import_kwh", "Netzbezug heute", "kWh", "daily_energy"),
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "grid_export_kwh", "Netzeinspeisung heute", "kWh", "daily_energy"),
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "pv_self_consumption_kwh", "PV-Eigenverbrauch heute", "kWh", "daily_energy"),
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "pv_self_consumption_ratio", "PV-Eigenverbrauchsquote heute", "%", "daily_energy"),
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "battery_charge_kwh", "Speicherladung heute", "kWh", "daily_energy"),
        HaEnergyManagerDailyMetricSensor(coordinator, entry, "battery_discharge_kwh", "Speicherentladung heute", "kWh", "daily_energy"),
    ]
    async_add_entities([
        HaEnergyManagerStatusSensor(entry), *configured, *daily_metrics,
        HaEnergyManagerCostSensor(coordinator, entry, "grid_import_cost_eur", "Netzbezugskosten heute", "€"),
        HaEnergyManagerCostSensor(coordinator, entry, "feed_in_revenue_eur", "Einspeiseerlöse heute", "€"),
        HaEnergyManagerCostSensor(coordinator, entry, "avoided_grid_cost_eur", "Vermiedene Netzbezugskosten heute", "€"),
        HaEnergyManagerCostSensor(coordinator, entry, "net_energy_cost_eur", "Nettostromkosten heute", "€"),
        HaEnergyManagerCostSensor(coordinator, entry, "effective_price_eur_kwh", "Effektiver Bezugspreis heute", "€/kWh"),
    ])


class HaEnergyManagerStatusSensor(SensorEntity):
    """Integration health/status sensor."""
    _attr_has_entity_name = True
    _attr_name = "Integrationsstatus"
    _attr_icon = "mdi:transmission-tower"
    _attr_native_value = "Bereit"
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry) -> None:
        self._attr_unique_id = f"{entry.entry_id}_status"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title,
            manufacturer="HA Energy Manager", model="Einheitliche Energie- und Kostenverwaltung 0.9.6b1",
            configuration_url="https://github.com/Alexius30/ha-energy-manager",
        )
        self._attr_extra_state_attributes = {
            "version": "0.9.6b1", "konfiguration": "geladen",
            "datenspeicher": "initialisiert",
            "hinweis": "Sensoren und PV-Anlagen werden direkt im Energy Manager verwaltet.",
        }


class HaEnergyManagerValueSensor(CoordinatorEntity, SensorEntity):
    """A normalized or calculated value sensor."""
    _attr_has_entity_name = True

    def __init__(self, coordinator: EnergyDataCoordinator, entry: ConfigEntry, key: str, definition: dict) -> None:
        super().__init__(coordinator)
        self.key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}_normalized"
        self._attr_name = f"{definition['label']} (aufbereitet)"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title)
        self._attr_native_unit_of_measurement = definition["unit"]
        self._attr_device_class = definition["device_class"]
        self._attr_state_class = definition["state_class"]
        self._attr_icon = "mdi:home-lightning-bolt" if key == CONF_HOME_POWER else "mdi:flash"

    @property
    def native_value(self):
        return self.coordinator.get_sensor(self.key).get("value")

    @property
    def extra_state_attributes(self):
        result = self.coordinator.get_sensor(self.key)
        return {
            "quelle": result.get("entity_id"),
            "datenqualitaet": result.get("quality"),
            "hinweis": result.get("message"),
            "originaleinheit": result.get("source_unit"),
            "berechnung": result.get("calculation"),
        }


class HaEnergyManagerCostSensor(CoordinatorEntity, SensorEntity):
    """Daily tariff cost and revenue values from the integration-owned ledger."""
    _attr_has_entity_name = True
    _attr_state_class = "total"

    def __init__(self, coordinator: EnergyDataCoordinator, entry: ConfigEntry, key: str, name: str, unit: str) -> None:
        super().__init__(coordinator)
        self.key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}_daily"
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        # Custom currency unit is intentionally not assigned a monetary device class.
        self._attr_icon = "mdi:cash"

    @property
    def native_value(self):
        day = dt_util.now().date().isoformat()
        finance = self.coordinator.stored_data.get("daily_financials", {}).get(day, {})
        energy = self.coordinator.stored_data.get("daily_energy", {}).get(day, {})
        legacy = self.coordinator.stored_data.get("daily_costs", {}).get(day, {})
        observed = set(finance.get("observed_valuations", []))
        if self.key == "effective_price_eur_kwh":
            amount = float(finance.get("grid_import_cost_eur", legacy.get("grid_import_cost_eur", 0)))
            quantity = float(energy.get("grid_import_kwh", legacy.get("grid_import_kwh", 0)))
            if observed and "cost" not in observed:
                return None
            return round(amount / quantity, 6) if quantity > 0 else None
        if not finance and not legacy:
            return None
        valuation_type = {
            "grid_import_cost_eur": "cost",
            "feed_in_revenue_eur": "revenue",
            "avoided_grid_cost_eur": "avoided_cost",
        }.get(self.key)
        if valuation_type and observed and valuation_type not in observed:
            return None
        if self.key == "net_energy_cost_eur" and observed and not observed.intersection({"cost", "revenue"}):
            return None
        return round(float(finance.get(self.key, legacy.get(self.key, 0))), 6)

    @property
    def extra_state_attributes(self):
        day = dt_util.now().date().isoformat()
        record = self.coordinator.stored_data.get("daily_financials", {}).get(day, {})
        return {"datum": day, "datenqualitaet": record.get("quality_flags", []), "berechnung": "Unveränderliche Tarifbewertungen aus dem einheitlichen Energiemodell"}

class HaEnergyManagerDailyMetricSensor(CoordinatorEntity, SensorEntity):
    """Daily metric from the canonical energy model."""
    _attr_has_entity_name = True
    _attr_state_class = "measurement"

    def __init__(self, coordinator: EnergyDataCoordinator, entry: ConfigEntry, key: str, name: str, unit: str, store_key: str) -> None:
        super().__init__(coordinator)
        self.key = key
        self.store_key = store_key
        self._attr_unique_id = f"{entry.entry_id}_{key}_daily"
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = {
            "home_consumption_kwh": "mdi:home-lightning-bolt",
            "pv_generation_kwh": "mdi:solar-power",
            "grid_import_kwh": "mdi:transmission-tower-import",
            "grid_export_kwh": "mdi:transmission-tower-export",
            "battery_charge_kwh": "mdi:battery-arrow-up",
            "battery_discharge_kwh": "mdi:battery-arrow-down",
        }.get(key, "mdi:flash")

    @property
    def native_value(self):
        day = dt_util.now().date().isoformat()
        record = self.coordinator.stored_data.get(self.store_key, {}).get(day, {})
        if "pv_self_consumption_incomplete" in record.get("quality_flags", []):
            return None
        if self.key == "pv_self_consumption_ratio":
            generation = record.get("pv_generation_kwh")
            self_consumption = record.get("pv_self_consumption_kwh")
            if "pv_self_consumption" not in record.get("observed_flows", []):
                return None
            if not isinstance(generation, (int, float)) or generation <= 0 or not isinstance(self_consumption, (int, float)):
                return None
            return round(self_consumption / generation * 100, 2)
        flow_type = self.key.removesuffix("_kwh")
        if flow_type not in record.get("observed_flows", []):
            return None
        value = record.get(self.key)
        return round(float(value), 6) if isinstance(value, (int, float)) else None

    @property
    def extra_state_attributes(self):
        day = dt_util.now().date().isoformat()
        record = self.coordinator.stored_data.get(self.store_key, {}).get(day, {})
        return {"datum": day, "datenqualitaet": record.get("quality_flags", []), "berechnung": "Einheitliches Energiemodell"}
