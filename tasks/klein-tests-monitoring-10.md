# klein-tests-monitoring-10 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-monitoring-10 · Review: am Ende
Spec: docs/features/klein-tests-monitoring-10.md (Roadmap R-2553)
Heavy: none — eine Route im Monitoring, kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Tasks

### T1 — Umschalten antwortet mit seinem eigenen Ergebnis (R-2553)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/routers/checks.py, apps/monitoring/tests/test_exceptions_api.py, changelog.d/klein-tests-monitoring-10.md
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_exceptions_api.py) @a0b5bad9f 2026-12-26T01:38:16+01:00
Review: am Ende (Branch-Review)
Änderung: `toggle_check` liest `running` nach `flush` und vor dem Commit; Test, der das zweite Umschalten zwischen Commit und Antwort legt (zuerst rot). Dauerlauf 50/50 des Wackler-Tests im Commit-Body.
Beweis: feature/kern-monitoring-68@47069d69b: 1 failed / 9479 passed, `tests/test_exceptions_api.py:1562`.
Dedup-Key: bug:monitoring:tests/test_exceptions_api.py:test_two_toggles_at_once_never_leave_two_skips
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_exceptions_api.py
Doku: changelog.d/klein-tests-monitoring-10.md

## Entscheidungen
