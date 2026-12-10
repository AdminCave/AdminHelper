### Fixed

- **Monitoring: geschrumpftes App-Backup warnt:** Die Module `gitlab_backup`, `gitlab_backup_docker` und `3cx_backup`
  warnen jetzt wie dokumentiert fuer ein Intervall, wenn die juengste Backup-Datei nur halb so gross ist wie beim Lauf
  davor. Bisher daempfte `consecutive_fails` 3 die Regel weg, die nur einen Lauf lang gilt. Ein Katalog-Check bringt
  seine Daempfung jetzt mit; eine vom Admin geaenderte Daempfung eines Modul-Checks bleibt bei einem Katalog-Update.
