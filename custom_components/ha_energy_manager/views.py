"""Authenticated API and backup endpoints for HA Energy Manager."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import logging
import re

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.components import websocket_api
from homeassistant.core import callback
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .ev_model import validate_ev_config, assign_vehicle
from .storage_protection import preview_from_config
from .entity_bindings import FIELDS
from .device_profiles import PROFILES, device_ids
from .configuration_checks import configuration_checks
from homeassistant.helpers import entity_registry as er, device_registry as dr
from .xlsx_export import build_energy_export
from .tariff_engine import validate_tariff_profile
from .tariff_forecast import build_tariff_forecast
from .billing_manager import calculate_period_cost, create_invoice_record
from .energy_model import summarize_period, sync_energy_sources, sync_tariff_versions

PERIODS = {"day", "month", "year", "custom"}
MAX_PLANTS = 20
_LOGGER = logging.getLogger(__name__)


def _stored_entry(hass: HomeAssistant) -> dict | None:
    entries = hass.data.get(DOMAIN, {})
    return next(
        (value for value in entries.values() if isinstance(value, dict) and "stored_data" in value),
        None,
    )


def _data_summary(data: dict) -> dict:
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    daily = data.get("daily_totals", {})
    baselines = data.get("meter_baselines", {})
    tariffs = data.get("tariff_history", [])
    feed_in = data.get("feed_in_history", [])
    invoices = data.get("invoices", [])
    return {
        "storage_bytes": len(encoded), "storage_kib": round(len(encoded) / 1024, 2),
        "daily_count": len(daily) if isinstance(daily, dict) else 0,
        "baseline_count": len(baselines) if isinstance(baselines, dict) else 0,
        "tariff_count": len(tariffs) if isinstance(tariffs, list) else 0,
        "feed_in_count": len(feed_in) if isinstance(feed_in, list) else 0,
        "invoice_count": len(invoices) if isinstance(invoices, list) else 0,
        "energy_model_version": data.get("energy_model_version", 0),
        "energy_source_count": len(data.get("energy_sources", [])),
        "energy_asset_count": len(data.get("energy_assets", [])),
        "energy_interval_count": len(data.get("energy_intervals", [])),
        "energy_pending_buffer_count": len(data.get("energy_interval_buffers", {})),
        "energy_valuation_count": len(data.get("energy_valuations", [])),
        "tariff_version_count": len(data.get("tariff_versions", [])),
        "daily_energy_count": len(data.get("daily_energy", {})),
        "daily_financial_count": len(data.get("daily_financials", {})),
    }


def _entity_is_valid(hass: HomeAssistant, entity_id: str | None, unit: str, previous=None) -> bool:
    if entity_id in (None, ""):
        return True
    if not isinstance(entity_id, str) or not re.fullmatch(r"sensor\.[a-z0-9_]+", entity_id):
        return False
    state = hass.states.get(entity_id)
    return bool(state and state.attributes.get("unit_of_measurement") == unit) or (state is None and entity_id == previous)


def _device_ids(obj, previous):
    try:
        return device_ids(obj, previous)
    except ValueError as err:
        raise web.HTTPBadRequest(text=str(err)) from err


def _validate_config(hass: HomeAssistant, payload: object, previous: dict | None = None) -> dict:
    if not isinstance(payload, dict):
        raise web.HTTPBadRequest(text="Ungültige Konfiguration.")
    previous = previous or {}
    name = str(payload.get("display_name", "HA Energy Manager")).strip()
    if not name or len(name) > 64:
        raise web.HTTPBadRequest(text="Der Anzeigename muss 1 bis 64 Zeichen lang sein.")
    plants = payload.get("plants", [])
    if not isinstance(plants, list) or len(plants) > MAX_PLANTS:
        raise web.HTTPBadRequest(text=f"Es sind höchstens {MAX_PLANTS} PV-Anlagen erlaubt.")
    clean_plants = []
    seen = set()
    for index, plant in enumerate(plants):
        if not isinstance(plant, dict):
            raise web.HTTPBadRequest(text="Ungültige PV-Anlage.")
        plant_id = str(plant.get("id", f"pv-{index + 1}"))[:64]
        plant_name = str(plant.get("name", f"PV-Anlage {index + 1}")).strip()[:64]
        if not plant_id or not plant_name or plant_id in seen:
            raise web.HTTPBadRequest(text="PV-Anlagen benötigen eindeutige IDs und Namen.")
        seen.add(plant_id)
        power = plant.get("power_entity") or None
        energy = plant.get("energy_entity") or None
        old_plant = next((p for p in previous.get("plants", []) if p.get("id") == plant_id), {})
        if not _entity_is_valid(hass, power, "W", old_plant.get("power_entity")) or not _entity_is_valid(hass, energy, "kWh", old_plant.get("energy_entity")):
            raise web.HTTPBadRequest(text=f"Sensor-Einheit bei {plant_name} stimmt nicht (Leistung: W, Energie: kWh).")
        clean_plants.append({"id": plant_id, "name": plant_name, "power_entity": power, "energy_entity": energy, "ha_device_ids": _device_ids(plant, old_plant)})
    grid = payload.get("grid") or {}
    battery = payload.get("battery") or {}
    if not isinstance(grid, dict) or not isinstance(battery, dict):
        raise web.HTTPBadRequest(text="Ungültige Zählerkonfiguration.")
    for field, unit in (
        ("power_entity", "W"),
        ("import_energy_entity", "kWh"),
        ("export_energy_entity", "kWh"),
    ):
        if not _entity_is_valid(hass, grid.get(field), unit, previous.get("grid", {}).get(field)):
            raise web.HTTPBadRequest(text=f"Netzsensor {field} muss die Einheit {unit} haben.")
    for field, unit in (("power_entity", "W"), ("soc_entity", "%")):
        if not _entity_is_valid(hass, battery.get(field), unit, previous.get("battery", {}).get(field)):
            raise web.HTTPBadRequest(text=f"Speichersensor {field} muss die Einheit {unit} haben.")
    # A single physical entity must not be assigned to multiple roles:
    # otherwise PV totals, grid totals, or the calculated house load can be
    # silently double-counted.
    assigned_entities: dict[str, str] = {}
    assignments = [
        (plant.get("power_entity"), f"{plant.get('name', 'PV-Anlage')} Leistung")
        for plant in plants
    ] + [
        (plant.get("energy_entity"), f"{plant.get('name', 'PV-Anlage')} Energie")
        for plant in plants
    ] + [
        (grid.get("power_entity"), "Netzleistung"),
        (grid.get("import_energy_entity"), "Netzbezug-Zähler"),
        (grid.get("export_energy_entity"), "Einspeise-Zähler"),
        (battery.get("power_entity"), "Speicherleistung"),
        (battery.get("soc_entity"), "Speicher-Ladezustand"),
    ]
    for entity_id, role in assignments:
        if not entity_id:
            continue
        previous_role = assigned_entities.get(entity_id)
        if previous_role:
            raise web.HTTPBadRequest(
                text=f"Sensor {entity_id} ist mehrfach zugeordnet ({previous_role} und {role}). "
                "Jeder Messwert darf nur einmal verwendet werden."
            )
        assigned_entities[entity_id] = role

    grid_sign = grid.get("power_sign", "import_positive")
    battery_sign = battery.get("power_sign", "discharge_positive")
    theme = payload.get("theme", "default")
    period = payload.get("period", "day")
    if not isinstance(grid_sign, str) or grid_sign not in {"import_positive", "export_positive"}:
        raise web.HTTPBadRequest(text="Ungültige Vorzeichen-Einstellung für den Netzsensor.")
    if not isinstance(battery_sign, str) or battery_sign not in {"discharge_positive", "charge_positive"}:
        raise web.HTTPBadRequest(text="Ungültige Vorzeichen-Einstellung für den Speicher.")
    if not isinstance(theme, str) or not theme.strip() or len(theme) > 128 or any(ord(char) < 32 for char in theme) or not isinstance(period, str) or period not in PERIODS:
        raise web.HTTPBadRequest(text="Ungültiges Theme oder Zeitfilter.")
    price = payload.get("price") or {}
    if not isinstance(price, dict):
        raise web.HTTPBadRequest(text="Ungültige Preisverwaltung.")
    price_source = price.get("source", "manual")
    if price_source not in {"manual", "ha_entity", "external"}:
        raise web.HTTPBadRequest(text="Ungültige Preisquelle.")
    clean_price = {}
    for field in ("import_price", "feedin_price"):
        try:
            value = float(price.get(field, 0))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text=f"Preisfeld '{field}' muss eine Zahl sein.")
        if not 0 <= value <= 100:
            raise web.HTTPBadRequest(text=f"Preisfeld '{field}' liegt außerhalb des erlaubten Bereichs.")
        clean_price[field] = round(value, 6)
    price_entity = price.get("price_entity") or None
    if price_source == "ha_entity" and price_entity and not _entity_is_valid(hass, price_entity, "€/kWh", previous.get("price", {}).get("price_entity")):
        raise web.HTTPBadRequest(text="Der Preis-Sensor muss die Einheit €/kWh haben.")
    clean_price.update({"source": price_source, "price_entity": price_entity})
    price_ids = _device_ids(price, previous.get("price", {}))
    if price_ids or "ha_device_ids" in previous.get("price", {}):
        clean_price["ha_device_ids"] = price_ids
    tariff_profiles = price.get("tariff_profiles", [])
    if not isinstance(tariff_profiles, list) or len(tariff_profiles) > 100:
        raise web.HTTPBadRequest(text="Es sind höchstens 100 Tarifprofile erlaubt.")
    clean_profiles = []
    profile_ids = set()
    for profile in tariff_profiles:
        try:
            clean_profile = validate_tariff_profile(profile)
        except ValueError as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        if not clean_profile["id"] or clean_profile["id"] in profile_ids:
            raise web.HTTPBadRequest(text="Jedes Tarifprofil benötigt eine eindeutige ID.")
        profile_ids.add(clean_profile["id"])
        clean_profiles.append(clean_profile)
    clean_price["tariff_profiles"] = clean_profiles
    previous = previous or {}
    # Older open panels may omit EV settings. Never erase them on save.
    forbidden = {e.entity_id for e in er.async_get(hass).entities.values() if e.platform == DOMAIN}
    try:
        ev = validate_ev_config(payload.get("ev", previous.get("ev", {})), hass.states.get,
                                previous=previous.get("ev", {}), forbidden=forbidden)
    except (ValueError, TypeError) as err:
        raise web.HTTPBadRequest(text=str(err)) from err
    for point in ev["charge_points"]:
        if point["enabled"]:
            for role in ("power", "energy_total", "energy_session"):
                source = point["bindings"][role]["entity_id"]
                if source and source in assigned_entities:
                    raise web.HTTPBadRequest(text=f"Ladepunkt {point['name']}: {source} misst bereits {assigned_entities[source]}. Eigenständige Ladepunktmessung erforderlich.")
    return {
        "display_name": name, "plants": clean_plants, "ev": ev,
        "grid": {
            "power_entity": grid.get("power_entity") or None,
            "import_energy_entity": grid.get("import_energy_entity") or None,
            "export_energy_entity": grid.get("export_energy_entity") or None,
            "power_sign": grid_sign,
            "ha_device_ids": _device_ids(grid, previous.get("grid", {})),
        },
        "battery": {
            "power_entity": battery.get("power_entity") or None,
            "soc_entity": battery.get("soc_entity") or None,
            "power_sign": battery_sign,
            "ha_device_ids": _device_ids(battery, previous.get("battery", {})),
        },
        "theme": theme, "period": period, "price": clean_price,
    }


class EnergyConfigView(HomeAssistantView):
    """Read and save panel-owned settings."""

    url = "/api/ha_energy_manager/config"
    name = "api:ha_energy_manager:config"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        return self.json({"config": entry["stored_data"].get("app_config", {}), "ev_fields": FIELDS, "device_profiles": PROFILES,
                          "excluded_entities": [e.entity_id for e in er.async_get(self.hass).entities.values() if e.platform == DOMAIN]})

    async def post(self, request: web.Request) -> web.Response:
        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        try:
            payload = await request.json()
        except (json.JSONDecodeError, ValueError):
            raise web.HTTPBadRequest(text="Ungültiges JSON.")
        data = entry["stored_data"]
        async with entry["storage_lock"]:
            config = _validate_config(self.hass, payload, data.get("app_config", {}))
            candidate = json.loads(json.dumps(data))
            previous_price = candidate.get("app_config", {}).get("price", {})
            new_price = config.get("price", {})
            recorded_at = datetime.now(timezone.utc).isoformat()
            candidate["app_config"] = config
            candidate = sync_energy_sources(candidate, config, recorded_at)
            if {k:v for k,v in previous_price.items() if k!="ha_device_ids"} != {k:v for k,v in new_price.items() if k!="ha_device_ids"}:
                live_price = None
                if new_price.get("source") == "ha_entity" and new_price.get("price_entity"):
                    live_state = self.hass.states.get(new_price["price_entity"])
                    try:
                        candidate_value = float(live_state.state) if live_state else None
                        if candidate_value is not None and 0 <= candidate_value <= 100:
                            live_price = candidate_value
                    except (TypeError, ValueError):
                        live_price = None
                candidate = sync_tariff_versions(
                    candidate, new_price, recorded_at, live_import_price=live_price
                )
            try:
                await entry["store"].async_save(candidate)
            except Exception as err:
                raise web.HTTPInternalServerError(
                    text="Konfiguration konnte nicht dauerhaft gespeichert werden. Die bisherige Konfiguration bleibt erhalten."
                ) from err
            data.clear()
            data.update(candidate)
        coordinator = entry.get("coordinator")
        if coordinator:
            plants = config["plants"]
            coordinator.entities.update({
                "pv_power_entities": [p["power_entity"] for p in plants if p["power_entity"]],
                "pv_energy_entities": [p["energy_entity"] for p in plants if p["energy_entity"]],
                "grid_power_entity": config["grid"]["power_entity"],
                "grid_import_energy_entity": config["grid"]["import_energy_entity"],
                "grid_export_energy_entity": config["grid"]["export_energy_entity"],
                "grid_power_sign": config["grid"]["power_sign"],
                "battery_power_entity": config["battery"]["power_entity"],
                "battery_soc_entity": config["battery"]["soc_entity"],
                "battery_power_sign": config["battery"]["power_sign"],
            })
            try:
                coordinator.configure_ev_tracking()
                if entry.get("charging_ready"):
                    entry["schedule"].configure()
                    entry["rule_tracker"].configure()
                await coordinator.async_request_refresh()
            except Exception:
                _LOGGER.exception("Configuration saved; refreshing live readings failed")
                return self.json({"saved": True, "config": config, "warning": "Gespeichert; Live-Aktualisierung fehlgeschlagen."})
        return self.json({"saved": True, "config": config})


class DeviceRegistryView(HomeAssistantView):
    """Read registry data only on user request, never create HA entities."""
    url = "/api/ha_energy_manager/device_registry"
    name = "api:ha_energy_manager:device_registry"
    requires_auth = True

    def __init__(self, hass):
        self.hass = hass

    async def get(self, request):
        user = request["hass_user"]
        if not user.is_admin:
            raise web.HTTPForbidden(text="Geräteauswahl erfordert HA-Administratorrechte.")
        entries = [
            {"entity_id": e.entity_id, "device_id": e.device_id, "name": e.name,
             "original_name": e.original_name, "device_class": e.device_class,
             "original_device_class": e.original_device_class, "hidden_by": e.hidden_by,
             "platform": e.platform}
            for e in er.async_get(self.hass).entities.values()
            if e.device_id and not e.disabled_by and e.platform != DOMAIN
        ]
        ids = {e["device_id"] for e in entries}
        devices = [
            {"id": d.id, "name": d.name, "name_by_user": d.name_by_user,
             "manufacturer": d.manufacturer, "model": d.model}
            for d in dr.async_get(self.hass).devices.values() if d.id in ids and not d.disabled_by
        ]
        return self.json({"devices": devices, "entries": entries})


class ConfigurationChecksView(HomeAssistantView):
    url = "/api/ha_energy_manager/configuration_checks"
    name = "api:ha_energy_manager:configuration_checks"
    requires_auth = True

    def __init__(self, hass):
        self.hass = hass

    async def post(self, request):
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        try:
            payload = await request.json()
        except (ValueError, TypeError):
            raise web.HTTPBadRequest(text="Ungültige Konfiguration.")
        config = _validate_config(self.hass, payload, entry["stored_data"].get("app_config", {}))
        return self.json(configuration_checks(config, self.hass.states.get, self.hass.services.has_service))


@websocket_api.websocket_command({"type": "ha_energy_manager/ev_state"})
@callback
def websocket_ev_state(hass, connection, msg):
    """Read the cached EV state on HA's existing authenticated connection."""
    entry = _stored_entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Energiemanagement ist nicht geladen.")
        return
    connection.send_result(msg["id"], entry["coordinator"].get_ev_snapshot())


