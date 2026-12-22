# Development status

## 0.3.0 — sensor data processing foundation

Implemented and committed:
- Home Assistant custom integration with config flow and dedicated sidebar panel.
- Versioned persistent storage initialized per config entry.
- A 30-second coordinator reads the six configured source sensors.
- Power values are normalized to W (source units W or kW).
- Energy values are normalized to kWh (source units Wh or kWh).
- Invalid, unavailable, and unsupported-unit values are identified explicitly.
- Normalized read-only Home Assistant sensor entities are exposed with data-quality attributes.
- No device-control services, switch actions, charging logic, or EVCC dependency.

## Not implemented yet

- Energy direction/sign conventions and a verified live energy-flow calculation.
- Daily/monthly/yearly aggregation and backfill after downtime.
- Tariff schedule editor, invoice entry, and feed-in remuneration history.
- Historical charts and customizable dashboard layouts.
- Energy management or device control.

## Validation status

Source changes are committed to GitHub. They have **not yet been installed or run on the user's Home Assistant instance**. No claim of runtime compatibility or stable operation is made yet.

The next development steps are automated static validation, unit tests for the conversion and accounting rules, then a controlled HACS installation test. Installation must not require changes to Proxmox, the Home Assistant operating system, or the base HA configuration.
