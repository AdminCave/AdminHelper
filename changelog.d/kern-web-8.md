### Added

- **Web-Panel: Ersteinrichtung:** Auf der Anmeldeseite entsteht der erste Administrator mit dem Einrichtungs-Token
  im Browser statt per `curl`.
- **Web-Panel: Audit-Zeitraum:** Das Audit-Log filtert nach einem Zeitraum (Von/Bis) und blaettert ueber 200 Eintraege hinaus;
  `GET /api/audit` nimmt dafuer `since` und `until`.
- **Web-Panel: Server-Version:** Die Seitenleiste zeigt die Version des Servers (`GET /api/auth/me` liefert `version`).

### Changed

- **Web-Panel: Caching:** Die gehashten Dateien unter `/assets` werden ein Jahr gecacht, `index.html` nie; das Gateway
  komprimiert auch `text/javascript`.
