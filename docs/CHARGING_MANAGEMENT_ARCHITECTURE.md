# Charging management architecture

**Target:** build a safe, modular charging-rule system on top of the existing EV device configuration.  
**Current baseline:** 0.9.8b3. Device discovery, typed entity bindings, tariff forecast, configuration checks and the read-only EV overview already exist. No charging actuator or rule scheduler exists yet.

## 1. Design boundaries

Keep four independent layers:

1. **Device capability and configuration** — vehicles, charge points, entity bindings, limits and supported operations.
2. **Readiness and telemetry** — typed live readings, freshness, plausibility, service availability and per-feature readiness.
3. **Rule definition and simulation** — persisted, versioned rule documents; deterministic evaluation; preview and impact estimates. This layer must not call Home Assistant services.
4. **Execution and safety** — the only layer allowed to call HA services. It consumes validated commands from the rule engine and enforces interlocks, rate limits, command verification and fail-safe behavior.

The energy accounting model remains separate. EV energy can later be represented as a consumer/allocation against canonical energy intervals; it must not be added as a second grid-import meter. No changes to historical PV/grid valuations.

## 2. Binding classification

Every binding must expose a stable semantic category:

- `control_required`: actuator required for the selected control profile.
- `measurement_required`: live input required for a selected rule.
- `optional_telemetry`: useful status or diagnostics, but never blocks unrelated rules.
- `optional_control`: supported capability such as phase switching; required only by rules that use it.

Do not infer necessity from the existence of an entity or from a generic `required` flag. Requirements are declared per rule capability.

### Initial charge-point control profile

- **Enable / inhibit charging:** required for rules that need to start/stop charging. Prefer a dedicated switch with explicit on/off semantics. A select control is allowed only with an explicit mapping and verified service support.
- **Set current:** required for variable-current strategies; `number` entity, A, finite min/max/step, with values constrained to the device and HA ranges.
- **Set phase:** optional capability; `select` or supported number/switch mapping. Required only for phase-switching rules.
- **Set power:** optional alternative limit; W. Never issue current and power limits concurrently unless the device profile explicitly defines their precedence.
- **Reset:** diagnostics/manual maintenance only. Never callable by an automatic rule.

### Measurement catalogue

| Role | Expected unit / type | Classification |
|---|---|---|
| Charge-point power | W | required for live verification and session estimation |
| Vehicle connected / charging status | binary or mapped enum | required for safe start/stop decisions; power alone is not a connection signal |
| Grid power | W, configured sign | required for grid-aware PV charging |
| PV power | W | required for PV-surplus charging |
| Battery power / SoC | W / % | optional unless storage protection mode requires them |
| Import price | EUR/kWh | required for tariff-optimised rules |
| Vehicle SoC | % | required for target-SoC rules |
| Battery capacity | kWh | needed for energy-to-SoC estimates; may be a validated vehicle specification |
| Charge-point energy | kWh cumulative or session delta | optional for control; recommended for verified session accounting |
| Current / voltage / active phases | A / V / count | optional diagnostics and phase verification |
| Error / availability | mapped status / boolean | optional telemetry, but any detected fault blocks execution |

Each field must show a short description, expected unit/domain, whether it is required for a named capability, and a live value/quality. Do not overload the current generic `required` property.

## 3. Readiness contract

Readiness is evaluated independently for each capability and charge point:

1. Binding exists, entity is registered and domain is allowed.
2. Unit and device limits are valid; enum mappings exactly match live HA options.
3. Live value is available, finite/plausible and within a role-specific freshness limit.
4. For actuators, the corresponding HA service exists, its schema accepts the intended value, and the post-command state can be verified.
5. No conflicting rule or other integration owns the same actuator.

Statuses: `ready`, `missing`, `stale`, `unavailable`, `invalid`, `unsupported`, `conflict`. Optional telemetry warnings must not downgrade an unrelated capability. A generic “all configured entities are present” result is not sufficient.

