# Optionaler externer Ladestopp

Der Dienst muss außerhalb der HA-VM laufen (separater Proxmox-LXC oder anderer
Host), sonst schützt er nicht vor einem HA-VM-Ausfall. Er darf ausschließlich
einen dedizierten, vom Energy Manager gesteuerten Ladepunkt überwachen.
Die Fahrzeuggrenze von 80 % und die Installationsgrenzen bleiben unverändert.

Der authentifizierte HA-Endpunkt /api/ha_energy_manager/watchdog liefert einen
Gesundheitsstatus. Nach 120 Sekunden ohne positiven Status prüft das Skript
die lokale go-e-Seriennummer und fordert ausschließlich Force State Off an.
Die Rückmeldung frc=1 und alw=false wird geprüft. Kein automatischer On-Befehl.
Bei Authentifizierungsfehlern werden keine weiteren HA-Anfragen gesendet,
bis der Prozess kontrolliert neu gestartet wird.

Lokale HTTP API v2 in der go-e-App prüfen. Dokumentation:
https://github.com/goecharger/go-eCharger-API-v2/blob/main/http-en.md
Die Schlüssel sse, frc, alw müssen am konkreten Gerät bestätigt werden.
Token nur als geschützte Datei auf dem externen Host ablegen (chmod 600).
Keine Zugangsdaten in Protokollen, Git oder Kommandozeilenargumenten.

Testmodus (ohne --arm, keine Schreibbefehle):

    python3 tools/goe_watchdog.py --ha https://HA-ADRESSE --token-file /pfad/token --charger-ip WALLBOX-IP --serial SERIENNUMMER

Erst nach Prüfung von Erreichbarkeit, tatsächlicher Seriennummer und Verhalten
bei abgeschalteter HA-VM kann der Dienst mit --arm aktiviert werden.
Die Integration installiert oder aktiviert ihn nicht eigenständig.
Bei Ausfall von Wallbox, LAN, externem Dienst oder gesamtem Proxmox-Host
ist kein Ladestopp garantiert. Für diese Fälle sind geräteinterne Grenzen
und gegebenenfalls zusätzliche unabhängige Hardware erforderlich.
