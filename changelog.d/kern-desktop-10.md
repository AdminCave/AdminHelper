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
- **Desktop:** Tunnel-Konfiguration und Schluessel der Tunnel-Identitaet liegen nur fuer den angemeldeten Benutzer
  ab (0600 auch ueber einer vorhandenen Datei, unter Windows eine eigene Zugriffsliste) und werden nie durch einen
  Link geschrieben (R-2166).
- **Desktop:** Scheitert nach der Anmeldung das Laden des Kontos, meldet die App die frischen Tokens am Server ab
  (R-2168). Externe Programme (RDP-Client, ssh, hostname) startet sie ueber den im PATH gefundenen Pfad (R-2174).
