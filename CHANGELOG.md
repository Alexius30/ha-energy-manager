## 0.9.8b19

- Für die neue Checkbox „Bei HA-Neustart Ladevorgang weiterlaufen lassen“ UI Core 0.1.0b18 installieren. Standardmäßig bleibt sie aus. Bei normalem Herunterfahren oder Neuladen der Integration wird eine eigene Ladung weiterhin beendet.
- Beim geplanten HA-Neustart bleibt eine bestätigte eigene Ladung mit gültigem go-e-Sitzungszähler und erfolgreich gesicherter Sitzung freigegeben. HA überwacht während des Ausfalls weder SoC und Tarif noch PV und Strom. Für PV-Regeln und zwingende Abschaltgrenzen ausgeschaltet lassen. Die Option begrenzt die Dauer des unbeaufsichtigten Ladens nicht.
- Die Prüfung beginnt nach dem HA-Start im Hintergrund. Bei plausibler Fortsetzung innerhalb von zehn Minuten übernimmt die Regel ohne erneuten Start. Zähler und Gerätezustand sind Indizien, keine eindeutige Transaktions-ID. Bei unklarer Zuordnung oder längerem Ausfall die Wallbox direkt prüfen und bei Bedarf manuell stoppen.
- Zeitfenster ohne Endzeit berücksichtigen zusammenhängende günstige Zeiträume über mehrere Tage. Weiterhin gilt die aktuelle Preisgrenze. Unbekannte künftige Sensorpreise sind keine Zusage. Die Modellrechnung berücksichtigt den Energiebedarf und die jeweiligen Teilpreise.
- Gemeinsame Tests für Kalendergrenzen, Neustart mit und ohne Freigabe, veränderte Zähler, Ladeziel und Tarifende. Bei gleichem Sollwert ist eine unterbrechungsfreie Übernahme durch eine nachrangige Regel möglich.

## 0.9.8b18

- Nachtfenster und Folgeprüfungen berücksichtigen Tageswechsel, Tarifwechsel und Zeitumstellung. Ein explizites Regelende ist exklusiv. Tarifprofile behalten ihre letzte volle Minute. Für ein Ende um 06:00 Uhr daher 05:59 als letzte Tarifminute oder 06:00 als Regelende wählen.
- Bei identischen bestätigten Einstellungen kann eine andere Regel ohne Schalten übernehmen. Ein nicht einsatzbereiter Nachfolger entzieht der laufenden Regel keine Hardwarefreigabe.
- PV-Stromvorgaben können bei bestätigter eigener Ladung in beide Richtungen angepasst werden. Phasenwechsel bleiben gesperrt, bis der Stromfluss beendet ist.
- Pausen merken sich Regel bzw. Ladepunkt. Bei unklarer Freigabe nach einem Neustart bleibt die Wallbox unangetastet. Alte Fensterpausen ohne Regelzuordnung bitte manuell entsperren.
- Live-Prüfung ohne Tarifvorschau. Gemeinsames Prüftool mit zusätzlichen Zeit-, Pausen-, Folge- und PV-Abläufen. Keine Änderung der Preisabrechnung.

## 0.9.8b14

- Optionales UI-Core-Logcenter (API v1 ab Core 0.1.0b4, getestet im CI-Vertrag gegen b5); lokales Protokoll und Ladehistorie bleiben eigenständig.
- Registrierte Systemfehler und Auflösungen werden ohne private Details zentral gemeldet.
- Isolierte UI-Einbindung mit Rückfall bei fehlendem bzw. inkompatiblem Core; keine zusätzlichen Sensoren oder Änderungen an der Lade-/Abrechnungslogik.
- Release-Schutz für Main und erfolgreiche Validierung; UI-Core-Browservertrag ergänzt.

## 0.9.8b13

- Hardwarefreigabe vom Start getrennt, manuelle Programme und Konfliktdialog bei laufender oder bevorstehender Ladung ergänzt.
- Wartende Regeln geben den Ladepunkt frei. Bestehende technische Freigaben werden bei übereinstimmender Konfiguration übernommen.

## 0.9.8b12

- Renault-Start in Freigabe und Simulation, getrennte Phasentoleranzen mit zeitlicher Überwachung, konfigurierbare Protokollschwelle und gemeinsame Planung für überwachte Tests.

## 0.9.8b11

- Renault-Startaktion am zugeordneten Fahrzeug, zwei überwachte Versuche nach Wallboxfreigabe. Renault-Regeln vor Betrieb neu prüfen.
- Einstellbare Messschwellen und Zeitlimits, Restzeitprognose, dynamische Wallboxgrenzen.
- Gemeinsame Ladevorschau, kompakte Diagrammfilter und feste Fahrzeugzuordnung in der Historie.

## 0.9.8b9

