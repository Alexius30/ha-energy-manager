# Unified energy data and accounting model

**Status:** Implemented as the canonical internal model; live Home Assistant validation is still required.  
**Scope:** PV generation, grid import/export, household consumption, home battery flows, tariff costs, feed-in revenue, avoided grid costs, reporting and invoice reconciliation. No EV, wallbox or device control is included.

## 1. Design invariants

1. Every sensor is represented by one stable `EnergySource` definition with a canonical unit and role.
2. Every energy quantity is stored as an `EnergyInterval` in kWh with a start/end timestamp, source, asset, flow type, provenance and quality.
3. Every monetary amount is stored as an immutable `EnergyValuation` linked to its interval and the exact tariff version/price used.
4. Tariff changes append versions. They never rewrite old interval valuations.
5. Daily, monthly and yearly reports are derived from canonical intervals and valuations. Closed months and years are snapshotted once and not silently rewritten.
6. Actual cash costs, feed-in revenue and avoided grid costs remain separate measures.
7. The calculation engine does not depend on Home Assistant, the Store or a time-series database. Storage providers implement a common history interface.
8. Missing or stale data is never silently treated as a measured zero.

## 2. Canonical objects

### EnergySource

`source_id`, `entity_id`, `asset_id`, `measurement_type`, `unit`, `role`, `enabled`, `metadata`.

Canonical units are W for power, kWh for energy and % for state of charge. The registry currently mirrors the existing PV, grid and battery configuration. Calculated household and battery-energy sources are represented as derived sources. The `energy_consumers` and `energy_allocations` registries exist but remain empty; no future EV consumer is preconfigured.

### EnergyInterval

`id`, `schema_version`, `source_id`, `asset_id`, `flow_type`, `start`, `end`, `energy_kwh`, `unit`, `quality`, `provenance`, `metadata`.

Supported flow types:
- `pv_generation`
- `grid_import`
- `grid_export`
- `home_consumption`
- `battery_charge`
- `battery_discharge`
- `pv_self_consumption`

Cumulative meter increments are measured energy. Household and battery energy derived from power samples use trapezoidal integration and are estimated. Gaps longer than five minutes are not interpolated. The coordinator updates daily rollups at its normal sample cadence but buffers raw samples into compact five-minute immutable history intervals, reducing Home Assistant Store growth.

### TariffVersion and EnergyValuation

A tariff version freezes tariff ID, direction, price, validity, schedule, source and effective timestamp. A valuation stores its interval link, segment boundaries, quantity, exact unit price, EUR amount, tariff version ID, valuation type and quality.

Valuation types:
- `cost`: actual grid import cost.
- `revenue`: actual feed-in revenue.
- `avoided_cost`: estimated purchase cost avoided by self-consumed PV energy.

The configured import tariff is a complete price in €/kWh. Tariff zones replace the base tariff for their matching window; they are not added to it. A Home Assistant price entity creates a new base-price version only when its numeric value changes.

### EnergyAsset, EnergyConsumer and EnergyAllocation

Assets currently represent the site, PV plants, grid connection and home battery. Consumer/allocation collections are schema-ready but intentionally unused until an explicitly requested consumer integration is designed. Energy must never be double-counted: a sub-metered consumer is an allocation of an upstream flow, not an additional grid import.

## 3. Accounting semantics

- Grid import cost = sum of `cost` valuations.
- Feed-in revenue = sum of `revenue` valuations.
- Net cash energy cost = grid import cost minus feed-in revenue.
- PV self-consumption = PV generation minus grid export when an export meter is configured.
- Avoided grid cost = PV self-consumption valued against the applicable import tariff. This is a calculated benefit, not a payment or feed-in credit.
- Household consumption and battery charge/discharge from power sensors are estimated integrations. They are not added again to the grid meter.
- No PV self-consumption figure is presented as measurable if no grid-export meter is configured.

Cumulative meter intervals that span tariff boundaries are allocated by elapsed time because two cumulative readings do not reveal the exact intra-interval load. Their monetary valuations are marked estimated even though the total meter delta itself is measured.

## 4. Persistence and migration

The Home Assistant Store remains the active durable store for configuration, meter baselines, tariff versions, valuations, daily aggregates, billing snapshots and invoices. Existing legacy daily totals and cost intervals are retained. The one-time migration copies their historical summaries into the canonical structures without re-aggregating legacy intervals, avoiding double counting.

The `energy_model_version` is separate from Home Assistant's Store version. This permits additive internal schema migrations without changing the Store key/version. Existing data is backed up before integration-version updates as before.

Excel backup exports both canonical records and legacy records. A backup therefore retains enough information to inspect or migrate the original and new structures.

## 5. Historical provider boundary

`EnergyHistoryProvider` defines append and time-range query operations. `HomeAssistantStoreHistoryProvider` is the active implementation. The model and report code call the provider contract rather than binding their public record shape to a particular database.

InfluxDB 1.x is not connected or queried in this release. Its adapter can be added behind this interface after endpoint, database, retention and authentication settings are explicitly configured. It must return the same canonical interval shape and must not alter tariff valuation semantics.

## 6. Reports and reconciliation

Daily reports aggregate canonical interval and valuation segments. Completed months and years are snapshotted once in `billing_periods`; the report endpoint returns the frozen snapshot for those periods. Invoice reconciliation stores actual-vs-calculated differences and a separate immutable invoice-period snapshot. It never rewrites historic measurements, tariffs or valuations.

## 7. Explicit exclusions

This implementation does not add EV charging, wallbox entities, charge sessions, charging controls, inverter/battery commands, dynamic electricity market integrations or automated energy-management decisions. Those require a separate design after this model is validated with the existing PV, grid and battery sources.
