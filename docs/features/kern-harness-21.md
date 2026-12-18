<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-harness-21 — ein gezieltes Verify beweist nur, was es fuhr

Roadmap: R-2276, R-2277 (Testcode-Audit 2026-12-09, THX-01 und THX-02). Die übrigen Zeilen des Zugs (R-2384,
R-2424, R-2425, R-2429, R-2430) ändern Dateien des offenen Branches `feature/klein-tests-skripte-2` und fahren in
`kern-harness-22`.

## Problem
- **R-2276:** `verify.sh <py-komponente> --strict -- <testdatei>` endet grün, wenn pytest jeden gewählten Test
  überspringt (pytest endet dann mit 0). `filtered`/`tests_ran` in `scripts/tests/run.sh` kennt nur cargo, go und
  vitest. Drei committete Haken auf Postgres-only-Dateien des Monitorings belegen es.
- **R-2277:** `task-close.sh` zerlegt die `Verify:`-Zeile als Wortliste (Absicht: kein Glob gegen das Repo). Ein
  `'` oder `"` bleibt dabei ein Zeichen des Arguments: `-run 'A|B|C'` lässt Go nach `'A`, `B` und `C'` suchen.

## Ziel und Nicht-Ziele
- Ein gezielter pytest-Lauf (gesetztes `AH_ARGS`) ist rot, wenn kein Test lief, wie bei cargo, go und vitest.
- `task-close.sh` weist eine `Verify:`-Zeile mit Anführungszeichen in den Argumenten ab (Exit 2, mit Hinweis auf
  die Form ohne Anführungszeichen); `tasks/README.md` nennt die Regel.
- Nicht-Ziel: eine Datenbank für gezielte Monitoring-Läufe auf der Dev-Box. Eine Task, deren Tests nur mit Postgres
  laufen, nennt im `Verify:` einen Test, der lokal läuft, und trägt den Postgres-Teil über `Heavy:` (stack_pytest)
  oder die PR-CI.
- Nicht-Ziel: Shell-Quoting nachbauen; die Wortliste bleibt.

## Betroffene Dateien
`scripts/tests/run.sh` (`filtered`, `tests_ran`, drei `run_py_step`-Aufrufe), `scripts/tests/run_flags_test.sh`,
`scripts/dev/task-close.sh` (Stufe 6), `scripts/tests/task_close_test.sh`, `tasks/README.md`.

## Trade-offs
- Prüfung über die pytest-Summary (letzte Zeile, `N passed|failed|error|xfailed|xpassed`) statt über die
  JUnit-Datei: gleiche Form wie die übrigen Arten, keine neue Abhängigkeit. Empfehlung: Summary.
- Abweisen statt eigener Quote-Zerlegung: einfacher, keine zweite Shell-Grammatik; ohne Shell braucht `A|B` keine
  Anführungszeichen.

## Risiken und Rollback
Bestehende `Verify:`-Zeilen auf reine Postgres-Dateien des Monitorings werden lokal rot; offene Ledger mit solchen
Zeilen gibt es heute nicht (geprüft beim Plan). Rollback: die Commits zurücknehmen.

## Doku-Impact
`tasks/README.md` (Form der `Verify:`-Zeile). Kein Produktverhalten, keine Nutzer-Doku.

## Offene Fragen
Keine.
