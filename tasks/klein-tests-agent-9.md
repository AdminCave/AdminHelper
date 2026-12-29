# Agent-Tests: Restlücken — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-agent-9 · Review: pro Task
Spec: docs/features/klein-tests-agent-9.md (Roadmap R-0597, R-0789, R-2261, R-2335)
Heavy: none — Unit-Tests und Test-Nähte, kein Stack-, PKI- oder Install-Pfad; Windows-Tests fährt die PR-CI.
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — provision 0700, Log-Rückfall, lumberjack-Kommentar, Dienstname (R-0597)  [x]
Komponente: agent · Dateien: apps/agent/internal/provision/provision_test.go, apps/agent/internal/logging/logging_test.go, apps/agent/internal/frpc/sync_windows_test.go, apps/agent/internal/service/service_windows.go, apps/agent/cmd/adminhelper-agent/run_windows.go, apps/agent/internal/service/selfupdate_windows.go, apps/agent/internal/selfupdate/chain_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @ce28d0772 2026-12-29T11:43:35+01:00
Review: approve (.ah-out/review/klein-tests-agent-9/T1.verdict.json)
Änderung: Test, dass provision ohne Monitor-Key ein 0755-Datenverzeichnis auf 0700 setzt; Test, dass `Init` bei scheiterndem Service-Reporter weiter nach stdout loggt und kein agent.log anlegt; Kommentar zu den Open-Flags berichtigt; der Dienstname ist eine exportierte Konstante in `service`, `run_windows.go` nutzt sie.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests und eine interne Konstante)

### T2 — Monitor-Init: Fehlerart, Pin-Fälle, Kommentar (R-0789)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/push_test.go, apps/agent/internal/monitor/push/init.go, apps/agent/internal/frpc/servertoml_test.go, apps/agent/internal/monitor/push/init_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @6e19a2796 2026-12-29T11:55:26+01:00
Review: approve (.ah-out/review/klein-tests-agent-9/T2.verdict.json)
Änderung: Der Insecure-Fehlertest prüft die Meldung; neue Tests für leere Kette (Naht um den Zertifikatsabruf) und Pin-Schreibfehler; der Kommentar zum Test-Push sagt nur, was die Assertion belegt; der bloße `err == nil` in servertoml_test prüft die Meldung.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests und eine Test-Naht)

### T3 — Diagnosebericht: Aufräumen nach Schreibfehler (R-0789)  [x]
Komponente: agent · Dateien: apps/agent/internal/diagnostics/diagnostics.go, apps/agent/internal/diagnostics/diagnostics_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @5c85d4fde 2026-12-29T12:03:10+01:00
Review: approve (.ah-out/review/klein-tests-agent-9/T3.verdict.json)
Änderung: Naht um das Schreiben des Berichts; Test, dass ein Schreibfehler als Fehler herauskommt und keine Datei liegen bleibt.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests und eine Test-Naht)

### T4 — Report-Tests ohne Platten und Sensoren des Testrechners (R-2261)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/report_test.go, apps/agent/internal/monitor/report_golden_linux_test.go, apps/agent/internal/monitor/report.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @8f04bb800 2026-12-29T12:18:42+01:00
Review: approve (.ah-out/review/klein-tests-agent-9/T4.verdict.json)
Änderung: `stubReportHost` stubbt Platten- und Temperaturabruf; ein Test prüft, dass beide im Report ankommen.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T5 — WMI: Panic im Abfrage-Goroutine wird Fehler (R-2335)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/wmi_windows.go, apps/agent/internal/probe/wmi_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @f348fd0c0 2026-12-29T12:36:07+01:00
Review: approve (.ah-out/review/klein-tests-agent-9/T5.verdict.json)
Änderung: Naht um `wmi.QueryNamespace`; Windows-Test, dass eine Panic darin als Fehler der Abfrage zurückkommt.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests und eine Test-Naht)

## Entscheidungen
