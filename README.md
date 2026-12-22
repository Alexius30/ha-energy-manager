# HA Energy Manager

A custom Home Assistant energy-management integration with its own sidebar panel, in-panel PV and sensor configuration, local daily energy records, tariff history storage, and later automation capabilities.

> **Version 0.9.0 — preview.** Adds selectable Home Assistant themes, a dedicated sensor-management page with live values, and expanded energy statistics. Automated checks and live Home Assistant testing are required before release.

## Installation via HACS

1. Open **HACS → Integrations** in Home Assistant.
2. Open the three-dot menu and choose **Custom repositories**.
3. Add `Alexius30/ha-energy-manager` as an **Integration**.
4. Find **HA Energy Manager** in HACS and select **Download**.
5. Restart Home Assistant.
6. Open **Settings → Devices & services → Add integration**.
7. Search for **HA Energy Manager** and add it. This step only creates the integration entry; sensor assignments are not entered here.
8. Open **Energiemanagement** from the Home Assistant sidebar.
9. Choose **Sensoren verwalten / ergänzen**, create each PV plant and assign its sensors. Configure grid and battery sensors there as well.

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
- Existing 0.6.0 sensor assignments are migrated automatically.

## Historical data and InfluxDB

Before each integration-version upgrade, the integration stores a separate snapshot of the existing configuration, daily totals, tariffs, feed-in records and invoices. Ordinary restarts do not overwrite that snapshot. The history view combines locally stored daily aggregates with Home Assistant Recorder statistics. Energy sensors need valid long-term statistics; power charts use short-term or long-term statistics as appropriate. **InfluxDB is deliberately not connected in version 0.8.0.** The planned target is InfluxDB 1.x on the same Home Assistant host; this will be implemented separately after the basic integration has been tested.

## Safety and scope

Version 0.8.0 is read-only with respect to the source sensors and devices. It does not control chargers, relays, inverters, batteries or other equipment. It does not depend on evcc.

See [CHANGELOG.md](CHANGELOG.md) for version history and [GitHub Actions](https://github.com/Alexius30/ha-energy-manager/actions) for automated checks.
