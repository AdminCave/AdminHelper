### Fixed

- **Server:** Ein ausdrueckliches `null` fuer den Namen eines Playbooks oder den Typ einer Verbindung beim Aendern
  ergibt 422 statt 500 (R-1986).
- **Server:** Scheitert das Speichern eines geaenderten Playbooks, bleiben Inhalt und Name der Datei wie vorher
  (R-1987).
- **Server:** Das Loeschen eines Admins wartet auf eine gleichzeitige Herabstufung oder Loeschung; es bleibt immer
  ein Admin (R-1988).

### Changed

- **Server:** Der Export aller Verbindungen schreibt eine Zeile `connections.exported` mit der Anzahl ins
  Audit-Log (R-2113).
- **Server:** Ein `SECRET_KEY` unter 32 Zeichen gilt weiter, der Server warnt aber beim Start (R-2115).
