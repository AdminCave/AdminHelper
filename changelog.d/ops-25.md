### Added

- **Backup: `backup.sh --keep N`:** Nach einem gelungenen Backup loescht `backup.sh --keep N` die aeltesten eigenen
  Archive im Zielordner, bis N uebrig sind; das neue bleibt immer, umbenannte und fremde Dateien bleiben stehen.
  `update.sh` nennt nach seinem Backup die Zahl der Vollbackups und ab vier den Befehl zum Ausduennen, loescht
  selbst aber nichts.

### Fixed

- **Betrieb: update, backup und restore laufen nicht mehr gleichzeitig:** `update.sh`, `backup.sh` und `restore.sh`
  nehmen eine gemeinsame Sperre im Installationsverzeichnis (`.adminhelper-ops.lock`); ein zweiter Aufruf bricht ab,
  ohne etwas zu aendern, und nennt den Grund. Das Backup, das `update.sh` selbst startet, laeuft unter dessen Sperre.
