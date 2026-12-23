"""Pluggable historical interval repository.

The Home Assistant Store implementation aggregates high-frequency samples into
five-minute immutable intervals. A future InfluxDB 1.x adapter can implement the
same contract without changing the energy model or tariff calculation rules.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Any, Protocol


BUCKET_SECONDS = 300


class EnergyHistoryProvider(Protocol):
    """Storage contract consumed by the canonical energy model."""

    def append_records(
        self, data: dict[str, Any], interval: dict[str, Any],
        valuations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Buffer one sample and its immutable valuations."""

    def flush_completed(self, data: dict[str, Any], now: datetime) -> dict[str, Any]:
        """Persist completed aggregate intervals."""

    def query_intervals(
        self, data: dict[str, Any], start: datetime, end: datetime,
        source_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return persisted intervals overlapping the requested time range."""

    def query_valuations(
        self, data: dict[str, Any], start: datetime, end: datetime,
        valuation_types: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return persisted immutable valuations overlapping the time range."""


class HomeAssistantStoreHistoryProvider:
    """Current durable backend backed by the integration's Home Assistant Store."""

    @staticmethod
    def _bucket_start(value: datetime) -> datetime:
        epoch = int(value.timestamp())
        return datetime.fromtimestamp((epoch // BUCKET_SECONDS) * BUCKET_SECONDS, tz=timezone.utc)

    @staticmethod
    def _merge_quality(current: str, incoming: str) -> str:
        order = {"measured": 0, "estimated": 1, "incomplete": 2}
        return current if order.get(current, 2) >= order.get(incoming, 2) else incoming

    def append_records(
        self, data: dict[str, Any], interval: dict[str, Any],
        valuations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        buffers = data.setdefault("energy_interval_buffers", {})
        input_id = interval["id"]
        processed = data.setdefault("energy_processed_interval_ids", [])
        if input_id in processed:
            return data
        start = datetime.fromisoformat(interval["start"])
        end = datetime.fromisoformat(interval["end"])
        total_seconds = (end - start).total_seconds()
        if total_seconds <= 0:
            return data
        cursor = start
        while cursor < end:
            bucket_start = self._bucket_start(cursor)
            bucket_end = bucket_start + timedelta(seconds=BUCKET_SECONDS)
            stop = min(end, bucket_end)
            fraction = (stop - cursor).total_seconds() / total_seconds
            key = "|".join((
                interval["source_version_id"] or interval["source_id"],
                interval["flow_type"], bucket_start.isoformat(),
            ))
            buffer = buffers.setdefault(key, {
                "source_id": interval["source_id"],
                "source_version_id": interval.get("source_version_id"),
                "asset_id": interval["asset_id"],
                "flow_type": interval["flow_type"],
                "bucket_start": bucket_start.isoformat(),
                "bucket_end": bucket_end.isoformat(),
                "start": cursor.isoformat(), "end": stop.isoformat(),
                "energy_kwh": 0.0, "quality": interval["quality"],
                "provenance": interval.get("provenance", "home_assistant_meter"),
                "metadata": deepcopy(interval.get("metadata", {})),
                "input_interval_ids": [],
                "valuations": [],
            })
            if input_id not in buffer["input_interval_ids"]:
                buffer["energy_kwh"] = round(
                    float(buffer["energy_kwh"]) + float(interval["energy_kwh"]) * fraction, 9
                )
                buffer["start"] = min(buffer["start"], cursor.isoformat())
                buffer["end"] = max(buffer["end"], stop.isoformat())
                buffer["quality"] = self._merge_quality(buffer["quality"], interval["quality"])
                buffer["input_interval_ids"].append(input_id)
            cursor = stop

        processed.append(input_id)
        if len(processed) > 1024:
            del processed[:-1024]

        # Allocate valuation samples into the same five-minute buckets. Adjacent
        # segments with identical tariff identity and price are coalesced.
        for valuation in valuations:
            v_start = datetime.fromisoformat(valuation["start"])
            v_end = datetime.fromisoformat(valuation["end"])
            v_seconds = (v_end - v_start).total_seconds()
            if v_seconds <= 0:
                continue
            cursor = v_start
            while cursor < v_end:
                bucket_start = self._bucket_start(cursor)
                bucket_end = bucket_start + timedelta(seconds=BUCKET_SECONDS)
                stop = min(v_end, bucket_end)
                fraction = (stop - cursor).total_seconds() / v_seconds
                key = "|".join((
                    interval["source_version_id"] or interval["source_id"],
                    interval["flow_type"], bucket_start.isoformat(),
                ))
                buffer = buffers.get(key)
                if buffer is None:
                    cursor = stop
                    continue
                part = {
                    "start": cursor.isoformat(), "end": stop.isoformat(),
                    "direction": valuation["direction"],
                    "energy_kwh": round(float(valuation["energy_kwh"]) * fraction, 9),
                    "price_eur_kwh": float(valuation["price_eur_kwh"]),
                    "amount_eur": round(float(valuation["amount_eur"]) * fraction, 9),
                    "tariff_id": valuation.get("tariff_id"),
                    "tariff_version_id": valuation.get("tariff_version_id"),
                    "valuation_type": valuation["valuation_type"],
                    "quality": valuation["quality"],
                    "metadata": deepcopy(valuation.get("metadata", {})),
                }
                previous = buffer["valuations"][-1] if buffer["valuations"] else None
                same_tariff = previous and all(previous.get(field) == part.get(field) for field in (
                    "direction", "price_eur_kwh", "tariff_id", "tariff_version_id", "valuation_type", "quality",
                ))
                if same_tariff and previous["end"] == part["start"]:
                    previous["end"] = part["end"]
                    previous["energy_kwh"] = round(previous["energy_kwh"] + part["energy_kwh"], 9)
                    previous["amount_eur"] = round(previous["amount_eur"] + part["amount_eur"], 9)
                else:
                    buffer["valuations"].append(part)
                cursor = stop
        return data

    def flush_completed(self, data: dict[str, Any], now: datetime) -> dict[str, Any]:
        buffers = data.setdefault("energy_interval_buffers", {})
        intervals = data.setdefault("energy_intervals", [])
        valuations = data.setdefault("energy_valuations", [])
        # Build lookup indexes once per flush. Scanning the full history for
        # every bucket makes repeated coordinator flushes degrade toward
        # O(history × pending buckets) as the Store grows.
        interval_ids = {item.get("id") for item in intervals}
        valuation_ids = {item.get("id") for item in valuations}
        for key, buffer in list(buffers.items()):
            if datetime.fromisoformat(buffer["bucket_end"]) > now:
                continue
            start, end = buffer["start"], buffer["end"]
            identity = "|".join((
                buffer["source_id"], buffer.get("source_version_id") or "unversioned",
                buffer["flow_type"], start, end,
            ))
            interval_id = sha256(identity.encode("utf-8")).hexdigest()
            interval = {
                "id": interval_id, "schema_version": 1,
                "source_id": buffer["source_id"],
                "source_version_id": buffer.get("source_version_id"),
                "asset_id": buffer["asset_id"], "flow_type": buffer["flow_type"],
                "start": start, "end": end,
                "energy_kwh": round(float(buffer["energy_kwh"]), 9),
                "unit": "kWh", "quality": buffer["quality"],
                "provenance": buffer["provenance"],
                "metadata": deepcopy(buffer.get("metadata", {})),
                "aggregation_seconds": BUCKET_SECONDS,
            }
            if interval_id not in interval_ids:
                intervals.append(interval)
                interval_ids.add(interval_id)
            for part in buffer.get("valuations", []):
                kind = part["valuation_type"]
                tariff_identity = part.get("tariff_version_id") or part.get("tariff_id") or "base"
                valuation_identity = "|".join((interval_id, part["start"], part["end"], kind, tariff_identity))
                valuation_id = sha256(valuation_identity.encode("utf-8")).hexdigest()
                if valuation_id in valuation_ids:
                    continue
                valuations.append({
                    "id": valuation_id, "schema_version": 1,
                    "interval_id": interval_id,
                    "start": part["start"], "end": part["end"],
                    "direction": part["direction"],
                    "energy_kwh": part["energy_kwh"],
                    "price_eur_kwh": part["price_eur_kwh"],
                    "amount_eur": part["amount_eur"], "currency": "EUR",
                    "tariff_id": part.get("tariff_id"),
                    "tariff_version_id": part.get("tariff_version_id"),
                    "valuation_type": kind, "quality": part["quality"],
                    "metadata": deepcopy(part.get("metadata", {})),
                })
                valuation_ids.add(valuation_id)
            del buffers[key]
        return data

    def query_intervals(
        self, data: dict[str, Any], start: datetime, end: datetime,
        source_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query by overlap, preserving the original interval boundaries."""
        if end <= start:
            raise ValueError("Abfrageende muss nach Abfragebeginn liegen.")
        results = []
        for interval in data.get("energy_intervals", []):
            if source_ids and interval.get("source_id") not in source_ids:
                continue
            try:
                interval_start = datetime.fromisoformat(interval["start"])
                interval_end = datetime.fromisoformat(interval["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if interval_start < end and interval_end > start:
                results.append(interval)
        return sorted(results, key=lambda item: item.get("start", ""))
    def query_valuations(
        self, data: dict[str, Any], start: datetime, end: datetime,
        valuation_types: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query frozen costs/revenues by overlap, independent of storage backend."""
        if (start.tzinfo is None) != (end.tzinfo is None):
            raise ValueError("Abfragebeginn und -ende müssen dieselbe Zeitzonenart verwenden.")
        try:
            if end <= start:
                raise ValueError("Abfrageende muss nach Abfragebeginn liegen.")
        except TypeError as err:
            raise ValueError("Abfragebeginn und -ende verwenden inkompatible Zeitzonen.") from err
        results = []
        for valuation in data.get("energy_valuations", []):
            if valuation_types and valuation.get("valuation_type") not in valuation_types:
                continue
            try:
                valuation_start = datetime.fromisoformat(valuation["start"])
                valuation_end = datetime.fromisoformat(valuation["end"])
                if (valuation_start.tzinfo is None) != (start.tzinfo is None):
                    continue
                if valuation_start < end and valuation_end > start:
                    results.append(valuation)
            except (KeyError, TypeError, ValueError):
                continue
        return sorted(results, key=lambda item: item.get("start", ""))

