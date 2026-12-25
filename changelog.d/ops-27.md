### Fixed

- **Restore:** `restore.sh` vergleicht die Version des Backups mit der `.env`, die Docker Compose danach liest. Der
  Ordner zum Auspacken und die Ordner darueber muessen dem Aufrufer oder root gehoeren und fuer andere gesperrt sein
  (oder das Sticky-Bit tragen); das gilt jetzt auch fuer `$TMPDIR`. Sonst bricht der Restore ab, bevor er etwas
  aendert, und nennt `AH_STAGE_DIR`. In einem Ordner ohne Installation legt er keine Sperrdatei mehr an.
- **Update:** Antwortet Docker bei der Frage nach dem Postgres-Container nicht, nennt `update.sh` den Grund, statt
  ohne Meldung zu enden. Die Zahl der Vollbackups zaehlt nur noch, was `backup.sh --keep` loeschen wuerde. Die Warnung
  zur Frist des Agent-Repos schreibt am letzten Tag "less than a day" statt "0 days", ebenso `diagnostics.sh`.
