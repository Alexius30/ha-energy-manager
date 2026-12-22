"""Sensors for HA Energy Manager."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up status sensor."""
    async_add_entities([HaEnergyManagerStatusSensor(entry)])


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
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="HA Energy Manager",
            model="Basisversion 0.1.0",
            configuration_url="https://github.com/Alexius30/ha-energy-manager",
        )
        self._attr_extra_state_attributes = {
            "version": "0.1.0",
            "konfiguration": "geladen",
            "datenspeicher": "initialisiert",
            "hinweis": "Messwertverarbeitung und Dashboard folgen in weiteren Entwicklungsschritten.",
        }