## 4. Rule model and lifecycle

A rule is a versioned, declarative document: stable ID, name, charge point, optional vehicle, enabled flag, priority, strategy, conditions, constraints, action policy, creation/update timestamps and last evaluation summary.

Lifecycle:
- `draft`: newly created; always inactive.
- `inactive`: saved but cannot issue commands.
- `active`: explicitly armed after preflight and user confirmation.
- `blocked`: active intent cannot execute because a safety/readiness condition failed.
- `fault`: command or verification failure; execution is inhibited until reviewed.

Never auto-activate a new or copied rule. Editing a safety-critical field, changing the device assignment, changing bindings or losing readiness invalidates the activation approval and returns the rule to inactive/blocked. Persisted active intent after restart must not execute until a fresh startup preflight succeeds. Do not silently resume after an HA restart or a controller fault.

Activation flow:
1. Show a fresh readiness report and exact affected charge point.
2. Show the next 48 hours of expected windows, requested actions and estimated energy/cost impact.
3. Require explicit confirmation for this rule (HA administrator only).
4. Store an activation record bound to the exact rule revision and configuration fingerprint.
5. Re-check the fingerprint and safety gates before every command. Any mismatch invalidates the approval.

Deactivation immediately prevents new commands. It must not silently reset the wallbox or interrupt an ongoing manual charge; any “stop charging on deactivation” behavior must be a separate explicit policy.

## 5. Rule evaluation and execution

The evaluator is pure and deterministic: inputs + timestamp + rule revision -> desired state/reason. It does not import HA service APIs. The executor is the sole service boundary.

- One serialized command queue per physical charge point; no concurrent writers.
- Idempotent commands; do not resend an unchanged target.
- Respect min/max/step and phase-specific current limits; never assume 6 A universally without a device profile.
- Apply hysteresis and minimum dwell times to avoid relay/current oscillation.
- Verify every command from the returned entity state within a bounded timeout.
- Rate-limit writes and persist last successful target/command timestamp.
- Unknown, unavailable, stale, contradictory or out-of-range critical data => no new command; move to blocked/fault.
- Detect manual overrides and relinquish control rather than fighting the user.
- Never call reset automatically.
- Provide a global emergency inhibit and a per-charge-point manual override.

## 6. Preview and impact calculation

Reuse the existing 48-hour tariff timeline component and forecast API; do not create a second price engine.

For each rule preview show:
- when it is expected to trigger and why;
- the planned state/current/phase action and its duration;
- estimated charging power, energy and cost, with assumptions visible;
- unavailable inputs and uncertainty.

Tariff rules can preview exact known tariff windows. PV-surplus rules are reactive, not forecastable from current PV readings; show threshold bands and historical/current conditions, not fabricated future PV. Label estimates separately from measured values. Include a timeline overlay for rule windows and a compact action list below it.

## 7. Recommended implementation phases

**A. Contracts and settings:** extend field metadata, visual categories, concise descriptions and unit/domain hints; define per-capability requirements; expand read-only checks and tests. No service calls.

**B. Rule editor and preview:** persist draft/inactive rules, modular condition/constraint blocks, 48-hour preview and impact estimates. No service calls.

**C. Activation and executor:** implement explicit activation approval, service-schema checks, command queue, verification, watchdog, manual override and emergency inhibit. Enable only after hardware-in-the-loop tests on the configured go-e device.

**D. Controlled rollout:** dry-run mode first, then one rule on one charge point, followed by session history and canonical energy allocations.

## 8. Required regression and hardware tests

- Unit/domain/enum mismatch, stale/unknown/unavailable values, sensor update gaps and contradictory states.
- HA service missing, service schema changed, entity renamed/removed, device unavailable during a command, command timeout and failed read-back.
- Boundary values, min/max/step, single/three-phase limits, phase-switch dwell time and rapid PV fluctuation.
- Two rules targeting one charger, duplicate actuator assignments, manual override and priority conflict.
- Restart during an active rule, config edit after activation, tariff change/DST boundary and failed storage write.
- Preview vs evaluator parity: the preview must use the same pure evaluation and price calculations as execution.
- No automatic control until the go-e service calls and state feedback have been verified against the actual HA instance.

