### Fixed

- **Desktop-Registrierung unter Windows:** Zertifikatskette und CA der Geraete-Identitaet passten nicht in einen
  Eintrag der Windows-Anmeldeinformationsverwaltung; die Registrierung scheiterte nach dem Einloesen des Tokens.
  Grosse Werte liegen dort jetzt in Teilen (R-1948).
- **Desktop-Registrierung:** Vor dem Einloesen des Einmal-Tokens prueft die App, ob der Schluesselbund einen Eintrag
  in Kettenlaenge schreiben, lesen und loeschen kann; sonst bricht sie ab, ohne den Token zu verbrauchen (R-2039).
- **Desktop:** Zugriffe auf den Schluesselbund blockieren nicht mehr die Worker der async-Laufzeit (TLS-Handshake,
  erstes Lesen der Identitaet, Registrierung, Erneuerung) (R-2042).
- **Desktop:** Antworten von Anmeldung, Konto, Token-Erneuerung, Registrierung und Zertifikats-Erneuerung werden nur
  bis 64 KiB gelesen, Antworten ueber den API-Proxy bis 16 MiB, jeweils mit Gesamtfrist (R-2164).
