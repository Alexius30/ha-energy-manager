"""Sensors for HA Energy Manager."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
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
    async_add_entities([HaEnergyManagerStatusSensor(entry), *configured])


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
            manufacturer="HA Energy Manager", model="Basisversion 0.8.0",
            configuration_url="https://github.com/Alexius30/ha-energy-manager",
        )
        self._attr_extra_state_attributes = {
            "version": "0.8.0", "konfiguration": "geladen",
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
