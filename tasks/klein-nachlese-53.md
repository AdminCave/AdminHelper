# klein-nachlese-53 — Task-Ledger
Status: erledigt · Branch: feature/klein-nachlese-53 · Review: am Ende
Spec: docs/features/klein-nachlese-53.md (Roadmap R-2674, R-2672, R-2670)
Heavy: none — nur Server-Tests und eine Doku-Zeile
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server-Tests: Reihenfolge der Audit-Zeilen und volle Null-Matrix (R-2674, R-2672, R-2670)  [x]
Komponente: server · Dateien: apps/server/tests/test_provision_token_audit.py, apps/server/tests/test_update_null_matrix.py, docs/features/kern-deps-14.md
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_provision_token_audit.py tests/test_update_null_matrix.py) @270bdc01f 2026-12-30T13:31:37+01:00
Review: am Ende (Branch-Review)
Beweis: ci.yml Lauf 52743640103 shard 4/4 @c2352a27e, `test_a_new_token_supersedes_the_open_ones_and_says_so`
Änderung: `_rows` sortiert nach `AuditLog.id`; die Null-Matrix füllt beim Anlegen die übrigen optionalen Felder, soweit die Ressource sie annimmt; die überlange Zeile in `kern-deps-14.md` auf 120 Zeichen umbrechen.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_provision_token_audit.py tests/test_update_null_matrix.py
Doku: keine (nur Tests und ein Umbruch)

### T2 — Null-Matrix: die übrigen sechs optionalen Felder (R-2672)  [x]
Komponente: server · Dateien: apps/server/tests/test_update_null_matrix.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_update_null_matrix.py) @24f5534a3 2026-12-30T13:48:03+01:00
Review: am Ende (Branch-Review)
Änderung: `options`, `trustCert`, `dashboard_password`, `auth_token`, `secret_key` und `is_admin` beim Anlegen füllen (Nit der Abschlussprüfung).
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_update_null_matrix.py
Doku: keine (nur Tests)
