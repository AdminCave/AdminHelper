# klein-tests-server-19 — Task-Ledger
Status: geplant · Branch: feature/klein-tests-server-19 · Review: am Ende
Spec: docs/features/klein-tests-server-19.md (Roadmap R-2685)
Heavy: none — nur ein Server-Test
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — server_ids im Vergleich sortieren  [ ]
Komponente: server · Dateien: apps/server/tests/test_users.py
Änderung: Die vier wörtlichen Vergleiche der Antwort mit `_expected` sortieren `server_ids` auf beiden Seiten.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_users.py
Doku: keine (Test)
Beweis: ci.yml 53003493241, main@e75cc858d, Server py3.14 shard 1/4, zweimal rot an test_users.py