- Panel communication via HA WebSocket, shared interactive tariff and history charts.
- Supervised go-e commissioning with separate test and release, session-only overrides.
- Experimental. No automatic reactivation after restart. Check charger locally if communication fails.

## 0.9.8b8

- Central API authentication stop and explicit reconnect, reduced requests. EV state reads use the existing HA WebSocket connection instead of the former REST endpoint implicated in IP bans.
- Shared hardware setpoint limits with installation limits, simulation and read-only action trace. The rounded 11 kW three-phase nameplate permits 16 A (11.04 kW at 230 V), while current limits and actual PV budgets remain strict.
- Interactive tariff planning axes, energy/power flows and compact consumption charts.
- Hardware control remains locked; no new HA sensors.

## 0.9.8b7

- Frei kombinierbare Tarifzonen, Preisgrenze, Zeitgrenzen, PV-Hysterese und Folgeregel-Vorschau.
- Gemeinsame 48-Stunden-Ladeplanung und optionale HA-Buttons/Schalter zur Vorschau-Aktivierung.
- Migration vorhandener Entwürfe; keine zusätzlichen Sensoren oder Hardware-Steuerung.

## 0.9.8b6

- EV capabilities and event-driven internal snapshot; unchanged HA values stay valid, explicit unknown/unavailable remain distinct.
- go-e Gemini/Renault entity discovery tested with anonymized representative real entity naming; Wh/kWh counters, actual phase currents only (0.5 A on / 0.2 A off hysteresis), raw status options, optional diagnostics, HA actuator limits.
- Simplified vehicle configuration and migration archive for obsolete bindings; manual battery capacity, existing data and rules preserved.
- Fix rule editor save with HA scoped custom-element registry; recover from failed saves without locking preview or close.
- No new HA entities, control actions or history collection; live activation remains locked.

## 0.9.8b5

- Save incomplete inactive charging rules; unique priorities with automatic free allocation and migration of legacy duplicates.
- Condition-specific previews, immediate charging without irrelevant charts, actionable readiness checks and improved go-e/Renault entity guidance.
- No new HA sensors or live actuator commands.

## 0.9.8b4

- Central inactive charging rules with atomic revisioned storage, composable time/price/PV/SoC conditions, 48-hour preview and configuration checks.
- Improved EV binding categories and live reading labels. Live activation remains locked pending hardware safety tests; no new HA entities or service calls.

## 0.9.8b3

- Save incomplete EV configurations, separate readiness from storage, restore unsaved session drafts after refresh.
- Shared device selection for EVs, charging points, PV, grid, battery and price entities, with multi-device support, preselected review, metadata and scoped pickers.
- Compact status mapping and central configuration/program prerequisite checks (read-only).

## 0.9.8b2

- Device registry selection with individually confirmed, exact-unit entity suggestions; preserves existing assignments and supports textual phase options.
- Shared EV battery protection settings and tested read-only power-budget contract with household priority and bounded buffering. No active charging, new sensors or history capture.

## 0.9.8b1

- Read-only EV vehicle and charge point setup, typed HA entity bindings and flexible phase modes.
- New Laden and E-Auto UI, manual vehicle assignment, future session contracts and XLSX configuration export.
- Retire seven mirrored sensors; preserve 15 existing calculated/status entities and independent accounting updates.

# Changelog

## 0.9.7b1 — 2026-12-23 (Beta)

- Unified theme-aware navigation and responsive design system for overview, energy analysis, tariffs, costs and settings.
- Separate settings sections with draft editing, exact sensor-unit filtering, live readings and Excel export.
- Add read-only 48-hour tariff API using existing tariff resolution, DST-safe interval timestamps and unknown future sensor prices. Reusable timeline supports future independent planning tracks.
- Lazy history loading, filtered tariff history, invoice comparison via existing API and targeted live updates.
- No changes to accounting, storage schema or device control. Browser smoke test uses simulated HA inputs; live HA verification remains required.

## 0.9.6b2 — 2026-12-23 (Beta)

### Hardened energy accounting and tariff history
- Fixed tariff-version identity so the complete tariff rule and effective timestamp are included, preventing collisions when schedules, validity, source or names change at the same price.
- Fixed live Home Assistant price-entity replacement so the old tariff version is closed and the new entity starts a new effective-dated version.
- Preserve validated effective tariff timestamps and reject invalid ranges or incompatible timezone-aware/naive interval boundaries with explicit validation errors.
- Report flow coverage now compares available data against every calendar day in the requested period, including days with no readings; coverage ratios retain precision.
- Require every configured PV meter to have a valid delta over the same export interval before reporting combined PV self-consumption.
- Battery flow observations only mark the actually observed charge/discharge direction; idle samples no longer imply both directions.

