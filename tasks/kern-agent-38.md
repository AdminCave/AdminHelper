# Agent: systemd-Units nachschärfen, Sonden robuster — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-38 · Review: pro Task
Spec: docs/features/kern-agent-38.md (Roadmap R-2025, R-1965, R-2032, R-2033, R-2034, R-2035, R-2036, R-2037, R-2038, R-2161, R-2162)
Heavy: scenario --tunnel — neue Sandbox-Direktiven in frpc.service wirken auf den Tunnel-Datenpfad (Agent-frpc → frps → Visitor); ask-first. Die Agent-Unit und die Sonden fährt dazu der Sammellauf linux-full mit allen Collector-Werkzeugen (Notiz R-2025)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — frpc.service: Sandbox ergänzen (R-2025)  [x]
Komponente: agent · Dateien: apps/agent/systemd/frpc.service, apps/agent/internal/service/service_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @e73386694 2026-12-10T13:37:25+01:00
Review: approve (.ah-out/review/kern-agent-38/T1.verdict.json)
Änderung: frpc.service bekommt die Direktiven aus der Roadmap-Notiz: Capability-Satz leer bzw. minimal, `AmbientCapabilities=`, `PrivateDevices`, `ProtectKernelLogs`, `ProtectHostname`, `ProtectProc=invisible`, `SystemCallArchitectures=native` und `SystemCallFilter=@system-service`. Ein Test liest die ausgelieferte Unit und hält die Direktiven fest.
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestPackagedFrpcUnit ./internal/service/
Doku: → T12

### T2 — adminhelper-agent.service: Sandbox-Grundsatz (R-2025)  [x]
Komponente: agent · Dateien: apps/agent/systemd/adminhelper-agent.service, apps/agent/internal/service/service_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @4d4b268b2 2026-12-10T13:41:04+01:00
Review: approve (.ah-out/review/kern-agent-38/T2.verdict.json)
Änderung: Die Agent-Unit bekommt `ProtectKernelModules`, `ProtectKernelTunables`, `ProtectClock`, `RestrictSUIDSGID`, `LockPersonality` und `RestrictNamespaces`, aber nichts, was Collector-Werkzeuge (docker, smartctl, pvesh, dnf) oder das Schreiben von /etc/frp und das Selbst-Update brechen würde. Ein Test hält die Direktiven fest.
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestPackagedUnit ./internal/service/
Doku: → T12

### T3 — Panic-Schutz für Hilfs-Goroutinen (R-2032)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/sensor_local.go, apps/agent/internal/probe/wmi_windows.go, apps/agent/internal/probe/winviews_windows.go, apps/agent/internal/probe/probe.go, apps/agent/internal/probe/probe_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @a1faafd24 2026-12-10T13:44:45+01:00
Review: approve (.ah-out/review/kern-agent-38/T3.verdict.json)
Änderung: Ein gemeinsamer Helfer fängt eine Panic in `untilDone`, `wmiQuery.run` und `winUpdates` wie `callSensor` (lokales Log, fester Fehler über den Kanal); der WMI-Slot wird weiter frei. Test: eine Panic unter `untilDone` über `callSensor` liefert den Fehler, der Prozess lebt.
Beweis: Audit 2026-12-09 AGP-01, main@970875b74 sensor_local.go:716 (Goroutine ohne recover)
Verify: bash scripts/dev/verify.sh agent --strict -- -run Panic ./internal/probe/
Doku: keine (internes Verhalten, keine dokumentierte Zusage geändert)

### T4 — Konfigurationstest durch Signal beendet: Fehler statt Befund (R-1965)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/app_web.go, apps/agent/internal/probe/app_conftest.go, apps/agent/internal/probe/app_samba.go, apps/agent/internal/probe/sensor_app.go, apps/agent/internal/probe/app_web_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @3b9df15b3 2026-12-10T13:48:27+01:00
Review: approve (.ah-out/review/kern-agent-38/T4.verdict.json)
Änderung: Ein `*exec.ExitError` mit `ExitCode() < 0` (oder 137/143 eines Shell-Wrappers) ist ein Fehler der Sonde, kein `config_ok=false`; ein Helfer in `sensor_app.go` dient allen drei Sichten.
Beweis: Audit 2026-12-09 AGP-02, main@970875b74 app_web.go:98 (jeder ExitError wird config_ok=false)
Verify: bash scripts/dev/verify.sh agent --strict -- -run Config|Testparm|Signal ./internal/probe/
Doku: keine (Fehlalarm-Fix, Check-Semantik unverändert dokumentiert)