## 9. Implemented foundation (0.9.8b4)

- `configuration_checks.py` and field metadata are shared by settings and rule previews. HA service existence is checked read-only; command compatibility and feedback remain hardware-test requirements.
- `charging_rules.py` owns the versioned rule contract, validation, pure AND evaluator, and tariff/PV/SoC preview. Conditions may be combined; blank conditions do not restrict the rule. Time windows use the HA time zone, including overnight.
- `charging_rules` is separate from `app_config` in the same atomic HA Store. List revisions prevent concurrent lost writes, and every new or edited rule remains inactive. Removal of a device leaves the reference visible and blocks readiness instead of removing the rule.
- The editor reuses the 48-hour tariff timeline. Future PV, connection and SoC are not forecast. Cost and energy are conditional nominal scenarios, not actual charges. Automatic phase selection preserves arbitrary mapped HA options and has no invented fixed phase power.
- The preview reports per-rule requirements, not an execution permit. Priorities are persisted for the future deterministic arbitration layer; no scheduler, actuator, automatic phase switching or emergency-stop service is enabled in this release. Activation is explicitly rejected server-side, even if a client tries to bypass the UI.

## 0.9.8b5: practical device bindings and draft readiness

- Incomplete rules (including unnamed rules and one-sided time windows) are stored inactive; malformed or out-of-range values and explicit duplicate priorities still fail validation. Blank priority allocates a free slot. Historical duplicate priorities are migrated after backup, retaining the first and assigning the next free slot to subsequent duplicates; the interface shows the changes.
- Immediate charging has no price/PV/time conditions and no tariff chart or artificial 48h cost estimate. Time-only previews use a time track without an unrelated price curve. PV/SoC remain conditional live inputs.
- go-e API v2: `car` defines Idle, Charging, WaitCar, Complete, Error. Idle is the disconnected state, WaitCar is waiting for the connected car. The `frc` force state is Neutral/Off/On, and `alw` is read-only status, not the command. The device's exposed number or explicit ampere select is used for current, and actual HA options for `psm` are used for phase selection. See [go-e API keys](https://github.com/goecharger/go-eCharger-API-v2/blob/main/API_KEYS_FIRMWARE/apikeys-en.md) and [MQTT HA integration](https://github.com/syssi/homeassistant-goecharger-mqtt). Names depend on firmware and integration.
- Renault's [HA integration](https://www.home-assistant.io/integrations/renault/) exposes model-dependent battery percentage, plug/charging state, range, remaining charge time and available battery energy. Available energy is not nominal capacity. The [HA sensor implementation](https://github.com/home-assistant/core/blob/dev/homeassistant/components/renault/sensor.py) distinguishes actual charging power (W, may be displayed in kW) from admissible charging power (kW). Optional fields remain optional; select measured wallbox power for control. No duplicate HA entities are created.
- A fault enum can map its explicitly known no-fault value; other reported values are treated conservatively as faults. Existing mappings remain user-controlled; known go-e polarity mistakes are flagged with specific corrections. Activation continues to be blocked until execution and hardware safety checks are implemented.

### b7 — Freie Bausteine und gemeinsame Planung

Keine fest vorgegebenen Lademodi: Jede Regel besteht aus frei kombinierbaren
Zeitgrenzen, optionaler Tarif-Whitelist (ODER innerhalb der Auswahl), optionalem
Preislimit, PV-Hysterese und Ladeziel (UND zwischen aktiven Bedingungen).
Nur Beginn oder Ende ist zulässig; die andere Grenze folgt bei ausgewählten
Tarifen der tatsächlichen Tarifperiode, sonst Mitternacht. Historische
Tarif-Endminuten bleiben wie im zentralen Tarifmodell inklusive.
Bei unvollständigen Regeln ist das Speichern erlaubt, die Vorschau-Aktivierung
setzt eine bestandene Konfigurationsprüfung voraus. Version 1 wird auf Version 2
migriert; gespeicherte Regeln behalten IDs und Prioritäten.

