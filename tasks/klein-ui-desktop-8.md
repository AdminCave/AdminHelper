# Desktop-UI: Aufraeumen, Zug 8 — Task-Ledger
Status: bereit · Branch: feature/klein-ui-desktop-8 · Review: am Ende
Spec: docs/features/klein-ui-desktop-8.md (Roadmap R-2203, R-0734)
Heavy: none — kein Stack-, Gateway-, PKI- oder Journey-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Mockup-Baum loeschen  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/mockups, apps/desktop/ui/mockup.html, apps/desktop/ui/src/styles/tokens.test.ts, apps/desktop/ui/src/styles/tokens.source.test.ts, DEVELOPMENT.md, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/adr/0004-monitoring-neuordnung.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @627cdcb07 2026-12-29T14:47:23+01:00
Review: am Ende (Branch-Review)
Änderung: Baum und Einstiegsseite entfernen; die beiden Token-Tests verlieren ihre Mockup-Ausnahme (R-2203). Mehr als acht Dateien, weil es eine reine Loeschung ist.
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: DEVELOPMENT.md (Abschnitt zum Mockup entfaellt), docs/developer/monitoring.html DE+EN und ADR 0004 (Mockup geloescht, Stand in der git-Historie)
Test-Löschung: apps/desktop/ui/src/mockups/monitoring-neu/ObjectRow.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/details.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/exceptions.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/fixtures.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/fixtures/scale.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/grammar.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/isolation.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/views/ExceptionDialog.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/views/limits.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/views/overview.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/views/servers.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/views/sorting.test.ts::* — Test des geloeschten Mockups (R-2203); apps/desktop/ui/src/mockups/monitoring-neu/views/views.test.ts::* — Test des geloeschten Mockups (R-2203)

### T2 — Dev-Server: server.ws statt server.hmr  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/vite.config.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @e11770a79 2026-12-29T14:58:35+01:00
Review: am Ende (Branch-Review)
Änderung: Protokoll, Host und Port der Dev-WebSocket stehen unter `server.ws`, gegen die Typen des gepinnten Vite und seine Doku geprueft (R-0734).
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: keine (nur Entwickler-Konfiguration)

### T3 — Agent-Doku: Windows-Status ohne verwaisten Namen  [x]
Komponente: scripts · Dateien: docs/developer/agent.html, docs/en/developer/agent.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @759697fa3 2026-12-29T17:41:45+01:00
Review: am Ende (Branch-Review)
Änderung: STOPPED stand im Code nur in den geloeschten Mockups; die Doku nennt die Windows-Zustaende als Woerter statt als Code-Namen (PR-CI #925, doc-smoke --env).
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: docs/developer/agent.html, docs/en/developer/agent.html
Task-Review: am Ende
