### Changed

- **Server:** Scheitert das Skript eines Webhook-Triggers, steht der Text des Fehlers im Server-Log und im Lauf von Hand,
  die Antwort des Triggers nennt nur `Script mit Fehler beendet`. `result` und die eigenen Log-Zeilen des Skripts bleiben
  in der Antwort (R-2581).
