"""HA Energy Manager integration."""
from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store

from .views import EnergyDataView, EnergyExportView

from .const import (
    CONF_BATTERY_POWER_ENTITY, CONF_BATTERY_SOC_ENTITY, CONF_GRID_EXPORT_ENERGY,
    CONF_GRID_IMPORT_ENERGY, CONF_GRID_POWER, CONF_GRID_POWER_SIGN,
    CONF_BATTERY_POWER_SIGN, CONF_PV_ENERGY, CONF_PV_ENERGY_ENTITIES,
    CONF_PV_POWER, CONF_PV_POWER_ENTITIES, DOMAIN, PLATFORMS, STORAGE_VERSION,
)
from .coordinator import EnergyDataCoordinator

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PANEL_PATH = "energy-manager"
PANEL_COMPONENT = "ha-energy-manager-panel"
PANEL_VERSION = "0.6.0"
STATIC_URL = f"/{DOMAIN}"
STATIC_DIR = Path(__file__).parent / "www"
PANEL_MODULE_URL = f"{STATIC_URL}/panel.js?v={PANEL_VERSION}"


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up static frontend files."""
    hass.data.setdefault(DOMAIN, {})
    await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(STATIC_DIR), False)])
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up HA Energy Manager from a config entry."""
    store = Store(hass, STORAGE_VERSION, f"{DOMAIN}_{entry.entry_id}")
    stored_data = await store.async_load()
    if stored_data is None:
        stored_data = {
            "schema_version": STORAGE_VERSION, "created_at": None,
            "daily_totals": {}, "meter_baselines": {}, "tariff_history": [], "feed_in_history": [], "invoices": [],
        }
        await store.async_save(stored_data)

    stored_data.setdefault("schema_version", STORAGE_VERSION)
    stored_data.setdefault("daily_totals", {})
    stored_data.setdefault("meter_baselines", {})
    stored_data.setdefault("tariff_history", [])
    stored_data.setdefault("feed_in_history", [])
    stored_data.setdefault("invoices", [])

    if not hass.data[DOMAIN].get("_export_view_registered"):
        hass.http.register_view(EnergyExportView(hass))
        hass.http.register_view(EnergyDataView(hass))
        hass.data[DOMAIN]["_export_view_registered"] = True

    coordinator = EnergyDataCoordinator(hass, entry, store, stored_data)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "store": store, "stored_data": stored_data, "coordinator": coordinator,
    }
    _register_panel(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


def _register_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Register the dedicated sidebar panel."""
    settings = {**entry.data, **entry.options}
    if CONF_PV_POWER_ENTITIES not in settings:
        legacy = settings.get(CONF_PV_POWER)
        settings[CONF_PV_POWER_ENTITIES] = [legacy] if legacy else []
    if CONF_PV_ENERGY_ENTITIES not in settings:
        legacy = settings.get(CONF_PV_ENERGY)
        settings[CONF_PV_ENERGY_ENTITIES] = [legacy] if legacy else []
    entities = {
        CONF_PV_POWER_ENTITIES: settings.get(CONF_PV_POWER_ENTITIES, []),
        CONF_GRID_POWER: settings.get(CONF_GRID_POWER),
        CONF_BATTERY_POWER_ENTITY: settings.get(CONF_BATTERY_POWER_ENTITY),
        CONF_BATTERY_SOC_ENTITY: settings.get(CONF_BATTERY_SOC_ENTITY),
        CONF_GRID_POWER_SIGN: settings.get(CONF_GRID_POWER_SIGN, "import_positive"),
        CONF_BATTERY_POWER_SIGN: settings.get(CONF_BATTERY_POWER_SIGN, "discharge_positive"),
        CONF_PV_ENERGY_ENTITIES: settings.get(CONF_PV_ENERGY_ENTITIES, []),
        CONF_GRID_IMPORT_ENERGY: settings.get(CONF_GRID_IMPORT_ENERGY),
        CONF_GRID_EXPORT_ENERGY: settings.get(CONF_GRID_EXPORT_ENERGY),
    }
    frontend.async_register_built_in_panel(
        hass, component_name="custom", frontend_url_path=PANEL_PATH,
        sidebar_title="Energiemanagement", sidebar_icon="mdi:home-lightning-bolt",
        require_admin=False,
        config={
            "_panel_custom": {
                "name": PANEL_COMPONENT, "embed_iframe": False,
                "trust_external": False, "module_url": PANEL_MODULE_URL,
                "handle_safe_area": False,
            },
            "config_entry_id": entry.entry_id,
            "entities": entities, "display_name": settings.get("name", entry.title),
        },
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        frontend.async_remove_panel(hass, PANEL_PATH, warn_if_unknown=False)
    return unload_ok
