# Preisverwaltung – Umsetzungskonzept

## Einstellungen im HA Energy Manager

Die Einstellungen werden in drei Unterbereiche gegliedert:

1. **Sensorverwaltung** – bestehende PV-, Netz- und Batteriesensor-Konfiguration.
2. **Preisverwaltung** – Tarifquellen, Bezugspreis, Einspeisevergütung, Tarifprofile, Fixkosten und Abrechnungsdaten.
3. **Sonstiges** – Theme, Darstellung und allgemeine Optionen.

Die bestehende Sensorverwaltung und deren gespeicherte Auswahl bleiben unverändert.

## Preisverwaltung – Anforderungen

- Gesamt-Arbeitspreise pro kWh inklusive Netzentgelten, Steuern und Abgaben.
- Universelle manuelle Tarifprofile mit Gültigkeitsdatum, Wochentagen und Zeitfenstern.
- Getrennte Bezugspreise und Einspeisevergütung.
- Grundgebühren und weitere Fixkosten.
- Auswahl zwischen manueller Tarifverwaltung, Home-Assistant-Preissensoren und später ergänzbaren externen Quellen.
- Historische Tarife werden versioniert und nicht durch aktuelle Preise überschrieben.
- Rechnungen können nach Zeitraum eingetragen, mit berechneten Kosten verglichen und zur nachvollziehbaren Korrektur verwendet werden.

## Berechnung und Datenqualität

Kosten werden anhand zeitlich zugeordneter Zählerdifferenzen und des zu diesem Zeitpunkt gültigen Tarifs berechnet. Ein Tarifwechsel innerhalb eines Tages darf nicht mit dem Tagesendpreis rückwirkend bewertet werden.

Wenn ein Messintervall einen Tarifwechsel, Tageswechsel oder längere HA-Ausfälle überbrückt und die Aufteilung nicht sicher rekonstruierbar ist, wird der Zeitraum als Schätzung bzw. Datenlücke gekennzeichnet. Die Integration darf keine Genauigkeit vortäuschen, die aus den Zählerständen nicht hervorgeht.

Netzbezugskosten, Einspeiseerlöse, Fixkosten, Nettokosten und effektiver Gesamtpreis pro kWh werden getrennt ausgewiesen. Rechnungsabgleiche und manuelle Korrekturen bleiben revisionsnachvollziehbar.

## Technische Umsetzung

- Preis-Konfiguration in `app_config` speichern und über die bestehende authentifizierte Config-API validieren.
- Tarifhistorie, Kostenintervalle, Tages-/Monatsaggregate und Rechnungen in Integration-Store ablegen.
- Preislogik als unabhängiges Python-Modul implementieren und unit-testen.
- Kostenberechnung nicht direkt in die 30-Sekunden-Liveanzeige mischen; getrennte Services und persistente Transaktionen verwenden.
- Bestehende Daten vor Schemaänderungen sichern und Migrationen rückwärtsverträglich halten.
- Sensor-Auswahlfelder weiterhin bereits bei der Auswahl auf erwartete Einheiten begrenzen und serverseitig validieren.

## Umsetzungsreihenfolge

1. Einstellungen in Sensorverwaltung / Preisverwaltung / Sonstiges gliedern.
2. Tarifmodell und validierte, persistente CRUD-API implementieren.
3. Tarifprofile mit Wochentagen, Zeitfenstern und Gültigkeiten bearbeiten.
4. Zeitgenauen Kostenrechner und Qualitätshinweise ergänzen.
5. Kosten-Sensoren, Verlauf und Übersichten hinzufügen.
6. Rechnungsabgleich und Korrekturen implementieren.
7. Testfälle, Upgrade-Migration, HACS-Installationsprüfung und Release vorbereiten.
