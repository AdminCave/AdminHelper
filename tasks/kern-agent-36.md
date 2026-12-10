# Agent: Identität, Paket-Upgrade, Dienst, Health-Gate — Task-Ledger
Status: erledigt · Branch: feature/kern-agent-36 · Review: pro Task
Spec: docs/features/kern-agent-36.md (Roadmap R-1960, R-2149, R-2021, R-2023, R-2155, R-2022, R-2026, R-2027, R-2151)
Heavy: linux-full — apps/agent (Enrollment/Renew, deb-Maintainer-Skripte, Dienst); Sammellauf mit upgrade_path; Windows über den PR-Job agent-windows
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Issuer-Antwort vor dem Ersetzen der Identität prüfen (R-1960)  [x]
Komponente: agent · Dateien: apps/agent/internal/enroll/enroll.go, apps/agent/internal/enroll/enroll_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @2d9203bc8 2026-12-10T16:57:20+01:00
Review: approve (.ah-out/review/kern-agent-36/T1.verdict.json)
Änderung: `Submit` (oder `Store` vor dem Stagen) prüft: `fullchain` und `chain` parsen als PEM-Zertifikate, der öffentliche Schlüssel des Leafs passt zum eigenen Schlüssel, das Leaf verifiziert gegen `chain`. Scheitert eine Prüfung, gibt es einen Fehler, und die alte Identität bleibt unverändert. Test: je Fehlerform (kein PEM, fremder Schlüssel, Leaf nicht von `chain` signiert) ein Fehler, und die gespeicherte Identität ist bytegleich.
Beweis: Audit 2026-12-09 AGT-01, main@970875b74 apps/agent/internal/enroll/enroll.go:124 (nur „nicht leer“ geprüft)
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/enroll/
Doku: → T9

### T2 — Commit der Identität vollendet sich nach einem Absturz (R-2149)  [x]
Komponente: agent · Dateien: apps/agent/internal/enroll/enroll.go, apps/agent/internal/enroll/enroll_test.go, apps/agent/internal/enroll/renew.go, apps/agent/internal/enroll/renew_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @07f42bccf 2026-12-10T17:07:44+01:00
Review: approve (.ah-out/review/kern-agent-36/T2.verdict.json)
Änderung: `stageIdentity` schreibt nach dem Stagen und vor dem ersten Rename eine Marker-Datei (fsync) mit den drei Temp-Namen und löscht sie nach `syncDir`. `RemoveStaleTemps` fährt einen Commit mit Marker zu Ende (verbleibende Temps umbenennen, Marker löschen) und löscht nur Temps ohne Marker. Test: Abbruch nach dem ersten und nach dem zweiten Rename (Seam), dann `RemoveStaleTemps`. Danach passen Schlüssel und Zertifikat zusammen (neues Paar). Ohne Marker werden die Temps gelöscht wie bisher.
Beweis: Audit 2026-12-09 AGT-09, main@970875b74 apps/agent/internal/enroll/enroll.go:269 (drei Renames ohne Roll-forward)
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/enroll/
Doku: → T9
Abhängt von: T1

### T3 — deb-Upgrade lässt Tunnel und Timer bis postinst laufen (R-2021)  [~] (verschoben in kern-agent-37: nach zwei Prüfrunden offener Blocker (Neuinstallation aus dpkg-Zustand rc ruft postinst configure <alt>; Unterscheidung braucht preinst))
Komponente: agent · Dateien: apps/agent/deb/DEBIAN/prerm, apps/agent/deb/DEBIAN/postinst, apps/agent/cmd/adminhelper-agent/packaging_deb_test.go, apps/agent/cmd/adminhelper-agent/packaging_rpm_test.go
Änderung: `prerm upgrade|failed-upgrade` stoppt nichts mehr. `postinst configure` mit alter Version (`$2` gesetzt) ruft kein `enable` auf, sondern `try-restart` für Timer und `frpc.service` (frpc nur mit `frpc.toml`). Eine Neuinstallation läuft wie bisher. Folge: Wer den Timer abgeschaltet hat (`service uninstall`, R-2023), dem schaltet ihn das nächste Upgrade nicht wieder ein. Test im deb-Harness: Upgrade, das nach `prerm` abbricht, lässt Timer und frpc laufen; vollständiges Upgrade lässt beide laufen; abgeschalteter Timer bleibt nach dem Upgrade aus.
Beweis: Audit 2026-12-09 AGT-02, main@970875b74 apps/agent/deb/DEBIAN/prerm:13 (Stopp schon im prerm)
Verify: bash scripts/dev/verify.sh agent --strict -- -run TestDEB ./cmd/adminhelper-agent/
Doku: → T9

