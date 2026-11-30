### Fixed

- **Docker: Image-Signatur uebersteht einen kurzen Ausfall des Token-Dienstes:** `docker.yml` versucht Signieren und
  Pruefen der Images je bis zu viermal (30, 60 und 90 s Pause). Bisher liess ein einzelnes 503 des OIDC-Dienstes von
  GitHub das Image unsigniert, weil cosign die Token-Anfrage nur bei einem Netzfehler wiederholt.
