# ops-19 — Backup-Ordner, Rollback-Restore, Upgrade-Pfad-Test

Roadmap: R-1841, R-1846, R-1849, R-1847 (Zug `tasks/ops-19.md`).

## Problem
- **R-1841:** Der optionale Dienst `pg-backup` läuft als root im Container und hat `./backups` ganz als Bind-Mount.
  Dort liegen auch die Archive von `backup.sh`, die `restore.sh` und `update.sh` als Backups des Hosts behandeln.
  Dateien des Containers und Backups des Hosts teilen sich so einen Ordner.
- **R-1846:** Rollt `update.sh` zurück, nachdem die neue Version die Datenbank schon migriert hat, verweist der
  Hinweis auf `./scripts/restore.sh`. Das ist nach dem Rollback die Datei der alten Version. Deren
  `pg_restore --clean` kann neuere Tabellen mit Fremdschlüsseln nicht entfernen (v0.47.0 vor R-1686), der Restore
  scheitert, und die migrierten Daten bleiben stehen.
- **R-1849:** `upgrade_path_test.sh` pinnt im Release-Stack alle Dienste auf die Vorversion, nur `db-init` nicht. Dessen
  Image ist im Release `server:latest`, die Rollen des alten Stands legt also das neueste Image an.
- **R-1847:** `upgrade_path_test.sh` gibt das Admin-Token des Test-Stacks als Argument an `upgrade_exceptions.py`.
  `e2e_api` macht es genauso.

## Ziel
- `pg-backup` schreibt nach `./backups/pg/` (im Container weiter `/backups`). Er läuft als uid `postgres` des Images,
  ohne Capabilities. `install.sh` und `update.sh` legen `backups/pg/` für diese uid an (0700).
  `update.sh` verschiebt Dumps eines früheren `pg-backup` aus `backups/` dorthin. Archive von `backup.sh` bleiben in
  `backups/`, der Container erreicht sie nicht (Kevin 2026-11-29: „Eigener Dump-Ordner“).
- Der Rollback-Zweig „Datenbank schon migriert“ legt die `restore.sh` der Zielversion als
  `./scripts/restore-<ziel>.sh` ab, und der Hinweis nennt genau diese Datei (Kevin 2026-11-29: „Neue restore.sh
  behalten“).
- `compose.prev.yml` pinnt `db-init` auf `server:$PREV_VER`.
- Das Token geht als Umgebungsvariable an beide Helfer, `upgrade_exceptions.py` und `e2e_api.py`.

**Nicht-Ziele:** eine Signatur für Backups; eine Änderung an `backup.sh`; ein anderer Ort für die Archive.

## Betroffene Komponenten und Dateien
`docker-compose.yml` (`pg-backup`), `scripts/pg-backup.sh`, `scripts/pg-restore.sh` (Pfade im Hinweis),
`scripts/install.sh`, `scripts/update.sh`, `scripts/tests/update_test.sh`, `scripts/tests/install_test.sh`,
`scripts/tests/backup_restore_test.sh`, `scripts/tests/upgrade_path_test.sh`, `scripts/tests/upgrade_exceptions.py`,
`scripts/tests/e2e_api.py`, `scripts/tests/lib_e2e_stack.sh`, `apps/server/tests/test_compose_hardening.py`,
`apps/server/tests/test_env_parity.py`.

## Datenmodell, API, Migrationen
Keine. Kein Alembic, keine API.

## Trade-offs
- **Ordner statt Signatur:** Ein eigener Mount zieht die Grenze im Dateisystem, mit wenig Code. Eine Signatur der
  Archive wäre stärker, aber Alt-Backups haben keine.
- **Nicht-root ohne Capabilities:** Der Ordner muss vorher für die uid des Images bereitstehen. Legt `docker compose`
  ihn selbst an (root, 0755), schreibt der Dienst nicht. Der Backup-Check des Monitoring meldet das dann
  („keine Datei“), und die Doku nennt `update.sh` als Weg zum Anlegen.
- **Ziel-`restore.sh` als eigene Datei:** Der Rollback bleibt vollständig, alle übrigen Laufzeitdateien sind auf dem
  alten Stand. Nur der Weg zurück zu den Daten nutzt den neueren Restore, der die Datenbank zuerst leert (R-1686).

## Risiken und Rollback
Update- und Install-Pfad, Container-Rechte. Der Beweis: `update_test.sh`, `install_test.sh`,
`backup_restore_test.sh`, dazu im Sammellauf die Schritte upgrade-path und backup-restore auf der VM. Jede Task
ist ein eigener Commit und für sich zurücknehmbar.

## Doku-Impact
`docs/admin/betrieb.html` und EN (Ort der Dumps, Rechte), `docs/admin/monitoring.html` und EN (Backup-Check:
Hostpfad), die Update-Doku (Rollback-Hinweis), `changelog.d/ops-19.md`.

## Offene Fragen
Keine. Beide Weichen hat Kevin am 2026-11-29 gestellt.
