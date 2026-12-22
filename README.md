# HA Energy Manager

A custom Home Assistant energy-management integration with its own sidebar panel, in-panel PV and sensor configuration, local daily energy records, tariff history storage, and later automation capabilities.

> **Project status:** Preview build 0.7.0. Automated source checks and Home Assistant hassfest validation are run on every change. Version 0.5.0 was installed in a live Home Assistant instance. The 0.7.0 UI and API changes require CI and live Home Assistant verification before being treated as install-ready.

## Goals

- Run locally inside Home Assistant; no dependency on evcc.
- Install and update through HACS as a custom integration repository.
- Provide its own page in the Home Assistant sidebar.
- Manage all PV plants and sensor assignments directly inside the Energy Manager panel.
- Provide selectable dashboard themes and daily, monthly, yearly, and custom date filters.
- Use Home Assistant entities for live readings.
- Keep historical data sources separate from configuration storage; InfluxDB history is planned for a later phase.
- Persist tariff values, monthly bill data, and feed-in remuneration so historical reports never change when current prices are edited.
- Add energy-management and EV charging strategies in later phases, with configurable rules and safe manual overrides.
- Make installation, setup, and operation understandable without editing YAML.

## Target environment

Home Assistant 2026.12.2 running as a virtual machine on Proxmox. Installation is intended through HACS as a public custom integration repository. No direct Proxmox, host OS, or Home Assistant base-system changes are part of the installation plan.

## Current implementation

### 0.7.0 — in-panel configuration and dashboard controls

- Minimal integration setup: sensor assignments are no longer requested in the HA integration setup/options page.
- Existing 0.6.0 sensor assignments are migrated into the integration-owned settings store.
- Multiple PV plants are represented separately, each with its own name, power sensor (W), and cumulative energy sensor (kWh).
- Grid power, import/export counters, battery power, battery state of charge, and sign conventions are managed in the panel.
- Authenticated server-side API for reading and saving settings and listing eligible Home Assistant sensors.
- Sensor selectors are filtered by exact unit (W, kWh, %); the server validates every assignment before saving.
- Selectable dashboard themes: Home Assistant automatic, dark, light, blue, and green.
- Historical filters: daily, monthly, yearly, and custom date range.
- Local history currently uses the integration's stored daily aggregates. **InfluxDB is intentionally not implemented in this phase.** The planned target is InfluxDB 1.x running on the same Home Assistant host; its connection/query implementation will be developed separately after the basic system is stable.
- Live PV, grid, battery, state-of-charge, and calculated home-power dashboard values.
- 30-second read-only data coordinator.
- Private integration-owned JSON storage through Home Assistant Store.
- Authenticated Excel export of the integration-owned data.
- No device control, charging control, or tariff changes.
- No writes to source entities or other integrations.

## Planned phases

1. **Integration and panel foundation** — config flow, storage, dedicated sidebar panel.
2. **Sensor data and energy accounting** — verified sign conventions, cumulative meter handling, daily/monthly/yearly aggregation and downtime behavior.
3. **Dashboard configuration and history** — in-panel sensor management, multiple PV plants, themes, period filters; InfluxDB 1.x history query support follows after the basic system is stable.
4. **Tariffs and billing** — time-based tariff configuration, month-specific price snapshots, invoice and feed-in remuneration entries.
5. **Energy management** — configurable strategies and controls, added only after the monitoring/calculation base is reliable.
6. **Marketplace installation and release** — public release repository, versioned release, installation guide, test checklist, backups and migrations.

## Important accounting principle

Historical tariff and remuneration values must be stored with the period they apply to. Updating a current price must not rewrite earlier months. A total invoice average price is useful for actual-cost reporting, but it cannot accurately reconstruct separate day/night costs unless the corresponding tariff consumption or bill breakdown is available.
