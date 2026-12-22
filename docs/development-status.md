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

## 0.4.0 development work — accounting helpers

Implemented and committed:
- Unit normalization moved into a Home Assistant-independent helper module.
- Cumulative meter increment helper distinguishes first baseline, normal increase, invalid reading, and detected reset.
- Reset detection is explicitly flagged; a non-zero reset cannot be reconstructed reliably from two readings alone.
- Unit tests cover W/kW, Wh/kWh, unsupported units, first readings, normal increments, resets, and invalid values.
- GitHub Actions now runs the accounting unit tests as part of validation.

This is tested helper logic only. It is not yet connected to persistent daily accounting; no historical consumption totals are calculated from it yet.

## Not implemented yet

- Energy direction/sign conventions and a verified live energy-flow calculation.
- Daily/monthly/yearly aggregation and backfill after downtime.
- Tariff schedule editor, invoice entry, and feed-in remuneration history.
- Historical charts and customizable dashboard layouts.
- Energy management or device control.

## Validation status

Source changes are committed to GitHub. They have **not yet been installed or run on the user's Home Assistant instance**. No claim of runtime compatibility or stable operation is made yet.

The next development steps are:
1. Unit tests for unit conversion, meter resets, and energy accounting.
2. Robust cumulative-meter processing with persistent daily totals and clearly defined handling of downtime.
3. Tariff and feed-in remuneration history, invoice entry, and historical calculations.
4. Dashboard expansion with live energy flow and historical views.
5. A controlled runtime test after the integration has passed the automated checks.

The intended installation channel is the built-in Home Assistant Marketplace. Marketplace distribution requires a public GitHub repository; this repository remains private unless the owner explicitly approves making it public. Installation must not require changes to Proxmox, the Home Assistant operating system, or the base HA configuration.
