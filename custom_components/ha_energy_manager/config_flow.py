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
        unit = state.attributes.get("unit_of_measurement")
        if unit != expected_unit:
            continue
        friendly_name = state.attributes.get("friendly_name", state.entity_id)
        options.append({
            "label": f"{friendly_name} ({state.entity_id})",
            "value": state.entity_id,
        })
    return sorted(options, key=lambda item: item["label"].casefold())


def _single_entity_selector(hass, unit: str) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=_entity_options(hass, unit))
    )


def _multi_entity_selector(hass, unit: str) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=_entity_options(hass, unit),
            multiple=True,
        )
    )


def _options_schema(current: dict, hass) -> vol.Schema:
    """Build unit-filtered selectors and preserve current selections."""
    pv_power = current.get(CONF_PV_POWER_ENTITIES)
    if pv_power is None:
        legacy = current.get(CONF_PV_POWER)
        pv_power = [legacy] if legacy else []

    pv_energy = current.get(CONF_PV_ENERGY_ENTITIES)
    if pv_energy is None:
        legacy = current.get(CONF_PV_ENERGY)
        pv_energy = [legacy] if legacy else []

    schema: dict = {
        vol.Required(
            CONF_NAME, default=current.get(CONF_NAME, "Mein Energiemanagement")
        ): str,
        vol.Optional(
            CONF_PV_POWER_ENTITIES, default=pv_power
        ): _multi_entity_selector(hass, POWER_UNIT),
        (
            vol.Optional(CONF_GRID_POWER, default=current[CONF_GRID_POWER])
            if current.get(CONF_GRID_POWER) else vol.Optional(CONF_GRID_POWER)
        ): _single_entity_selector(hass, POWER_UNIT),
        (
            vol.Optional(CONF_BATTERY_POWER_ENTITY, default=current[CONF_BATTERY_POWER_ENTITY])
            if current.get(CONF_BATTERY_POWER_ENTITY) else vol.Optional(CONF_BATTERY_POWER_ENTITY)
        ): _single_entity_selector(hass, POWER_UNIT),
        vol.Optional(
            CONF_GRID_POWER_SIGN,
            default=current.get(CONF_GRID_POWER_SIGN, "import_positive"),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(options=[
                {"label": "Positiver Wert = Netzbezug", "value": "import_positive"},
                {"label": "Positiver Wert = Einspeisung", "value": "export_positive"},
            ])
        ),
        vol.Optional(
            CONF_BATTERY_POWER_SIGN,
            default=current.get(CONF_BATTERY_POWER_SIGN, "discharge_positive"),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(options=[
                {"label": "Positiver Wert = Entladen", "value": "discharge_positive"},
                {"label": "Positiver Wert = Laden", "value": "charge_positive"},
            ])
        ),
        (
            vol.Optional(CONF_BATTERY_SOC_ENTITY, default=current[CONF_BATTERY_SOC_ENTITY])
            if current.get(CONF_BATTERY_SOC_ENTITY) else vol.Optional(CONF_BATTERY_SOC_ENTITY)
        ): _single_entity_selector(hass, SOC_UNIT),
        vol.Optional(
            CONF_PV_ENERGY_ENTITIES, default=pv_energy
        ): _multi_entity_selector(hass, ENERGY_UNIT),
        (
            vol.Optional(CONF_GRID_IMPORT_ENERGY, default=current[CONF_GRID_IMPORT_ENERGY])
            if current.get(CONF_GRID_IMPORT_ENERGY) else vol.Optional(CONF_GRID_IMPORT_ENERGY)
        ): _single_entity_selector(hass, ENERGY_UNIT),
        (
            vol.Optional(CONF_GRID_EXPORT_ENERGY, default=current[CONF_GRID_EXPORT_ENERGY])
            if current.get(CONF_GRID_EXPORT_ENERGY) else vol.Optional(CONF_GRID_EXPORT_ENERGY)
        ): _single_entity_selector(hass, ENERGY_UNIT),
    }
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
    """Manage sensor selections.

    Home Assistant injects the config entry into the OptionsFlow instance.
    Do not override __init__: newer Home Assistant releases instantiate this
    flow without positional arguments.
    """

    async def async_step_init(self, user_input: dict | None = None):
        """Manage sensor selections."""
        if user_input is not None:
            # Empty optional selectors are omitted by the frontend. Explicitly
            # retain an existing value unless the user selected a replacement.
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
