"""Config flow for HA Energy Manager."""
from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback

from .const import DOMAIN


class HaEnergyManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create the integration entry; sensor setup lives in the panel."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Set up the integration with no sensor configuration."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            name = (user_input.get("name") or "HA Energy Manager").strip()
            return self.async_create_entry(title=name, data={"name": name})
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Optional("name", default="HA Energy Manager"): str,
            }),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HaEnergyManagerOptionsFlow()


class HaEnergyManagerOptionsFlow(config_entries.OptionsFlow):
    """Keep the HA options page intentionally empty."""

    async def async_step_init(self, user_input: dict | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="init", data_schema=vol.Schema({}))
