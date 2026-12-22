# HA Energy Manager — Version 1 Blueprint

**Status:** Initial blueprint for discussion and implementation planning  
**Target:** Home Assistant VM on Proxmox  
**Language/UI:** German-first user interface  
**Independence:** No evcc dependency

## 1. Product principle

Build a Home Assistant custom integration with a dedicated frontend panel. The integration owns configuration, calculations, and persistent historical records; Home Assistant supplies live entity states and remains responsible for executing service calls. The system should recover cleanly after HA restarts and should not rely on long-running user automations for its core calculations.

The user should be able to configure entities, tariffs, and dashboard views through graphical forms wherever practical. YAML editing should not be required for normal setup.

## 2. Version 1 scope: monitoring and reliable data

### Included
- Integration setup and options flow.
- UI-based mapping of user-selected HA entities (PV power/energy, grid import/export, house consumption, battery charge/discharge and state of charge; optional EV/charger entities).
- Current values and a live energy-flow visualization, with clear indication when a source is missing or unavailable.
- Historical charts and totals for day, month, and year.
- Persistent storage for imported readings, calculated aggregates, tariff periods, monthly bill records, and feed-in remuneration.
- Configurable tariff schedule using local time and weekday/weekend rules.
- Monthly/yearly cost and feed-in reports.
- Diagnostics, clear data status, and a documented backup/export path.

### Not included in first monitoring MVP
- Automatic EV charging decisions or charger control.
- Weather/PV forecasting.
- Battery optimization or dynamic price market integration.
- Complex user-defined automation scripting.

These can be added after sensor ingestion, accounting, and dashboard behavior are validated.

## 3. Tariffs and accounting

Initial known schedule to support as a configurable default:
- Standard tariff: Monday–Friday, 06:00–20:00.
- Reduced tariff: all remaining hours, including weekends.
- Time zone: Home Assistant's configured local time zone.

The schedule and prices must be editable. Every price change must have an effective date/time and be stored historically. Calculations for a past month must use the tariff versions valid at that time, never today's price.

For monthly actual-cost reporting, allow entry of:
- Invoice period / month.
- Total final invoice amount including taxes, network charges, and other fees.
- Metered kWh for that period (or the relevant billing quantity).
- Optional day/night kWh and bill breakdown where available.

The invoice total divided by billed kWh provides an actual average effective cost per kWh. This actual average is suitable for overall cost reporting but does **not** by itself accurately allocate costs between day and reduced tariff periods. The UI must label estimated allocations clearly and must not present them as exact.

Feed-in remuneration is also period-specific and may change month to month. Store each period's rate and actual credited amount if available.

## 4. Data and persistence

- Use Home Assistant's supported integration storage mechanisms for configuration and small structured state, and a dedicated durable database approach for time-series/history only after compatibility and performance are assessed.
- Do not depend on recorder history being retained forever.
- Keep raw samples or appropriately aggregated data with timestamps, source entity, units, and quality/availability flags.
- Store calculated daily/monthly/yearly aggregates in a way that can be recalculated from retained source data.
- Include schema versioning and migration strategy before a public/stable release.
- Never silently delete historical data on configuration changes or upgrades.

## 5. Proposed architecture

- **Custom integration (Python):** setup, entity selection/config, HA state ingestion, calculation engine, tariff schedule, persistent data access, service/API endpoints, diagnostics.
- **Frontend panel (TypeScript/JavaScript):** live energy flow, charts, settings pages, tariff and invoice forms, management pages in future versions.
- **Storage layer:** structured records and time-series/aggregates with explicit timestamps and schema version.
- **HA interaction layer:** read configured entities and call HA services for future controls; validate availability and provide a safe manual stop/override.

Exact framework and database choice will be finalized after checking current HA frontend/integration conventions and the target HA version.

## 6. Dashboard navigation proposal

1. **Übersicht** — live flow, PV, grid, home load, battery, optional EV; current day totals.
2. **Energie** — daily/monthly/yearly graphs and source breakdown.
3. **Kosten** — tariff schedule, effective price history, invoice entries, cost trends.
4. **Einspeisung** — exported energy and month-specific remuneration.
5. **Geräte & Sensoren** — entity mapping, units, availability and validation.
6. **Einstellungen** — data retention, display preferences, export/backup.
7. **Energiemanagement** — reserved for later phase; initially clearly marked as not yet active.

Navigation and cards should be configurable over time; do not lock the user into one fixed dashboard layout.

## 7. Safety and reliability

- Monitoring works even when optional devices/entities are unavailable.
- No charger, inverter, or battery commands in the first MVP.
- Future control actions require explicit configuration, clear status, and manual override.
- Use HA services rather than direct device protocols wherever suitable.
- Detect stale/unavailable sensor data and avoid using it in control decisions.
- Provide logs/diagnostics and clear errors rather than silently falling back to zero.

## 8. Acceptance criteria for the first MVP

- Integration can be installed and removed using documented steps.
- Configured entities are selected through the UI and validated for expected units/state types.
- Live dashboard values update and display unavailable data honestly.
- Historical data survives HA restart and integration reload.
- Tariff changes affect only their effective period; prior monthly reports remain unchanged.
- User can enter a monthly invoice and feed-in rate/amount through the UI.
- Day/month/year summaries are consistent with stored readings and clearly distinguish measured vs estimated values.
- No EV charging or other physical control is triggered by the monitoring MVP.

## 9. Development workflow

Develop in small installable increments. Each increment should include code, automated checks where feasible, a changelog, and exact installation/test instructions. Test in a separate or backed-up HA environment before treating it as stable. GitHub is the versioned source of truth; do not ask the user to manually write code.
