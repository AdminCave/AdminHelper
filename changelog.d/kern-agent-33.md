### Changed

- **Agent: `service install` unter Linux verweist auf die Pakete:** Unter Linux richten das deb/rpm-Paket oder
  `scripts/agent-install.sh` den Agent und seine systemd-Units ein, `provision` schaltet den Timer ein.
  `adminhelper-agent service install` schreibt dort keine eigenen Units mehr, sondern lehnt mit diesem Hinweis ab.
  Windows und FreeBSD bleiben unveraendert, `service uninstall` auch.
