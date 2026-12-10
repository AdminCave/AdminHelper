### Fixed

- **Desktop: Zeitstempel ohne Zone:** Zeiten, die der Server ohne Zeitzone liefert, werden an allen Stellen als UTC
  gelesen, ein Zeitstempel in der Zukunft erscheint als "gerade eben" statt mit negativer Dauer.
- **Desktop: Schreibaufruf mit Timeout:** Laeuft ein Schreibaufruf in den Timeout, meldet die Oberflaeche, dass das
  Ergebnis unbekannt ist und die Liste neu geladen werden sollte; die spaete Antwort wird verworfen. Falsch geformte
  Listenantworten ergeben eine leere Liste.
- **Desktop: Monitoring-Refresh:** Das Monitoring laedt bei verborgenem Fenster nicht mehr alle 30 Sekunden nach und
  holt beim Einblenden einmal nach; eine aeltere Antwort der Objekterkennung ueberschreibt keine neuere mehr.

### Changed

- **Desktop: gekappte Objektliste:** Erreicht die Objektliste eines Servers die Seitengrenze, zeigt die Server-Seite
  einen Hinweis, dass nicht alle Objekte angezeigt werden.
- **Desktop: Massenaktionen bei Verbindungen:** Mehrfach-Tags und Mehrfach-Loeschen laden die Verbindungsliste einmal
  neu statt nach jedem Eintrag.
- **Desktop: Benachrichtigungsseite:** Auswahl und Abgleich mit dem Glockenfeed pruefen ueber ein Set; mit vielen
  Eintraegen bleibt die Seite flott.
