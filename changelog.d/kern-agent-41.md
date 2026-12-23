### Fixed

- **Agent-Pakete (deb/rpm):** Ein Upgrade stoppt Timer und Tunnel nicht mehr; bricht es ab, bleibt der Host
  erreichbar. Eine abgeschaltete Unit (`adminhelper-agent.timer`, `frpc.service`) bleibt nach dem Upgrade aus,
  eingeschaltete starten neu. Installation und Neuinstallation nach `apt remove`/`dnf remove` schalten wie bisher ein.

### Changed

- **Agent (Windows-Self-Update):** Der Agent pinnt eine Liste von Release-Schluesseln statt eines einzelnen, damit
  ein kuenftiger Schluesselwechsel ohne Bruch moeglich ist; heute steht dort weiter nur der bisherige Schluessel.
