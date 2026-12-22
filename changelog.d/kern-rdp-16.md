### Added

- **RDP: Zwischenablage je Verbindung abschaltbar:** Die RDP-Optionen einer Verbindung tragen das Feld
  `clipboard`. Mit `false` startet die Sitzung ohne Zwischenablage, eingebettet wie mit FreeRDP und mstsc; der
  Verbindungs-Editor des Desktops bietet den Schalter an. Ein API-Key darf die Zwischenablage abschalten, aber nicht
  wieder einschalten (R-2184). Leer bedeutet an. Aeltere Desktop-Versionen kennen das Feld nicht: speichert man die
  Verbindung dort im Editor, geht die Einstellung verloren; Desktop deshalb mit aktualisieren.
