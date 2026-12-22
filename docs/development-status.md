# Development status

## 0.2.0 — dedicated sidebar panel

Implemented and committed:
- Home Assistant custom integration scaffold with config flow.
- Optional selectors for PV, grid, and home power/energy sensors.
- Versioned Home Assistant storage file initialized per config entry.
- Basic integration status sensor and device entry.
- German and English translation resources.
- HACS metadata.
- Dedicated **Energiemanagement** sidebar panel registered by the integration.
- Responsive first panel shell displaying the configured sensor states directly from Home Assistant.
- Static frontend file served from the integration directory; no manual YAML panel configuration is required.
- Existing sensor selections are used as defaults in the options flow.

## Not implemented yet

- Validation of sensor units, signs, availability, and cumulative energy behavior.
- Calculated energy flow and robust daily/monthly/yearly aggregation.
- Tariff schedule editor, invoice entry, and feed-in remuneration history.
- Historical charts and customizable dashboard layouts.
- Energy management or device control.

## Validation status

The source changes are committed to GitHub. They have **not yet been installed or run on the user's Home Assistant instance**. No claim of runtime compatibility or stable operation is made yet.

The next development step is automated static validation (Python syntax, JSON resources, and Home Assistant integration checks), followed by a controlled installation test. Do not install this development version on the live Home Assistant instance until that validation and a backup/rollback procedure are ready.
