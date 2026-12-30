"""HA Energy Manager integration."""
from __future__ import annotations

import asyncio
import logging
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers import entity_registry as er
from homeassistant.exceptions import ConfigEntryNotReady

from .views import WatchdogView, EnergyConfigView, EnergyDataView, EnergyExportView, EnergyInvoiceView, EnergyPriceHistoryView, EnergyReportView, EnergyTariffForecastView, EVAssignmentView, EVProtectionView, DeviceRegistryView, ConfigurationChecksView, ChargingRulesView, ChargingPreviewView, websocket_ev_state, websocket_panel
from .const import DOMAIN, PLATFORMS, STORAGE_VERSION, CONF_HOME_POWER
from .coordinator import EnergyDataCoordinator, SENSOR_DEFINITIONS
from .energy_model import migrate_legacy_energy_data, sync_energy_sources, sync_tariff_versions
from .ev_model import validate_ev_config, migrate_ev_config

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_LOGGER = logging.getLogger(__name__)

PANEL_PATH = "energy-manager"
PANEL_COMPONENT = "ha-energy-manager-panel"
PANEL_VERSION = "0.9.8b14"
STATIC_URL = f"/{DOMAIN}"
STATIC_DIR = Path(__file__).parent / "www"
PANEL_MODULE_URL = f"{STATIC_URL}/panel.js?v={PANEL_VERSION}"


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})
    websocket_api.async_register_command(hass, websocket_panel)
    websocket_api.async_register_command(hass, websocket_ev_state)
    await hass.http.async_register_static_paths([StaticPathConfig(STATIC_URL, str(STATIC_DIR), False)])
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    store = Store(hass, STORAGE_VERSION, f"{DOMAIN}_{entry.entry_id}", atomic_writes=True)
    store_file_exists = await hass.async_add_executor_job(Path(store.path).exists)
    try:
        stored_data = await store.async_load()
    except Exception as err:
        raise ConfigEntryNotReady(f"Datenspeicher konnte nicht sicher gelesen werden: {err}") from err
    if stored_data is not None and not isinstance(stored_data, dict):
        raise ConfigEntryNotReady("Der vorhandene Datenspeicher hat ein ungültiges Format. Er wird nicht überschrieben.")
    if stored_data is None and store_file_exists:
        raise ConfigEntryNotReady(
            "Der vorhandene Datenspeicher ist beschädigt oder hat ein nicht unterstütztes Format. "
            "Home Assistant hat die Datei gegebenenfalls als .corrupt gesichert; es wird kein leerer Speicher angelegt."
        )
    is_new_store = stored_data is None
    if stored_data is None:
        stored_data = {
            "schema_version": STORAGE_VERSION, "created_at": None,
            "daily_totals": {}, "meter_baselines": {}, "tariff_history": [],
            "feed_in_history": [], "invoices": [], "cost_intervals": [], "daily_costs": {},
        }

    expected_types = {
        "daily_totals": dict, "meter_baselines": dict,
        "tariff_history": list, "feed_in_history": list, "invoices": list, "cost_intervals": list, "daily_costs": dict,
    }
    for key, expected_type in expected_types.items():
        if key in stored_data and not isinstance(stored_data[key], expected_type):
            raise ConfigEntryNotReady(
                f"Datenspeicher-Feld '{key}' ist beschädigt. Die vorhandenen Daten werden nicht überschrieben."
            )
    if "charging_rules" in stored_data:
        from .charging_rules import validate_rule
        records = stored_data["charging_rules"]
        try:
            if not isinstance(records, dict) or type(records.get("revision")) is not int or records["revision"] < 0 or not isinstance(records.get("rules"), list):
                raise ValueError("Format")
            ids = set()
            for rule in records["rules"]:
                if not isinstance(rule, dict) or not isinstance(rule.get("id"),str) or rule["id"] in ids or type(rule.get("revision")) is not int or rule["revision"] < 1 or rule.get("version") not in (1, 2) or type(rule.get("enabled")) is not bool or rule.get("version")==1 and rule.get("enabled") is not False:
                    raise ValueError("Regelkennung oder Version")
                validate_rule(rule)
                ids.add(rule["id"])
        except (ValueError,TypeError,KeyError) as err:
            raise ConfigEntryNotReady("Gespeicherte Laderegeln ungültig; Daten bleiben unverändert.") from err
    stored_data.setdefault("schema_version", STORAGE_VERSION)
    if not isinstance(stored_data["schema_version"], int) or stored_data["schema_version"] > STORAGE_VERSION:
        raise ConfigEntryNotReady("Der Datenspeicher stammt aus einer neueren Version. Update wird zum Schutz der Daten abgebrochen.")
    stored_data.setdefault("daily_totals", {})
    stored_data.setdefault("meter_baselines", {})
    stored_data.setdefault("tariff_history", [])
    stored_data.setdefault("feed_in_history", [])
    stored_data.setdefault("invoices", [])
    stored_data.setdefault("cost_intervals", [])
    stored_data.setdefault("daily_costs", {})
    if "app_config" in stored_data and not isinstance(stored_data["app_config"], dict):
        raise ConfigEntryNotReady("Die gespeicherte Konfiguration ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
    for day, record in stored_data["daily_totals"].items():
        if not isinstance(record, dict):
            raise ConfigEntryNotReady(f"Gespeicherter Tagesdatensatz '{day}' ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
        if not isinstance(record.get("quality_flags", []), list):
            raise ConfigEntryNotReady(f"Qualitätsangaben für '{day}' sind beschädigt. Vorhandene Daten werden nicht überschrieben.")
        for field in ("pv_production_kwh", "grid_import_kwh", "grid_export_kwh"):
            if field in record and not isinstance(record[field], (int, float)):
                raise ConfigEntryNotReady(f"Messwert '{field}' für '{day}' ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
    for day, record in stored_data["daily_costs"].items():
        if not isinstance(record, dict) or not isinstance(record.get("quality_flags", []), list):
            raise ConfigEntryNotReady(f"Kosten-Tagesdatensatz {day} ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
        for field in ("grid_import_kwh", "grid_import_cost_eur", "grid_export_kwh", "feed_in_revenue_eur", "net_energy_cost_eur"):
            if field in record and not isinstance(record[field], (int, float)):
                raise ConfigEntryNotReady(f"Kostenfeld {field} für {day} ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
    if any(not isinstance(value, dict) for value in stored_data["meter_baselines"].values()):
        raise ConfigEntryNotReady("Mindestens ein Zähler-Ausgangswert ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
    for key in ("tariff_history", "feed_in_history", "invoices", "cost_intervals"):
        if any(not isinstance(record, dict) for record in stored_data[key]):
            raise ConfigEntryNotReady(f"Datensätze in '{key}' sind beschädigt. Vorhandene Daten werden nicht überschrieben.")
    if "app_config" in stored_data:
        app_config = stored_data["app_config"]
        if not isinstance(app_config.get("plants", []), list):
            raise ConfigEntryNotReady("Die gespeicherte PV-Anlagenliste ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
        if any(not isinstance(plant, dict) for plant in app_config.get("plants", [])):
            raise ConfigEntryNotReady("Mindestens eine gespeicherte PV-Anlage ist beschädigt. Vorhandene Daten werden nicht überschrieben.")
        if not isinstance(app_config.get("grid", {}), dict) or not isinstance(app_config.get("battery", {}), dict):
            raise ConfigEntryNotReady("Die gespeicherte Netz- oder Speicherkonfiguration ist beschädigt. Vorhandene Daten werden nicht überschrieben.")

    # Before code-version changes, keep a separate durable snapshot of all
    # user-entered records. Never replace this snapshot during ordinary restarts.
    if not is_new_store and stored_data.get("integration_version") != PANEL_VERSION:
        backup_store = Store(hass, STORAGE_VERSION, f"{DOMAIN}_backup_{entry.entry_id}", atomic_writes=True)
        try:
            await backup_store.async_save({
                "source_version": stored_data.get("integration_version"),
                "backup_created_at": datetime.now(timezone.utc).isoformat(),
                "data": deepcopy(stored_data),
            })
        except Exception as err:
            raise ConfigEntryNotReady(f"Datensicherung vor Update fehlgeschlagen: {err}") from err

    if "charging_rules" in stored_data:
        from .charging_rules import migrate_priorities, migrate_rule_modules
        try:
            migrated_rules = migrate_rule_modules(migrate_priorities(stored_data["charging_rules"]))
            if migrated_rules != stored_data["charging_rules"]:
                candidate = {**stored_data, "charging_rules": migrated_rules}
                await store.async_save(candidate)
                stored_data = candidate
        except (ValueError, StopIteration, KeyError) as err:
            raise ConfigEntryNotReady("Laderegel-Prioritäten konnten nicht sicher migriert werden.") from err

    # Migrate existing 0.6.0 sensor selections into the panel-owned settings.
    if "app_config" not in stored_data:
        old = {**entry.data, **entry.options}
        old_power = old.get("pv_power_entities", old.get("pv_power_entity"))
        old_energy = old.get("pv_energy_entities", old.get("pv_energy_entity"))
        if isinstance(old_power, str):
            old_power = [old_power]
        if isinstance(old_energy, str):
            old_energy = [old_energy]
        power_list = old_power if isinstance(old_power, list) else []
        energy_list = old_energy if isinstance(old_energy, list) else []
        plant_count = max(len(power_list), len(energy_list))
        migrated_plants = []
        for index in range(plant_count):
            migrated_plants.append({
                "id": f"pv-{index + 1}",
                "name": f"PV-Anlage {index + 1}",
                "power_entity": power_list[index] if index < len(power_list) else None,
                "energy_entity": energy_list[index] if index < len(energy_list) else None,
            })
        stored_data["app_config"] = {
            "display_name": old.get("name", entry.title),
            "plants": migrated_plants,
            "grid": {
                "power_entity": old.get("grid_power_entity"),
                "import_energy_entity": old.get("grid_import_energy_entity"),
                "export_energy_entity": old.get("grid_export_energy_entity"),
                "power_sign": old.get("grid_power_sign", "import_positive"),
            },
            "battery": {
                "power_entity": old.get("battery_power_entity"),
                "soc_entity": old.get("battery_soc_entity"),
                "power_sign": old.get("battery_power_sign", "discharge_positive"),
            },
            "theme": "default", "period": "day",
        }
        await store.async_save(stored_data)

    if "ev" in stored_data["app_config"]:
        try:
            ev = stored_data["app_config"]["ev"]
            migrated_ev = migrate_ev_config(ev)
            validate_ev_config(migrated_ev, lambda _: None, previous=migrated_ev)
            if ev != migrated_ev:
                candidate = {**stored_data, "app_config": {**stored_data["app_config"], "ev": migrated_ev}}
                await store.async_save(candidate)
                stored_data = candidate
        except (ValueError, TypeError, KeyError) as err:
            raise ConfigEntryNotReady(f"E-Auto-Konfiguration ungültig; Daten unverändert: {err}") from err

    # Migrate the legacy ledgers additively into the canonical model. The
    # original records remain in place for compatibility and auditability.
    try:
        migrated_data = migrate_legacy_energy_data(stored_data)
        app_config = migrated_data.get("app_config", {})
        migrated_data = sync_energy_sources(migrated_data, app_config)
        price_config = app_config.get("price")
        if isinstance(price_config, dict):
            migrated_data = sync_tariff_versions(
                migrated_data, price_config, datetime.now(timezone.utc)
            )
        if migrated_data != stored_data:
            await store.async_save(migrated_data)
            stored_data = migrated_data
    except (TypeError, ValueError) as err:
        raise ConfigEntryNotReady(
            f"Das einheitliche Energieschema konnte nicht sicher migriert werden: {err}"
        ) from err

    if stored_data.get("integration_version") != PANEL_VERSION:
        stored_data["integration_version"] = PANEL_VERSION
        try:
            await store.async_save(stored_data)
        except Exception as err:
            raise ConfigEntryNotReady(f"Versionsstand konnte nicht sicher gespeichert werden: {err}") from err

    if not hass.data[DOMAIN].get("_views_registered"):
        for view in (WatchdogView(hass), EnergyExportView(hass), EnergyDataView(hass), EnergyConfigView(hass), EnergyInvoiceView(hass), EnergyPriceHistoryView(hass), EnergyReportView(hass), EnergyTariffForecastView(hass), EVAssignmentView(hass), EVProtectionView(hass), DeviceRegistryView(hass), ConfigurationChecksView(hass), ChargingRulesView(hass), ChargingPreviewView(hass)):
            hass.http.register_view(view)
        hass.data[DOMAIN]["_views_registered"] = True

    storage_lock = asyncio.Lock()
    coordinator = EnergyDataCoordinator(hass, entry, store, stored_data, storage_lock)
    app_config = stored_data["app_config"]
    coordinator.entities.update({
        "pv_power_entities": [p["power_entity"] for p in app_config.get("plants", []) if p.get("power_entity")],
        "pv_energy_entities": [p["energy_entity"] for p in app_config.get("plants", []) if p.get("energy_entity")],
        "grid_power_entity": app_config.get("grid", {}).get("power_entity"),
        "grid_import_energy_entity": app_config.get("grid", {}).get("import_energy_entity"),
        "grid_export_energy_entity": app_config.get("grid", {}).get("export_energy_entity"),
        "grid_power_sign": app_config.get("grid", {}).get("power_sign", "import_positive"),
        "battery_power_entity": app_config.get("battery", {}).get("power_entity"),
        "battery_soc_entity": app_config.get("battery", {}).get("soc_entity"),
        "battery_power_sign": app_config.get("battery", {}).get("power_sign", "discharge_positive"),
    })
    # Do not delete registry entries/history. Surface internal references to
    # retired mirrors rather than silently remapping them to an arbitrary input.
    registry = er.async_get(hass)
    retired_ids = {
        registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}_normalized")
        for key in SENSOR_DEFINITIONS if key != CONF_HOME_POWER
    } - {None}
    inputs = set()
    for value in coordinator.entities.values():
        if isinstance(value, str):
            inputs.add(value)
        elif isinstance(value, list):
            inputs.update(item for item in value if isinstance(item, str))
    price_id = app_config.get("price", {}).get("price_entity")
    if price_id:
        inputs.add(price_id)
    if inputs & retired_ids:
        _LOGGER.warning("Energy Manager configuration references retired mirror entities: %s. Select their original HA sources in Settings.", sorted(inputs & retired_ids))
    await coordinator.async_config_entry_first_refresh()
    coordinator.configure_ev_tracking()
    entry.async_on_unload(coordinator.stop_ev_tracking)
    # Keep accounting active even when every published entity is disabled.
    entry.async_on_unload(coordinator.async_add_listener(lambda: None))
    hass.data[DOMAIN][entry.entry_id] = {
        "store": store, "stored_data": stored_data, "coordinator": coordinator,
        "storage_lock": storage_lock,
    }
    from .rule_preview_tracker import RulePreviewTracker
    from .rule_controls import signal
    from homeassistant.helpers.dispatcher import async_dispatcher_connect
    tracker=RulePreviewTracker(hass,stored_data)
    hass.data[DOMAIN][entry.entry_id]["rule_tracker"]=tracker
    entry.async_on_unload(tracker.stop)

    from .charging_controller import ChargingController
    current=hass.data[DOMAIN][entry.entry_id]
    current["session_store"]=Store(hass,1,f"{DOMAIN}_{entry.entry_id}_session",atomic_writes=True)
    from .journal import Journal
    from .log_adapter import CentralIncidents
    current["journal"]=Journal(hass,hass.config.path(".storage",f"{DOMAIN}_{entry.entry_id}.sqlite"),CentralIncidents(hass))
    current["coordinator"].journal=current["journal"]
    current["approval_store"]=Store(hass,1,f"{DOMAIN}_{entry.entry_id}_approvals",atomic_writes=True)
    current["controller"]=ChargingController(hass,current)
    current["charging_ready"]=False
    from homeassistant.helpers.dispatcher import async_dispatcher_send
    current["controller"].notify=lambda:async_dispatcher_send(hass,signal(entry.entry_id))
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP, RESTART_EXIT_CODE
    from .charging_schedule import Schedule, after_start
    async def shutdown(_event):
        current["shutting_down"]=True
        schedule.stop()
        tracker.stop()
        await current["controller"].shutdown(hass.exit_code==RESTART_EXIT_CODE)
    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP,shutdown))
    async def reconcile(_now):
        if not current.get("shutting_down"):
            try:
                await current["controller"].reconcile()
                current["journal"].resolved("Automatikprüfung")
                from time import monotonic
                controller=current["controller"]
                if not controller.owner:controller.heartbeat=monotonic()
                return True
            except Exception:
                current["journal"].incident("Automatikprüfung","Automatikprüfung fehlgeschlagen","ERROR")
                _LOGGER.exception("Automatic reconciliation failed")
                return False
    schedule=current["schedule"]=Schedule(hass,current,reconcile)
    entry.async_on_unload(schedule.stop)
    from homeassistant.core import callback
    tracker.on_transition=schedule.wake

    async def activate_charging():
        try:
            await current["controller"].recover()
            if current.get("shutting_down"):return
            entry.async_on_unload(async_dispatcher_connect(hass,signal(entry.entry_id),tracker.configure))
            entry.async_on_unload(async_dispatcher_connect(hass,signal(entry.entry_id),callback(lambda: schedule.wake())))
            tracker.configure()
            current["charging_ready"]=True
            schedule.configure()
            current["journal"].event("Ladesteuerung nach HA-Start aktiviert")
        except Exception:
            current["charging_ready"]=False
            schedule.stop()
            tracker.stop()
            _LOGGER.exception("Ladesteuerung konnte nach HA-Start nicht aktiviert werden")

    entry.async_on_unload(after_start(hass,current,activate_charging))
    _register_panel(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


def _register_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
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
        },
    )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    current=hass.data[DOMAIN][entry.entry_id]
    current["shutting_down"]=True
    current["schedule"].stop()
    current["rule_tracker"].stop()
    await current["controller"].shutdown(False)
    await current["journal"].flush()
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        frontend.async_remove_panel(hass, PANEL_PATH, warn_if_unknown=False)
    return unload_ok
