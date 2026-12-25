# CI Restore 1 — Task-Ledger
Status: erledigt · Branch: feature/klein-ci-restore-1 · Review: pro Task
Spec: docs/features/klein-ci-restore-1.md (Roadmap R-2378, R-2379)
Heavy: none — Skript-Tests und ein Workflow-Auslöser; der PR ändert nightly.yml und fährt die Restore-Probe damit selbst, vor dem Einreihen muss ihr Job grün sein
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Test für die drei Signier-Wrapper (R-2378)  [x]
Komponente: scripts · Dateien: scripts/tests/release_sign_test.sh, scripts/tests/run.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @51d30cb2f 2026-12-25T23:28:52+01:00
Review: approve (.ah-out/review/klein-ci-restore-1/T1.verdict.json)
Änderung: Neuer Test (SPDX-Header) fährt die Wrapper mit Wegwerf-Schlüsseln in einem eigenen Baum mit Stub-Bauskripten: falsche base64-Form, fremder Schlüssel, fehlender Pin, Erfolgsweg, kein Schlüssel bleibt liegen; Eintrag in `AH_SCRIPT_TESTS_DEFAULT`.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (nur Tests)

### T2 — Test für gen-third-party-licenses.sh (R-2378)  [x]
Komponente: scripts · Dateien: scripts/tests/third_party_inventory_test.sh, scripts/tests/run.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @7d6d04729 2026-12-25T23:45:13+01:00
Review: approve (.ah-out/review/klein-ci-restore-1/T2.verdict.json)
Änderung: Neuer Test (SPDX-Header) fährt das Skript mit Stub-Werkzeugen auf PATH in einem Kopie-Baum: eine Datei je Komponente, Skip-Meldungen ohne Toolchain bzw. node_modules, Abbruch bei scheiterndem pip.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (nur Tests)

### T3 — pg-restore.sh gegen ein echtes Postgres (R-2378)  [x]
Komponente: scripts · Dateien: scripts/tests/pg_restore_test.sh, scripts/tests/run.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @0c7054f56 2026-12-26T00:07:18+01:00
Review: approve (.ah-out/review/klein-ci-restore-1/T3.verdict.json)
Änderung: Neuer Test (SPDX-Header) startet ein Wegwerf-Postgres (Image wie in docker-compose.yml, ohne Netz), dumpt eine Datenbank, verändert sie, spielt den Dump mit pg-restore.sh zurück und prüft Daten und Registerzeile; ohne Docker Exit 75.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (nur Tests)

### T4 — Nightly-Workflow auf PRs, die Backup oder Restore ändern (R-2379)  [x]
Komponente: server · Dateien: .github/workflows/nightly.yml, apps/server/tests/test_ci_workflow.py, docs/developer/cicd.html, docs/en/developer/cicd.html
Evidenz: run.sh[quick] server: 3 passed, 0 failed, 15 skipped, 0 test-skips (-- tests/test_ci_workflow.py) @6978f95c4 2026-12-26T00:11:28+01:00
Review: approve (.ah-out/review/klein-ci-restore-1/T4.verdict.json)
Änderung: Die `pull_request`-Pfade nehmen scripts/backup.sh, scripts/restore.sh, scripts/pg-*.sh, docker-compose*.yml, scripts/tests/backup_restore_test.sh und scripts/tests/lib_e2e_stack.sh dazu; der Workflow-Test verlangt die Liste.
Verify: bash scripts/dev/verify.sh server --strict -- tests/test_ci_workflow.py
Doku: docs/developer/cicd.html und docs/en/developer/cicd.html

## Entscheidungen
- Kein Umgebungs-Override für den gepinnten Fingerabdruck (Audit-Vorschlag): er schwächte das Signierskript; der Test ersetzt ihn in seiner Kopie.
- Ein Pfadfilter in nightly.yml statt eines eigenen Workflows: weniger Doppelung, dafür läuft Schemathesis auf diesen PRs mit.
