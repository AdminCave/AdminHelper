# klein-nachlese-38 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-38 · Review: am Ende
Spec: docs/features/klein-nachlese-38.md (Roadmap R-2590, R-2604, R-2608)
Heavy: linux-full — geänderte Desktop-Journeys (drei Live-Specs des Monitorings)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Tasks

### T1 — Verwaiste Teile der alten Server-Ansicht entfernen, Nits aus P2c (R-2590, R-2608)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/ui/src/components/monitoring/MonSparkline.svelte, apps/desktop/ui/src/components/monitoring/MonSparkline.test.ts, apps/desktop/ui/src/styles/app.css, apps/desktop/ui/src/lib/stores/monitoring.ts, apps/desktop/ui/src/lib/stores/monitoring.test.ts, apps/desktop/ui/src/lib/models/checkDetails.ts, apps/desktop/ui/src/lib/models/checkDetails.test.ts, apps/desktop/ui/src/lib/models/monitoring.ts, apps/desktop/ui/src/lib/models/monitoring.test.ts, apps/desktop/ui/src/lib/models/monitoringText.ts, apps/desktop/ui/src/lib/models/monitoringText.test.ts, apps/desktop/ui/src/components/monitoring/card/MonCard.svelte, apps/desktop/ui/src/components/monitoring/card/MonCard.test.ts, apps/desktop/ui/src/components/monitoring/ExceptionDialog.svelte, apps/desktop/ui/src/components/monitoring/ExceptionDialog.test.ts, apps/desktop/e2e/test/specs/monitoring-server-page.live.js, apps/desktop/e2e/test/specs/monitoring-cross.live.js, apps/desktop/e2e/test/specs/monitoring-check.live.js, apps/desktop/ui/src/lib/api/monitoring.ts
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips @e22c1d83f 2026-12-26T01:20:55+01:00
Review: am Ende (Branch-Review)
Änderung: `MonSparkline` samt `.mon-spark*`, `ignoreService`, `serviceDetails`, `backupGuestDetails`, `cardStatus`, `statusClass`, `cardSummary`, Prop `note` von `MonCard`, `.mon-chip-row`, `.mon-hero-badge-row`, `.mon-period-selector` entfernen, dazu was dadurch verwaist. Der Ausnahme-Dialog wählt `leadMetric` vor (Test zuerst rot). Live-Specs: Chart-Werte statt nur `aria-expanded`, Scrub-Text prüfen, zwei Kommentare. Mehr als acht Dateien, weil fast alles Löschungen sind.
Test-Löschung: apps/desktop/ui/src/components/monitoring/MonSparkline.test.ts::* — die Komponente entfällt; apps/desktop/ui/src/lib/stores/monitoring.test.ts::masks [, * and ? so the entry matches the name and nothing else — ignoreService entfällt; apps/desktop/ui/src/lib/stores/monitoring.test.ts::keeps the check as it was and reports a failed PUT — ignoreService entfällt; apps/desktop/ui/src/lib/stores/monitoring.test.ts::puts the answer of the PUT in place of the check — ignoreService entfällt; apps/desktop/ui/src/lib/models/checkDetails.test.ts::returns valid details unchanged — serviceDetails entfällt; apps/desktop/ui/src/lib/models/checkDetails.test.ts::drops a field of the wrong type — serviceDetails entfällt; apps/desktop/ui/src/lib/models/checkDetails.test.ts::returns valid details unchanged and ignores the fields of the guest beside them — backupGuestDetails entfällt; apps/desktop/ui/src/lib/models/checkDetails.test.ts::keeps an empty job list: no job covers the guest — backupGuestDetails entfällt; apps/desktop/ui/src/lib/models/checkDetails.test.ts::drops a field of the wrong type and a job that is no object — backupGuestDetails entfällt; apps/desktop/ui/src/lib/models/monitoring.test.ts::a card with a hint shows info, a problem still wins (R-1280) — cardStatus entfällt; apps/desktop/ui/src/lib/models/monitoring.test.ts::maps status to css class — statusClass entfällt; apps/desktop/ui/src/lib/models/monitoringText.test.ts::counts the problems by status, worst first — cardSummary entfällt; apps/desktop/ui/src/lib/models/monitoringText.test.ts::counts the checks when nothing is wrong — cardSummary entfällt; apps/desktop/ui/src/components/monitoring/card/MonCard.test.ts::shows the note while closed and renders the actions beside the toggle — das Prop note entfällt, der Test prüft weiter die Aktionen
Verify: bash scripts/dev/verify.sh desktop-ui --strict
Doku: keine (toter Code und Vorauswahl ohne dokumentiertes Verhalten)

### T2 — `_free_ports` bei niedrigem ephemeren Bereich (R-2604)  [x]
Komponente: server · Dateien: apps/server/tests/test_frps_supervisor_policy.py, tasks/klein-tests-server-15.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frps_supervisor_policy.py) @c18a31f8c 2026-12-26T01:24:48+01:00
Review: am Ende (Branch-Review)
Änderung: untere Grenze nie unter 1024, mit Test bei gestubter Grenze (zuerst rot); die Zahl im alten Ledger an den Code angleichen.
Beweis: `apps/server/tests/test_frps_supervisor_policy.py:96` `randrange(below - 12000, below - count)` bei `below` < 12000.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor_policy.py
Doku: keine (nur Test)

### T3 — Kommentar zum Load-Gate bei `consecutive_fails` > 1 (R-2608)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/agent.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_agent_report.py) @19bec0e2d 2026-12-26T01:25:36+01:00
Review: am Ende (Branch-Review)
Änderung: Kommentar an `objects["rest"] = shedding`, was bei `consecutive_fails` > 1 gilt; kein Verhalten.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_agent_report.py
Doku: keine (Kommentar)

### T4 — Funde der Abschlussprüfung: Chart-Warten in der Live-Spec (R-2608)  [x]
Komponente: desktop-ui · Dateien: apps/desktop/e2e/test/specs/monitoring-server-page.live.js, apps/desktop/ui/src/lib/models/checkDetails.test.ts, changelog.d/klein-nachlese-38.md
Evidenz: run.sh[quick] desktop-ui: 1 passed, 0 failed, 17 skipped, 0 test-skips (-- src/lib/models/checkDetails.test.ts) @6d2755ba4 2026-12-26T01:35:30+01:00
Review: am Ende (Branch-Review)
Änderung: die Spec wartet in der Schublade auf den uPlot-Chart (`.mon-chart-container .uplot`) mit `REFRESH_WAIT`, nicht auf `.time-chart`, das es dort nicht gibt; verwaister Kommentar im Test weg; Changelog-Fragment zur Vorauswahl im Ausnahme-Dialog.
Verify: bash scripts/dev/verify.sh desktop-ui --strict -- src/lib/models/checkDetails.test.ts
Doku: changelog.d/klein-nachlese-38.md

## Entscheidungen
- T3: Den Query-Test zu `proxmox_backup_excluded`/`_stopped` aus R-2608 gibt es schon
  (`test_backup_metrics_read_the_guests_left_out_and_stopped_too`); keine Änderung.
- T1: Zum Nit „Agent-Timer im Teillauf ohne Docker“ (monitoring-check.live.js) reicht ein Kommentar: der
  Orchestrator lässt den Agent genau einmal melden.
