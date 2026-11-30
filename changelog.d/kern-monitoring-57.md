### Changed

- **Monitoring-API: Template-Zuweisung begrenzt Hostname und Servername:** `POST /templates/{id}/assign` nimmt
  `hostname` und `server_name` mit hoechstens 255 Zeichen an, wie die Server-ID; laenger gibt 422.
- **Monitoring-API: Listen eines Checks lesen sich immer als Liste:** `GET /checks` liefert `ignore`,
  `ignore_mounts`, `ignore_devices`, `ignore_containers` und `exclude_vmids` stets als Liste, auch ohne Ausnahme
  und auch wenn `ignore` als kommagetrennter Text gespeichert ist. Schreiben nimmt weiter beide Formen an.
