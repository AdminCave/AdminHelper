# klein-nachlese-39 — Task-Ledger
Status: geplant · Branch: feature/klein-nachlese-39 · Review: am Ende
Spec: docs/features/klein-nachlese-39.md (Roadmap R-2615)
Heavy: none — Tests und eine Zeichengrenze im Diagnosebericht, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Diagnosebericht: Home-Grenze negativ fassen (R-2615)  [ ]
Komponente: desktop-rust · Dateien: apps/desktop/src-tauri/src/diagnostics.rs, changelog.d/klein-nachlese-39.md
Änderung: hinter dem Home-Pfad gilt jedes Zeichen als Grenze, das keinen Namen fortsetzt; erst der rote Test.
Verify: bash scripts/dev/verify.sh desktop-rust --strict -- diagnostics
Doku: changelog.d/klein-nachlese-39.md

### T2 — Agent-Tests: erfolgreiche Verbindung muss ankommen, Import-Blöcke (R-2615)  [ ]
Komponente: agent · Dateien: apps/agent/internal/probe/peer_freebsd_test.go, apps/agent/internal/enroll/renew_test.go, apps/agent/internal/enroll/enroll_test.go
Änderung: der Erfolgsfall unter FreeBSD scheitert, wenn der Listener nichts annimmt; die eigenen Importe stehen in
einem eigenen Block.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Tests)

### T3 — Desktop-UI-Tests: keine Frist unter 90 s (R-2615)  [ ]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/mockups/monitoring-neu/views/limits.test.ts, apps/desktop/ui/src/mockups/monitoring-neu/views/sorting.test.ts, apps/desktop/ui/src/mockups/monitoring-neu/views/views.test.ts, apps/desktop/ui/src/pages/Notifications.test.ts
Änderung: die eigenen Test- und `describe`-Fristen von 20, 40 und 60 s fallen weg, es gilt `testTimeout`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/mockups/monitoring-neu/views src/pages/Notifications.test.ts
Doku: keine (Tests)

## Entscheidungen
