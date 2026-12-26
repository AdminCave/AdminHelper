# klein-nachlese-39 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-39 · Review: am Ende
Spec: docs/features/klein-nachlese-39.md (Roadmap R-2615)
Heavy: none — Tests und eine Zeichengrenze im Diagnosebericht, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Diagnosebericht: Home-Grenze negativ fassen (R-2615)  [x]
Komponente: desktop-rs · Dateien: apps/desktop/src-tauri/src/diagnostics.rs, changelog.d/klein-nachlese-39.md
Evidenz: run.sh[quick] desktop-rs: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- diagnostics) @2a4e2517b 2026-12-26T02:30:55+01:00
Review: am Ende (Branch-Review)
Änderung: hinter dem Home-Pfad gilt jedes Zeichen als Grenze, das keinen Namen fortsetzt; erst der rote Test.
Verify: bash scripts/dev/verify.sh desktop-rs --strict -- diagnostics
Doku: changelog.d/klein-nachlese-39.md

### T2 — Agent-Tests: erfolgreiche Verbindung muss ankommen, Import-Blöcke (R-2615)  [x]
Komponente: agent · Dateien: apps/agent/internal/probe/peer_freebsd_test.go, apps/agent/internal/enroll/renew_test.go, apps/agent/internal/enroll/enroll_test.go
Evidenz: run.sh[quick] agent: 2 passed, 0 failed, 16 skipped, 0 test-skips @8e3073e29 2026-12-26T02:34:45+01:00
Review: am Ende (Branch-Review)
Änderung: der Erfolgsfall unter FreeBSD scheitert, wenn der Listener nichts annimmt; die eigenen Importe stehen in
einem eigenen Block.
Verify: bash scripts/dev/verify.sh agent --strict
Doku: keine (Tests)

### T3 — Desktop-UI-Tests: keine Frist unter 90 s (R-2615)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/mockups/monitoring-neu/views/limits.test.ts, apps/desktop/ui/src/mockups/monitoring-neu/views/sorting.test.ts, apps/desktop/ui/src/mockups/monitoring-neu/views/views.test.ts, apps/desktop/ui/src/pages/Notifications.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/mockups/monitoring-neu/views src/pages/Notifications.test.ts) @6a98dd9d0 2026-12-26T02:38:44+01:00
Review: am Ende (Branch-Review)
Änderung: die eigenen Test- und `describe`-Fristen von 20, 40 und 60 s fallen weg, es gilt `testTimeout`.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/mockups/monitoring-neu/views src/pages/Notifications.test.ts
Doku: keine (Tests)

### T4 — Funde der Abschlussprüfung: übrige Test-Fristen unter 90 s (R-2615)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/infra/tabs/TunnelsTab.test.ts, apps/desktop/ui/src/components/ConnectionEditor.tabs.test.ts, apps/desktop/ui/src/components/connections/ConnectionInspector.test.ts, apps/desktop/ui/src/components/monitoring/MonHeartbeatBar.test.ts, apps/desktop/ui/src/components/monitoring/MonSparkline.test.ts, apps/desktop/ui/src/components/monitoring/section/ServiceList.test.ts, apps/desktop/ui/src/components/monitoring/section/ExpandChart.test.ts, apps/desktop/ui/src/mount.smoke.test.ts, apps/desktop/ui/src/mockups/monitoring-neu/views/limits.test.ts, apps/desktop/ui/src/mockups/monitoring-neu/views/views.test.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/components/infra/tabs/TunnelsTab.test.ts src/components/ConnectionEditor.tabs.test.ts src/components/connections/ConnectionInspector.test.ts src/components/monitoring/MonHeartbeatBar.test.ts src/components/monitoring/MonSparkline.test.ts src/components/monitoring/section/ServiceList.test.ts src/components/monitoring/section/ExpandChart.test.ts src/mount.smoke.test.ts src/mockups/monitoring-neu/views/limits.test.ts src/mockups/monitoring-neu/views/views.test.ts) @05577e915 2026-12-26T02:54:15+01:00
Review: am Ende (Branch-Review)
Änderung: `vi.setConfig({ testTimeout: 60_000 })` und `MOUNT_TIMEOUT_MS` fallen weg, die Kommentare zu den alten
5 s ebenso.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/components/infra/tabs/TunnelsTab.test.ts src/components/ConnectionEditor.tabs.test.ts src/components/connections/ConnectionInspector.test.ts src/components/monitoring/MonHeartbeatBar.test.ts src/components/monitoring/MonSparkline.test.ts src/components/monitoring/section/ServiceList.test.ts src/components/monitoring/section/ExpandChart.test.ts src/mount.smoke.test.ts src/mockups/monitoring-neu/views/limits.test.ts src/mockups/monitoring-neu/views/views.test.ts
Doku: keine (Tests)

## Entscheidungen
- Der FreeBSD-Erfolgsfall aus T2 ist nicht auf FreeBSD gelaufen, nur `GOOS=freebsd go vet`; die Datei läuft erst auf
  der Pool-Box.