class EVProtectionView(HomeAssistantView):
    """One-shot advisory calculation without any actuator or persisted data."""
    url = "/api/ha_energy_manager/ev_protection"
    name = "api:ha_energy_manager:ev_protection"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        return self.json(preview_from_config(entry["stored_data"].get("app_config", {}), self.hass.states.get))


class EVAssignmentView(HomeAssistantView):
    """Change only a stored vehicle assignment; never execute a device command."""
    url = "/api/ha_energy_manager/ev_assignment"
    name = "api:ha_energy_manager:ev_assignment"
    requires_auth = True

    def __init__(self, hass):
        self.hass = hass

    async def post(self, request):
        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Ungültige Zuordnung.")
        except (ValueError, TypeError) as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        async with entry["storage_lock"]:
            data = entry["stored_data"]
            candidate = json.loads(json.dumps(data))
            try:
                ev = assign_vehicle(candidate.get("app_config", {}).get("ev", {}),
                                    payload.get("charge_point_id"), payload.get("vehicle_id"))
            except ValueError as err:
                raise web.HTTPBadRequest(text=str(err)) from err
            candidate["app_config"]["ev"] = ev
            try:
                await entry["store"].async_save(candidate)
            except Exception as err:
                raise web.HTTPInternalServerError(text="Fahrzeugzuordnung konnte nicht gespeichert werden.") from err
            data.clear()
            data.update(candidate)
        return self.json({"ev": ev})


