"""Config flow for HA Energy Manager."""
from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_GRID_EXPORT_ENERGY,
    CONF_GRID_IMPORT_ENERGY,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_NAME,
    CONF_PV_ENERGY,
    CONF_PV_POWER,
    DOMAIN,
)

ENTITY_FIELDS = (
    CONF_PV_POWER,
    CONF_GRID_POWER,
    CONF_HOME_POWER,
    CONF_PV_ENERGY,
    CONF_GRID_IMPORT_ENERGY,
    CONF_GRID_EXPORT_ENERGY,
)


def _entity_selector() -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))


def _options_schema(current: dict) -> vol.Schema:
    """Build a schema that keeps existing sensor selections as defaults."""
    schema: dict = {
        vol.Required(
            CONF_NAME, default=current.get(CONF_NAME, "Mein Energiemanagement")
        ): str
    }
    for field in ENTITY_FIELDS:
        if current.get(field):
            schema[vol.Optional(field, default=current[field])] = _entity_selector()
        else:
            schema[vol.Optional(field)] = _entity_selector()
    return vol.Schema(schema)


class HaEnergyManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for HA Energy Manager."""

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
            data_schema=_options_schema({}),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HaEnergyManagerOptionsFlow(config_entry)


class HaEnergyManagerOptionsFlow(config_entries.OptionsFlow):
    """Handle options for HA Energy Manager."""

    def __init__(self, config_entry):
        self.config_entry = config_entry

    async def async_step_init(self, user_input: dict | None = None):
        """Manage sensor selections."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(current),
        )
