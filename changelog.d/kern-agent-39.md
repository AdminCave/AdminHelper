### Fixed

- **Agent:** Ein externes Werkzeug, dessen Enkelprozess die Ausgabe offen hielt, blockierte das Lesen eines
  Archivs ueber die Zeitgrenze hinaus; das Lesen endet jetzt zur Zeitgrenze. Die Ausgabe der Werkzeuge der
  Collector und Sonden ist auf 16 MiB begrenzt (R-2150).
