### Fixed

- **Server:** Loescht jemand einen Benutzer, waehrend er noch angelegt wird, antwortet `POST /api/users` mit dem angelegten
  Benutzer statt mit einem Serverfehler. Dasselbe gilt fuer das Anlegen des ersten Admins (R-2599).
