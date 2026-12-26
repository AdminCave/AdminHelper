### Fixed
- **Restore der Datenbank:** `pg-restore.sh` spielt einen Dump in einer Transaktion ein. Ist der Dump beschaedigt oder
  abgeschnitten, bleiben die vorherigen Daten erhalten; bisher waren sie dann weg (R-2619).
