# klein-tests-server-17 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-17 · Review: am Ende
Spec: docs/features/klein-tests-server-17.md (Roadmap R-2617)
Heavy: none — nur ein Server-Test
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Prozess-Frist der Hook-Tests mit Ergebnis-Pruefung auf 30 s (R-2617)  [x]
Komponente: server · Dateien: apps/server/tests/test_hook_isolation.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_hook_isolation.py) @5ad7a11a7 2026-12-26T00:40:44+01:00
Review: am Ende (Branch-Review)
Änderung: `timeout=30` in den Tests `..._ends_soon_with_the_result` und `..._in_its_own_session_holds_open`; Dauerlauf 50/50 im Commit-Body.
Beweis: Abschlusspruefung kern-nachlese-8 2026-12-25 @fd537c676: 465 passed, 1 failed (Timeout nach 5s, Last um 12), Datei allein 33 passed.
Dedup-Key: bug:server-tests:hook-isolation:timeout-5s
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_hook_isolation.py
Doku: keine (nur Test)
