### Changed

- **Server:** Scheitert das Skript eines Webhook-Triggers, steht der Text des Fehlers im Server-Log und im Lauf von Hand,
  die Antwort des Triggers nennt nur `Script mit Fehler beendet`. `result` und die eigenen Log-Zeilen des Skripts bleiben
  in der Antwort (R-2581).

### Security

- **Server, Monitoring, CA-Issuer:** SQLAlchemy haengt die Parameter einer gescheiterten Datenbank-Anweisung nicht mehr
  an den Fehlertext an, der im Log landet. Die Meldung von Postgres selbst kann einzelne Werte weiter nennen (R-2579).
