### Fixed

- **Desktop: unlesbarer Verbindungsspeicher:** Laesst sich der lokale Verbindungsspeicher nicht lesen, legt die App ihn vor dem naechsten Speichern als
  `connections.local.json.unreadable-<Zeit>` beiseite, statt ihn zu ueberschreiben (R-1968).
