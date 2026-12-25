# Tests Server 16 — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-16 · Review: am Ende
Spec: docs/features/klein-tests-server-16.md (Roadmap R-2526)
Heavy: none — nur ein Server-Unit-Test
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Konflikt-Test an die paarweise Referenz statt an die Wanduhr binden (R-2526)  [x]
Komponente: server · Dateien: apps/server/tests/test_frp_policy.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frp_policy.py) @1719cb7e1 2026-12-25T22:40:19+01:00
Review: am Ende (Branch-Review)
Änderung: Der Test misst mit `time.process_time` die kleinste von drei Laufzeiten von `_conflicts` und verlangt weniger als ein Zehntel der Laufzeit von `_reference_conflicts`; beide liefern dasselbe Ergebnis.
Beweis: CI-Lauf 50281729468, `AssertionError: 0.2665` bei unverändertem Code. Dedup-Key: bug:server:test_frp_policy.py:test_the_conflicts_of_2000_hostnames_take_no_quadratic_time
Semantik: keine Stelle in docs/ — Laufzeitgrenze eines Tests, kein beschriebenes Verhalten.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frp_policy.py
Doku: keine (nur Tests)

## Entscheidungen