### T5 — log-Sensor zählt Einträge über JSON (R-2033)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/sensor_log.go, apps/agent/internal/probe/sensor_log_test.go, apps/agent/internal/allowlist/allowlist.go, apps/agent/internal/allowlist/allowlist_test.go, apps/agent/internal/execx/execx.go, apps/agent/internal/execx/execx_unix_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @ca4672d13 2026-12-10T14:02:55+01:00
Review: approve (.ah-out/review/kern-agent-38/T5.verdict.json)
Änderung: `countJournal` ruft `--output=json --output-fields=PRIORITY` und zählt Zeilen (ein Eintrag je Zeile); der Cursor bleibt. Test mit JSON-Stub samt mehrzeiliger MESSAGE.
Beweis: Audit 2026-12-09 AGP-03, main@970875b74 sensor_log.go:125
Verify: bash scripts/dev/verify.sh agent --strict -- -run Journal|SensorLog|Log|Allowlist|RunReader ./internal/probe/ ./internal/allowlist/ ./internal/execx/
Doku: keine (Zählweise wie dokumentiert)

### T6 — Ausgabe von pm2 und smbstatus begrenzen (R-2034)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/app_pm2.go, apps/agent/internal/probe/app_samba.go, apps/agent/internal/probe/app_pm2_unix_test.go, apps/agent/internal/probe/app_samba_test.go, apps/agent/internal/probe/sensor_app.go, apps/agent/internal/probe/sensor_log_test.go, apps/agent/internal/probe/app_repo_test.go, apps/agent/internal/execx/execx.go, apps/agent/internal/execx/execx_unix_test.go, apps/agent/internal/allowlist/allowlist.go, apps/agent/internal/allowlist/allowlist_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @6a7fd5ed0 2026-12-10T14:10:59+01:00
Review: approve (.ah-out/review/kern-agent-38/T6.verdict.json)
Änderung: `pm2 jlist` und `smbstatus` laufen über `runCapped` mit festem Deckel; mehr Ausgabe ist ein Fehler der Sonde, der Lauf lebt. Stellen, die stderr lesen, bleiben unberührt.
Beweis: Audit 2026-12-09 AGP-04, main@970875b74 app_pm2.go:73 (runTool ohne Deckel)
Verify: bash scripts/dev/verify.sh agent --strict -- -run PM2|Pm2|Samba|Smbstatus|RunCapped|Log ./internal/probe/ ./internal/execx/ ./internal/allowlist/
Doku: keine (interner Deckel)

### T7 — Benutzerwechsel ohne runuser (R-2035)  [x]
Komponente: agent · Dateien: apps/agent/internal/execx/execx.go, apps/agent/internal/execx/execx_unix.go, apps/agent/internal/execx/execx_test.go, apps/agent/internal/probe/sensor_sql.go, apps/agent/internal/probe/app_pm2.go, apps/agent/internal/probe/app_backup.go, apps/agent/internal/probe/app_moodle.go, apps/agent/internal/allowlist/allowlist.go, apps/agent/internal/execx/execx_other.go, apps/agent/internal/execx/execx_unix_test.go, apps/agent/internal/probe/sensor_sql_test.go, apps/agent/internal/probe/app_pm2_unix_test.go, apps/agent/internal/probe/app_backup_test.go, apps/agent/internal/probe/app_moodle_linux_test.go, apps/agent/internal/probe/app_moodle_windows.go, apps/agent/internal/probe/sensor_app.go, apps/agent/internal/probe/sensor_log_test.go, apps/agent/internal/allowlist/allowlist_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @746c313b7 2026-12-10T14:25:37+01:00
Review: approve (.ah-out/review/kern-agent-38/T7.verdict.json)
Änderung: `execx` bekommt einen Lauf „als Nutzer“ über `SysProcAttr.Credential` (uid, gid, Gruppen aus `os/user`, dazu `HOME` und `USER`); die vier Aufrufer starten `psql`, `pm2`, BackupPC und `php` damit direkt, die Allowlist führt die Werkzeuge selbst. Das Zeitlimit trifft das Werkzeug; keine PAM-Sitzung mehr.
Beweis: Audit 2026-12-09 AGP-05, main@970875b74 sensor_sql.go:261 (runuser je Aufruf)
Verify: bash scripts/dev/verify.sh agent --strict -- -run CommandAs|RunAs|Postgres|SqlSensor|PM2|Pm2|Backup|Moodle|Allowlist ./internal/execx/ ./internal/probe/ ./internal/allowlist/
Doku: → T12

