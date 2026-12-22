# HA Energy Manager

A custom Home Assistant energy-management integration with a configurable dashboard, persistent energy and tariff history, and later automation capabilities.

> **Project status:** Planning / architecture. Not ready for installation yet.

## Goals

- Run locally inside Home Assistant; no dependency on evcc.
- Select Home Assistant energy, power, battery, grid, PV, and consumption entities through the UI.
- Provide a custom dashboard with live energy flow, historical charts, and configurable views.
- Persist measurements, tariff values, monthly bill data, and feed-in remuneration so historical reports never change when current prices are edited.
- Add energy-management and EV charging strategies in later phases, with configurable rules and safe manual overrides.
- Make installation, setup, and operation understandable without editing YAML.

## Target environment

Home Assistant running as a virtual machine on Proxmox. The first implementation will be designed for a current Home Assistant release and tested incrementally before being called stable.

## Planned phases

1. **Architecture and data model** — define components, storage, calculations, and scope.
2. **Integration foundation** — installable custom integration, configuration flow, persistent storage, diagnostics.
3. **Energy dashboard MVP** — sensor mapping, live values/flow, daily/monthly/yearly views.
4. **Tariffs and billing** — time-based tariff configuration, month-specific price snapshots, invoice and feed-in entries.
5. **Energy management** — configurable strategies and controls, added only after the monitoring/calculation base is reliable.
6. **Testing and release** — installation guide, test checklist, backups/migrations, versioned releases.

## Important accounting principle

Historical tariff and remuneration values must be stored with the period they apply to. Updating a current price must not rewrite earlier months. A total invoice average price is useful for actual-cost reporting, but it cannot accurately reconstruct separate day/night costs unless the corresponding tariff consumption or bill breakdown is available.

## Documentation

- [Version 1 blueprint](docs/blueprint-v1.md)
