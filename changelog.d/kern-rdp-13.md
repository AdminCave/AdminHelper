### Fixed

- **Desktop: Terminal-Sitzung endet sicher:** Schliessen einer Terminal-Sitzung beendet unter Linux und macOS auch ein
  Programm, das das Auflegesignal (SIGHUP) ignoriert: nach drei Sekunden folgt SIGKILL.
- **Desktop: Broadcast wartet nicht auf eine Sitzung:** Ein Snippet an alle SSH-Sitzungen erreicht die uebrigen, auch
  wenn das Programm einer Sitzung gerade keine Eingabe liest; was dort nach zwei Sekunden nicht angekommen ist, zaehlt
  als nicht erreicht.
- **Desktop: RDP-Host mit Port:** Ein Host der Form `name:3390` bei einer eingebetteten RDP-Sitzung scheitert mit dem
  Hinweis, den Port ins Port-Feld zu schreiben, statt mit einem Aufloesungsfehler. IPv6-Adressen mit und ohne eckige
  Klammern bleiben erlaubt.
- **Desktop: OpenH264 ohne Wartezeit im App-Kern:** Pruefen, Entpacken und Schreiben der OpenH264-Bibliothek laufen
  in einem eigenen Thread.

### Security

- **Desktop: RDP-Zertifikat vertrauen nur nach Rueckfrage:** "Vertrauen und verbinden" einer eingebetteten
  RDP-Sitzung merkt sich nur das Zertifikat, das die Sitzung zuvor gemeldet hat, und nur einmal je Meldung.
