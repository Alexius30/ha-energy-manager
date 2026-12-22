"""Pluggable historical interval repository.

The Home Assistant Store implementation is the active backend. A future InfluxDB
1.x adapter can implement this protocol without changing the energy model,
tariff engine, reports, or UI contracts.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol


class EnergyHistoryProvider(Protocol):
    """Storage contract consumed by the canonical energy model."""

    def append_records(
        self, data: dict[str, Any], interval: dict[str, Any],
        valuations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Append interval and immutable valuations idempotently."""

    def query_intervals(
        self, data: dict[str, Any], start: datetime, end: datetime,
        source_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return intervals overlapping the requested time range."""


class HomeAssistantStoreHistoryProvider:
    """Current durable backend backed by the integration's Home Assistant Store."""

    def append_records(
        self, data: dict[str, Any], interval: dict[str, Any],
        valuations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        known_intervals = {item.get("id") for item in data.setdefault("energy_intervals", [])}
        if interval["id"] not in known_intervals:
            data["energy_intervals"].append(interval)
        known_valuations = {item.get("id") for item in data.setdefault("energy_valuations", [])}
        for valuation in valuations:
            if valuation["id"] not in known_valuations:
                data["energy_valuations"].append(valuation)
                known_valuations.add(valuation["id"])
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
