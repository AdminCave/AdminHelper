<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-harness-21 — ein gezieltes Verify beweist nur, was es fuhr — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-21 · Review: am Ende
Spec: docs/features/kern-harness-21.md (Roadmap R-2276, R-2277)
Heavy: none — Harness-Skripte und ihre hermetischen Tests; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Gezielter pytest-Lauf ohne gelaufenen Test ist rot  [x]
Komponente: scripts · Dateien: scripts/tests/run.sh, scripts/tests/run_flags_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- run_flags_test) @f8b481830 2026-12-18T16:54:00+01:00
Review: am Ende (Branch-Review)
Änderung: R-2276 (BUG). `tests_ran` kennt `pytest` (Summary-Zeile mit `N passed|failed|error|xfailed|xpassed`, N ≥ 1); die drei pytest-Schritte (monitoring, ca-issuer, server) laufen über `filtered pytest`. Test erst rot: ein Fake-pytest, das nur Skips meldet, macht den gezielten Lauf rot; „3 passed, 2 skipped“ bleibt grün; ohne `AH_ARGS` unverändert.
Beweis: Testcode-Audit 2026-12-09 THX-01 · main@970875b74 scripts/tests/run.sh:663-671 · Dedup-Key: bug:harness:run.sh:testaudit-2026-12-09-thx-01
Verify: bash scripts/dev/verify.sh scripts --strict -- run_flags_test
Doku: → T3

### T2 — task-close weist Anführungszeichen in Verify-Argumenten ab  [x]
Komponente: scripts · Dateien: scripts/dev/task-close.sh, scripts/tests/task_close_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- task_close_test) @c2525a743 2026-12-18T16:57:36+01:00
Review: am Ende (Branch-Review)
Änderung: R-2277 (BUG). Enthalten die Argumente nach `--` ein `'` oder `"`, endet `task-close.sh` vor dem Lauf mit Exit 2 und nennt die Form ohne Anführungszeichen (`-run TestA|TestB`). Test erst rot: eine `Verify:`-Zeile mit `-run 'A|B'` gibt Exit 2 ohne Lauf und ohne Haken; ohne Anführungszeichen läuft sie.
Beweis: Testcode-Audit 2026-12-09 THX-02 · main@970875b74 scripts/dev/task-close.sh:267-276 · Dedup-Key: bug:harness:task-close.sh:testaudit-2026-12-09-thx-02
Verify: bash scripts/dev/verify.sh scripts --strict -- task_close_test
Doku: → T3

### T3 — Verify-Form in tasks/README.md  [x]
Komponente: scripts · Dateien: tasks/README.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- doc_smoke_test) @d0ac1dfce 2026-12-18T17:02:33+01:00
Review: am Ende (Branch-Review)
Änderung: Die Beschreibung der `Verify:`-Zeile nennt: Argumente sind eine Wortliste ohne Shell (keine Anführungszeichen, `A|B` direkt); ein gezielter Lauf ist rot, wenn kein Test lief, auch bei pytest; Postgres-only-Tests gehören nicht allein ins `Verify:`.
Verify: bash scripts/dev/verify.sh scripts --strict -- doc_smoke_test
Doku: tasks/README.md

### T4 — Doku nach der Branch-Prüfung  [x]
Komponente: scripts · Dateien: DEVELOPMENT.md, docs/developer/cicd.html, docs/en/developer/cicd.html, tasks/README.md, scripts/tests/run.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- run_flags_test doc_smoke_test) @5b1246def 2026-12-18T17:29:33+01:00
Review: am Ende (Branch-Review)
Änderung: R-2276/R-2277, Funde der Branch-Prüfung: DEVELOPMENT.md und CI/CD-Seite DE+EN nennen pytest unter den Schritten, die rot sind, wenn `-- <args>` keinen Test fährt (auch: alle gewählten übersprungen); tasks/README.md nennt, dass Postgres-only-Tests nicht allein ins `Verify:` gehören; die Meldung in run.sh nennt den übersprungenen Fall.
Verify: bash scripts/dev/verify.sh scripts --strict -- run_flags_test doc_smoke_test
Doku: DEVELOPMENT.md, docs/developer/cicd.html, docs/en/developer/cicd.html, tasks/README.md
Task-Review: am Ende

## Entscheidungen
- 2026-12-18: R-2384, R-2424, R-2425, R-2429, R-2430 überlappen `feature/klein-tests-skripte-2` (#799) und fahren in `kern-harness-22`.
- 2026-12-18: Keine Monitoring-Test-DB auf der Dev-Box (THX-01 „größerer Teil“): Postgres-only-Tests über `Heavy:`/PR-CI, das gezielte Verify nennt lokal lauffähige Tests.
