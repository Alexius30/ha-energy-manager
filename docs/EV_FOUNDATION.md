# 0.9.8b1 – EV foundation (read-only)

No services are called, no new HA entities are produced, no charging sessions are collected.
Configure vehicles and charge points under Einstellungen / E-Auto. A vehicle needs a SoC sensor; a point needs a W power sensor. Enter actual rated values (in particular phase capability, capacity, current and power); no automatic device limits are guessed. Each binding is a typed reference to an existing HA entity. For enum/status values, map canonical states to the exact HA state/option, including automatic phase choice. For a switch only two modes can be represented. Measured phases and selected phase mode are separate. A HA report timestamp is not necessarily a device/API sample timestamp.

The EV configuration lives in app_config.ev, participates in the existing atomic Store and XLSX backup, and adds versioned assets/meter source definitions and EV consumer identities to the existing model without accounting for any new energy yet. Deactivation/assignment changes do not erase ledger records. ChargingSession and ChargingSegment are future model contracts, not collectors.

The seven mirrored normalized measurement entities are no longer created. The calculated household-power entity, eight daily energy metrics, five daily cost metrics, and integration status retain their existing unique IDs. The coordinator has a persistent listener even when all public entities are disabled. Original recorder statistics are unchanged; no historical rows or registry entries are deleted automatically. Existing unavailable legacy registry entries may be manually removed after checking external automations, templates, dashboards and energy settings. Source selections need to refer to original HA entities. The code review cannot see configuration on a live installation.

No concurrent control with EVCC is introduced; all associated controls are metadata only. External database work and historical storage refactoring remain separate.

## 0.9.8b2 – Geräteerkennung und Hausspeicherschutz

- HA-Geräte- und Entitätsregister werden erst beim Klick auf Geräteauswahl gelesen. Vorschläge nutzen vorhandene Entitäten des ausgewählten Geräts mit passenden Domains und exakten Einheiten. Mehrdeutige Zuordnungen bleiben manuell. Einzelne Vorschläge müssen ausdrücklich bestätigt und anschließend gespeichert werden.
- Die go-e-Phasenoptionen (z. B. Auto / Force_1 / Force_3) sind Textwerte. Technisch unterstützte Phasen und automatische Phase zuerst einstellen. Unbekannte numerische Modi bleiben manuell.
- Ein standortweiter Speicherschutz gilt für alle Ladepunkte: ausgeschlossen, kurzfristiger Puffer (Standard: 500 W, 120 s, 0,02 kWh je rollender Stunde, Mindest-SoC 20 %) oder verfügbar.
- Der reine Budget-Rechenkern zieht den Haushaltsbedarf ohne Wallboxen sowie den aktuellen Speicherladebedarf von PV ab. Im Puffer-Modus begrenzen Dauer, Leistung, SoC und tatsächliche verbrauchte Pufferenergie gemeinsam die Freigabe. Der derzeitige Einmal-Vorschauaufruf kalkuliert bewusst ohne Puffer, da noch keine laufende Verbrauchserfassung implementiert ist.
- Keine aktive Ladesteuerung, keine Datenerfassung und keine neuen HA-Sensoren. Einstellungen liegen im bestehenden Konfigurationsspeicher und werden im Excel-Export berücksichtigt.

## 0.9.8b3

Incomplete EV configuration is persisted with nullable technical fields. Strict units and actual invalid inputs remain validated. Readiness is evaluated independently in the configuration checks endpoint, including missing and unavailable entities, per charge point. Device selection uses the authenticated HA registry endpoint, reusable profile declarations and one shared browser matching engine; existing selections are preserved by default. Scope can be expanded explicitly, and metadata is filled only if empty or still the default name. No actuator or session collector is added.


## 0.9.8b6 – EV-Neuarchitektur

- Fahrzeug: SoC aus HA, Kapazität ausschließlich manuell; technische Fahrzeuggrenzen optional. Alte Kapazitäts-/Phasenzuordnungen werden archiviert, nicht als Messwerte weiterverwendet. Der vorhandene Update-Backup-Mechanismus greift vor der Migration.
- Wallbox: Ladeleistung (W), Status bzw. Verbindung, Freigabeaktion und Stromaktion. Der zulässige Bereich kommt aus HA number (min/max/step) oder eindeutigen A-Select-Optionen; manuelle Eingaben dürfen ihn nur einschränken.
- go-e: Car state, Force state, Allowed to charge, Allowed charge current, Phase switch mode sind verschiedene Funktionen. Energiezähler dürfen Wh oder kWh liefern, intern kWh. Renault: Batterie (%), Ladezustand, Stecker, Soll-Ladestand, Restreichweite und optionale weitere Werte. Verfügbare Batterieenergie ist keine Kapazität.
- Zentrale Zustandslogik in ev_state.py; interne Snapshot-Aktualisierung nur durch Änderungen an konfigurierten HA-Entitäten. Keine pauschale Altersgrenze, kein Ersatz fehlender Werte durch Null. Separate Ladepunktverbindung, keine Ableitung aus Fahrzeug-Cloudzustand. L1/L2/L3 müssen drei unterschiedliche tatsächliche Strommessungen sein; 0,5 A Einschalt- und 0,2 A Ausschaltschwelle, niemals aus dem ausgewählten Phasenmodus ableiten. Fehlende Phase = Anzahl unbekannt. Keine Speicherung der Rohwerte.
- Globale und regelbezogene Prüfungen unterscheiden Grundfunktionen, optionale Diagnosen und Phasenwahl. Unbekannte optionale Fehlerdiagnose wird nicht als Fehlerfreiheit interpretiert; eine bekannte Störung blockiert. Aktive Regelsteuerung bleibt gesperrt. Vor Freigabe sind echte HA-/Wallbox-Tests und eine Befehls-/Rückmeldesicherheitsprüfung erforderlich.