Die gemeinsame 48-Stunden-Planung zeigt die eigenen Zeitfenster aller Regeln
mit Preisdiagramm, bedingten Zeitstreifen und Kennzahlen; sie ist kein
Optimierungsergebnis und addiert konkurrierende Regeln nicht. PV- und SoC-Werte
werden nicht in die Zukunft fortgeschrieben. Ein HA-Button bzw. HA-Schalter
kann je Regel ausdrücklich gewählt werden (oder beide). Die stabilen Entitäten
aktivieren/deaktivieren ausschließlich die interne **Vorschau**, nie eine
Wallbox. Neue oder bearbeitete Regeln bleiben inaktiv. Eine frühere
Vorschau-Aktivierung darf später niemals als Freigabe zur Hardwaresteuerung
migriert werden. EVCC wird nach erfolgreicher Hardwareabnahme separat entfernt.

PV-Beobachtung nutzt ausschließlich konfigurierte Originalentitäten, mit
eventbasierten Start-/Stopptimern ohne Verfallszeit für unveränderte Messwerte.
Bei Neustart oder Konfigurationsänderung werden Zeitqualifikationen vorsichtshalber
neu begonnen. Speicher kann pro Regel vollständig ausgeschlossen werden; die
globale Schutzrichtlinie kann nicht abgeschwächt werden. Das Leistungsbudget
berücksichtigt bereits gemessene Leistung anderer Ladepunkte. Buffer-Freigabe
bleibt ohne nachgewiesene rollierende Energiezuordnung ausgeschlossen.
## 0.9.8b9
Diagramme folgen AGENTS.md. Vorhandene HA-Komponenten bevorzugen.
Der Assistent verwendet flüchtige, benutzergebundene Einmalfreigaben (5 min).
Die Prüfung verändert reale Stellgrößen und lässt Force State auf Off.
Vorher evcc und alle konkurrierenden Steuerungen deaktivieren. Ausschließlich
beaufsichtigt testen. Ein Netz- oder HA-Ausfall kann die Ladefreigabe bestehen
lassen. Nach Neustart Wallbox direkt überprüfen. Der HA-Zustand einer
MQTT-Entität ist keine unabhängige Bestätigung der physischen Hardware.

Für einen Ladepunkt gilt je Regel und Konfiguration eine eigene Freigabe
im laufenden HA-Prozess. Die Folgeregel zuerst testen, freigeben und beenden.
Unterhalb des Mindest-SoC ab Prüfzeit wechselt der Controller nach bestätigter
Sperre zur geprüften Folgeregel. Sie wartet auf ihre eigenen Bedingungen.
Keine Verkettung. Ein ausdrücklich ausgelöster HA-Start kann eine laufende
Regel nur mit höherer Priorität (kleinere Zahl) und erfüllten Bedingungen ablösen.
Nach einem Neustart zeigt eine gespeicherte Regel-ID mit Revision eine
Unterbrechung an. Keine automatische Wiederfreigabe. Sitzungseinstellungen verfallen.

PV mit Automatik kalkuliert den Strom für die höchste mögliche Phasenzahl.
Mit dynamischer Wahl prüft der Hardwaretest zusätzlich Force_1 und Force_3.
Der Controller bevorzugt die höhere zulässige Leistung und hält bei weniger
als 460 W Vorteil den bisherigen zulässigen Modus. Vor Wechsel Off und
Stromlosigkeit prüfen. Die tatsächliche Phasenzahl stammt allein aus L1–L3.
Der Puffer bilanziert den rechnerischen Anteil der Speicherentladung für
das Auto über eine Stunde im Arbeitsspeicher. Er setzt eine laufende Last voraus.
