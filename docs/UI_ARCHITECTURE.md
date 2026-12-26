# Energy Manager UI architecture

The panel uses one persistent navigation shell and five views (overview, energy analysis, tariffs, costs, settings). Home Assistant custom elements remain native. No new runtime package or CDN is required.

- `www/styles.mjs`: common theme tokens, semantic colors, responsive grids, cards, fields, tables, charts and navigation. Container queries respond to the panel width rather than the whole browser.
- `www/ui.mjs`: escaped, reusable navigation, section and metric primitives, price/time formatting. Extend the route definitions here and the controller in `panel.js`.
- `www/timeline.mjs`: reusable measured-time timeline, independent numeric series and optional interval tracks. Each track uses the same absolute x-axis, so future charging programs can supply their own time intervals with no changes to price rendering. It does not choose or execute charging windows.
- `panel.js`: view/controller, authenticated API requests, existing recorder/statistics and billing visualization. HA updates refresh visible live values, not the navigation or settings form. Historics load on demand; a configuration draft is separate from the saved model and is only committed by Save. The period filter changes immediately in memory; its selection is persisted with the next settings save.

## Forecast API

`GET /api/ha_energy_manager/tariff_forecast` requires existing HA authentication and returns `start`, `end`, `time_zone`, `current` (import/feed_in), and `lanes` (import/feed_in arrays). Each segment has UTC ISO start/end (half-open), and `tariff: {id,name,price_eur_kwh,source}`. Segments cover exactly 48 elapsed hours, including across daylight saving transitions. It uses saved tariff rules, calls the existing `resolve_price`, and does not write history or change any device.

Tariff zone ending rules retain the original inclusive HH:MM semantics (e.g. 06:00 includes the minute until 06:01). Unknown future HA sensor fallback prices are null, not zero or estimates. A configured fallback is used only for the current reading when the sensor is unavailable. The UI displays known scheduled sections separately from unknown values. Future charge planning must treat unknown prices as unknown and must independently validate any schedule.

The timeline adapter consumes this contract and is not tied to HA sensor state. The generic `timelineMarkup` takes time bounds, timezone, series of segments, display unit/formatter and optional tracks. Tracks are presentation-only. Add new functions in modules without duplicating style or tariff evaluation.

## Checks

`python -m unittest discover -s tests -v` checks accounting and tariff schedules. `node --test tests/frontend/components.test.mjs` checks the UI primitives. The CI Chromium smoke test checks all pages at widths 1280, 768, 390 and 320 px with mocked HA API, sensor states and native picker. It is not a substitute for live Home Assistant theme and native-picker tests.

## Optional UI Core

See [UI Core integration and rollout](UI_CORE_INTEGRATION.md). The central log view is isolated from the product shell; complex charts and forms are not replaced until the shared APIs preserve their capabilities.
