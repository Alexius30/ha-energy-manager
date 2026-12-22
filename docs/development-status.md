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

## 0.4.0 development work — accounting and backup foundations

Implemented and committed:
- Unit normalization moved into a Home Assistant-independent helper module.
- Cumulative meter increment helper distinguishes first baseline, normal increase, invalid reading, and detected reset.
- Reset detection is explicitly flagged; a non-zero reset cannot be reconstructed reliably from two readings alone.
- Unit tests cover W/kW, Wh/kWh, unsupported units, first readings, normal increments, resets, and invalid values.
- Dependency-free XLSX workbook generator with separate sheets for export information, daily totals, tariff history, feed-in remuneration history, and invoices.
- Authenticated Home Assistant download endpoint and an Excel backup button in the sidebar panel.
- Export tests verify workbook ZIP integrity, sheet names, stored values, and clear messages for empty data sections.
- GitHub Actions runs the unit tests and Home Assistant integration validation.

The download currently exports the data already present in persistent storage. The accounting pipeline does not yet populate daily totals, so those sheets will remain empty until persistent meter aggregation is implemented.

## Not implemented yet

- Persistent cumulative-meter processing and daily/monthly/yearly aggregation.
- Downtime backfill and explicit estimation flags.
- Tariff schedule editor, invoice entry, and feed-in remuneration history UI.
- Historical charts and customizable dashboard layouts.
- Energy management or device control.

## Validation status

Source changes are committed to GitHub. They have **not yet been installed or run on the user's Home Assistant instance**. No claim of runtime compatibility or stable operation is made yet.

The intended installation channel is the built-in Home Assistant Marketplace. Marketplace distribution requires a public GitHub repository; this repository remains private unless the owner explicitly approves making it public. Installation must not require changes to Proxmox, the Home Assistant operating system, or the base HA configuration.
