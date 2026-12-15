### Changed

- **Monitoring: Listen blaettern:** Die Ausnahmen, die Wartungsfenster und die Checks eines Servers lassen sich mit `limit` und `offset` blaettern; `X-Total-Count` nennt die Gesamtzahl, ohne `limit` kommt die ganze Liste wie bisher (R-2135).
- **Monitoring: Objekte schneller:** `GET /objects` laedt die Kennzahlen je Check einmal statt je Objekt, die Status-Routen laden sie nicht mehr mit (R-1956).

### Fixed

- **Monitoring: null im Update:** `null` fuer `name`, `config` oder `consecutive_fails` eines Checks und fuer `check_definitions` eines Templates ergibt 422, statt den Wert zu verlieren; ein weggelassenes Feld bleibt wie bisher (R-1955).
- **Monitoring: abgelaufene Ausnahmen:** Eine einmalige Ausnahme endet mit ihrem Endzeitpunkt und wird nach 90 Tagen geloescht; einmalige Wartungsfenster der alten Tabelle ebenso (R-2005).
- **Monitoring: Karenz vor dem Aufraeumen:** Ein Server, der im Server-Inventar fehlt, wird erst nach 24 Stunden wie geloescht aufgeraeumt, nicht beim ersten Abgleich ohne ihn (R-2004).
- **Monitoring: Entwarnungen im Hintergrund:** Template loeschen, Zuweisung aufheben und Template-Update senden ihre Entwarnungen nach der Antwort, statt sie warten zu lassen (R-2136).
- **Monitoring: gleichzeitige Aufrufe:** Zwei gleichzeitige Agent-Schluessel-Anfragen fuer einen Server enden nicht mehr mit 500, und zwei gleichzeitige Abschaltungen legen keinen doppelten Skip an (R-2137).
