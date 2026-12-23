<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-harness-22 — Exit-Codes der VM-Wrapper und ein Haken nur mit Lauf

Roadmap: R-2384, R-2424, R-2425, R-2429, R-2430 (Testcode-Audit 2026-12-09, THX-06, -08, -09, -13, -14). Die
Zeilen warteten auf `feature/klein-tests-skripte-2` (#799, gemergt 2026-12-23).

## Problem
- **R-2384:** `warm_server` in `scripts/vm/warm.sh` liest den Exit-Code des Box-Laufs (`vm_py run … box_serverbox.sh`)
  nicht. Stehen die Marker `MB_SID`/`MB_PTOK` in der Ausgabe, wird der Slot warm, auch wenn das Skript danach
  scheiterte oder `vm.py run` mit 74 endete.
- **R-2425:** `scripts/vm/reap.sh` pipt `vm_py reap` durch `sed` und verliert so dessen Exit-Code. Ein gescheiterter
  Ablauf-Sweep endet mit 0, sofern die abschließende Liste sauber ist.
- **R-2424:** Ein `[x]` ist an keinen Lauf gebunden. `ledger.sh mark-done --evidence` nimmt freien Text,
  `ledger.sh lint` warnt nur bei fehlender Zeile, und `review.sh final` prüft die Evidenz nicht.
- **R-2429:** Negativ-Assertionen über eine Pipe mit `grep -q` unter `pipefail` in `ledger_test.sh`. Das ist durch
  571b223f7 (#799) schon behoben.
- **R-2430:** Platzhalter-Adressen aus 10.0.0.0/8 in Tests. `vm_wrappers_test.sh` hat #799 schon umgestellt
  (153ee94f9); offen sind zwei Stellen in `scripts/vm/tests/test_vm.py`.

## Ziel und Nicht-Ziele
- `warm_server` behandelt einen Box-Lauf mit Exit ≠ 0 wie fehlende Marker: kein Slot, die VM bleibt mit Grund
  (`kept`), Exit 1.
- `reap.sh` endet ≠ 0, wenn `vm.py reap` scheitert, auch nach einer sauberen Liste. Die Liste läuft weiter zu Ende.
- `review.sh final` verlangt je `[x]` eine Evidenz aus `task-close.sh` (`run.sh[<tier>] … @<sha> <ISO-Zeit>`, mit
  `<sha>` in der Geschichte von HEAD) oder eine ausdrücklich manuelle (`manuell: <Grund>`). Sonst Exit 3 mit Grund.
- Nicht-Ziel: `ledger.sh lint` bleibt bei WARN (es läuft auch über alte, längst gemergte Ledger), und `mark-done`
  nimmt weiter freien Text. Die Schranke steht vor dem Merge, wo sie zählt.

## Betroffene Dateien
`scripts/vm/warm.sh`, `scripts/vm/reap.sh`, `scripts/tests/vm_wrappers_test.sh`, `scripts/vm/tests/test_vm.py`,
`scripts/dev/review.sh` (`final`), `scripts/tests/review_scripts_test.sh`, `tasks/README.md`.

## Datenmodell / API / Migrationen
Keine.

## Trade-offs
- Evidenz-Form: `review.sh final` prüft die Form, die `task-close.sh` schreibt, statt Kommandos nachzufahren. Das
  bindet den Haken an einen Lauf auf einem Commit dieses Branches, ohne den Lauf zu wiederholen. Ein `[x]` ohne
  task-close (Doku-Haken einer Abschlussrunde, eine Gegenprobe von Hand) braucht `manuell:` und steht damit im
  PR-Text sichtbar da.
- Alle Ledger auf `origin/main` tragen die task-close-Form; offene Branches werden vor der Umstellung geprüft (T2).

## Risiken und Rollback
Harness-Pfad: `review.sh final` sperrt Merges. Eine zu strenge Prüfung hält Branches anderer Sessions an. Die Tests
fahren die heutige Form aus `task-close.sh`; Rollback ist ein Revert.

## Doku-Impact
`tasks/README.md` (Evidenz-Form, `manuell:`). Keine Produktdoku.

## Offene Fragen
Keine.
