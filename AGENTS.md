# HA Energy Manager
Alle Diagramme müssen über die zentralen Vorlagen in www/charts.mjs und
www/timeline.mjs laufen. Neue Diagrammtypen dort wiederverwendbar entwickeln.
HA-eigene Komponenten, Themes, Icons, Datenquellen und Interaktionsmuster
bevorzugen, soweit zuverlässig verfügbar. Keine parallelen Seitenrenderer.
Skalen, Datenqualität, Farben, Einheiten, Tastatur, Touch und Hover zentral testen.
Keine Sensoren zum Spiegeln vorhandener Werte anlegen.

Vor jeder Änderung Start, Neustart, Entladen und Ressourcenbedarf prüfen.
Daueraufgaben dürfen den HA-Start nie blockieren. Wiederholte Starts und
Regelwechsel auf doppelte Tasks, Timer, Listener, wachsende Speicherbelegung
und CPU-Last prüfen. Wartezeiten und Puffer begrenzen. Relevante Regressionen
automatisiert testen und Grenzen der Prüfung dokumentieren.
