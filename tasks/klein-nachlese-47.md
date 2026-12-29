# Nachlese 47 — Task-Ledger
Status: geplant · Branch: feature/klein-nachlese-47 · Review: am Ende
Spec: docs/features/klein-nachlese-47.md (Roadmap R-2646, R-2647, R-2657, R-2658)
Heavy: none — nur Tests, Kommentare und ein ADR
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Agent-Tests: Platten/Sensoren stubben, Kommentare umbrechen (R-2646, R-2647)  [ ]
Komponente: go-agent · Dateien: apps/agent/internal/monitor/processes_test.go, apps/agent/internal/monitor/report_test.go, apps/agent/internal/monitor/report_golden_linux_test.go, apps/agent/internal/frpc/sync_windows_test.go
Änderung: Der Top-Prozess-Test stubbt Platten und Temperaturen; die drei Kommentare werden umbrochen.
Verify: bash scripts/dev/verify.sh go-agent --strict
Doku: keine (nur Tests)

### T2 — diagnostics_test liest auch `environment:` der Compose-Secrets (R-2657)  [ ]
Komponente: scripts · Dateien: scripts/tests/diagnostics_test.sh
Änderung: Die Namensliste aus docker-compose.yml nimmt auch `environment: NAME` mit Geheimnis-Muster auf.
Verify: bash scripts/dev/verify.sh scripts --strict -- diagnostics_test
Doku: keine (nur Test)

### T3 — Verweise auf die gelöschten Mockups (R-2658)  [ ]
Komponente: monitoring · Dateien: apps/monitoring/tests/rule_model_prototype.py, docs/adr/0004-monitoring-neuordnung.md
Änderung: Docstring nennt `exceptions.ts` nicht mehr als vorhanden; zwei ADR-Sätze ins Präteritum.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_rule_model_prototype.py
Doku: docs/adr/0004-monitoring-neuordnung.md
