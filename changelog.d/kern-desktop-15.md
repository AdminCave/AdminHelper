### Fixed

- **Desktop: Einstellungen und Verbindungen einer neueren Version bleiben erhalten:** Speichert eine aeltere Version
  `prefs.json`, `workspace.json` oder die Verbindungen, behaelt sie Felder und Werte, die sie nicht kennt; ein
  Verbindungseintrag, den sie nicht lesen kann, versteckt die uebrigen nicht mehr und bleibt beim Speichern stehen.
  `prefs.json` und `workspace.json` tragen dafuer `schemaVersion` (R-2046).
- **Desktop: Keyring-Lesefehler der Geraete-Identitaet:** Laesst sich die Identitaet nicht aus dem Keyring lesen,
  bricht der Request mit einer Fehlermeldung ab, statt ohne Zertifikat zum Server zu gehen (R-2163).
