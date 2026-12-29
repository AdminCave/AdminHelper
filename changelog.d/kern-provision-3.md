### Changed

- **Server: Widerruf eines eingeloesten Provision-Tokens:** `DELETE /api/servers/{id}/provision/tokens/{token_id}`
  antwortet mit 409 statt 204, wenn der Agent das Token schon eingeloest hat, auch bei gleichzeitiger Aktivierung; der
  Desktop meldet das und laedt die Liste neu.
