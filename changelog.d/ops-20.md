### Security

- **Install/Update: Dump-Ordner von pg-backup strenger vorbereitet:** `install.sh` und `update.sh` setzen die Rechte
  der Dumps in `backups/pg/` nur noch als deren Benutzer. Steht an Stelle von `backups/pg` ein Link, ersetzen sie
  ihn durch den Ordner; das Ziel des Links bleibt unberuehrt.

### Fixed

- **Update: Name der behaltenen restore.sh:** Nach einem Rollback heisst die behaltene `restore.sh` der Zielversion
  nur dann `scripts/restore-<version>.sh`, wenn die Version die Form eines Releases hat, sonst
  `scripts/restore-target.sh`.
