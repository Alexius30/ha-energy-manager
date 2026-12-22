# Development status

## 0.1.0 — integration foundation

Repository structure now contains a first custom integration at `custom_components/ha_energy_manager`.

Implemented in this development step:
- Home Assistant config flow with optional selectors for PV, grid, and home power/energy sensors.
- A basic integration status sensor and device entry.
- A versioned Home Assistant storage file initialized per config entry.
- German and English translation resources.
- HACS repository metadata.

Not implemented yet:
- Reading and validating selected sensor states.
- Power-flow calculations and energy aggregation.
- Tariff schedule editor, invoice entry, and feed-in remuneration history.
- Dedicated frontend panel and dashboard.
- Energy management or device control.

## Validation status

The files have been committed to GitHub, but this increment has **not yet been installed or tested on the user's Home Assistant instance**. Treat it as an early development scaffold, not as a stable release. The next development task is static validation and a test installation on a backup/test Home Assistant instance before live use.
