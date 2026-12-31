### Fixed

- **Desktop:** Verbindungsliste, Sitzungsverlauf (Linux und macOS) und Portkarte der Tunnel liegen jetzt vollstaendig
  auf der Platte, bevor sie die alte Datei ersetzen. Ein Stromausfall im falschen Moment hinterlaesst keine leere
  Datei mehr (R-0713).
- **Desktop:** Eine beschaedigte Portkarte der Tunnel gilt nicht mehr als leer. Bis der naechste Tunnelabgleich sie neu
  schreibt (die alte bleibt als `port-registry.json.unreadable` liegen), lehnt die App Verbindungen zu diesem Rechner
  mit einer Meldung ab; der eigene Tunnel und alle anderen Verbindungen gehen weiter (R-0713).
