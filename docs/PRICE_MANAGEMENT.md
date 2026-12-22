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

## Tarifprofil-Datenformat (erste Engine-Version)

Ein Profil enthält `id`, `name`, `direction` (`import` oder `feed_in`), `price_eur_kwh`, `weekdays` (0=Montag bis 6=Sonntag), `start_time`, `end_time`, optionale `valid_from`/`valid_to` (YYYY-MM-DD) und `enabled`. Ein Zeitfenster darf über Mitternacht gehen, z. B. 22:00 bis 06:00. Bei mehreren passenden Profilen hat das zuletzt gelistete Profil Vorrang. Nicht konfigurierte Zeiten nutzen den Basistarif.

Beispiel:

```json
[
  {"id":"weekday-day","name":"Werktag Tag","direction":"import","price_eur_kwh":0.32,"weekdays":[0,1,2,3,4],"start_time":"06:00","end_time":"21:59","enabled":true},
  {"id":"weekday-night","name":"Werktag Nacht","direction":"import","price_eur_kwh":0.24,"weekdays":[0,1,2,3,4],"start_time":"22:00","end_time":"05:59","enabled":true},
  {"id":"feed-in","name":"Einspeisevergütung","direction":"feed_in","price_eur_kwh":0.08,"weekdays":[0,1,2,3,4,5,6],"start_time":"00:00","end_time":"23:59","enabled":true}
]
```

Die erste Kostenengine verteilt kumulative Zählerdifferenzen zeitanteilig auf die 5-Minuten-Preisabschnitte. Das ist bei Tarifwechseln eine nachvollziehbare Schätzung, keine exakte Lastmessung. Datensätze erhalten daher `estimated_time_weighted` als Qualitätskennzeichen.

## Rechnungsabgleich API

Der authentifizierte Endpoint `POST /api/ha_energy_manager/invoices` nimmt `id`, `period_start`, `period_end`, `actual_total_eur` und optional `note` entgegen. Die Integration summiert lokale Tageskosten und Einspeiseerlöse für den Zeitraum, legt die anteilige monatliche Grundgebühr dazu und speichert Vergleich, Differenz und Berechnungsdetails. `GET /api/ha_energy_manager/invoices` liefert gespeicherte Abgleiche. Rechnungen mit bereits verwendeter ID werden abgelehnt. Die Differenz wird dokumentiert; vergangene Zählerintervalle werden nicht automatisch verändert.

## Kosten-Sensoren

- `Netzbezugskosten heute` – zeitgewichtete Bezugskosten des Tages
- `Einspeiseerlöse heute` – Vergütung aus dem Einspeisezähler
- `Nettostromkosten heute` – Bezugskosten abzüglich Einspeiseerlöse
- `Effektiver Bezugspreis heute` – Bezugskosten plus anteilige Monatsgrundgebühr geteilt durch Netzbezug des Tages

Kosten werden aus den kumulativen Import-/Exportzählern gebildet. Bei Zählerreset wird das betroffene Intervall nicht bewertet. Eine Datenlücke, die einen Tarifwechsel überspannt, kann nicht exakt aufgelöst werden und bleibt als zeitgewichtete Schätzung markiert.
