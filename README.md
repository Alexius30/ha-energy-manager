# HA Energy Manager

A custom Home Assistant energy-management integration with its own sidebar panel, configurable energy sensors, persistent energy and tariff history, and later automation capabilities.

> **Project status:** Early development. The first sidebar-panel shell is committed, but it has not yet been installed or tested on a Home Assistant instance. It is not a stable release.

## Goals

- Run locally inside Home Assistant; no dependency on evcc.
- Provide its own page in the Home Assistant sidebar — installed and updated together with the integration.
- Select Home Assistant energy, power, battery, grid, PV, and consumption entities through the UI.
- Provide a custom dashboard with live energy flow, historical charts, and configurable views.
- Persist measurements, tariff values, monthly bill data, and feed-in remuneration so historical reports never change when current prices are edited.
- Add energy-management and EV charging strategies in later phases, with configurable rules and safe manual overrides.
- Make installation, setup, and operation understandable without editing YAML.

## Target environment

Home Assistant running as a virtual machine on Proxmox. The first implementation is designed for current Home Assistant releases and will be tested incrementally before being called stable.

## Current implementation

### 0.2.0 — dedicated panel shell

- Custom integration scaffold and UI config flow.
- Versioned persistent storage initialized by Home Assistant.
- Own **Energiemanagement** entry in the Home Assistant sidebar.
- First responsive panel with live display of up to six configured PV, grid, home-power, and energy sensors.
- Sensor selections are passed from the integration configuration to the panel.
- No device control, charging control, or tariff changes are performed.

## Planned phases

1. **Integration and panel foundation** — config flow, storage, dedicated sidebar panel.
2. **Energy dashboard MVP** — robust sensor validation, correct live power flow, daily/monthly/yearly aggregation.
3. **Tariffs and billing** — time-based tariff configuration, month-specific price snapshots, invoice and feed-in entries.
4. **Dashboard refinement** — configurable cards/layouts, charts, and historical views.
5. **Energy management** — configurable strategies and controls, added only after the monitoring/calculation base is reliable.
6. **Testing and release** — installation guide, test checklist, backups/migrations, versioned releases.

## Important accounting principle

Historical tariff and remuneration values must be stored with the period they apply to. Updating a current price must not rewrite earlier months. A total invoice average price is useful for actual-cost reporting, but it cannot accurately reconstruct separate day/night costs unless the corresponding tariff consumption or bill breakdown is available.

## Documentation

- [Version 1 blueprint](docs/blueprint-v1.md)
- [Development status](docs/development-status.md)
