### Fixed

- **Restore:** Bricht `restore.sh` auf einem frischen Host ab, bevor die `.env` aus dem Backup an ihrem Platz ist,
  bleibt keine Arbeitskopie mit den Secrets des Backups mehr liegen; `uninstall.sh` raeumt auch eine nach `kill -9`
  zurueckgebliebene (R-2225).
