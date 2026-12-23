### Changed

- **Monitoring: Doku und Tests:** Die Entwickler-Doku nennt fuer `PUT /templates/{id}` alle drei Felder, bei denen `null` ein 422 ergibt (`name`, `alert_definitions`, `check_definitions`). Dazu neue Tests: das Entbinden eines Tags und der Abgleich melden die Alarm-Rueckmeldungen erst nach der Antwort, die Migration der Regel-Ueberschreibungen laeuft ohne Datenverlust hin und zurueck, die Benutzerseite loescht nach Ablehnen nichts und nach Zustimmung genau einmal, und die Rueckfrage zum neu Lernen nennt bei `smart_health` die SMART-Zaehlerstaende.
