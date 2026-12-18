### Fixed

- **Desktop: unlesbarer Verbindungsspeicher:** Laesst sich der lokale Verbindungsspeicher nicht lesen, legt die App
  ihn vor dem naechsten Speichern als `connections.local.json.unreadable-<Zeit>` beiseite, statt ihn zu
  ueberschreiben, und meldet das in der Verbindungsliste (R-1968).
- **Desktop: Migration ohne Registry:** Fehlt `workspaces.json`, obwohl schon fertige Workspaces im Datenordner
  liegen, haelt die Migration an, statt sie neu zu bauen; verschoben oder geloescht wird nichts (R-2045).
- **Desktop: Einstellungen je Fenster:** Nur das Hauptfenster legt den Stand fest, gegen den das Speichern der
  Einstellungen abgleicht (R-2043).
- **Desktop: Datei-Befehle:** Laden und Speichern der Verbindungen, Diagnose und Launcher blockieren das Fenster nicht
  mehr (R-2170).
- **Desktop: Serverliste:** Eine abgelehnte Anfrage (401/403) kommt als HTTP-Fehler mit Status statt als
  Verbindungsfehler (R-2172).

### Changed

- **Desktop: Dateiuebertragung abbrechen:** Das Datei-Panel einer SSH-Sitzung bricht eine laufende Uebertragung ab und
  nennt bei sehr grossen Ordnern die Zahl der nicht gezeigten Eintraege (R-2057).

### Security

- **Desktop: Fenster gehaertet:** Strengere Richtlinien fuer die Webview, Navigation nur innerhalb der App, URLs in den
  Einstellungen maskiert, Terminals nur aus dem Hauptfenster (R-2169, R-2171, R-2173).