class EnergyTariffForecastView(HomeAssistantView):
    """Expose the same tariff rules as billing, without writing any data."""
    url = "/api/ha_energy_manager/tariff_forecast"
    name = "api:ha_energy_manager:tariff_forecast"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        price = entry["stored_data"].get("app_config", {}).get("price", {})
        live_price = None
        if price.get("source") == "ha_entity" and price.get("price_entity"):
            state = self.hass.states.get(price["price_entity"])
            if state and state.attributes.get("unit_of_measurement") == "€/kWh":
                try:
                    live_price = float(state.state)
                except (TypeError, ValueError):
                    pass
        try:
            result = await self.hass.async_add_executor_job(
                build_tariff_forecast, price, datetime.now(timezone.utc),
                self.hass.config.time_zone, live_price,
            )
        except (ValueError, KeyError) as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        return self.json(result)


class EnergyPriceHistoryView(HomeAssistantView):
    """Return price snapshots and their effective periods."""
    url = "/api/ha_energy_manager/price_history"
    name = "api:ha_energy_manager:price_history"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        records = entry["stored_data"].get("tariff_versions", [])
        return self.json({"history": sorted(records, key=lambda item: item.get("effective_at", ""), reverse=True)})

class EnergyDataView(HomeAssistantView):
    """Expose the current integration-owned data to its authenticated UI."""

    url = "/api/ha_energy_manager/data"
    name = "api:ha_energy_manager:data"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement-Daten sind nicht geladen.")
        data = entry["stored_data"]
        return self.json({"summary": _data_summary(data), "data": data})