### Performance and future database readiness
- Optimize completed-history flush by indexing interval and valuation IDs once rather than repeatedly scanning persisted records.
- Add an injectable history-provider boundary for interval/valuation append and completed-bucket flush operations.
- Extend the history-provider contract with time-range and type-filtered immutable valuation queries, keeping the accounting calculations independent of the storage backend.
- Home Assistant Store remains the active backend. InfluxDB 1.x is not connected in this release.

### Validation
- Add regression coverage for tariff source replacement, tariff identity and effective-time handling, timezone compatibility, incomplete period coverage and history-provider interchangeability/querying.
- Automated CI validation is tracked in GitHub Actions. Live Home Assistant VM verification, DST/long-gap real sensor tests, restore/migration testing and final storage-retention review are still required before production billing reliance.

### Scope
- Still read-only for source sensors/devices; no EV/wallbox, charger control or consumer automation.
- This beta prepares the storage interface for a future DB adapter; it does not include that adapter.

## 0.9.6b1 — 2026-12-23 (Beta)

### Added
- Introduced a canonical, Home Assistant-independent energy schema for versioned sources, assets, energy intervals, immutable valuations, generic consumers and allocations.
- Added safe additive migration from legacy daily totals and cost intervals without double-counting or deleting the old records.
- Added effective-dated tariff versions, including live Home Assistant price-sensor changes, and exact interval splitting at tariff-version boundaries.
- Added canonical measured PV/grid meter intervals and estimated household/battery energy intervals using trapezoidal power integration with a five-minute gap limit.
- Buffered high-frequency samples into compact five-minute immutable history intervals while updating daily rollups at sample cadence.
- Versioned sensor-to-source assignments and reset their baselines when the underlying entity changes.
- Separated actual grid-import costs, feed-in revenue and estimated avoided grid costs from PV self-consumption.
- Added daily energy/financial rollups, frozen monthly/yearly snapshots, invoice-period snapshots and an authenticated date-range report API.
- Added a pluggable history-provider contract. Home Assistant Store is the active provider; the InfluxDB 1.x adapter remains a separate future integration behind the contract.
- Expanded Excel backups with canonical records and preserved legacy accounting data.

### Changed
- New monetary accounting is written only to canonical energy valuations; the legacy cost ledger is retained for migration and audit but is no longer actively duplicated.
- Grid meter baselines are keyed by entity, and source assignments are versioned, preventing false deltas when sensors are replaced.
- History view now displays energy consumption, PV self-consumption, import costs, feed-in revenue, avoided costs and net energy costs.
- No EV, wallbox, charging session, charging control or consumer automation has been added.

### Accuracy
- Direct cumulative meter deltas are marked measured; time-weighted tariff allocation and power-integrated flows are explicitly estimated.
- Daily reports distinguish observed zero readings from unavailable sources and omit unobserved flows rather than presenting them as zero.
- PV self-consumption is shown only when the PV/export meter intervals align; otherwise the report marks the value incomplete.
- Completed months and years are snapshotted once. Later tariff edits do not rewrite previous valuations.

## 0.9.5b2 — 2026-12-22 (Beta)

### Fixed
- Fixed a JavaScript syntax error in the settings navigation click handler that blocked panel initialization and caused CI to fail.
- Initialized the active settings subsection and removed the malformed escaped newline from the event wiring.

### Release process
- Beta releases are published automatically only after the integration validation workflow succeeds on `main`.
- Stable releases are not created automatically and require explicit authorization.

## 0.9.5b1 — 2026-12-22 (Beta)

### Added
- Graphical tariff-zone editor in the price-management panel instead of raw JSON editing.
- Tariff zones can define name, import/feed-in direction, €/kWh price, time window, weekdays, validity dates and enabled status.
- Authenticated price-history endpoint and panel table showing recorded tariff changes and price snapshots.

### Changed
- Removed the separate monthly base-fee field. The configured grid-import total price per kWh is treated as inclusive of fixed charges; no additional monthly fee is added to calculated costs.

### Notes
- Beta release for early testing. Verify tariff profile behavior and historical price tracking in a live Home Assistant instance before relying on it for billing.
- Normal tariff edits do not rewrite previously recorded costs. Invoice reconciliation remains a separate adjustment workflow and does not silently alter historical tariff records.

## 0.9.4 — 2026-12-22

### Fixed
- Overnight tariff windows now apply the weekday and validity date of the day on which the tariff window starts, including after midnight.
- Daily import costs and feed-in revenue are allocated from the individual tariff calculation segments instead of spreading interval totals uniformly across calendar days.
- Invoice reconciliation rejects non-numeric, negative, NaN, and infinite amounts.

### Improved
- Added regression tests for overnight weekday/date boundaries, midnight segmentation, and accurate daily cost allocation across different tariffs.
- CI tests can import the pure tariff and cost helpers without initializing Home Assistant, so they run in the lightweight unit-test environment.

