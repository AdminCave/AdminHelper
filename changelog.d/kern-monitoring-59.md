### Added

- **Monitoring: Alles jetzt pruefen:** Ein Knopf auf der Server-Seite stoesst den Scan an, laesst jeden zentralen
  Check des Servers sofort laufen und laesst den Agent ab 0.48.1 im naechsten Bericht jede Probe ohne Ruecksicht auf
  ihr Intervall fahren (`POST /api/monitoring/discovery/{server_id}/check-all`).
- **Desktop: neue Server-Seite vollstaendig:** Neu gefunden mit Uebernehmen und Ignorieren, Jetzt scannen,
  Wartungsfenster, + Check, Heartbeat-Balken, Monitoring-Kosten und ausgeschaltete Checks zum Einschalten. Die
  Schublade eines Objekts prueft, bearbeitet und loescht seinen Check.

### Fixed

- **Monitoring: Ausnahmen wirken sofort:** Eine neue, geaenderte oder beendete Ausnahme bewertet den letzten Bericht
  des Agents neu, ohne Haltezeit; ein Problem, das sie beendet, endet still.
- **Monitoring: nicht unterstuetzter Sensor:** Kann der Host einen Sensor nicht (etwa Galera ohne Cluster), steht der
  Check auf `ok` und sein Objekt auf „Nicht erhoben“ statt „Unbekannt“.
- **Desktop: Objektgruppen bleiben offen:** Aufgeklappte Gruppen der Server-Seite klappen beim Auto-Refresh alle
  30 s nicht mehr zu.
