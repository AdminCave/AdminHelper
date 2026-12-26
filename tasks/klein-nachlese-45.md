# Nachlese 45 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-45 · Review: am Ende
Spec: docs/features/klein-nachlese-45.md (Roadmap R-2609)
Heavy: none — eine Funktion im Monitoring, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Clustername an beiden Stellen auf 200 Zeichen (R-2609)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/objects.py, apps/monitoring/app/routers/agent.py, apps/monitoring/tests/test_exceptions_api.py, changelog.d/klein-nachlese-45.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_exceptions_api.py tests/test_module_boundaries.py) @c0aa37767 2026-12-26T14:00:23+01:00
Review: am Ende (Branch-Review)
Änderung: eine öffentliche Funktion in `objects.py` kürzt einen Attributwert; `_cluster` kürzt damit.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exceptions_api.py tests/test_module_boundaries.py
Doku: changelog.d/klein-nachlese-45.md