### T8 — Thin-Pools über dmsetup statt lvs (R-2036)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/host_storage.go, apps/agent/internal/probe/host_storage_test.go, apps/agent/internal/allowlist/allowlist.go, apps/agent/internal/allowlist/allowlist_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @f020917ad 2026-12-10T14:30:05+01:00
Review: approve (.ah-out/review/kern-agent-38/T8.verdict.json)
Änderung: `lvmThin` liest `dmsetup status --target thin-pool` (belegte und gesamte Daten- und Metadatenblöcke, Modus) statt `lvs`; Parser-Tests mit rw, ro, out_of_data_space und needs_check.
Verify: bash scripts/dev/verify.sh agent --strict -- -run Thin|Lvm|Dmsetup|Allowlist ./internal/probe/ ./internal/allowlist/
Doku: → T12 (monitoring.html Zeile lvm-thin, agent.html Freigabeliste, DE+EN)

### T9 — Merkliste umgeleiteter Ports im Report-Zustand (R-2037)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/guard.go, apps/agent/internal/probe/guard_test.go, apps/agent/internal/monitor/reportstate.go, apps/agent/internal/monitor/report.go, apps/agent/internal/monitor/reportstate_test.go, apps/agent/internal/monitor/cycle.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @054efd44a 2026-12-10T14:38:07+01:00
Review: approve (.ah-out/review/kern-agent-38/T9.verdict.json)
Änderung: Die Merkliste geht über `Access` in den Report-Zustand und wird beim Start geladen; ein alter Zustand ohne Feld bleibt lesbar. Test: zwei Läufe mit gespeichertem und neu geladenem Zustand, der zweite verbindet nicht.
Beweis: Audit 2026-12-09 AGP-07, main@970875b74 guard.go:460 (Merkliste nur im Prozess)
Verify: bash scripts/dev/verify.sh agent --strict -- -run Redirect|ReportState ./internal/probe/ ./internal/monitor/
Doku: keine (interner Zustand)

### T10 — win_updates hält das letzte Ergebnis; repadmin absolut (R-2038, R-2161)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/winviews_windows.go, apps/agent/internal/probe/winviews_test.go, apps/agent/internal/probe/winviews.go, apps/agent/internal/probe/app_net.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @4df20d177 2026-12-10T14:45:44+01:00
Review: approve (.ah-out/review/kern-agent-38/T10.verdict.json)
Änderung: Eine Suche, die über das Zeitlimit läuft, legt ihr Ergebnis mit Zeitstempel ab; der nächste Aufruf nimmt es bis zu einem Höchstalter, und eine laufende Suche wird nicht doppelt gestartet. `repadmin` wird wie `appcmd` über `<System32>\repadmin.exe` adressiert. Tests auf Windows (CI-Job), lokal per `GOOS=windows go vet`.
Beweis: Audit 2026-12-09 AGP-08/AGP-09, main@970875b74 winviews_windows.go:109 und :26
Verify: bash scripts/dev/verify.sh agent --strict -- -run WinUpdates|Repadmin ./internal/probe/
Doku: keine (Werte der Sicht unverändert)

### T11 — UrBackup: Rundenzahl begrenzen (R-2162)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/app_backup.go, apps/agent/internal/probe/app_backup_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @98cffff4c 2026-12-10T14:48:29+01:00
Review: approve (.ah-out/review/kern-agent-38/T11.verdict.json)
Änderung: Die Obergrenze der PBKDF2-Runden sinkt auf eine Größenordnung über UrBackups Vorgabe; darüber `ErrDenied`. Test knapp über der Grenze.
Verify: bash scripts/dev/verify.sh agent --strict -- -run UrBackup|Urbackup ./internal/probe/
Doku: keine (interne Grenze)

### T12 — Doku und Changelog  [x]
Komponente: scripts · Dateien: changelog.d/kern-agent-38.md, docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/agent.html, docs/en/developer/agent.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @3e09a6595 2026-12-10T14:55:03+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Changelog-Fragment (umlautfrei); die Absätze zur Sandbox der Units und zum Benutzerwechsel ohne runuser in der Agent-Doku DE+EN, falls dort beschrieben (Dateien per set-files); dazu T8: Zeile `lvm-thin` in `docs/admin/monitoring.html` (dmsetup statt lvs, nur aktive Pools, kein LVM-Lock mehr) und die Freigabeliste in `docs/developer/agent.html`, DE+EN; T7: Zusatzgruppen nur aus `/etc/group`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: changelog.d/kern-agent-38.md · docs/ DE+EN
Task-Review: am Ende

