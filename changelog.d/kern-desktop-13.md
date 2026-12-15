### Fixed

- **Desktop: RDP-Fehlermeldungen:** xfreerdp-Meldungen, die keinen Fehler bedeuten (der Hinweis, dass die Sitzung weiterlaeuft,
  und ein abgebrochener Verbindungsaufbau), loesen keine Fehlermeldung mehr aus. Nach dem Verbinden meldet die
  laufende Sitzung keine Fehler aus ihrer Ausgabe mehr; ueber das Ende entscheidet weiter ihr Ausgang (R-1970).
- **Desktop: RDP unter Windows:** Die `.rdp`-Datei fuer mstsc ist jetzt UTF-16LE mit Byte-Order-Mark, sodass
  Umlaute in Benutzer und Domaene ankommen. Sie wird unter einem zufaelligen Namen neu angelegt und schreibt nie in
  eine schon vorhandene Datei (R-2049).
