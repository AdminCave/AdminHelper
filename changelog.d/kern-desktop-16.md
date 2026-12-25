### Changed

- **Desktop: RDP-Client des Systems ohne gespeichertes Passwort:** FreeRDP lehnt ein unbekanntes oder geaendertes
  Zertifikat jetzt mit einer Meldung ab, statt ohne sichtbare Frage zu warten; die Meldung nennt den Eintrag, der zu
  entfernen ist (R-2438).

### Fixed

- **Desktop: Provisionieren:** Laesst sich der Keyring nicht lesen, zeigt der Dialog den Fehler und keinen
  Installationsbefehl, statt das Geraet als nicht registriert zu behandeln (R-2489).
- **Desktop: Workspace loeschen:** Das Loeschen entfernt auch das lokale Verzeichnis des Workspace (R-2435).
- **Desktop: Diagnose-Bericht:** Hostnamen, die der Workspace kennt, werden an jeder Stelle ersetzt; aeltere Berichte
  sind nur noch fuer den eigenen Nutzer lesbar (R-2438).
- **Desktop: Adressen in der Oberflaeche:** Benutzer und Passwort einer Web-Adresse bleiben auch dann verborgen, wenn
  sich die Adresse wegen unkodierter Sonderzeichen im Passwort nicht lesen laesst (R-2438).
- **Desktop: Eingebettetes RDP:** Offene Verbindungen ohne Anmeldung halten das Fenster nicht mehr von seinem Bild ab
  (R-2453).
- **Desktop: Geraete-Identitaet im Keyring:** Beschaedigte oder halb geloeschte Eintraege verhindern das Speichern
  einer neuen Identitaet nicht mehr (R-2490).
- **Desktop: Uebernahme alter Einstellungen:** Scheitert der erste Start nach dem Update, nennt die Meldung die
  beiseitegelegte `settings.json` (R-2491).