### T13 — Doku: Sandbox der Units  [x]
Komponente: scripts · Dateien: docs/developer/agent.html, docs/en/developer/agent.html, docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @f687d9aa3 2026-12-10T15:10:28+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fund der Abschlussprüfung (wichtig, Kriterium 6): der Unit-Absatz der Agent-Doku nennt die Sandbox-Direktiven beider Units und ihre beiden Tests; der Betriebsabschnitt „Ressourcen-Deckel“ sagt, welche Sandbox gilt und wie man eine zu enge per `systemctl edit` zurücknimmt, DE+EN.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/ DE+EN
Task-Review: am Ende

## Entscheidungen
- T2: ProtectClock aus dem Audit-Vorschlag bleibt draußen: es impliziert DeviceAllow=char-rtc r, und ein explizites DeviceAllow schließt unter DevicePolicy=auto alle übrigen Geräte (smartctl, ipmitool, RAID-Werkzeuge; systemd.exec(5), systemd.resource-control(5) lokal gelesen, systemd 257).
- T7: Die Allowlist führt Läufe als anderer Nutzer in einer eigenen Tabelle `asCommands` (exakter Name, erstes Argument der Nutzer, root nie); BackupPC bleibt auf seine zwei Pfade gepinnt. Der Nutzer wird über `os/user` aufgelöst wie schon in `pm2Home`; ein unbekannter Nutzer ist `ErrUnsupported`, kein Start. Kein Test, der nur als root läuft (SKIP = rot): der echte Benutzerwechsel ist Teil der Heavy-Frage an Kevin.
- T7 (Prüfrunde 1): Der Lauf als Nutzer bekommt eine eigene Sitzung (`Setsid`, ohne `Setpgid` und `Setctty`), gebaut an einer Stelle (`commandAs`) für `RunAs` und `RunCappedAs`; uid 0 wird abgelehnt. Zusatzgruppen kommen aus `/etc/group` (`os/user` ohne cgo), nicht aus NSS (LDAP/sssd) wie bei runuser (initgroups); für postgres, backuppc und Webserver-Nutzer reicht das, T12 nennt es.
- T8: Statt `lvs` fragt der Sensor `dmsetup status --target thin-pool --noflush` ab. Das Feld `--noflush` verhindert, dass der Pool für den Bericht seine Metadaten auf die Platte schreibt; der Aufruf ist ein reiner ioctl, sperrt kein LVM und scannt keine PV. Zählt jetzt nur noch aktive Pools, weil inaktive nicht gemappt sind (lvs hatte sie mit 0 % gezählt). Als fehlgeschlagen gilt jeder Modus außer `rw`, dazu `needs_check` und `Fail`. Prozent = used/total, auf zwei Stellen gerundet wie bei lvs. Ob dmsetup beim Auflisten den Gerätenamen voranstellt, sagt die Manpage nicht (nicht verifiziert): Der Parser sucht `<start> <länge> thin-pool` und kommt mit und ohne Namen aus.
- T9: Die Merkliste der Umleitungen geht nicht über `probe.Access`, sondern über `probe.LoadRedirects`/`KeptRedirects`. Sie ist prozessweit, weil der Guard jeder Verbindung sie ohne `Access` liest; ein Feld in `Access` müsste trotzdem in die globale Liste kopiert werden. Gespeichert wird sie als `redirects` (Adresse:Port → Unix-Zeit) im Report-Zustand, auch nach einem verlorenen Push. Ein Zustand ohne das Feld liest sich leer, abgelaufene Einträge fallen beim Laden weg, und ein Zeitstempel aus der Zukunft zählt ab jetzt.
- T10: Das Zeitlimit-Ergebnis hält `lateResult` in `winviews.go`, ohne Build-Tag und damit auch unter Linux getestet. Ein Aufruf wartet zuerst auf eine neue Suche. Überholt die Suche die Probe, liefert er das letzte gute Ergebnis bis `wuaKeep` (6 h); eine fehlgeschlagene Suche löscht es nicht. Eine laufende Suche wird nicht neu gestartet. `repadmin` wird wie `appcmd` über `GetSystemDirectory` adressiert; die Allowlist zählt nach dem Basisnamen ohne `.exe` (`allowlist.Key`), sie bleibt unverändert. Mit dem absoluten Pfad meldet `exec` ein fehlendes Werkzeug als `fs.ErrNotExist` statt `exec.ErrNotFound` (`lp_windows.go`); `runAppTool` zählt beides als nicht installiert, Test `TestRepadminMissingIsUnsupported`. Den Aufruf selbst baut und vettet der Windows-CI-Job.
