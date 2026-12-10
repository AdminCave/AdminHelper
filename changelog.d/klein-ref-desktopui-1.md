### Fixed

- **Desktop: Zeitstempel mit Offset:** Zeiten mit Offset wie `+00:00` wurden mit einem angehaengten `Z` zu einem
  ungueltigen Datum; alle sechs Stellen lesen Zeitstempel jetzt ueber einen Helfer (ohne Zone als UTC). Ein
  Zeitstempel in der Zukunft erscheint als "gerade eben" statt als "nie".
- **Desktop: Schreibaufruf mit Timeout:** Laeuft ein Schreibaufruf in den Timeout, meldet die Oberflaeche, dass das
  Ergebnis unbekannt ist und die Liste neu geladen werden sollte; die spaete Antwort wird verworfen. Falsch geformte
  Antworten auf Status-, Server-, Wartungs-, Vorlagen-, Fund-, Regel- und Log-Abfragen ergeben eine leere Liste.
- **Desktop: Monitoring-Refresh:** Das Monitoring laedt bei verborgenem Fenster nicht mehr alle 30 Sekunden nach und
  holt beim Einblenden einmal nach; eine aeltere Antwort der Objekterkennung ueberschreibt keine neuere mehr.

### Changed

- **Desktop: gekappte Objektliste:** Erreicht die Objektliste eines Servers die Seitengrenze, zeigt die Server-Seite
  einen Hinweis, dass nicht alle Objekte angezeigt werden.
- **Desktop: Massenaktionen bei Verbindungen:** Mehrfach-Tags und Mehrfach-Loeschen laden die Verbindungsliste einmal
  neu statt nach jedem Eintrag.
- **Desktop: Benachrichtigungsseite:** Auswahl und Abgleich mit dem Glockenfeed pruefen ueber ein Set; mit vielen
  Eintraegen bleibt die Seite flott.