### T4 — service uninstall stoppt den Tunnel und meldet Fehler; FreeBSD-Install atomar (R-2023, R-2155)  [x]
Komponente: agent · Dateien: apps/agent/internal/service/service_linux.go, apps/agent/internal/service/service_linux_uninstall_test.go, apps/agent/internal/service/service_freebsd.go, apps/agent/internal/service/service_freebsd_test.go, apps/agent/internal/service/install_binary.go, apps/agent/internal/service/install_binary_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @eb249121e 2026-12-10T17:13:36+01:00
Review: approve (.ah-out/review/kern-agent-36/T4.verdict.json)
Änderung: Linux: `Uninstall` stoppt und deaktiviert Timer und `frpc.service`, löscht keine Unit-Dateien mehr (Paketbesitz), lädt neu und liefert bei einem gescheiterten Schritt einen Fehler statt der Erfolgszeile; eine fehlende Unit gilt nicht als Fehler. FreeBSD: `Uninstall` stoppt `adminhelper_frpc` und schaltet es ab, dazu entfernt es den Cron-Eintrag wie bisher; `Install` schreibt das Binary in eine Temp-Datei im Zielverzeichnis, fsync, Rename. Tests: aufgezeichnete systemctl- bzw. service-Aufrufe (Seam), Fehler bei gescheitertem disable, Unit-Dateien bleiben; ein abgebrochenes Kopieren lässt das alte Binary unverändert. Neue Testdatei mit SPDX-Header (`reuse annotate`).
Beweis: Audit 2026-12-09 AGT-04, main@970875b74 apps/agent/internal/service/service_linux.go:52; AGT-15 apps/agent/internal/service/service_freebsd.go:61
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/service/
Doku: → T9

### T5 — Health-Gate wertet das Ergebnis des Zyklus (R-2022)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/run.go, apps/agent/cmd/adminhelper-agent/run_windows.go, apps/agent/cmd/adminhelper-agent/health.go, apps/agent/cmd/adminhelper-agent/health_test.go, apps/agent/cmd/adminhelper-agent/run_windows_test.go, apps/agent/cmd/adminhelper-agent/run_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @cde1d6e94 2026-12-10T17:20:12+01:00
Review: approve (.ah-out/review/kern-agent-36/T5.verdict.json)
Änderung: `cycle` liefert den Fehler von `runOnce`; `serve` verwirft ihn wie bisher. Die Health-Entscheidung zieht in eine plattformneutrale Datei `health.go` (SPDX): gesund nach dem ersten Zyklus ohne Fehler, ein von Stop abgebrochener Zyklus zählt nicht. `run_windows.go` verdrahtet sie. Test auf Linux: Zyklus mit Fehler markiert nicht, danach markiert ein Zyklus ohne Fehler genau einmal.
Beweis: Audit 2026-12-09 AGT-03, main@970875b74 apps/agent/cmd/adminhelper-agent/run_windows.go:24 (nur „Zyklus beendet“)
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/
Doku: → T9

### T6 — Selbst-Update-Kette Ende zu Ende auf Windows (R-2026)  [x]
Komponente: agent · Dateien: apps/agent/internal/selfupdate/chain_windows_test.go, apps/agent/internal/selfupdate/apply_windows.go, apps/agent/internal/selfupdate/e2e_windows.go, apps/agent/cmd/adminhelper-agent/e2e.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @9192fcd42 2026-12-10T17:26:44+01:00
Review: approve (.ah-out/review/kern-agent-36/T6.verdict.json)
Änderung: Ein Test mit `//go:build windows` baut den Agenten, registriert ihn als temporären Dienst und spielt die Kette Dienst → abgelöster Helfer → Tausch → Health einmal mit Erfolg und einmal mit Rollback (Release meldet nie gesund) durch. Danach räumt er den Dienst ab. Er läuft im PR-Job `agent-windows` (Admin). Lokal kompiliert er nur über `GOOS=windows go vet`; Beleg ist der grüne CI-Job, Ergebnis im Commit-Body bzw. im PR. SPDX-Header.
Beweis: Audit 2026-12-09 AGT-07, main@970875b74 apps/agent/internal/selfupdate/apply_windows.go:187 (Kette nirgends Ende zu Ende)
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/selfupdate/
Doku: keine (nur Test)
Abhängt von: T5

