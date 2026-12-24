"""Constants for HA Energy Manager."""
from homeassistant.const import Platform

DOMAIN = "ha_energy_manager"
PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON, Platform.SWITCH]
STORAGE_VERSION = 1

CONF_NAME = "name"
CONF_PV_POWER = "pv_power_entity"  # Legacy single-entity option
CONF_PV_POWER_ENTITIES = "pv_power_entities"
CONF_BATTERY_POWER_ENTITY = "battery_power_entity"
CONF_BATTERY_POWER_SIGN = "battery_power_sign"
CONF_BATTERY_SOC_ENTITY = "battery_soc_entity"
CONF_GRID_POWER = "grid_power_entity"
CONF_GRID_POWER_SIGN = "grid_power_sign"
CONF_HOME_POWER = "home_power_entity"  # Calculated; never selected as a source
CONF_PV_ENERGY = "pv_energy_entity"  # Legacy single-entity option
CONF_PV_ENERGY_ENTITIES = "pv_energy_entities"
CONF_GRID_IMPORT_ENERGY = "grid_import_energy_entity"
CONF_GRID_EXPORT_ENERGY = "grid_export_energy_entity"
