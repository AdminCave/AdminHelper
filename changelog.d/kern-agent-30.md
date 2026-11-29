### Changed

- **Agent: systemctl-Fehler mit Meldung:** Schlaegt ein systemctl-Aufruf des Linux-Agents fehl (FRP-Abgleich,
  `service install`, `service uninstall`, Timer-Aktivierung), nennt der Fehler die Meldung von systemctl statt nur den
  Exit-Status, etwa `Failed to enable unit: Unit /etc/systemd/system/frpc.service is masked` nach
  `systemctl mask frpc`. `service install` und `service uninstall` warten hoechstens 30 Sekunden auf systemctl.