class EnergyReportView(HomeAssistantView):
    """Return canonical energy and financial aggregates for a date range."""
    url = "/api/ha_energy_manager/report"
    name = "api:ha_energy_manager:report"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        start = request.query.get("start")
        end = request.query.get("end")
        if not start or not end:
            raise web.HTTPBadRequest(text="Bitte Start- und Enddatum als YYYY-MM-DD angeben.")
        try:
            report = summarize_period(entry["stored_data"], start, end)
            snapshot = None
            try:
                first, last = date.fromisoformat(start), date.fromisoformat(end)
                if first.day == 1 and last == date(first.year + (first.month == 12), 1 if first.month == 12 else first.month + 1, 1) - timedelta(days=1):
                    period_id = f"month:{first:%Y-%m}"
                elif first.month == 1 and first.day == 1 and last.month == 12 and last.day == 31 and last.year == first.year:
                    period_id = f"year:{first.year}"
                else:
                    period_id = None
                if period_id:
                    snapshot = next((item for item in entry["stored_data"].get("billing_periods", []) if item.get("period_id") == period_id), None)
                    if snapshot:
                        report = snapshot.get("report", report)
            except ValueError:
                period_id = None
        except ValueError as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        return self.json({"report": report, "snapshot": snapshot})


class EnergyInvoiceView(HomeAssistantView):
    """Authenticated invoice reconciliation endpoint."""
    url = "/api/ha_energy_manager/invoices"
    name = "api:ha_energy_manager:invoices"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        return self.json({"invoices": entry["stored_data"].get("invoices", [])})

    async def post(self, request: web.Request) -> web.Response:
        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement ist nicht geladen.")
        try:
            payload = await request.json()
        except (json.JSONDecodeError, ValueError):
            raise web.HTTPBadRequest(text="Ungültiges JSON.")
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(text="Rechnung muss ein Objekt sein.")
        start = payload.get("period_start")
        end = payload.get("period_end")
        app_config = entry["stored_data"].get("app_config", {})
        # Full €/kWh tariff already includes fixed charges; never add a monthly fee again.
        monthly_fee = 0.0
        try:
            calculation = calculate_period_cost(entry["stored_data"], start, end, monthly_fee)
            invoice = create_invoice_record(payload, calculation)
        except (TypeError, ValueError) as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        data = entry["stored_data"]
        async with entry["storage_lock"]:
            candidate = json.loads(json.dumps(data))
            invoices = candidate.setdefault("invoices", [])
            if any(item.get("id") == invoice["id"] for item in invoices):
                raise web.HTTPConflict(text="Diese Rechnungs-ID ist bereits gespeichert.")
            invoices.append(invoice)
            period_id = "invoice:" + invoice["id"]
            if not any(item.get("period_id") == period_id for item in candidate.setdefault("billing_periods", [])):
                candidate["billing_periods"].append({
                    "period_id": period_id, "period_type": "invoice",
                    "period_start": calculation["period_start"],
                    "period_end": calculation["period_end"],
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "locked": True, "snapshot_source": "invoice_reconciliation",
                    "energy_model_version": candidate.get("energy_model_version", 0),
                    "report": summarize_period(candidate, calculation["period_start"], calculation["period_end"]),
                    "invoice_id": invoice["id"],
                })
            try:
                await entry["store"].async_save(candidate)
            except Exception as err:
                raise web.HTTPInternalServerError(text="Rechnungsabgleich konnte nicht gespeichert werden.") from err
            data.clear()
            data.update(candidate)
        return self.json({"saved": True, "invoice": invoice})


