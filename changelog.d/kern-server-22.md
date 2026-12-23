### Added

- **Eigenes Passwort aendern:** Jeder Benutzer aendert sein Passwort selbst, im Web-Panel ueber das Schloss-Symbol
  der Seitenleiste und im Desktop-Client unter Einstellungen -> Konto. Der Server beendet danach alle Sitzungen des
  Kontos, Web und Desktop melden mit einem Hinweis ab (neue Route `POST /api/auth/password`; R-2112).
