"""HA controls delegate to the supervised controller."""
import json
import re
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send, async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers import entity_registry as er
from homeassistant.core import callback
from .const import DOMAIN
from .charging_rules import preview_rule, preview_all, update_rules

def signal(entry_id):
    return f"{DOMAIN}_rules_{entry_id}"

def snapshot(hass, data):
    config=json.loads(json.dumps(data.get("app_config",{})))
    ids=set(re.findall(r'"([a-z0-9_]+\.[a-z0-9_]+)"',json.dumps(config)))
    states={entity:hass.states.get(entity) for entity in ids}
    services={(d,n) for d,entries in hass.services.async_services().items() for n in entries}
    return config,states.get,lambda d,s:(d,s) in services

async def calculate(hass,data,rule=None,runtime=None,live_only=False):
    config,get_state,has_service=snapshot(hass,data)
    records=data.get("charging_rules",{"rules":[]})["rules"]
    if rule is None:
        return await hass.async_add_executor_job(preview_all,records,config,get_state,hass.config.time_zone,None,has_service,dict(runtime or {}))
    return await hass.async_add_executor_job(preview_rule,rule,config,get_state,hass.config.time_zone,None,has_service,records,None,dict(runtime or {}),live_only)

async def change_enabled(hass, entry, rule_id, enabled, domain=None, revision=None):
    """Serialize with editing; validate saved rule before a preview activation."""
    async with entry["storage_lock"]:
        data=entry["stored_data"]
        records=data.get("charging_rules",{"revision":0,"rules":[]})
        rule=next((r for r in records["rules"] if r["id"]==rule_id),None)
        if not rule or domain and rule.get("ha_control") not in (domain,"both"):
            raise HomeAssistantError("Laderegel oder HA-Bedienung nicht verfügbar.")
        if revision is not None and revision!=records["revision"]:
            raise HomeAssistantError("Regelliste geändert. Bitte neu laden.")
        if enabled and not rule["enabled"]:
            preview=await calculate(hass,data,rule)
            if not preview["ready"]:
                issues=[c["label"] for c in preview["checks"] if c["status"]!="ready"]
                raise HomeAssistantError("Konfiguration prüfen: "+", ".join(issues))
        if rule["enabled"]==enabled:
            return records
        updated=update_rules(records,{"revision":records["revision"],"action":"set_preview_enabled","rule":{"id":rule_id,"enabled":enabled}})
        await entry["store"].async_save({**data,"charging_rules":updated})
        data["charging_rules"]=updated
    async_dispatcher_send(hass,signal(entry["coordinator"].entry.entry_id))
    return updated

class RuleControl:
    _attr_has_entity_name=True
    _attr_should_poll=False
    def __init__(self, entry, data, rule, domain):
        self.entry_data=data
        self.rule_id=rule["id"]
        self.domain=domain
        self._attr_unique_id=f"{entry.entry_id}_rule_{rule['id']}_{domain}"
        self._attr_device_info=DeviceInfo(identifiers={(DOMAIN,entry.entry_id)},name=entry.title)
        self.refresh(rule)

    def refresh(self, rule):
        self._attr_name=f"{rule['name'] or 'Laderegel'} · "+("Laderegel starten" if self.domain=="button" else "Laderegel")
        self._attr_extra_state_attributes={"regel_id":rule["id"]}
        self._attr_available=rule.get("ha_control") in (self.domain,"both")
        self._attr_is_on=self.entry_data["controller"].owner==self.rule_id

    async def set_enabled(self,enabled):
        try:
            await self.entry_data["controller"].trigger(self.rule_id,enabled,self.domain)
        except ValueError as exc:
            raise HomeAssistantError(str(exc)) from exc

async def setup_controls(hass, entry, async_add_entities, domain, cls):
    data=hass.data[DOMAIN][entry.entry_id]
    entities={}
    registry=er.async_get(hass)
    @callback
    def sync():
        rules={r["id"]:r for r in data["stored_data"].get("charging_rules",{}).get("rules",[]) if r.get("ha_control") in (domain,"both")}
        for rid in list(entities):
            if rid not in rules:
                entity=entities.pop(rid)
                entity._attr_available=False
                entity_id=registry.async_get_entity_id(domain,DOMAIN,entity.unique_id)
                if entity_id:
                    registry.async_remove(entity_id)
                elif getattr(entity,"hass",None) is not None and getattr(entity,"entity_id",None):
                    hass.async_create_task(entity.async_remove())
            else:
                entity=entities[rid]
                entity.refresh(rules[rid])
                if getattr(entity,"hass",None) is not None and getattr(entity,"entity_id",None):
                    entity.async_write_ha_state()
        # Remove opted-out registry entries left by downtime (only own controls).
        prefix=f"{entry.entry_id}_rule_"
        for reg in er.async_entries_for_config_entry(registry,entry.entry_id):
            if reg.domain==domain and reg.platform==DOMAIN and reg.unique_id.startswith(prefix) and reg.unique_id.endswith("_"+domain):
                rid=reg.unique_id[len(prefix):-(len(domain)+1)]
                if rid not in rules: registry.async_remove(reg.entity_id)
        new=[]
        for rid,rule in rules.items():
            if rid not in entities:
                entities[rid]=cls(entry,data,rule,domain)
                new.append(entities[rid])
        if new: async_add_entities(new)
    entry.async_on_unload(async_dispatcher_connect(hass,signal(entry.entry_id),sync))
    sync()
