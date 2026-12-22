# Changelog

## 0.7.0 — 2026-12-22

### Added
- In-panel management for named PV plants and their individual power and energy sensors.
- In-panel assignment for grid power, import/export counters, battery power and state of charge.
- Exact-unit filtering and server-side validation for W, kWh and % entities.
- Dashboard theme choices: Home Assistant automatic, dark, light, blue and green.
- Daily, monthly, yearly and custom date-range history filters.
- Authenticated API endpoints for settings and eligible Home Assistant sensors.
- Independent cumulative-meter baselines for each PV energy meter.

### Changed
- Initial integration setup now creates the integration only; sensor assignments are managed in the Energy Manager panel.
- Existing sensor assignments from earlier versions are migrated to the integration-owned settings store.
- The panel no longer sends users to the Home Assistant integration options page for sensor management.

### Deferred
- InfluxDB 1.x historical queries are intentionally deferred to a separate implementation phase.
- No EV charging or device-control functionality is included.
