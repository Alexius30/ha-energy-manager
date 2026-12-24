"""Optional on/off status of a rule preview."""
from homeassistant.components.switch import SwitchEntity
from .rule_controls import RuleControl, setup_controls

class RuleSwitch(RuleControl,SwitchEntity):
    async def async_turn_on(self,**kwargs):
        await self.set_enabled(True)

    async def async_turn_off(self,**kwargs):
        await self.set_enabled(False)

async def async_setup_entry(hass,entry,async_add_entities):
    await setup_controls(hass,entry,async_add_entities,"switch",RuleSwitch)
