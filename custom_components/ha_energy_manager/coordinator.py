"""Read, validate, and normalize configured energy sensors."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
import logging
import math

from homeassistant.util import dt as dt_util
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .ev_state import ev_snapshot, referenced_entities
from .accounting import calculate_home_power, meter_increment, update_daily_totals
from .energy_model import append_energy_interval, append_meter_interval, make_energy_interval, integrate_power_interval, record_live_import_price, ensure_closed_period_snapshots, mark_daily_quality, mark_daily_flow_observed, flush_completed_intervals, pv_meter_intervals_aligned
from .const import (
    CONF_BATTERY_POWER_ENTITY,
    CONF_BATTERY_POWER_SIGN,
    CONF_BATTERY_SOC_ENTITY,
    CONF_GRID_EXPORT_ENERGY,
    CONF_GRID_IMPORT_ENERGY,
    CONF_GRID_POWER,
    CONF_GRID_POWER_SIGN,
    CONF_HOME_POWER,
    CONF_PV_ENERGY,
    CONF_PV_ENERGY_ENTITIES,
    CONF_PV_POWER,
    CONF_PV_POWER_ENTITIES,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

SENSOR_DEFINITIONS = {
    CONF_PV_POWER_ENTITIES: {"label": "PV-Gesamtleistung", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_GRID_POWER: {"label": "Netzleistung", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_BATTERY_POWER_ENTITY: {"label": "Speicherleistung", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_HOME_POWER: {"label": "Hausverbrauch (berechnet)", "unit": "W", "device_class": "power", "state_class": "measurement"},
    CONF_BATTERY_SOC_ENTITY: {"label": "Speicher-Ladezustand", "unit": "%", "device_class": "battery", "state_class": "measurement"},
    CONF_PV_ENERGY_ENTITIES: {"label": "PV-Energie", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    CONF_GRID_IMPORT_ENERGY: {"label": "Netzbezug", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
    CONF_GRID_EXPORT_ENERGY: {"label": "Netzeinspeisung", "unit": "kWh", "device_class": "energy", "state_class": "total_increasing"},
}


class EnergyDataCoordinator(DataUpdateCoordinator[dict]):
    """Coordinator for normalized Home Assistant energy sensor data."""

    def __init__(self, hass: HomeAssistant, entry, store, stored_data: dict, storage_lock) -> None:
        self.entry = entry
        self.store = store
        self.stored_data = stored_data
        self.storage_lock = storage_lock
        self.entities = {**entry.data, **entry.options}
        if CONF_PV_POWER_ENTITIES not in self.entities:
            legacy = self.entities.get(CONF_PV_POWER)
            self.entities[CONF_PV_POWER_ENTITIES] = [legacy] if legacy else []
        if CONF_PV_ENERGY_ENTITIES not in self.entities:
            legacy = self.entities.get(CONF_PV_ENERGY)
            self.entities[CONF_PV_ENERGY_ENTITIES] = [legacy] if legacy else []
        self.entities[CONF_PV_POWER_ENTITIES] = self._as_list(self.entities.get(CONF_PV_POWER_ENTITIES))
        self.entities[CONF_PV_ENERGY_ENTITIES] = self._as_list(self.entities.get(CONF_PV_ENERGY_ENTITIES))
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=30))

    @staticmethod
    def _as_list(value) -> list[str]:
        if not value:
            return []
        if isinstance(value, str):
            return [value]
        return [item for item in value if isinstance(item, str)]

    def _read_one(self, entity_id: str | None, expected_unit: str) -> dict:
        if not entity_id:
            return {"entity_id": None, "value": None, "unit": expected_unit, "quality": "not_configured", "message": "Kein Sensor ausgewählt"}
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return {"entity_id": entity_id, "value": None, "unit": expected_unit, "quality": "unavailable", "message": "Sensorwert ist nicht verfügbar"}
        source_unit = state.attributes.get("unit_of_measurement", "")
        if source_unit != expected_unit:
            return {"entity_id": entity_id, "value": None, "unit": expected_unit, "quality": "unsupported_unit", "message": f"Erwartet wird {expected_unit}, Sensor liefert {source_unit or 'keine Einheit'}", "source_unit": source_unit}
        try:
            raw_value = float(state.state)
        except (TypeError, ValueError):
            raw_value = math.nan
        if not math.isfinite(raw_value):
            return {"entity_id": entity_id, "value": None, "unit": expected_unit, "quality": "invalid_value", "message": "Sensor liefert keinen gültigen Zahlenwert", "source_unit": source_unit}
        return {"entity_id": entity_id, "value": raw_value, "unit": expected_unit, "quality": "valid", "message": "Wert erfolgreich eingelesen", "source_unit": source_unit}

    def _read_many(self, entity_ids: list[str], expected_unit: str) -> dict:
        if not entity_ids:
            return {"entity_id": [], "value": None, "unit": expected_unit, "quality": "not_configured", "message": "Kein Sensor ausgewählt"}
        readings = [self._read_one(entity_id, expected_unit) for entity_id in entity_ids]
        invalid = [item for item in readings if item["quality"] != "valid"]
        if invalid:
            return {
                "entity_id": entity_ids, "value": None, "unit": expected_unit,
                "quality": invalid[0]["quality"],
                "message": "Nicht alle zugeordneten Sensoren liefern gültige Werte: " + "; ".join(item["message"] for item in invalid),
                "sources": readings,
            }
        return {
            "entity_id": entity_ids,
            "value": round(sum(item["value"] for item in readings), 3),
            "unit": expected_unit, "quality": "valid",
            "message": f"{len(readings)} Sensor(en) erfolgreich summiert",
            "sources": readings,
        }

    async def _async_update_data(self) -> dict:
        """Read source entities and calculate the house load from the energy balance."""
        result = {
            CONF_PV_POWER_ENTITIES: self._read_many(self.entities.get(CONF_PV_POWER_ENTITIES, []), "W"),
            CONF_GRID_POWER: self._read_one(self.entities.get(CONF_GRID_POWER), "W"),
            CONF_BATTERY_POWER_ENTITY: self._read_one(self.entities.get(CONF_BATTERY_POWER_ENTITY), "W"),
            CONF_BATTERY_SOC_ENTITY: self._read_one(self.entities.get(CONF_BATTERY_SOC_ENTITY), "%"),
            CONF_PV_ENERGY_ENTITIES: self._read_many(self.entities.get(CONF_PV_ENERGY_ENTITIES, []), "kWh"),
            CONF_GRID_IMPORT_ENERGY: self._read_one(self.entities.get(CONF_GRID_IMPORT_ENERGY), "kWh"),
            CONF_GRID_EXPORT_ENERGY: self._read_one(self.entities.get(CONF_GRID_EXPORT_ENERGY), "kWh"),
        }

        pv = result[CONF_PV_POWER_ENTITIES]
        grid = result[CONF_GRID_POWER]
        battery = result[CONF_BATTERY_POWER_ENTITY]
        battery_configured = bool(self.entities.get(CONF_BATTERY_POWER_ENTITY))
        if pv["quality"] == "valid" and grid["quality"] == "valid" and (
            not battery_configured or battery["quality"] == "valid"
        ):
            grid_value = grid["value"]
            if self.entities.get(CONF_GRID_POWER_SIGN, "import_positive") == "export_positive":
                grid_value = -grid_value
            battery_value = battery["value"] if battery_configured else 0.0
            if battery_configured and self.entities.get(CONF_BATTERY_POWER_SIGN, "discharge_positive") == "charge_positive":
                battery_value = -battery_value
            home_value = calculate_home_power(pv["value"], grid_value, battery_value)
            result[CONF_HOME_POWER] = {
                "entity_id": None, "value": home_value,
                "unit": "W", "quality": "valid",
                "message": "Berechnet: PV + Netzleistung + Speicherleistung",
                "calculation": "PV + grid_signed + battery_signed",
            }
        else:
            result[CONF_HOME_POWER] = {
                "entity_id": None, "value": None, "unit": "W",
                "quality": "incomplete_sources",
                "message": "Für den Hausverbrauch werden gültige PV- und Netzleistungssensoren benötigt; ein konfigurierter Speicher muss ebenfalls verfügbar sein.",
            }

        pv_energy = result[CONF_PV_ENERGY_ENTITIES]
        energy_readings = {}
        for config_key in (CONF_GRID_IMPORT_ENERGY, CONF_GRID_EXPORT_ENERGY):
            entity_id = self.entities.get(config_key)
            if entity_id and result[config_key].get("quality") == "valid":
                energy_readings[config_key + ":" + entity_id] = result[config_key].get("value")
        # Keep a separate baseline for each PV meter so one meter reset does
        # not corrupt the delta of the other plants.
        for source in pv_energy.get("sources", []):
            if source.get("quality") == "valid":
                energy_readings["pv_energy_entity:" + source["entity_id"]] = source["value"]
        # Persist a private candidate under one lock. A failed disk write must
        # never leave the in-memory store ahead of the durable copy.
        async with self.storage_lock:
            candidate = deepcopy(self.stored_data)
            timestamp = dt_util.now()
            import_entity = self.entities.get(CONF_GRID_IMPORT_ENERGY)
            export_entity = self.entities.get(CONF_GRID_EXPORT_ENERGY)
            import_key = CONF_GRID_IMPORT_ENERGY + ":" + import_entity if import_entity else None
            export_key = CONF_GRID_EXPORT_ENERGY + ":" + export_entity if export_entity else None
            import_current = energy_readings.get(import_key) if import_key else None
            export_current = energy_readings.get(export_key) if export_key else None
            canonical_baselines = candidate.setdefault("energy_meter_baselines", {})
            import_source = next((item for item in candidate.get("energy_sources", []) if item.get("source_id") == "grid:import" and item.get("enabled", True) and item.get("valid_to") is None), None)
            export_source = next((item for item in candidate.get("energy_sources", []) if item.get("source_id") == "grid:export" and item.get("enabled", True) and item.get("valid_to") is None), None)
            import_baseline_key = import_source.get("source_version_id") if import_source else import_key
            export_baseline_key = export_source.get("source_version_id") if export_source else export_key
            import_previous = canonical_baselines.get(import_baseline_key, {}) if import_baseline_key else {}
            export_previous = canonical_baselines.get(export_baseline_key, {}) if export_baseline_key else {}
            import_delta, import_quality = meter_increment(import_previous.get("value"), import_current) if import_current is not None else (None, "invalid")
            export_delta, export_quality = meter_increment(export_previous.get("value"), export_current) if export_current is not None else (None, "invalid")
            if import_current is not None and import_quality != "invalid" and import_baseline_key:
                canonical_baselines[import_baseline_key] = {"value": import_current, "timestamp": timestamp.isoformat()}
            if export_current is not None and export_quality != "invalid" and export_baseline_key:
                canonical_baselines[export_baseline_key] = {"value": export_current, "timestamp": timestamp.isoformat()}
            if import_quality == "baseline":
                candidate = mark_daily_quality(candidate, timestamp.date(), "grid_import_initial_baseline")
            elif import_quality == "invalid" and import_entity:
                candidate = mark_daily_quality(candidate, timestamp.date(), "grid_import_meter_unavailable")
            if export_quality == "baseline":
                candidate = mark_daily_quality(candidate, timestamp.date(), "grid_export_initial_baseline")
            elif export_quality == "invalid" and export_entity:
                candidate = mark_daily_quality(candidate, timestamp.date(), "grid_export_meter_unavailable")
            if import_quality == "reset_detected":
                candidate = mark_daily_quality(candidate, timestamp.date(), "grid_import_meter_reset")
            if export_quality == "reset_detected":
                candidate = mark_daily_quality(candidate, timestamp.date(), "grid_export_meter_reset")
            price_config = candidate.get("app_config", {}).get("price", {})
            import_fallback = float(price_config.get("import_price", 0))
            feed_in_fallback = float(price_config.get("feedin_price", 0))
            if price_config.get("source") == "ha_entity":
                price_state = self.hass.states.get(price_config.get("price_entity"))
                if price_state and price_state.attributes.get("unit_of_measurement") == "€/kWh":
                    try:
                        sensor_price = float(price_state.state)
                        if math.isfinite(sensor_price) and 0 <= sensor_price <= 100:
                            import_fallback = sensor_price
                            candidate = record_live_import_price(candidate, sensor_price, timestamp)
                    except (TypeError, ValueError):
                        pass
            if import_quality == "normal" and import_delta is not None and import_delta > 0 and import_previous.get("timestamp"):
                try:
                    import_start = datetime.fromisoformat(import_previous["timestamp"])
                    if import_start < timestamp:
                        candidate = append_meter_interval(
                            candidate, "grid:import", "house:grid", "grid_import",
                            import_start, timestamp, import_delta, direction="import",
                            tariff_profiles=price_config.get("tariff_profiles", []),
                            fallback_price=import_fallback,
                            tariff_versions=candidate.get("tariff_versions", []),
                            source_version_id=import_source.get("source_version_id") if import_source else None,
                        )
                except (TypeError, ValueError):
                    _LOGGER.warning("Unable to calculate import tariff cost for invalid meter interval")
            if export_quality == "normal" and export_delta is not None and export_delta > 0 and export_previous.get("timestamp"):
                try:
                    export_start = datetime.fromisoformat(export_previous["timestamp"])
                    if export_start < timestamp:
                        candidate = append_meter_interval(
                            candidate, "grid:export", "house:grid", "grid_export",
                            export_start, timestamp, export_delta, direction="feed_in",
                            tariff_profiles=price_config.get("tariff_profiles", []),
                            fallback_price=float(price_config.get("feedin_price", 0)),
                            tariff_versions=candidate.get("tariff_versions", []),
                            source_version_id=export_source.get("source_version_id") if export_source else None,
                        )
                except (TypeError, ValueError):
                    _LOGGER.warning("Unable to calculate feed-in revenue for invalid meter interval")
            # Record each PV plant's cumulative meter as its own canonical source.
            pv_deltas = []
            pv_bounds = []
            for source in pv_energy.get("sources", []):
                if source.get("quality") != "valid":
                    continue
                source_key = f"pv_energy_entity:{source['entity_id']}"
                configured = next((item for item in candidate.get("energy_sources", []) if item.get("entity_id") == source["entity_id"] and item.get("role") == "pv_generation" and item.get("enabled", True) and item.get("valid_to") is None), None)
                source_version_id = configured.get("source_version_id") if configured else None
                canonical_key = source_version_id or source_key
                canonical_baselines = candidate.setdefault("energy_meter_baselines", {})
                previous = canonical_baselines.get(canonical_key, {})
                delta, quality = meter_increment(previous.get("value"), source["value"])
                previous_time = previous.get("timestamp")
                if quality != "invalid":
                    canonical_baselines[canonical_key] = {"value": source["value"], "timestamp": timestamp.isoformat()}
                if quality == "baseline":
                    candidate = mark_daily_quality(candidate, timestamp.date(), "pv_meter_initial_baseline:" + source["entity_id"])
                    candidate = mark_daily_quality(candidate, timestamp.date(), "pv_self_consumption_incomplete")
                elif quality == "invalid":
                    candidate = mark_daily_quality(candidate, timestamp.date(), "pv_meter_unavailable:" + source["entity_id"])
                    candidate = mark_daily_quality(candidate, timestamp.date(), "pv_self_consumption_incomplete")
                if quality == "reset_detected":
                    candidate = mark_daily_quality(candidate, timestamp.date(), "pv_meter_reset:" + source["entity_id"])
                    candidate = mark_daily_quality(candidate, timestamp.date(), "pv_self_consumption_incomplete")
                if quality != "normal" or delta is None or delta < 0 or not previous_time:
                    continue
                try:
                    interval_start = datetime.fromisoformat(previous_time)
                    if interval_start >= timestamp:
                        continue
                    source_id = configured.get("source_id") if configured else "pv:" + source["entity_id"]
                    asset_id = configured.get("asset_id") if configured else "pv:unmapped"
                    interval = make_energy_interval(
                        source_id, asset_id, "pv_generation", interval_start, timestamp,
                        delta, quality="measured", provenance="home_assistant_cumulative_meter",
                        source_version_id=configured.get("source_version_id") if configured else None,
                        metadata={"entity_id": source["entity_id"]},
                    )
                    candidate = append_energy_interval(candidate, interval)
                    pv_deltas.append(delta)
                    pv_bounds.append((interval_start, timestamp))
                except (TypeError, ValueError):
                    _LOGGER.warning("Unable to normalize PV energy interval for %s", source["entity_id"])

            # The PV self-consumption energy is generation minus export. Only
            # create an avoided-cost valuation when the cumulative intervals align.
            if pv_deltas and export_source:
                aligned = pv_meter_intervals_aligned(
                    pv_bounds,
                    len(self.entities.get(CONF_PV_ENERGY_ENTITIES, [])),
                    export_previous.get("timestamp"),
                    export_quality,
                ) and export_delta is not None
                if aligned:
                    self_consumed = max(0.0, sum(pv_deltas) - export_delta)
                    candidate = append_meter_interval(
                        candidate, "derived:pv_self_consumption", "house:pv", "pv_self_consumption",
                        pv_bounds[0][0], timestamp, self_consumed, direction="import",
                        tariff_profiles=price_config.get("tariff_profiles", []),
                        fallback_price=import_fallback,
                        tariff_versions=candidate.get("tariff_versions", []),
                        interval_quality="estimated", valuation_quality="estimated",
                        provenance="pv_generation_minus_grid_export",
                        valuation_type="avoided_cost",
                        source_version_id=next((item.get("source_version_id") for item in candidate.get("energy_sources", []) if item.get("source_id") == "derived:pv_self_consumption" and item.get("enabled", True) and item.get("valid_to") is None), None),
                    )
                else:
                    candidate = mark_daily_quality(candidate, timestamp.date(), "pv_self_consumption_incomplete")

            # Integrate household and battery power using trapezoidal samples.
            nonlocal_candidate = [candidate]
            def append_power_sample(sample_id, asset_id, flow_type, power_w):
                power_samples = nonlocal_candidate[0].setdefault("energy_power_samples", {})
                source = next((item for item in nonlocal_candidate[0].get("energy_sources", []) if item.get("source_id") == sample_id and item.get("enabled", True) and item.get("valid_to") is None), None)
                source_version_id = source.get("source_version_id") if source else None
                sample_key = sample_id + ":" + (source_version_id or "unversioned")
                previous = power_samples.get(sample_key)
                power_samples[sample_key] = {"timestamp": timestamp.isoformat(), "power_w": power_w}
                if not previous:
                    return
                try:
                    previous_time = datetime.fromisoformat(previous["timestamp"])
                    previous_power = float(previous["power_w"])
                    interval = integrate_power_interval(
                        sample_id, asset_id, flow_type, previous_time, timestamp,
                        previous_power, power_w, source_version_id=source_version_id,
                    )
                except (KeyError, TypeError, ValueError):
                    return
                if interval:
                    nonlocal_candidate[0] = append_energy_interval(nonlocal_candidate[0], interval)
                elif (timestamp - previous_time).total_seconds() > 300:
                    nonlocal_candidate[0] = mark_daily_quality(nonlocal_candidate[0], timestamp.date(), sample_id + ":sample_gap_incomplete")

            home_power = result.get(CONF_HOME_POWER, {}).get("value")
            if result.get(CONF_HOME_POWER, {}).get("quality") == "valid" and home_power is not None:
                nonlocal_candidate[0] = mark_daily_flow_observed(nonlocal_candidate[0], timestamp.date(), "home_consumption")
                append_power_sample("derived:home_consumption", "house", "home_consumption", float(home_power))
            if battery_configured and battery.get("quality") == "valid":
                battery_signed = float(battery["value"])
                if self.entities.get(CONF_BATTERY_POWER_SIGN, "discharge_positive") == "charge_positive":
                    battery_signed = -battery_signed
                if battery_signed > 0:
                    nonlocal_candidate[0] = mark_daily_flow_observed(nonlocal_candidate[0], timestamp.date(), "battery_discharge")
                    append_power_sample("battery:discharge", "house:battery", "battery_discharge", battery_signed)
                elif battery_signed < 0:
                    nonlocal_candidate[0] = mark_daily_flow_observed(nonlocal_candidate[0], timestamp.date(), "battery_charge")
                    append_power_sample("battery:charge", "house:battery", "battery_charge", -battery_signed)
            candidate = nonlocal_candidate[0]

            # Keep legacy daily meter totals for compatibility; all new monetary
            # accounting is written only to canonical valuations and rollups.
            update_daily_totals(candidate, energy_readings, timestamp)
            candidate = flush_completed_intervals(candidate, timestamp)
            candidate = ensure_closed_period_snapshots(candidate, timestamp.date(), timestamp)
            if candidate != self.stored_data:
                try:
                    await self.store.async_save(candidate)
                except Exception:
                    _LOGGER.exception("Unable to persist energy accounting data; keeping the previous durable state")
                    if getattr(self,"journal",None):self.journal.incident("Energiespeicherung","Energiedaten nicht gespeichert","ERROR")
                else:
                    if getattr(self,"journal",None):self.journal.resolved("Energiespeicherung")
                    self.stored_data.clear()
                    self.stored_data.update(candidate)
        journal=getattr(self,"journal",None)
        if journal:
            for role,reading in result.items():
                if not isinstance(reading,dict) or not reading.get("entity_id"):continue
                key="Messwert "+str(reading["entity_id"])
                if reading.get("quality")!="valid":
                    actual=str(reading.get("quality"))
                    journal.incident(key,key+" · Soll gültiger Messwert · Ist "+actual)
                    if getattr(journal,"central",None):
                        journal.central.reading(key,actual)

                else:
                    journal.resolved(key)
                    if getattr(journal,"central",None):
                        journal.central.reading(key,None)
        return result

    @callback
    def configure_ev_tracking(self):
        """Subscribe to the configured existing entities, not the global event bus."""
        self.stop_ev_tracking()
        ev = self.stored_data.get("app_config", {}).get("ev", {})
        self._ev_snapshot = ev_snapshot(ev, self.hass.states.get, getattr(self, "_ev_snapshot", None))
        ids = referenced_entities(ev)
        if ids:
            self._ev_unsubscribe = async_track_state_change_event(self.hass, ids, self._ev_state_changed)

    @callback
    def _ev_state_changed(self, event):
        ev = self.stored_data.get("app_config", {}).get("ev", {})
        self._ev_snapshot = ev_snapshot(ev, self.hass.states.get, self._ev_snapshot)

    @callback
    def stop_ev_tracking(self):
        unsubscribe = getattr(self, "_ev_unsubscribe", None)
        if unsubscribe:
            unsubscribe()
            self._ev_unsubscribe = None

    def get_ev_snapshot(self):
        return self._ev_snapshot

    def get_sensor(self, key: str) -> dict:
        """Return a normalized sensor result."""
        if self.data and key in self.data:
            return self.data[key]
        definition = SENSOR_DEFINITIONS[key]
        return {
            "entity_id": self.entities.get(key), "value": None,
            "unit": definition["unit"], "quality": "pending",
            "message": "Erste Sensorabfrage läuft",
        }