class EnergyExportView(HomeAssistantView):
    """Serve the stored energy data as an authenticated XLSX download."""

    url = "/api/ha_energy_manager/export"
    name = "api:ha_energy_manager:export"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def get(self, request: web.Request) -> web.Response:
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable(text="Energiemanagement-Daten sind nicht geladen.")
        exported_at = datetime.now(timezone.utc)
        payload = build_energy_export(entry["stored_data"], exported_at)
        filename = f"ha-energy-manager-backup-{exported_at:%Y%m%d-%H%M%S}.xlsx"
        return web.Response(
            body=payload,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


class ChargingRulesView(HomeAssistantView):
    """Read/write rule drafts and preview state. Never invokes a HA service."""
    url = "/api/ha_energy_manager/charging_rules"
    name = "api:ha_energy_manager:charging_rules"
    requires_auth = True

    def __init__(self, hass):
        self.hass = hass

    async def get(self, request):
        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable()
        from .charging_limits import all_capabilities
        return self.json({**entry["stored_data"].get("charging_rules", {"revision":0,"rules":[]}),"capabilities":all_capabilities(entry["stored_data"].get("app_config",{}),self.hass.states.get)})

    async def post(self, request):
        from .charging_rules import update_rules, validate_rule
        from .charging_limits import all_capabilities, require_setpoint
        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable()
        from .rule_controls import calculate, change_enabled, signal
        from homeassistant.exceptions import HomeAssistantError
        from homeassistant.helpers.dispatcher import async_dispatcher_send
        try:
            payload = await request.json()
            if not isinstance(payload,dict):
                raise ValueError("Ungültige Anfrage.")
            if payload.get("action")=="simulate":
                from copy import deepcopy
                from .charging_controller import ChargingController
                from .ev_state import referenced_entities
                from .rule_lab import run
                if entry.get("lab_busy"):
                    raise ValueError("Eine Simulation läuft bereits.")
                data=entry["stored_data"]
                config=deepcopy(data["app_config"])
                records=deepcopy(data.get("charging_rules",{"revision":0,"rules":[]}))
                attrs={}
                for entity in referenced_entities(config["ev"]):
                    state=self.hass.states.get(entity)
                    if state:
                        attrs[entity]={k:deepcopy(state.attributes[k]) for k in
                                       ("unit_of_measurement","min","max","step","options")
                                       if k in state.attributes}
                entry["lab_busy"]=True
                try:
                    result=await self.hass.async_add_executor_job(
                        run,ChargingController,config,records,payload,attrs,self.hass.config.time_zone,
                        datetime.now(timezone.utc),dict(entry["controller"].opts))
                    return self.json(result)
                finally:
                    entry["lab_busy"]=False
            if payload.get("action")=="plan":
                result=await calculate(self.hass,entry["stored_data"],runtime=entry["controller"].live_runtime())
                state=entry["controller"].state()
                approved=state["approved"]
                result["rules"]=[r for r in result["rules"] if r["enabled"]]
                result["session"]={k:state[k] for k in ("owner","running","confirmed")}
                for row in result["rules"]:
                    row["approved"]=row["id"] in approved
                    row["decision"]=entry["controller"].decision_text(row)
                return self.json(result)
            if payload.get("action")=="set_preview_enabled":
                raw=payload.get("rule",{})
                if not isinstance(raw,dict) or type(raw.get("enabled")) is not bool or type(payload.get("revision")) is not int or raw["enabled"] and payload.get("confirm") is not True:
                    raise ValueError("Aktivierung der Vorschau ausdrücklich bestätigen.")
                records=await change_enabled(self.hass,entry,raw.get("id"),raw["enabled"],revision=payload["revision"])
                return self.json({**records,"capabilities":all_capabilities(entry["stored_data"].get("app_config",{}),self.hass.states.get)})
            async with entry["storage_lock"]:
                data=entry["stored_data"]
                caps=all_capabilities(data.get("app_config",{}),self.hass.states.get)
                if payload.get("action")=="save": require_setpoint(validate_rule(payload.get("rule")),caps)
                records=update_rules(data.get("charging_rules",{"revision":0,"rules":[]}),payload,instant=datetime.now(timezone.utc),zone=self.hass.config.time_zone)
                candidate={**data,"charging_rules":records}
                try:
                    await entry["store"].async_save(candidate)
                except Exception as err:
                    raise web.HTTPInternalServerError(text="Regel nicht gespeichert; bisheriger Stand bleibt erhalten.") from err
                data["charging_rules"]=records
            async_dispatcher_send(self.hass,signal(entry["coordinator"].entry.entry_id))
        except (ValueError,TypeError,HomeAssistantError) as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        return self.json({**records,"capabilities":caps})


class ChargingPreviewView(HomeAssistantView):
    url = "/api/ha_energy_manager/charging_preview"
    name = "api:ha_energy_manager:charging_preview"
    requires_auth = True

    def __init__(self, hass):
        self.hass = hass

    async def post(self, request):
        from .charging_rules import validate_rule, anchor_window
        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        entry = _stored_entry(self.hass)
        if entry is None:
            raise web.HTTPServiceUnavailable()
        try:
            from .rule_controls import calculate
            raw=await request.json()
            rule=validate_rule(raw)
            if isinstance(raw.get("id"),str):
                rule["id"]=raw["id"]
            old=next((r for r in entry["stored_data"].get("charging_rules",{}).get("rules",[]) if r["id"]==rule["id"]),None)
            anchor_window(rule,old,datetime.now(timezone.utc),self.hass.config.time_zone)
            result=await calculate(self.hass,entry["stored_data"],rule)
        except (ValueError, TypeError, KeyError) as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        return self.json(result)

# Shared request handlers retain validation and atomic storage across transports.
import base64
import voluptuous as vol

class PanelRequest(dict):
    async def json(self):
        return self["payload"]


@websocket_api.websocket_command({
    vol.Required("type"): "ha_energy_manager/panel",
    vol.Required("route"): str,
    vol.Required("method"): vol.In(["GET","POST"]),
    vol.Optional("payload"): dict,
})
@websocket_api.async_response
async def websocket_panel(hass, connection, msg):
    routes = {cls.url: cls for cls in (
        EnergyConfigView, EnergyDataView, EnergyInvoiceView, EnergyPriceHistoryView,
        EnergyTariffForecastView, EVAssignmentView, EVProtectionView, DeviceRegistryView,
        ConfigurationChecksView, ChargingRulesView, ChargingPreviewView, EnergyExportView,
    )}
    if msg["route"] == "/api/ha_energy_manager/commission":
        if not connection.user.is_admin or msg["method"]!="POST":
            connection.send_error(msg["id"], "unauthorized", "Administratorrechte erforderlich.")
            return
        entry=_stored_entry(hass)
        try:
            result=await entry["controller"].action(msg["payload"],connection.user.id)
        except Exception as exc:
            entry["journal"].event("Steuerung · "+str(exc),"ERROR")
            connection.send_error(msg["id"], "commission_failed", str(exc) or "Keine Rückmeldung. Wallbox direkt prüfen.")
            return
        connection.send_result(msg["id"], result)
        return
    cls = routes.get(msg["route"])
    method = msg["method"].lower()
    if not cls or method not in vars(cls):
        connection.send_error(msg["id"], "unknown_command", "Unbekannte Aktion.")
        return
    if method == "post" and not connection.user.is_admin and cls is not ConfigurationChecksView:
        connection.send_error(msg["id"], "unauthorized", "Administratorrechte erforderlich.")
        return
    request = PanelRequest(hass_user=connection.user, payload=msg.get("payload",{}))
    try:
        response = await getattr(cls(hass), method)(request)
        if method=="post" and msg.get("payload",{}).get("action") not in ("plan","simulate"):
            _stored_entry(hass)["journal"].event(cls.__name__+" · "+str(msg.get("payload",{}).get("action","ausgeführt"))[:60])
        if cls is EnergyExportView:
            result = {"xlsx":base64.b64encode(response.body).decode("ascii")}
        else:
            result = json.loads(response.body)
    except web.HTTPException as err:
        entry=_stored_entry(hass)
        if entry and entry.get("journal"):
            entry["journal"].incident("API "+cls.__name__,cls.__name__+" · "+str(err.reason),"FATAL" if err.status in (401,403) and connection.user.is_admin else "ERROR")
        connection.send_error(msg["id"], "unauthorized" if err.status==403 else "request_failed", err.text or err.reason)
        return
    except Exception:
        entry=_stored_entry(hass)
        if entry and entry.get("journal"):entry["journal"].incident("API "+cls.__name__,cls.__name__+" · Unerwarteter Fehler","ERROR")
        connection.send_error(msg["id"],"request_failed","Interner Fehler. Systemprotokoll prüfen.")
        return
    entry=_stored_entry(hass)
    if entry and entry.get("journal"):entry["journal"].resolved("API "+cls.__name__)
    connection.send_result(msg["id"], result)


class WatchdogView(HomeAssistantView):
    url="/api/ha_energy_manager/watchdog"
    name="api:ha_energy_manager:watchdog"
    requires_auth=True

    def __init__(self,hass):
        self.hass=hass

    async def get(self,request):
        from time import monotonic
        if not request["hass_user"].is_admin:raise web.HTTPForbidden()
        entry=_stored_entry(self.hass)
        controller=entry.get("controller") if entry else None
        healthy=bool(controller and not entry.get("shutting_down") and (monotonic()-controller.heartbeat<90 if controller.owner else monotonic()-entry["schedule"].due<90) and not controller.message.startswith("STOPP NICHT"))
        return self.json({"healthy":healthy})
