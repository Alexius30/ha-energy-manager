# Changelog

## 0.2.0 - 2026-12-22

- Added the dedicated Energiemanagement sidebar panel.
- Added a responsive first dashboard shell with live Home Assistant sensor values.
- Served the panel JavaScript directly from the integration.
- Preserved configured sensor selections as defaults in the options flow.
- Declared the integration as a single-config-entry calculated integration.
- Added GitHub Actions checks for Python compilation, JSON resources, and Home Assistant validation.

## 0.1.0 - 2026-12-22

- Initial custom integration foundation.
- UI-based config flow for selecting energy and power sensors.
- Persistent versioned storage initialized per config entry.
- Integration status sensor.

This is an early development build. It has not yet been installed or runtime-tested on a Home Assistant instance. It does not yet calculate energy totals, tariff costs, or device-control decisions.
