# Server-Tests: Portwahl der Policy-Tests — Task-Ledger
Status: erledigt · Branch: feature/klein-tests-server-15 · Review: am Ende
Spec: docs/features/klein-tests-server-15.md (Roadmap R-2589)
Heavy: none — nur eine Testdatei
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Policy-Tests nehmen Ports unterhalb des ephemeren Bereichs (R-2589)  [x]
Komponente: server · Dateien: apps/server/tests/test_frps_supervisor_policy.py
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_frps_supervisor_policy.py) @b4cb70d74 2026-12-25T18:45:17+01:00
Review: am Ende (Branch-Review)
Änderung: `_free_ports` wählt zufällig aus den 12000 Ports unter der unteren Grenze aus `ip_local_port_range` (ohne die Datei: 32768) und prüft wie bisher per `bind`. Dauerlauf 50/50 im Commit-Body.
Beweis: main-CI 8058a8367 2026-12-25 · Run 51802173955 Job 160148289589 · apps/server/tests/test_frps_supervisor_policy.py:357
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_frps_supervisor_policy.py
Doku: keine (nur Tests)

## Entscheidungen
