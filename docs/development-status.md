# Development status

## 0.9.6b1 — unified energy accounting implementation

Implemented on branch `feature/unified-energy-accounting`:
- Canonical schema for versioned `EnergySource` assignments, assets, energy intervals, tariff versions, immutable financial valuations, generic consumers and allocations.
- Additive migration of existing daily totals, cost intervals and tariff history; legacy records are preserved and are no longer duplicated by new accounting writes.
- Grid baselines are keyed by physical entity and source version. Changing a sensor cannot create a false cumulative-meter delta.
- Measured PV/grid energy intervals; household consumption and battery charge/discharge are integrated from power samples with a five-minute maximum interpolation gap.
- Effective-dated tariff versions, including live HA price-sensor changes. An interval crossing a tariff-version boundary is split at the exact effective timestamp.
- Actual grid costs, feed-in revenue and estimated avoided grid costs are stored separately.
- PV self-consumption is reported only when aligned PV and export meter intervals are available; missing alignment is flagged rather than silently treated as zero.
- Daily energy and financial aggregates, immutable completed-month/year snapshots, invoice-period snapshots and an authenticated date-range report endpoint.
- Pluggable history-provider contract. Home Assistant Store is the current backend; an InfluxDB 1.x adapter is not connected in this release.
- Excel backup includes the canonical model and preserved legacy data.
- No EV, wallbox, charge-session or device-control functionality is included.

Validation is pending on the feature branch. Source changes have not been installed or run on the user's Proxmox/Home Assistant VM.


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
- Dependency-free XLSX workbook generator with separate sheets for export information, daily totals, cumulative meter baselines, tariff history, feed-in remuneration history, and invoices.
- Authenticated Home Assistant download endpoint and an Excel backup button in the sidebar panel.
- Export tests verify workbook ZIP integrity, sheet names, stored values, and clear messages for empty data sections.
- GitHub Actions runs the unit tests and Home Assistant integration validation.

The authenticated download exports the current persistent data as a multi-sheet XLSX file. It includes the meter baselines required to continue cumulative-meter accounting after restoring the stored state manually. A dedicated in-Home-Assistant import/restore function is not implemented yet. Daily totals are now populated from cumulative meter increments. When a sample interval crosses midnight, the increment is assigned to the date of the current sample and explicitly flagged because the exact split cannot be inferred from the two readings.

## Remaining work / deliberate exclusions

- InfluxDB 1.x adapter and historical backfill are not connected yet; the provider boundary is implemented so this can be added without changing accounting semantics.
- Recorder-based downtime backfill is not implemented. Energy consumption during a full HA outage cannot be reconstructed from cumulative baselines alone.
- Directly metered household-consumption sensor selection is not added yet; current household consumption is estimated from PV, grid and battery power.
- EV charging, wallbox sessions, charging controls and device automation are deliberately excluded until the canonical model has been validated with PV, grid and battery data.

## Validation status

Source changes are committed to GitHub. They have **not yet been installed or run on the user's Home Assistant instance**. No claim of runtime compatibility or stable operation is made yet.

The intended installation channel is the built-in Home Assistant Marketplace. Marketplace distribution requires a public GitHub repository; this repository remains private unless the owner explicitly approves making it public. Installation must not require changes to Proxmox, the Home Assistant operating system, or the base HA configuration.


## 0.4.0 accounting implementation in progress

- Persistent baselines are stored independently for PV production, grid import, and grid export.
- Daily totals are accumulated from differences between consecutive cumulative readings.
- First valid readings establish baselines only; they are not counted as new consumption.
- Invalid/unavailable readings do not overwrite a valid baseline.
- Meter decreases are counted as a reset event and marked in the day's quality flags. The lost portion of a non-zero reset cannot be recovered.
- A reading interval spanning midnight is flagged; its entire increment is assigned to the date of the latest reading to avoid inventing an exact split.
- Automated tests for baseline creation, accumulation, invalid readings, reset handling, and midnight-boundary flags are included.
