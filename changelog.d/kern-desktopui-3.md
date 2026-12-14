### Fixed

- **Desktop: Web-URL host:port:** Eine Web-URL der Form `host:port` ohne Schema gilt wie im Backend als gueltig, statt als unbekanntes Schema abgelehnt zu werden (R-1972).
- **Desktop: Startseite aktualisiert das Monitoring:** Die Startseite laedt den Monitoring-Stand alle 30 Sekunden neu, solange das Fenster sichtbar ist, und einmal beim Wiedersichtbarwerden, statt nur beim Oeffnen (R-1973).
