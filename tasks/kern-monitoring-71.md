<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-monitoring-71 — Ausnahmen beim Wechsel der Prüfart — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-71 · Review: am Ende
Spec: docs/features/kern-monitoring-71.md (Roadmap R-2630)
Heavy: none — reine Logik in Route und Vorlagen-Sync, kein Stack-, Gateway- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Der Wechsel der Prüfart beendet die Ausnahmen der alten Liste (R-2630)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/checks.py, apps/monitoring/app/template_sync.py, apps/monitoring/tests/test_checks_crud.py, apps/monitoring/tests/test_template_sync.py, docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-71.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_checks_crud.py tests/test_template_sync.py tests/test_exceptions_api.py) @ed838c4b0 2026-12-26T09:19:20+01:00
Review: am Ende (Branch-Review)
Änderung: `update_check` und der Vorlagen-Sync beenden beim Wechsel der Prüfart die schlichten Ausnahmen der alten Liste.
Beweis: main@987e42198, der neue Test in test_checks_crud.py fällt dort · Dedup-Key: bug:monitoring:checks.py:left-auto
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_checks_crud.py tests/test_template_sync.py tests/test_exceptions_api.py
Doku: docs/developer/monitoring.html, docs/en/developer/monitoring.html, changelog.d/kern-monitoring-71.md

## Entscheidungen
- Kevin 2026-12-26: angenommen.
