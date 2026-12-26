<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-monitoring-70 — Eine Ausnahme an einem Dienst gilt auch im Modus `list` — Task-Ledger
Status: erledigt · Branch: feature/kern-monitoring-70 · Review: pro Task
Spec: docs/features/kern-monitoring-70.md (Roadmap R-1538)
Heavy: linux-full — Auswertung der Agent-Pushes im Monitoring-Dienst
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Ausnahmen eines Dienstes im Modus `list` anwenden (R-1538)  [x]
Komponente: monitoring · Dateien: apps/monitoring/app/checkers/agent.py, apps/monitoring/app/exception_scope.py, apps/monitoring/app/routers/agent.py, apps/monitoring/app/routers/checks.py, apps/monitoring/app/template_sync.py, apps/monitoring/tests/test_service_process_checker.py, apps/monitoring/tests/test_checks_crud.py, apps/monitoring/tests/test_exception_migration.py, apps/monitoring/tests/test_template_sync.py, apps/monitoring/app/routers/exceptions.py, apps/monitoring/tests/test_exceptions_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_service_process_checker.py tests/test_checks_crud.py tests/test_exception_migration.py tests/test_exception_scope.py tests/test_object_state.py tests/test_check_engine.py tests/test_module_boundaries.py tests/test_template_sync.py tests/test_template_overrides.py tests/test_openapi_snapshot.py tests/test_exceptions_api.py) @cccf4fdc5 2026-12-26T07:26:14+01:00
Review: approve (.ah-out/review/kern-monitoring-70/T1.verdict.json)
Änderung: `_evaluate_list` wendet die `no_rating`-Ausnahmen an wie der Modus `auto`; `ignore` bleibt im Modus `list` ein Listeneintrag; der Wechsel der Modi und die übernommenen Ausnahmen wie in der Spec. Elf Dateien, weil Auswertung, API und Template-Abgleich dieselbe Regel brauchen.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_service_process_checker.py tests/test_checks_crud.py tests/test_exception_migration.py tests/test_exception_scope.py tests/test_object_state.py tests/test_check_engine.py tests/test_module_boundaries.py tests/test_template_sync.py tests/test_template_overrides.py tests/test_openapi_snapshot.py tests/test_exceptions_api.py
Doku: → T2

### T2 — Doku und Changelog  [x]
Komponente: scripts · Dateien: docs/admin/monitoring.html, docs/en/admin/monitoring.html, docs/developer/monitoring.html, docs/en/developer/monitoring.html, docs/developer/api-reference.html, docs/en/developer/api-reference.html, changelog.d/kern-monitoring-70.md, changelog.d/arch-monitoring-neu-p2c.md, docs/features/kern-monitoring-70.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @a5b279441 2026-12-26T07:29:14+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Die Sätze zum Modus `list` und zur Liste `ignore`; der Changelog nennt die Ausnahmen aus 0.48.0 bis 0.48.3.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: diese Task
Task-Review: am Ende
Abhängt von: T1

## Entscheidungen
- Kevin 2026-12-26: Restrisiko der über `ignore` entstandenen Ausnahmen hingenommen, eine dritte Prüfrunde erlaubt.
- Der Code stammt aus dem Zug arch-monitoring-neu-p2c (dort T17, zwei Prüfrunden). Der Fund der zweiten Runde (Wechsel
  von `auto` nach `list` über das Template) ist darin behoben, aber noch nicht geprüft.
- Eine übernommene, noch nicht bestätigte Ausnahme meldet die API im Modus `list` weiter als `active`, obwohl sie erst
  mit dem Bestätigen oder Ändern gilt: Ein eigener Ruhegrund bräuchte einen neuen Wert in API und Desktop. Der Desktop zeigt sie in
  der Gruppe „Zur Prüfung“.
- Task-Prüfung T1, Runde 1: Das Bestätigen bewertet den Check einer übernommenen Ausnahme sofort neu, still wie Anlegen
  und Ändern. Auch das Ändern einer übernommenen Ausnahme setzt sie im Modus `list` in Kraft.
- Nit aus der Prüfung: eigene Roadmap-Zeile (R-2630).
