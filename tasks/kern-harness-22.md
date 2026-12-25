<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-harness-22 — Exit-Codes der VM-Wrapper und ein Haken nur mit Lauf — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-22 · Review: am Ende
Spec: docs/features/kern-harness-22.md (Roadmap R-2384, R-2424, R-2425, R-2429, R-2430)
Heavy: none — Harness-Skripte und ihre hermetischen Tests; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — VM-Wrapper enden mit dem Exit ihrer vm.py-Aufrufe  [x]
Komponente: scripts · Dateien: scripts/vm/warm.sh, scripts/vm/reap.sh, scripts/tests/vm_wrappers_test.sh, scripts/vm/tests/test_vm.py
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- vm_wrappers_test) @0eae34169 2026-12-23T13:34:43+01:00
Review: am Ende (Branch-Review)
Änderung: R-2384: `warm_server` fängt den Exit des Box-Laufs (`rc=0; out="$(vm_py run …)" || rc=$?`); rc ≠ 0 heißt wie fehlende Marker kein Slot, `kept` mit „stack bring-up failed (exit <rc>)“, Exit 1. R-2425: `reap.sh` liest den Exit von `vm_py reap` unter `pipefail` (`… | sed … || reap_rc=$?`) und endet ≠ 0, wenn er scheitert; die abschließende Liste läuft trotzdem. Tests erst rot: Fake-`run` mit Markern und Exit 74 → warm.sh rc 1, kein Slot; Fake-`reap` mit Exit 74 → reap.sh ≠ 0. R-2430: `scripts/vm/tests/test_vm.py` nimmt 192.0.2.9 statt 10.0.0.9.
Beweis: Testcode-Audit 2026-12-09 THX-06/THX-09/THX-14 · main@970875b74 scripts/vm/warm.sh:157-165, scripts/vm/reap.sh:84-85 · Dedup-Key: ref:harness:warm.sh:testaudit-2026-12-09-thx-06, ref:harness:reap.sh:testaudit-2026-12-09-thx-09, ref:harness:vm_wrappers_test.sh:testaudit-2026-12-09-thx-14
Verify: bash scripts/dev/verify.sh scripts --strict -- vm_wrappers_test
Doku: keine (Harness-Verhalten bei Fehlern, nirgends beschrieben)

### T2 — review.sh final verlangt je Haken einen Lauf  [x]
Komponente: scripts · Dateien: scripts/dev/review.sh, scripts/tests/review_scripts_test.sh, tasks/README.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- review_scripts_test) @0b608f260 2026-12-23T13:42:56+01:00
Review: am Ende (Branch-Review)
Änderung: R-2424: `final` nimmt je `[x]` nur eine Evidenz der Form aus `task-close.sh` (`run.sh[<tier>] … @<sha> <ISO-Zeit>`, `<sha>` Vorfahr von HEAD) oder `manuell: <Grund>`; sonst ein Grund und Exit 3. Vorher die Ledger der offenen Branches gegen die Form prüfen. Tests erst rot: freie Evidenz → rc 3; ein `<sha>`, der nicht in HEAD liegt → rc 3; task-close-Form und `manuell:` → rc 0.
Beweis: Testcode-Audit 2026-12-09 THX-08 · main@970875b74 scripts/dev/ledger.sh:144-160, :270-280 · Dedup-Key: ref:harness:ledger.sh:testaudit-2026-12-09-thx-08
Verify: bash scripts/dev/verify.sh scripts --strict -- review_scripts_test
Doku: tasks/README.md

### T3 — Negativ-Assertionen über eine Pipe  [~] (erledigt durch 571b223f7, #799: negated pipe assertions read the producer first)
Komponente: scripts · Dateien: scripts/tests/ledger_test.sh
Änderung: R-2429.
Verify: bash scripts/dev/verify.sh scripts --strict -- ledger_test
Doku: keine

### T4 — Abschlussprüfung: Evidenz-Prüfung von final in der Doku, Vorfahren-Test  [x]
Komponente: scripts · Dateien: docs/developer/cicd.html, docs/en/developer/cicd.html, scripts/dev/review.sh, scripts/tests/review_scripts_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- review_scripts_test) @416f4db58 2026-12-23T14:10:23+01:00
Review: am Ende (Branch-Review)
Änderung: Funde der Abschlussprüfung: Die Zeile zu `review.sh final` auf der CI/CD-Seite DE+EN und der Kopfkommentar von `final` nennen die Evidenz-Prüfung aus T2. Der Testfall „nicht in der Geschichte von HEAD“ nimmt einen echten Commit, der kein Vorfahr ist (`git commit-tree`), statt eines erfundenen SHA.
Verify: bash scripts/dev/verify.sh scripts --strict -- review_scripts_test
Doku: docs/developer/cicd.html, docs/en/developer/cicd.html

## Entscheidungen
- 2026-12-23: R-2430 ist für `vm_wrappers_test.sh` schon durch 153ee94f9 (#799) erledigt; T1 nimmt nur noch die zwei Stellen in `test_vm.py` mit (der Schritt vm-pytest läuft im scripts-Verify mit).
