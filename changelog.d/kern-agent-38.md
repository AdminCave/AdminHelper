### Changed

- **Agent: Programme als anderer Nutzer ohne runuser:** psql, pm2, BackupPC und die Moodle-Pruefungen startet der Agent direkt als ihr Nutzer — Nutzer, Gruppe und Zusatzgruppen (aus /etc/group) setzt der Kernel beim Start, in einer eigenen Sitzung ohne Terminal, ohne PAM-Sitzung und damit ohne Auth-Log-Zeilen je Lauf; das Zeitlimit trifft das Werkzeug selbst.
- **Agent: Thin-Pools ueber dmsetup statt lvs:** Die Ansicht lvm-thin liest dmsetup status --target thin-pool --noflush, nur aktive Pools, ohne LVM-Sperre und ohne die PVs zu lesen (keine schlafende Platte wird geweckt); ein schreibgeschuetzter oder pruefbeduerftiger Pool (needs_check) ist critical.
- **Agent: Sandbox der systemd-Units:** frpc.service laeuft ohne Capabilities, nur mit IP-Sockets, mit Syscall-Filter @system-service und eigenen Geraeten; adminhelper-agent.service schuetzt Kernel-Module und -Parameter und verbietet Namespaces, set-id-Dateien und Personality-Wechsel.

### Fixed

- **Agent: Panic in Hilfs-Goroutinen:** Eine Panic beim Warten auf einen Sensor, in einer WMI-Abfrage oder in der Windows-Update-Suche beendet nicht mehr den Agenten, sondern wird ein Fehler der Sonde.
- **Agent: Konfigurationstest durch Signal beendet:** Ein Konfigurationstest, den ein Signal beendet, ist ein Fehler der Sonde statt eines Befunds config_ok=false.
- **Agent: log-Sensor zaehlt mehrzeilige Eintraege einmal:** Das Journal wird ueber JSON gezaehlt, ein Eintrag mit mehrzeiliger Meldung zaehlt nur einmal.
- **Agent: Ausgabe von pm2 und smbstatus begrenzt:** Mehr Ausgabe als der Deckel ist ein Fehler der Sonde, der Lauf lebt.
- **Agent: umgeleitete Ports ueber Laeufe hinweg:** Die Merkliste umgeleiteter Ports bleibt im Report-Zustand und gilt auch fuer den naechsten oneshot-Lauf.
- **Agent: Windows-Update-Suche ueber ihre Frist:** Eine Suche, die laenger als die Probe laeuft, laeuft weiter; ihr Ergebnis beantwortet die naechsten Proben bis zu sechs Stunden, und eine laufende Suche startet nicht doppelt.
- **Agent: repadmin aus dem Systemverzeichnis:** repadmin startet wie appcmd ueber seinen absoluten Pfad; ein fehlendes Werkzeug macht die Ansicht nicht unterstuetzt statt fehlerhaft.
- **Agent: UrBackup-Anmeldung begrenzt die Rundenzahl:** Eine Salt-Antwort mit mehr als 100000 PBKDF2-Runden wird abgelehnt, bevor der Agent hasht.
