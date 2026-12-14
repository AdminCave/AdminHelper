# Agent-Monitoring: Sammler robuster, Lastabwurf begrenzt — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-37 · Review: pro Task
Spec: docs/features/kern-agent-37.md (Roadmap R-1961, R-2029, R-1962, R-1963, R-1964, R-2028, R-2030, R-2031, R-2156, R-2159, R-2157, R-2158, R-2160, R-2153)
Heavy: linux-full — apps/agent (Monitoring-Sammler, Discovery, systemd-Units); Windows über den PR-Job agent-windows
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Temperaturen: Teilergebnis behalten, doppelte Sensornamen unterscheiden (R-1961, R-2029)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/temperatures.go, apps/agent/internal/monitor/temperatures_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @4a95f09b5 2026-12-14T09:36:17+01:00
Review: approve (.ah-out/review/kern-agent-37/T1.verdict.json)
Änderung: Ein `*sensors.Warnings` als Fehler behält die gelesenen Werte und loggt die Zahl der Warnungen; doppelte `SensorKey` bekommen in Lesereihenfolge `_2`, `_3`. gopsutil-Aufruf über eine Test-Naht.
Beweis: R-1961 temperatures.go:22-25, R-2029 temperatures.go:32-37 (main@970875b74); Test zuerst rot.
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestCollectTemperatures ./internal/monitor/
Doku: → T13

### T2 — Windows-Dienste über die Dienst-API statt sc-query-Etiketten (R-1962)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/scquery.go, apps/agent/internal/monitor/scquery_test.go, apps/agent/internal/monitor/services_windows.go, apps/agent/internal/monitor/inventory.go, apps/agent/internal/monitor/report_golden_test.go, apps/agent/internal/monitor/scmevents.go, apps/agent/internal/monitor/scmevents_test.go, apps/agent/internal/monitor/scmevents_windows_test.go, apps/agent/internal/monitor/servicelogs_windows.go, apps/agent/internal/monitor/services.go, apps/agent/internal/monitor/services_test.go, apps/agent/internal/monitor/services_windows_test.go, apps/agent/internal/monitor/testdata/report/systemd_windows_sc_failed.json, apps/agent/internal/monitor/winevents.go, apps/agent/internal/monitor/winevents_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @af661345b 2026-12-14T09:48:31+01:00
Review: approve (.ah-out/review/kern-agent-37/T2.verdict.json)
Änderung: Inventar über `EnumServicesStatusEx` (golang.org/x/sys/windows); `scServiceHealth` nimmt eine strukturierte Liste (Name, Anzeigename, Status, Exit-Codes) statt Text und bleibt plattformfrei getestet.
Beweis: R-1962 scquery.go:100-121, services_windows.go:36; Test: übersetzte Ausgabe ergab leeres Inventar.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: → T13

