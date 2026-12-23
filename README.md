# HA Energy Manager

A custom Home Assistant energy-management integration with its own sidebar panel, in-panel PV and sensor configuration, local daily energy records, tariff history storage, and later automation capabilities.

 > **Version 0.9.7b1 — Beta: responsive Energy Manager interface and reusable 48-hour tariff forecast.** This beta hardens tariff versioning, timezone validation, report coverage and history performance on top of the unified, versioned energy and financial model. The history-provider boundary is now injectable and supports immutable valuation queries, preparing for a future InfluxDB adapter. Please validate the calculations in a live Home Assistant instance before relying on them for billing. Automated CI and live HA testing status should be checked in GitHub Actions.

## Marketplace versioning and releases

The Marketplace displays GitHub release tags as the available version. A manifest version alone, or a commit on the default branch, is not enough; without a published GitHub release HACS/Marketplace falls back to the short commit SHA.

For every release, keep these values identical:
- `custom_components/ha_energy_manager/manifest.json` → `version`
- The matching heading in `CHANGELOG.md`
- The published GitHub release tag (without a prefix, for example `0.8.1`)

The `Publish Marketplace version` workflow runs only after `Validate integration` has completed successfully on `main`. It validates the manifest version, compares it with the latest published release, and creates a tagged GitHub release with generated notes only when the version is new and greater. Repeated commits at the same version do not create duplicate releases. Patch versions such as `0.8.1`, `0.8.2`, `0.9.0`, `0.9.1`, `0.9.2`, `0.9.3`, and `0.9.4` are supported. Beta tags such as `0.9.5b1` are published as prereleases.

Do development and tests on feature branches; only merge a versioned, tested release to `main`. The workflow then publishes that exact manifest version for HACS / Marketplace.

## Installation via HACS

1. Open **HACS → Integrations** in Home Assistant.
2. Open the three-dot menu and choose **Custom repositories**.
3. Add `Alexius30/ha-energy-manager` as an **Integration**.
4. Find **HA Energy Manager** in HACS and select **Download**.
5. Restart Home Assistant.
6. Open **Settings → Devices & services → Add integration**.
7. Search for **HA Energy Manager** and add it. This step only creates the integration entry; sensor assignments are not entered here.
8. Open **Energiemanagement** from the Home Assistant sidebar.
9. Choose **Einstellungen** and configure PV-Anlagen, Sensoren (grid/battery), Tarife and Darstellung.

If the integration was already installed, update it through HACS and restart Home Assistant. Existing sensor selections from 0.6.0 are migrated to the new panel settings.

## Requirements

- Home Assistant 2026.12 or newer.
- HACS.
- Sensor entities with exact units:
  - power: `W`
  - energy counters: `kWh`
  - battery state of charge: `%`

The Home Assistant native searchable entity picker filters by these exact units; the server validates every assignment again before saving.

## Current functionality

- Multiple separately named PV plants, each with its own power and cumulative energy sensor.
- Grid power, import counter, export counter and configurable power sign.
- Battery power, state of charge and configurable power sign.
- Calculated instantaneous household power.
- Explicit selection of Home Assistant themes, including custom themes, for the Energy Manager panel.
- Daily, monthly, yearly and custom date-range filters with Recorder-backed energy and power charts, detailed legends, hover values and energy-flow distribution.
- Locally stored daily energy totals, authenticated Excel export and an automatic pre-upgrade data snapshot.
- Graphical tariff-zone management for grid import and feed-in, including price, weekdays, time window, validity dates and enabled status.
- Recorded tariff-price history displayed in the panel through an authenticated history endpoint.
- Canonical, versioned energy model for sources, assets, energy intervals, immutable valuations, daily energy and daily financial rollups.
- Immutable tariff versions for base tariffs, tariff zones and changing Home Assistant price-sensor values.
- Measured PV/grid meter intervals plus explicitly estimated household and battery energy integration from power samples.
- Separate actual grid costs, feed-in revenue and estimated avoided grid costs from PV self-consumption.
- Frozen monthly/yearly reports, invoice-period snapshots and a date-range report API.
- Pluggable history-provider contract with Home Assistant Store as the active backend; InfluxDB 1.x is not connected yet.
- Optional Home Assistant price entity as import-price fallback.
- Authenticated invoice comparison endpoint that stores the bill-vs-calculation difference without rewriting old meter intervals. Invoice reconciliation remains a separate adjustment pathway.
- Expanded Excel backup containing canonical assets, sources, intervals, valuations, tariff versions, daily aggregates, billing snapshots and preserved legacy records.

## Historical data and InfluxDB

Before each integration-version upgrade, the integration stores a separate snapshot of the existing configuration, daily totals, tariffs, feed-in records and invoices. Ordinary restarts do not overwrite that snapshot. The history view combines locally stored daily aggregates with Home Assistant Recorder statistics. Energy sensors need valid long-term statistics; power charts use short-term or long-term statistics as appropriate. **No external database adapter is connected in this beta.** The planned target is InfluxDB 1.x on the same Home Assistant host; this will be implemented separately after the basic integration has been tested.

## Safety and scope

Version 0.9.7b1 is read-only with respect to the source sensors and devices. It does not control chargers, relays, inverters, batteries or other equipment. It does not depend on evcc.

See [docs/ENERGY_DATA_MODEL.md](docs/ENERGY_DATA_MODEL.md) for the canonical schema and accounting rules, [CHANGELOG.md](CHANGELOG.md) for version history and [GitHub Actions](https://github.com/Alexius30/ha-energy-manager/actions) for automated checks.

## Frontend architecture

See [docs/UI_ARCHITECTURE.md](docs/UI_ARCHITECTURE.md) for shared components, the tariff forecast API, and extension points.
