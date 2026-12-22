"""Constants for HA Energy Manager."""
from homeassistant.const import Platform

DOMAIN = "ha_energy_manager"
PLATFORMS: list[Platform] = [Platform.SENSOR]
STORAGE_VERSION = 1
CONF_NAME = "name"
CONF_PV_POWER = "pv_power_entity"
CONF_GRID_POWER = "grid_power_entity"
CONF_HOME_POWER = "home_power_entity"
CONF_PV_ENERGY = "pv_energy_entity"
CONF_GRID_IMPORT_ENERGY = "grid_import_energy_entity"
CONF_GRID_EXPORT_ENERGY = "grid_export_energy_entity"
