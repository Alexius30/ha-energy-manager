"""Config flow for HA Energy Manager."""
from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_POWER_SIGN,
    CONF_BATTERY_SOC_ENTITY,
    CONF_GRID_EXPORT_ENERGY,
    CONF_GRID_IMPORT_ENERGY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_SIGN,
    CONF_NAME,
    CONF_PV_ENERGY,
    CONF_PV_ENERGY_ENTITIES,
    CONF_PV_POWER,
    CONF_PV_POWER_ENTITIES,
    DOMAIN,
)

POWER_UNIT = "W"
ENERGY_UNIT = "kWh"
SOC_UNIT = "%"


def _entity_options(hass, expected_unit: str) -> list[dict[str, str]]:
    """Return only sensor entities with the exact expected unit."""
    options = []
    for state in hass.states.async_all("sensor"):
        if state.attributes.get("unit_of_measurement") != expected_unit:
            continue
        friendly_name = state.attributes.get("friendly_name", state.entity_id)
        options.append({
            "label": f"{friendly_name} ({state.entity_id})",
            "value": state.entity_id,
        })
    return sorted(options, key=lambda item: item["label"].casefold())


def _single_entity_selector(hass, unit: str, current: str | None):
    """Build a single selector and retain a default only if its unit matches."""
    options = _entity_options(hass, unit)
    allowed = {item["value"] for item in options}
    default = current if current in allowed else None
    selector_instance = selector.SelectSelector(
        selector.SelectSelectorConfig(options=options)
    )
    return selector_instance, default


def _multi_entity_selector(hass, unit: str, current: list[str]):
    """Build a multi-selector and retain only valid existing selections."""
    options = _entity_options(hass, unit)
    allowed = {item["value"] for item in options}
    defaults = [entity_id for entity_id in current if entity_id in allowed]
    selector_instance = selector.SelectSelector(
        selector.SelectSelectorConfig(options=options, multiple=True)
    )
    return selector_instance, defaults


def _options_schema(current: dict, hass) -> vol.Schema:
    """Build unit-filtered selectors and preserve valid current selections."""
    pv_power = current.get(CONF_PV_POWER_ENTITIES)
    if pv_power is None:
        legacy = current.get(CONF_PV_POWER)
        pv_power = [legacy] if legacy else []
    elif isinstance(pv_power, str):
        pv_power = [pv_power]

    pv_energy = current.get(CONF_PV_ENERGY_ENTITIES)
    if pv_energy is None:
        legacy = current.get(CONF_PV_ENERGY)
        pv_energy = [legacy] if legacy else []
    elif isinstance(pv_energy, str):
        pv_energy = [pv_energy]

    schema: dict = {
        vol.Required(
            CONF_NAME, default=current.get(CONF_NAME, "Mein Energiemanagement")
        ): str,
    }

    for field, unit in (
        (CONF_GRID_POWER, POWER_UNIT),
        (CONF_BATTERY_POWER_ENTITY, POWER_UNIT),
        (CONF_BATTERY_SOC_ENTITY, SOC_UNIT),
        (CONF_GRID_IMPORT_ENERGY, ENERGY_UNIT),
        (CONF_GRID_EXPORT_ENERGY, ENERGY_UNIT),
    ):
        entity_selector, default = _single_entity_selector(
            hass, unit, current.get(field)
        )
        key = vol.Optional(field, default=default) if default else vol.Optional(field)
        schema[key] = entity_selector

    for field, unit, selected in (
        (CONF_PV_POWER_ENTITIES, POWER_UNIT, pv_power),
        (CONF_PV_ENERGY_ENTITIES, ENERGY_UNIT, pv_energy),
    ):
        entity_selector, defaults = _multi_entity_selector(hass, unit, selected)
        schema[vol.Optional(field, default=defaults)] = entity_selector

    schema[vol.Optional(
        CONF_GRID_POWER_SIGN,
        default=current.get(CONF_GRID_POWER_SIGN, "import_positive"),
    )] = selector.SelectSelector(selector.SelectSelectorConfig(options=[
        {"label": "Positiver Wert = Netzbezug", "value": "import_positive"},
        {"label": "Positiver Wert = Einspeisung", "value": "export_positive"},
    ]))
    schema[vol.Optional(
        CONF_BATTERY_POWER_SIGN,
        default=current.get(CONF_BATTERY_POWER_SIGN, "discharge_positive"),
    )] = selector.SelectSelector(selector.SelectSelectorConfig(options=[
        {"label": "Positiver Wert = Entladen", "value": "discharge_positive"},
        {"label": "Positiver Wert = Laden", "value": "charge_positive"},
    ]))
    return vol.Schema(schema)


class HaEnergyManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a config entry."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Set up the integration."""
        if user_input is not None:
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data=user_input,
            )

        return self.async_show_form(
            step_id="user",
            data_schema=_options_schema({}, self.hass),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HaEnergyManagerOptionsFlow()


class HaEnergyManagerOptionsFlow(config_entries.OptionsFlow):
    """Manage sensor selections using the current Home Assistant API.

    Home Assistant injects the config entry into the OptionsFlow instance.
    Do not override __init__: this flow is instantiated without arguments.
    """

    async def async_step_init(self, user_input: dict | None = None):
        """Manage sensor selections."""
        if user_input is not None:
            current = {**self.config_entry.data, **self.config_entry.options}
            merged = {**current, **user_input}
            for field in (CONF_PV_POWER_ENTITIES, CONF_PV_ENERGY_ENTITIES):
                if field not in user_input:
                    merged[field] = []
            for field in (
                CONF_GRID_POWER, CONF_BATTERY_POWER_ENTITY, CONF_BATTERY_SOC_ENTITY,
                CONF_GRID_IMPORT_ENERGY, CONF_GRID_EXPORT_ENERGY,
            ):
                if field not in user_input:
                    merged[field] = None
            merged.pop(CONF_PV_POWER, None)
            merged.pop(CONF_PV_ENERGY, None)
            return self.async_create_entry(title="", data=merged)

        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(current, self.hass),
        )
