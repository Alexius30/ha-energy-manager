# HA Energy Manager

A custom Home Assistant energy-management integration with its own sidebar panel, configurable energy sensors, persistent energy and tariff history, and later automation capabilities.

> **Project status:** Preview build 0.6.0. Automated source checks and Home Assistant hassfest validation are run on every change. Version 0.5.0 was installed in a live Home Assistant instance; 0.6.0 extends the configuration and calculation model and still requires runtime verification.

## Goals

- Run locally inside Home Assistant; no dependency on evcc.
- Install and update through the built-in Home Assistant Marketplace as a custom integration repository.
- Provide its own page in the Home Assistant sidebar.
- Select Home Assistant energy and power entities through the UI.
- Provide a custom dashboard with live energy flow, historical charts, and configurable views.
- Persist measurements, tariff values, monthly bill data, and feed-in remuneration so historical reports never change when current prices are edited.
- Add energy-management and EV charging strategies in later phases, with configurable rules and safe manual overrides.
- Make installation, setup, and operation understandable without editing YAML.

## Target environment

Home Assistant 2026.12.2 running as a virtual machine on Proxmox. Installation is intended to happen through **Settings → Marketplace** as a custom integration. The Marketplace only reads public GitHub repositories, so the repository must be made public before it can be added. No direct Proxmox, host OS, or Home Assistant base-system changes are part of the installation plan.

## Current implementation

### 0.6.0 — multi-source monitoring and energy balance

- Custom integration and dedicated **Energiemanagement** sidebar panel.
- Unit-filtered UI configuration: multiple PV power and energy sensors, grid power, battery power, battery state of charge, grid import and export counters.
- The options flow can be opened later to add, replace, or remove sensors; the flow uses Home Assistant's current config-entry API.
- House consumption is calculated from PV production, signed grid power and signed battery power. Grid positive means import; battery positive means discharge. Both conventions can be inverted in the setup.
- 30-second read-only data coordinator.
- Private integration-owned JSON storage through Home Assistant Store.
- Daily aggregation from cumulative energy meter differences; unchanged readings do not trigger repeat storage writes.
- Authenticated data inspection endpoint and dashboard view of stored records and serialized JSON size.
- Authenticated Excel export of the integration-owned data.
- Sensor selectors only offer exact matching units: W, kWh, and % respectively. Runtime readings are checked again.
- Explicit quality status for unavailable, invalid, and unsupported sensor values.
- Normalized read-only HA sensor entities.
- No device control, charging control, or tariff changes.
- No writes to source entities or other integrations.

## Planned phases

1. **Integration and panel foundation** — config flow, storage, dedicated sidebar panel.
2. **Sensor data and energy accounting** — verified sign conventions, cumulative meter handling, daily/monthly/yearly aggregation and downtime behavior.
3. **Tariffs and billing** — time-based tariff configuration, month-specific price snapshots, invoice and feed-in remuneration entries.
4. **Dashboard refinement** — configurable cards/layouts, charts, and historical views.
5. **Energy management** — configurable strategies and controls, added only after the monitoring/calculation base is reliable.
6. **Marketplace installation and release** — public release repository, versioned release, installation guide, test checklist, backups and migrations.

## Important accounting principle

Historical tariff and remuneration values must be stored with the period they apply to. Updating a current price must not rewrite earlier months. A total invoice average price is useful for actual-cost reporting, but it cannot accurately reconstruct separate day/night costs unless the corresponding tariff consumption or bill breakdown is available.

## Documentation

- [Version 1 blueprint](docs/blueprint-v1.md)
- [Development status](docs/development-status.md)
