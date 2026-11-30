### Changed

- **Backups: pg-backup schreibt nach backups/pg:** Der optionale Dienst `pg-backup` legt seine Dumps in
  `./backups/pg/` ab und laeuft als Benutzer `postgres` des Images ohne Capabilities. `install.sh` und `update.sh`
  legen den Ordner an (nur fuer diesen Benutzer zugaenglich), `update.sh` verschiebt Dumps eines frueheren
  `pg-backup` aus `./backups/` dorthin. Die Archive von `backup.sh` bleiben in `./backups/`.

### Fixed

- **Update: Rollback nach einer Migration nennt den passenden Restore:** Hat die neue Version die Datenbank schon
  migriert, legt `update.sh` beim Zuruecksetzen die `restore.sh` der neuen Version als
  `scripts/restore-<ziel>.sh` ab und nennt diese Datei im Hinweis. Die `restore.sh` des alten Stands konnte die
  Tabellen der migrierten Datenbank nicht immer leeren.
