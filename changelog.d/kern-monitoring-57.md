### Changed

- **Monitoring-API: Template-Zuweisung begrenzt Hostname und Servername:** `POST /templates/{id}/assign` nimmt
  `hostname` und `server_name` mit hoechstens 255 Zeichen an, wie die Server-ID; laenger gibt 422.