### Accuracy note
- Cumulative meter deltas crossing tariff changes remain time-weighted estimates, not exact interval metering. Cost records are flagged `estimated_time_weighted`.

## 0.9.3 — 2026-12-22

### Added
- Settings navigation groups Sensorverwaltung, Preisverwaltung, and Sonstiges.
- Universal tariff profile validation and editable JSON profile configuration (import/feed-in, price, weekdays, time windows, validity dates, enabled flag).
- Optional live Home Assistant price entity (€/kWh) used as the manual base-price fallback.
- Effective average import price sensor includes a pro-rata daily share of the monthly base fee.
- Pure tariff engine supports overnight windows, profile precedence, validity filtering, and time-weighted cost segmentation.
- Coordinator now writes independent cumulative-meter cost/revenue intervals to the durable ledger, including daily totals split over date boundaries.
- New daily sensors for grid import costs, feed-in revenue, net energy cost, and effective average import price.
- Invoice reconciliation API stores actual-versus-calculated invoice differences and calculation details without rewriting past interval data; fixed monthly fees are prorated over the invoice period.
- Store schema extended with cost intervals and daily cost totals, with validation for existing data.
- Added tariff and cost-storage unit tests.

### Accuracy note
- Cumulative meter deltas crossing a tariff change are time-weighted estimates, not exact interval metering. Cost records are flagged `estimated_time_weighted`.

## 0.9.2 — 2026-12-22

### Added
- Split Energy Manager settings into Sensorverwaltung, Preisverwaltung, and Sonstiges sections.
- Added persistent price configuration for manual pricing, an optional Home Assistant price sensor, total grid-import price per kWh, feed-in remuneration, and monthly base fee.
- Validate price source and numeric price fields server-side; price sensor must report €/kWh.
- Added initial price-management requirements and implementation roadmap in `docs/PRICE_MANAGEMENT.md`.

### Notes
- This is the first settings/configuration step only. Time-based tariff schedules, interval cost accounting, cost sensors, and invoice reconciliation are not yet implemented.

## 0.9.1 — 2026-12-22

### Fixed
- Corrected GitHub Actions release workflow expressions and Bash argument expansion so Marketplace releases publish reliably.
- Added regression checks against escaped GitHub expressions and shell array expansion in the release workflow.
- Prevented the same sensor entity from being assigned to multiple roles, which could double-count energy or power.
- Updated the integration status sensor version metadata to match the integration release.

### Improved
- Release automation now publishes the exact manifest version as a GitHub release tag for HACS / Marketplace.

## 0.9.0 — 2026-12-22

### Improved
- Replaced automatic theme inheritance with an explicit theme selector listing Home Assistant themes, including custom themes; selection applies only to the Energy Manager.
- Moved sensor and PV configuration to a dedicated management page with live sensor values and availability indicators.
- Improved statistics legends with exact date range, units, entity IDs and per-series totals; chart bars and points expose exact timestamps and values on hover.
- Added energy-flow distribution and derived PV self-consumption / solar-coverage indicators alongside energy and power charts.
- Fixed Recorder timestamp parsing for ISO date-time values.

## 0.8.0 — 2026-12-22

### Added
- Home Assistant theme inheritance: the panel now uses the active HA theme and its CSS variables, including custom themes.
- Home Assistant's native searchable entity picker for all sensor assignments, filtered by exact unit (W, kWh, %).
- Recorder statistics charts for energy counters and live-power sensors, using Home Assistant short-term and long-term statistics.
- Transactional, serialized storage writes; changed meter totals are persisted immediately instead of relying on a delayed save.
- Storage integrity checks that stop setup instead of overwriting malformed or newer stored data.
- A separate persistent snapshot of all existing user data before each integration-version upgrade; normal restarts do not overwrite that snapshot.

### Changed
- Removed the custom sensor-list endpoint and hand-built sensor dropdowns in favor of Home Assistant's own entity picker.
- Removed the independent color-scheme selector; the dashboard now follows the active Home Assistant theme automatically.
- Failed initial panel loading no longer triggers repeated API requests on every Home Assistant state update; retry is user-initiated.

### Preserved
- Existing 0.7.0 settings and daily records remain in the same Home Assistant Store key and storage version.
- Existing 0.6.0 configuration migration remains in place.
- InfluxDB 1.x remains deferred to a separate phase.

### Notes
- Statistics charts require source entities to have valid Home Assistant Recorder statistics. Sensors excluded from Recorder or lacking a supported state class cannot provide historical chart data.
- The current daily accounting table remains available alongside Recorder-backed charts.

## 0.7.0 — 2026-12-22

### Added
- In-panel management for named PV plants and their individual power and energy sensors.
- In-panel assignment for grid power, import/export counters, battery power and state of charge.
- Exact-unit filtering and server-side validation for W, kWh and % entities.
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
