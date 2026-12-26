### Fixed

- **Installation:** `install.sh --yes` ohne `--domain` fragt keine Domain mehr ab, auch nicht am Terminal. In einem
  Verzeichnis mit einer fremden `docker-compose.yml` bricht der Installer ab, ohne etwas zu aendern. `install.sh`,
  `agent-install.sh` und `agent-install-bsd.sh` laufen erst, wenn sie vollstaendig heruntergeladen sind.
- **Agent-Installation:** `agent-install.sh` bricht auf einer anderen Architektur als amd64 ab und nennt bei einem
  abgelaufenen Paket-Repo, seit wann es abgelaufen ist, und den Weg (Server aktualisieren) statt eines Netz- oder
  Signaturfehlers.
- **Update:** `update.sh --ref` zurueck auf ein Release mit PostgreSQL 17 bricht ab, bevor es etwas aendert; der
  Weg zurueck ist ein Restore. Eigene Skripte unter `scripts/` bleiben beim Update liegen (Liste `.shipped-paths`).
- **Deinstallation:** `uninstall.sh` bricht ab, wenn die Container des Projekts zu einem anderen Verzeichnis gehoeren.

### Added

- **Frist des Agent-Repos:** `update.sh --check`, ein Lauf ohne neueres Release, `--redeploy` und
  `diagnostics.sh` nennen, bis wann das Agent-Repo gueltig ist, und warnen ab 30 Tagen vor dem Ablauf.
  `diagnostics.sh` nennt die installierte Version aus den Image-Pins der `.env`.
