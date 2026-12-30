# Nachlese 47 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-47 · Review: am Ende
Spec: docs/features/klein-nachlese-47.md (Roadmap R-2646, R-2647, R-2657, R-2658)
Heavy: none — nur Tests, Kommentare und ein ADR
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Agent-Tests: Platten/Sensoren stubben, Kommentare umbrechen (R-2646, R-2647)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/processes_test.go, apps/agent/internal/monitor/report_test.go, apps/agent/internal/monitor/report_golden_linux_test.go, apps/agent/internal/frpc/sync_windows_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @1058e36a9 2026-12-29T21:33:41+01:00
Review: am Ende (Branch-Review)
Änderung: Der Top-Prozess-Test stubbt Platten und Temperaturen; die drei Kommentare werden umbrochen.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (nur Tests)

### T2 — diagnostics_test liest auch `environment:` der Compose-Secrets (R-2657)  [x]
Komponente: scripts · Dateien: scripts/tests/diagnostics_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- diagnostics_test) @ee64224bc 2026-12-29T21:36:36+01:00
Review: am Ende (Branch-Review)
Änderung: Die Namensliste aus docker-compose.yml nimmt auch `environment: NAME` mit Geheimnis-Muster auf.
Verify: bash scripts/dev/verify.sh scripts --strict -- diagnostics_test
Doku: keine (nur Test)

### T3 — Verweise auf die gelöschten Mockups (R-2658)  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/rule_model_prototype.py, docs/adr/0004-monitoring-neuordnung.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_rule_model_prototype.py) @b157b84bc 2026-12-29T21:37:27+01:00
Review: am Ende (Branch-Review)
Änderung: Docstring nennt `exceptions.ts` nicht mehr als vorhanden; zwei ADR-Sätze ins Präteritum.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_rule_model_prototype.py
Doku: docs/adr/0004-monitoring-neuordnung.md

### T4 — Zwei Nits der Abschlussprüfung (R-2646, R-2658)  [x]
Komponente: agent · Dateien: apps/agent/internal/monitor/report_test.go, docs/adr/0004-monitoring-neuordnung.md
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @bd064a5c8 2026-12-29T21:48:03+01:00
Review: am Ende (Branch-Review)
Änderung: Die noch zu lange Kommentarzeile umbrechen; der dritte Mockup-Satz im ADR ins Präteritum.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: docs/adr/0004-monitoring-neuordnung.md