### T7 — Wartefristen der Agent-Tests auf 30 s (R-2027)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/run_test.go, apps/agent/cmd/adminhelper-agent/run_windows_test.go, apps/agent/cmd/adminhelper-agent/run_signal_test.go, apps/agent/internal/enroll/renew_test.go, apps/agent/internal/frpc/sync_flow_test.go, apps/agent/cmd/adminhelper-agent/run.go, apps/agent/internal/selfupdate/chain_windows_test.go, apps/agent/internal/selfupdate/apply_windows.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @dfd53b196 2026-12-10T17:35:41+01:00
Review: approve (.ah-out/review/kern-agent-36/T7.verdict.json)
Änderung: Jede Stelle, die mit 2 s auf eine Bedingung wartet (`within(…, 2*time.Second, …)`, `time.After(2 * time.Second)`), bekommt eine Obergrenze von 30 s. Stub-Laufzeiten, die keine Frist sind (`stubProcesses`), bleiben. `execx_unix_test.go` fährt in kern-agent-37 mit (Überschneidung mit kern-agent-38).
Beweis: Audit 2026-12-09 AGT-08, main@970875b74 apps/agent/cmd/adminhelper-agent/run_test.go:76
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/ ./internal/enroll/ ./internal/frpc/
Doku: keine (nur Tests)
Abhängt von: T2, T5

### T8 — Betriebsfehler ohne Usage und ohne doppelte Meldung (R-2151)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/main.go, apps/agent/cmd/adminhelper-agent/main_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @d8f1894e1 2026-12-10T17:46:41+01:00
Review: approve (.ah-out/review/kern-agent-36/T8.verdict.json)
Änderung: Die Root-Command setzt `SilenceUsage` und `SilenceErrors`; `main` druckt den Fehler einmal auf stderr. Ein falsches Argument zeigt weiter die Usage (cobra-Argumentfehler über `SetFlagErrorFunc` bzw. Args-Prüfung). Test: Betriebsfehler ergibt genau eine Fehlerzeile ohne „Usage:“; unbekanntes Flag zeigt die Usage.
Beweis: Audit 2026-12-09 AGT-11, main@970875b74 apps/agent/cmd/adminhelper-agent/main.go:58
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/
Doku: → T9

### T9 — Doku und CHANGELOG  [x]
Komponente: scripts · Dateien: docs/admin/agent-deployment.html, docs/en/admin/agent-deployment.html, docs/developer/agent.html, docs/en/developer/agent.html, changelog.d/kern-agent-36.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @6355276c9 2026-12-10T17:49:05+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: `agent-deployment.html` DE+EN: `service uninstall` unter Linux (Timer und frpc aus, Units bleiben beim Paket, Fehler statt Erfolgsmeldung) und FreeBSD (frpc aus); den Satz zum Paket-Upgrade erst mit R-2021 (nach kern-agent-37 verschoben). `developer/agent.html` DE+EN: Zeilen `service.Install()` (FreeBSD: atomarer Tausch des Binarys) und `service.Uninstall()` (Linux: Timer, Service, frpc per `disable --now`, Units bleiben, Fehler statt Erfolgszeile; FreeBSD: zusätzlich `adminhelper_frpc faststop`/`disable`); Health-Gate (R-2022), falls dort beschrieben. `changelog.d/kern-agent-36.md` (umlautfrei) mit `### Fixed` für R-1960, R-2149, R-2022, R-2023, R-2155, R-2151.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/admin/agent-deployment.html DE+EN · docs/developer/agent.html DE+EN · changelog.d/kern-agent-36.md
Task-Review: am Ende

### T10 — Fehlendes Pflicht-Flag zeigt wieder die Usage (Abschlussprüfung, R-2151)  [x]
Komponente: agent · Dateien: apps/agent/cmd/adminhelper-agent/main.go, apps/agent/cmd/adminhelper-agent/main_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @eeb49ebbd 2026-12-10T18:01:02+01:00
Review: approve (.ah-out/review/kern-agent-36/T10.verdict.json)
Änderung: cobra prüft Pflicht-Flags und Flag-Gruppen erst nach PersistentPreRun; der Hook setzt `SilenceUsage` daher nur, wenn `ValidateRequiredFlags` und `ValidateFlagGroups` nil liefern. Test: `provision` ohne Pflicht-Flags, ohne Token-Flag und mit beiden Token-Flags zeigt die Usage.
Verify: bash scripts/dev/verify.sh agent --strict -- ./cmd/adminhelper-agent/
Doku: keine (stellt das in T9 dokumentierte Verhalten her)

