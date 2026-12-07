<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# reg-2026-12-07-monitoring-pytest — Task-Ledger
Status: erledigt · Branch: feature/reg-2026-12-07-monitoring-pytest · Review: am Ende
Spec: Roadmap R-1933
Heavy: linux-full — Beweis ist der Lauf `heavy.sh --step "monitoring pytest"` über main nach dem Merge (Kevin 2026-12-07)
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-07: R-1933 angenommen, Postgres-Skip, danach der Step-Lauf über main.
- Skip unter SQLite statt einer SQLite-Variante: SQLite kennt weder `pg_stat_activity` noch einen Zustand
  „idle in transaction“; das Muster `_postgres_only` (tests/test_check_rules_api.py) skippt aus demselben Grund. Die
  PR-CI und das Verify fahren Postgres, dort läuft der Test weiter voll.

## Tasks

### T1 — R-1933: test_check_all_holds_no_transaction_while_the_checks_run nur auf Postgres  [x]
Komponente: monitoring · Dateien: apps/monitoring/tests/test_findings_api.py
Evidenz: run.sh[quick] monitoring: 3 passed, 0 failed, 15 skipped @ed19cc79b 2026-12-07T13:03:02+01:00
Review: am Ende (Branch-Review)
Änderung: Der Test nimmt `db_engine` und skippt, wenn dessen Dialekt nicht `postgresql` ist (Grund im Skip-Text).
Beweis: Sammellauf 2026-12-07-0130, Schritt monitoring pytest (ohne Postgres, SQLite-Fallback): der Test fragt
`pg_stat_activity` ab, rot seit 1cc22dcca (kern-monitoring-59 T3, R-1920). Gegenprobe: lokal ohne `AH_TEST_DB` rot vorher, Skip nachher; mit Postgres grün vorher und nachher.
HEAD: e61f40648
Semantik: docs/developer/monitoring.html:399 — „dazu laufen nach der Antwort alle laufenden zentralen Checks des Servers nacheinander (<code>execute_check</code>)“; das Verhalten bleibt, nur der Test ist dialektgebunden.
Verify: bash scripts/dev/verify.sh monitoring --strict -- tests/test_findings_api.py
Doku: keine (nur ein Test)
