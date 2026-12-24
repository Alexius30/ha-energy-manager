"""Optional one-shot activation of a rule preview."""
from homeassistant.components.button import ButtonEntity
from .rule_controls import RuleControl, setup_controls

class RuleButton(RuleControl,ButtonEntity):
    async def async_press(self):
        await self.set_enabled(True)

async def async_setup_entry(hass,entry,async_add_entities):
    await setup_controls(hass,entry,async_add_entities,"button",RuleButton)
