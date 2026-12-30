# klein-nachlese-53 — Task-Ledger
Status: geplant · Branch: feature/klein-nachlese-53 · Review: am Ende
Spec: docs/features/klein-nachlese-53.md (Roadmap R-2674, R-2672, R-2670)
Heavy: none — nur Server-Tests und eine Doku-Zeile
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server-Tests: Reihenfolge der Audit-Zeilen und volle Null-Matrix (R-2674, R-2672)  [ ]
Komponente: server · Dateien: apps/server/tests/test_provision_token_audit.py, apps/server/tests/test_update_null_matrix.py
Beweis: ci.yml Lauf 52743640103 shard 4/4 @c2352a27e, `test_a_new_token_supersedes_the_open_ones_and_says_so`
Änderung: `_rows` sortiert nach `AuditLog.id`; die Null-Matrix füllt beim Anlegen die übrigen optionalen Felder, soweit die Ressource sie annimmt.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_provision_token_audit.py tests/test_update_null_matrix.py
Doku: keine (nur Tests)

### T2 — Zeilenumbruch in der Spec kern-deps-14 (R-2670)  [ ]
Komponente: scripts · Dateien: docs/features/kern-deps-14.md
Änderung: die überlange Zeile auf 120 Zeichen umbrechen.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (nur Umbruch)
Task-Review: am Ende
