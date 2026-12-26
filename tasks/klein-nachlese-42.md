# klein-nachlese-42 — Task-Ledger
Status: geplant · Branch: feature/klein-nachlese-42 · Review: am Ende
Spec: docs/features/klein-nachlese-42.md (Roadmap R-2628)
Heavy: none — Tests und zwei Doku-Sätze
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Server-Tests und CI/CD-Seite: Pull-Wiederholung, Hook-Test (R-2628)  [ ]
Komponente: server · Dateien: apps/server/tests/test_ci_workflow.py, apps/server/tests/test_hook_isolation.py, docs/developer/cicd.html, docs/en/developer/cicd.html
Änderung: der Pull-Test lässt jeden der Pulls scheitern; der Hook-Test prüft das Ergebnis, bevor er die PID braucht;
die Seite nennt den zweiten Versuch für Image-Pull und -Build.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py tests/test_hook_isolation.py
Doku: docs/developer/cicd.html DE+EN

### T2 — Monitoring-Tests: Factory wie in der Anwendung, ohne autoflush (R-2628)  [ ]
Komponente: monitoring · Dateien: apps/monitoring/tests/conftest.py
Änderung: `client_db` baut die Sessions mit `autoflush=False` wie `app/core/database.py`.
Verify: bash scripts/dev/verify.sh monitoring --strict
Doku: keine (Test-Fixture)