### T11 — SCM-Ereignisse: Bytes ohne UTF-8 beenden das Lesen nicht (Merge Queue #798)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/scmevents.go, apps/agent/internal/monitor/scmevents_test.go, apps/agent/internal/monitor/scmevents_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped @489a2b051 2026-12-10T18:46:02+01:00
Review: approve (.ah-out/review/kern-agent-36/T11.verdict.json)
Beweis: merge_group-Lauf 48605001804, Job „Go Agent (test, Windows)“: scmevents_windows_test.go:66 „event 15: XML syntax error on line 1: invalid UTF-8“. Der neue TestSelfUpdateChainEndToEnd startet den echten Dienst, dessen Anzeigename einen Gedankenstrich trägt; sein Ereignis 7036 steht danach im System-Log. Auf main 15 von 15 grün.
Änderung: `parseScmCrashes` ersetzt Bytes ohne UTF-8 vor dem Dekodieren durch U+FFFD wie `parseWinLogEvents`; bisher endete das Lesen am ersten solchen Byte und spätere Absturz-Ereignisse gingen verloren. Der Host-Test liest die Ausgabe ebenso. Test: ein Absturz nach einem Ereignis mit ungültigem Byte wird gefunden.
Verify: bash scripts/dev/verify.sh agent --strict -- ./internal/monitor/
Doku: keine (Fehlerbehebung ohne dokumentiertes Verhalten)

## Entscheidungen
- R-2150, R-2152, R-2153 fahren in kern-agent-37 (überlappen feature/kern-agent-38: execx.go, systemd-Units, service_linux_test.go); R-2154 dort nach Kevins Antwort (Release-Schlüssel).
- T4 testet Linux in einer neuen Datei `service_linux_uninstall_test.go`, weil `service_linux_test.go` auf feature/kern-agent-38 geändert wird.
- T1 prüft in `Store` (dort liegt der Schlüssel), vor `EnsureDataDir`; die Kette wird zum `NotBefore` des Leafs verifiziert (der Issuer klemmt das Leaf in die Gültigkeit des Intermediates, die Agent-Uhr kann nachgehen).
- T4: atomarer Binary-Tausch als `installBinary` in `install_binary.go` (`!windows`), damit sein Test auf Linux läuft; die FreeBSD-Tests (`service_freebsd_test.go`) sind hier nur übersetzt (`GOOS=freebsd go test -c`), CI fährt für FreeBSD nur vet und Build. Linux erkennt eine fehlende Unit über `systemctl show --property=LoadState --value` (`not-found`), `-P` bräuchte systemd 246.
- T5: `runCycle` liefert jeden Phasenfehler (`failed`) neben dem permanenten; das Health-Gate wertet `failed`, `run --once` behält als Exit-Code nur den permanenten (Prüfer-Blocker Runde 1).
- T6: Der Kettentest startet den Helfer `self-update-apply` selbst; den signierten Fetch und den Start durch den Dienst lässt er aus (kein Release-Schlüssel im Test). Die Test-Binaries baut er mit Build-Tag `e2e`: kürzere Health-Frist (`selfupdate/e2e_windows.go`, dafür `healthTimeout`/`healthPoll` als var) und `main.e2eBrokenCycle` für den Rollback (`cmd/adminhelper-agent/e2e.go`). Release-Builds tragen beides nicht. Er braucht Admin und einen Host ohne Agent (sonst Fatal, kein Skip); lokal nur `GOOS=windows go vet`, Beleg ist der Job `agent-windows` im PR.
- T7: Die Frist in `frpc/sync_flow_test.go` und `enroll/renew_test.go` wird 15 s statt 30 s: sie muss das Ende des ctx vom eigenen 30-s-Timeout des Clients unterscheiden. T7 nimmt die Prüfer-Nits aus T5 (doppelter Doc-Kommentar in `run.go`) und T6 (Kettentest prüft den Health-Rollback und das Datenverzeichnis, räumt mit `--purge` auf; Kommentar zu `healthTimeout`) mit.
- T11: Aus der Merge Queue (Abschnitt 4.7, echt rot): der Branch macht den Fehler sichtbar, der auf main schon steckt. Der Abgleich nicht-ASCII-Anzeigenamen zwischen sc query und wevtutil (verschiedene Codepages) bleibt außerhalb; eigene Roadmap-Zeile.
