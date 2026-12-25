### Fixed

- **Server:** Loescht jemand einen Benutzer, waehrend er noch angelegt wird, antwortet `POST /api/users` mit dem angelegten
  Benutzer statt mit einem Serverfehler. Dasselbe gilt fuer das Anlegen des ersten Admins (R-2599).
- **Backup, Restore, Update, Diagnose:** Steht `SERVER_IMAGE` doppelt in der `.env`, zaehlt die letzte Zeile, wie bei
  Compose (R-2594).
- **frps:** Der Healthcheck haelt eine Runde, die auf Dashboard und Policy-Plugin wartet, nicht mehr fuer einen haengenden
  Supervisor (R-2599).
