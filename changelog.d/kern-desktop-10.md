### Fixed

- **Desktop-Registrierung unter Windows:** Zertifikatskette und CA der Geraete-Identitaet passten nicht in einen
  Eintrag der Windows-Anmeldeinformationsverwaltung; die Registrierung scheiterte nach dem Einloesen des Tokens.
  Grosse Werte liegen dort jetzt in Teilen (R-1948).