### T3 — Kernsammler resources: Plattenbelegung mit Frist (R-1963)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/disks_other.go, apps/agent/internal/monitor/disks_other_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @781467b75 2026-12-14T09:55:33+01:00
Review: approve (.ah-out/review/kern-agent-37/T3.verdict.json)
Änderung: `disk.Usage` je Partition in einer Goroutine mit Frist; eine hängende Partition wird ausgelassen und im Prozess gemerkt, bis ihr Aufruf zurückkehrt. `report.go` bleibt unberührt (PR #792).
Beweis: R-1963 disks_other.go:11-28; Test mit hängender Usage-Naht.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: → T13

### T4 — Lastabwurf mit Pflichtlauf (R-1964)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/loadgate.go, apps/agent/internal/monitor/loadgate_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @a05e97f93 2026-12-14T09:59:34+01:00
Review: approve (.ah-out/review/kern-agent-37/T4.verdict.json)
Änderung: Nach einer Stunde ununterbrochenen Abwurfs misst jeder vierte Lauf wieder alles; gilt für jeden Grund.
Beweis: R-1964 loadgate.go:16-22, :103-105; Test: dauerhaft voller Host wirft nie wieder ab.
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestLoad ./internal/monitor/
Doku: → T13

### T5 — systemd: Fehler von list-unit-files nicht als gesund melden (R-2028)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/services_linux.go, apps/agent/internal/monitor/services_linux_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @2b089c07e 2026-12-14T10:02:25+01:00
Review: approve (.ah-out/review/kern-agent-37/T5.verdict.json)
Änderung: Schlägt `list-unit-files` fehl, fehlt `enabled_inactive` im Block (statt leer) und eine Logzeile nennt den Fehler.
Beweis: R-2028 services_linux.go:49-50.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: keine (Feld fehlt bei Fehler; der Monitoring-Dienst liest das als nicht erhoben)

### T6 — needs-restarting höchstens stündlich (R-2030)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/system_linux.go, apps/agent/internal/monitor/system_linux_test.go, apps/agent/internal/monitor/reportstate.go, apps/agent/internal/monitor/cycle.go, apps/agent/internal/monitor/reportstate_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @5f5061fa0 2026-12-14T10:08:04+01:00
Review: approve (.ah-out/review/kern-agent-37/T6.verdict.json)
Änderung: Das Ergebnis von `needs-restarting -r` gilt eine Stunde, gemerkt im Report-Zustand.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: → T13

### T7 — Netzsummen unter Windows nur über Hardware-Adapter (R-2031)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/collector.go, apps/agent/internal/monitor/collector_test.go, apps/agent/internal/monitor/netphys_windows.go, apps/agent/internal/monitor/netphys_other.go, apps/agent/internal/monitor/netphys_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @3717f8c09 2026-12-14T10:17:31+01:00
Review: approve (.ah-out/review/kern-agent-37/T7.verdict.json)
Änderung: Unter Windows zählen nur Adapter mit `HardwareInterface` (`GetIfEntry2Ex`); neue Dateien mit SPDX-Header; andere Systeme wie bisher.
Beweis: R-2031 collector.go:209-230.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: → T13

### T8 — smartctl höchstens vierfach parallel, überholte Kommentare (R-2156, R-2159)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/smart.go, apps/agent/internal/monitor/smart_test.go, apps/agent/internal/monitor/collector.go, apps/agent/internal/monitor/hostfacts.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @d1271dde1 2026-12-14T10:22:54+01:00
Review: approve (.ah-out/review/kern-agent-37/T8.verdict.json)
Änderung: Semaphor mit vier Plätzen um `querySmartDevice`; Kommentare collector.go:79, hostfacts.go:35, smart.go:101-103 auf den heutigen Stand.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: keine (internes Verhalten)
Abhängt von: T7

### T9 — Marker-Pfade begrenzen, gespeicherter Plan mit Höchstalter (R-2157)  [x]
Komponente: agent · Dateien: apps/agent/internal/discovery/discovery.go, apps/agent/internal/discovery/discovery_test.go, apps/agent/internal/monitor/plan.go, apps/agent/internal/monitor/plan_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @e4a1d00a6 2026-12-14T10:31:38+01:00
Review: approve (.ah-out/review/kern-agent-37/T9.verdict.json)
Änderung: `cleanPath` lehnt Pfade unter /home, /root, /proc, /sys, /dev, /run/user, /tmp ab; ein gespeicherter Plan älter als sieben Tage gilt nicht mehr (keine Proben ohne neuen Plan). Risikopfad: security.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/discovery/ ./internal/monitor/
Doku: → T13

### T10 — serverID im Report-Pfad kodieren (R-2158)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/send/send.go, apps/agent/internal/monitor/send/send_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @98fb3058f 2026-12-14T09:38:27+01:00
Review: approve (.ah-out/review/kern-agent-37/T10.verdict.json)
Änderung: `url.PathEscape(serverID)` wie im Plan-Pfad.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/send/
Doku: keine (Server-IDs sind heute pfadsicher)

### T11 — OPNsense: leere Instanz-ID ergibt keinen Namen name[] (R-2160)  [x]
Komponente: agent · Dateien: apps/agent/internal/opnsense/parse.go, apps/agent/internal/opnsense/parse_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @ddc7bb083 2026-12-14T09:37:30+01:00
Review: approve (.ah-out/review/kern-agent-37/T11.verdict.json)
Änderung: `null` oder `""` als ID ergibt den Dienstnamen ohne Klammern.
Beweis: R-2160 parse.go:375-385; Test zuerst rot.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/opnsense/
Doku: keine

### T12 — Timer ohne wirkungsloses Persistent, Kommentare nennen die echten Stellen (R-2153)  [x]
Komponente: agent · Dateien: apps/agent/systemd/adminhelper-agent.timer, apps/agent/systemd/adminhelper-agent.service, apps/agent/internal/httpclient/httpclient.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @755f32421 2026-12-14T09:43:31+01:00
Review: approve (.ah-out/review/kern-agent-37/T12.verdict.json)
Änderung: `Persistent=true` entfällt; die Kommentare zur „dynamic unit“ und zu `OnFailure` werden richtiggestellt. httpclient.go ist Risikopfad (nur Kommentar): security.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/httpclient/ ./internal/service/
Doku: keine (Verhalten unverändert)

### T13 — Doku und Changelog  [x]
Komponente: scripts · Dateien: changelog.d/kern-agent-37.md, docs/developer/agent.html, docs/en/developer/agent.html, docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/features/kern-agent-37.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @a7aa3831a 2026-12-14T10:40:44+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Agent-Monitoring-Doku DE+EN (Temperaturen, Windows-Dienste, Plattenfrist, Lastabwurf, needs-restarting, Netzsummen, Marker-Pfade, Plan-Höchstalter) und Changelog-Fragment (umlautfrei); Seiten per set-files.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/ DE+EN · changelog.d/kern-agent-37.md
Task-Review: am Ende

### T14 — Marker-Sperre auch für Link-Ziele der privaten Bäume und weitere Container-Bäume (R-2157)  [x]
Komponente: agent · Dateien: apps/agent/internal/discovery/discovery.go, apps/agent/internal/discovery/discovery_test.go, docs/developer/agent.html, docs/en/developer/agent.html, docs/features/kern-agent-37.md, docs/admin/monitoring.html, docs/en/admin/monitoring.html
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @0694c903e 2026-12-14T10:51:41+01:00
Review: approve (.ah-out/review/kern-agent-37/T14.verdict.json)
Änderung: Aus der Abschlussprüfung: `presentPaths` sperrt auch die aufgelösten Ziele der privaten Bäume (ein Baum, der selbst ein Link ist, etwa auf ein Verzeichnis unter /usr oder /var); die Liste nimmt die üblichen Container- und VM-Bäume unter /var/lib auf; gestat't wird der aufgelöste Pfad. Test mit gestubbtem `resolvePath` (erst rot). Risikopfad: security.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/discovery/
Doku: docs/developer/agent.html DE+EN (dazu Windows-Dienste per QueryServiceStatusEx, /proc/thread-self), docs/admin/monitoring.html DE+EN (Pflichtlauf nach einer Stunde Schonung), docs/features/kern-agent-37.md

### T15 — Plattenfrist-Test wartet auf den Start des hängenden Aufrufs (R-1963)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/disks_other_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @2c3819151 2026-12-14T16:50:40+01:00
Review: approve (.ah-out/review/kern-agent-37/T15.verdict.json)
Änderung: Aus der PR-CI (Windows rot): Die sofort abgelaufene Frist kann gewinnen, bevor die Goroutine `usage` aufruft; der Test zählte dann 0 Aufrufe. Der Stub meldet den Start des hängenden Aufrufs, der Test wartet darauf vor der Zählung.
Beweis: PR #803 Lauf 49260167136 (agent-windows, disks_other_test.go:78); lokal `go test -run TestCollectDisksLeavesOutAHangingMount -count=300 -cpu 1,2` 525 rot.
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestCollectDisks -count=300 -cpu 1,2 ./internal/monitor/
Doku: keine (nur Test)

### T16 — Windows-Netzsumme ohne abwesende Hardware-Adapter (R-2031)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/netphys_windows.go, apps/agent/internal/monitor/netphys_windows_test.go, docs/developer/agent.html, docs/en/developer/agent.html
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @957737b73 2026-12-14T17:03:08+01:00
Review: approve (.ah-out/review/kern-agent-37/T16.verdict.json)
Änderung: Aus der PR-CI (Windows rot): `GetIfTable2Ex` liefert auch Phantom-Zeilen entfernter oder abgeschalteter NICs (`HardwareInterface`, `OperStatus` NotPresent), die Get-NetAdapter nicht führt; `hardwareNetTotals` zählte 4 statt 2. Zeilen mit `IfOperStatusNotPresent` fallen weg, der Test vergleicht mit den anwesenden Hardware-Adaptern.
Beweis: PR #803 Lauf 49260167136 (agent-windows, netphys_windows_test.go:33); Probe-Lauf 49326050501 (zwei Zeilen „Microsoft Hyper-V Network Adapter“ mit flags=0x1, oper=6, 0 Byte).
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: docs/developer/agent.html DE+EN (Satz zu hardwareNetTotals)

## Entscheidungen
- Plan: R-2150 (execx.go, PR #792), R-2152 (build-deb.sh, Kevin reiht ein), R-2154 (Kevin-Frage) und R-2021 (mit R-2468) fahren in tasks/kern-agent-39.md.
- Werte: vier smartctl gleichzeitig, needs-restarting eine Stunde, Plan-Höchstalter sieben Tage, Pflichtlauf jeder vierte nach einer Stunde Abwurf; doppelte Sensornamen per Suffix in Lesereihenfolge (hwmon-Nummern können über Neustarts wandern).
- T2: auch die beobachteten Dienste (`collectWatchedServices`) fragen den Dienst-Manager (`QueryServiceStatusEx`, PID) statt `sc queryex`, damit kein Windows-Pfad mehr übersetzte sc-Etiketten liest; die Namensprüfung `reWinServiceName` bleibt. Der Log-Leser bekommt die Dienstliste als Funktion (`windowsLogReader(run, services)`). 15 Dateien, weil jeder Aufrufer und jede Fixture von `parseScQuery` mitzieht; `TestParseScQuery*`, `TestScCode` und `TestScServiceHealthTimedOut` entfallen mit dem Text-Parser bzw. dem sc-Prozess, Ersatz: `TestWindowsServiceEntries*`, `TestScServiceHealthListError`, `TestScServiceHealthIgnoresTheDisplayLanguage`. Fehlertext jetzt `service list failed: <API-Fehler>` (Golden `systemd_windows_sc_failed` nachgezogen). Die sc-Einträge der Allowlist bleiben (nicht Teil der Task, Nachlese).
- T3 (R-1963): Die Frist gilt nur für `disk.Usage`. `disk.Partitions` fragt unter Windows je Netzlaufwerk `GetVolumeInformationW` und kann auf derselben hängenden Freigabe blockieren; das bleibt Restrisiko dieses Zugs und fährt mit dem Windows-Partitionsfund als R-2480 (eigene Zeile, betrifft auch das Verwerfen aller Platten bei einer Warnung). Der Test nutzt eine Fristen-Naht statt einer Uhr, damit kein gesunder Aufruf an eine Zeitgrenze gebunden ist.
- T9 (R-2157): Die Sperrliste der Spec (`/proc`, `/sys`, `/dev` ganz) hätte Katalog-Marker verworfen (`/proc/mdstat` mdadm, `/proc/sys/kernel/tainted` kernel, `/dev/ipmi0` ipmi). Gesperrt sind daher die privaten Bäume `/home`, `/root`, `/tmp`, `/var/tmp`, `/run/user`, `/dev/shm`, `/run/media`, `/var/lib/lxc`, `/var/spool/cron`, `/var/mail` und die Prozess-Einträge `/proc/<pid>`, `/proc/self`, `/proc/thread-self`; `/sys` und das übrige `/dev` bleiben. Geprüft wird auch das Ziel nach dem Auflösen aller Links (`filepath.EvalSymlinks`): ein Pfad, der erst über einen Link privat wird oder sich nicht auflösen lässt, gilt als nicht vorhanden. Windows prüft keine Marker (`markerHost`), daher kein Windows-Eintrag. Ein Plan mit mtime in der Zukunft gilt ebenfalls als abgelaufen. Sperrliste statt Allowlist ist Restrisiko, Frage an Kevin. Das Planalter misst die mtime der Plan-Datei: jeder geholte Plan wird neu geschrieben.
