### Fixed

- **Backup:** Die Teile entstehen im Zielordner statt in TMPDIR (er braucht etwa das Doppelte des Backups), jedes Teilarchiv wird nach dem Schreiben
  gelesen, und das Manifest nennt App-Version, Alembic-Revisionen und Postgres-Version (R-2097, R-2100, R-2101).
- **Restore:** Jeder Teil des Backups (innere Archive, Server-Daten, Datenbank-Dumps) wird vor der Rueckfrage
  und vor jeder Aenderung geprueft; ausgepackt wird im Installationsordner, `AH_STAGE_DIR` legt es woandershin
  (R-2097, R-2100, R-2220).
- **Restore:** Ein Backup, das neuer ist als die Installation, bricht mit dem Update-Befehl ab, statt die
  Datenbank zu brechen; der Start wartet, bis alle Dienste gesund sind (`AH_WAIT_TIMEOUT`, Standard 600 s)
  (R-2101); `restore.sh` verlangt dafuer wie `install.sh` und `update.sh` Compose v2.17 und bricht sonst vor
  jeder Aenderung ab.
