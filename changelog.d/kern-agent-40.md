### Changed

- **Agent-Pakete:** deb und rpm legen `frpc.service`, `adminhelper-agent.service` und `adminhelper-agent.timer`
  nach `/usr/lib/systemd/system` statt nach `/etc/systemd/system`. Eigene Overrides unter `/etc/systemd/system`
  haben damit Vorrang, und `systemctl mask frpc` greift wieder. Ein Upgrade aktiviert Timer und (provisioniert)
  frpc mit `systemctl reenable` neu, damit keine Verknuepfung auf die alte Unit-Datei zeigt.
