# 0.9.8b1 – EV foundation (read-only)

No services are called, no new HA entities are produced, no charging sessions are collected.
Configure vehicles and charge points under Einstellungen / E-Auto. A vehicle needs a SoC sensor; a point needs a W power sensor. Enter actual rated values (in particular phase capability, capacity, current and power); no automatic device limits are guessed. Each binding is a typed reference to an existing HA entity. For enum/status values, map canonical states to the exact HA state/option, including automatic phase choice. For a switch only two modes can be represented. Measured phases and selected phase mode are separate. A HA report timestamp is not necessarily a device/API sample timestamp.

The EV configuration lives in app_config.ev, participates in the existing atomic Store and XLSX backup, and adds versioned assets/meter source definitions and EV consumer identities to the existing model without accounting for any new energy yet. Deactivation/assignment changes do not erase ledger records. ChargingSession and ChargingSegment are future model contracts, not collectors.

The seven mirrored normalized measurement entities are no longer created. The calculated household-power entity, eight daily energy metrics, five daily cost metrics, and integration status retain their existing unique IDs. The coordinator has a persistent listener even when all public entities are disabled. Original recorder statistics are unchanged; no historical rows or registry entries are deleted automatically. Existing unavailable legacy registry entries may be manually removed after checking external automations, templates, dashboards and energy settings. Source selections need to refer to original HA entities. The code review cannot see configuration on a live installation.

No concurrent control with EVCC is introduced; all associated controls are metadata only. External database work and historical storage refactoring remain separate.
