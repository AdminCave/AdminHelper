<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# ops-28 — Datenbank-Restore in einer Transaktion, Paket-Download in der CI mit Frist — Task-Ledger
Status: erledigt · Branch: feature/ops-28 · Review: pro Task
Spec: docs/features/ops-28.md (Roadmap R-2619, R-2631)
Heavy: none — pg-restore.sh läuft nur von Hand, pg_restore_test fährt es gegen ein echtes Postgres; der CI-Job prüft sich im PR selbst
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — pg-restore.sh: ganz oder gar nicht (R-2619)  [x]
Komponente: scripts · Dateien: scripts/pg-restore.sh, scripts/tests/pg_restore_test.sh, docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-28.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- pg_restore_test restore_guard_test doc_smoke_test) @9ae27401f 2026-12-26T09:15:22+01:00
Review: approve (.ah-out/review/ops-28/T1.verdict.json)
Änderung: `pg_restore` läuft mit `--single-transaction`. Der Test kürzt einen Dump mitten im Datenteil und verlangt, dass die vorherigen Daten bleiben.
Beweis: feature/klein-ci-restore-1@0c7054f56, Dump von 959544 auf 300000 Byte gekürzt: rc=1, Tabelle probe weg · Dedup-Key: BUG:scripts:scripts/pg-restore.sh:truncated-dump-not-atomic
Verify: bash scripts/dev/verify.sh scripts --strict -- pg_restore_test restore_guard_test doc_smoke_test
Doku: docs/admin/betrieb.html, docs/en/admin/operations.html, changelog.d/ops-28.md

### T2 — CI-Job pkg-repo: Paket-Download mit Frist und Wiederholung (R-2631)  [x]
Komponente: scripts · Dateien: .github/workflows/ci.yml, docs/admin/betrieb.html, docs/en/admin/operations.html, docs/developer/cicd.html, docs/en/developer/cicd.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- harness_consistency_test doc_smoke_test) @98c28a0b8 2026-12-26T09:35:24+01:00
Review: approve (.ah-out/review/ops-28/T2.verdict.json)
Änderung: Der Schritt lädt die Pakete mit `apt_cache.sh install` und bekommt eine eigene Grenze; die Grenze des Jobs steigt so weit, dass danach noch Zeit für den Bau bleibt.
Beweis: Lauf 51906698563, Job FreeBSD pkg repo: 20 min in apt-get install bis zur Grenze des Jobs · Dedup-Key: bug:ci:ci.yml:pkg-repo-apt-install
Verify: bash scripts/dev/verify.sh scripts --strict -- harness_consistency_test doc_smoke_test
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html

## Entscheidungen
- Kevin 2026-12-26: R-2619 und R-2631 angenommen; den PR mit der Workflow-Änderung reiht die Session bei grüner CI ein.
