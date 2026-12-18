### Changed

- **Verbindungen: `keyPath` nur per Benutzer-Login:** Ein API-Key darf den Schluesselpfad einer Verbindung nicht
  mehr setzen oder aendern (403), nur unveraendert zuruecksenden oder leeren. Der Pfad hat hoechstens 4096 Zeichen
  ohne Steuerzeichen (422).
- **Client-Adresse hinter Proxys:** Der Server liest `X-Forwarded-For` von rechts und ueberspringt Eintraege aus
  `TRUSTED_PROXIES`; mehrere Header-Zeilen zaehlen gemeinsam. Ratenlimits, `ALLOWED_IPS` und das Audit-Log
  beziehen sich damit auf den naechsten nicht vertrauten Hop.

### Fixed

- **Access-Logs ohne API-Key:** Server und Gateway schreiben die Query einer Anfrage mit `?api_key=` nur noch als
  `?***` ins Access-Log. Der Fallback `?api_key=` ist veraltet; der Header `X-API-Key` bleibt der empfohlene Weg.
