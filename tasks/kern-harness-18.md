# kern-harness-18 — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-18 · Review: pro Task
Spec: docs/features/kern-harness-18.md (Roadmap R-2381, R-2382, R-2383, R-2384, R-2385, R-2424)
Heavy: none — nur Harness-Skripte und ihre hermetischen Tests; kein Stack-, Gateway-, PKI- oder Install-Pfad
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — task-close: Evidenz nennt Argumente und Test-Skips; Verify-Form ehrlich  [x]
Komponente: scripts · Dateien: scripts/dev/task-close.sh, scripts/tests/task_close_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- task_close_test) @ffadc1f0e 2026-12-15T06:26:12+01:00
Review: approve (.ah-out/review/kern-harness-18/T1.verdict.json)
Änderung: R-2381: die Evidenz-Zeile trägt `test_skips` aus dem Artefakt und die Argumente eines engen Laufs in Klammern. R-2383: eine `run.sh`-Zeile mit anderer Ebene als quick ist ein Eingabefehler (Verweis auf `Heavy:`); der Rest nach dem ersten Kommando erscheint als `(not run: …)` in der Ausgabe. Tests für beides in `task_close_test.sh`.
Verify: bash scripts/dev/verify.sh scripts --strict -- task_close_test
Doku: keine (Ausgabeform der Harness, `tasks/README.md` beschreibt die Evidenz nur als Summary-Zeile)

### T2 — task-close: Task-Urteil an den geprüften Stand binden  [x]
Komponente: scripts · Dateien: scripts/dev/task-close.sh, scripts/tests/task_close_test.sh, .claude/agents/reviewer.md, docs/developer/cicd.html, docs/en/developer/cicd.html
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- task_close_test) @ee014f18d 2026-12-15T06:36:37+01:00
Review: approve (.ah-out/review/kern-harness-18/T2.verdict.json)
Änderung: R-2382: das Task-Urteil trägt `"tree"` (Ausgabe von `review-snap.sh WT <pfade>` beim Schreiben); `task-close.sh` zieht denselben Baum über die gestagten Dateien ohne Ledger und verlangt Gleichheit, sonst Exit 3 mit Grund. Die mtime-Prüfung bleibt. Tests: gleicher Stand grün, geänderter Inhalt nach dem Urteil rot, Urteil ohne `tree` rot.
Verify: bash scripts/dev/verify.sh scripts --strict -- task_close_test
Doku: .claude/agents/reviewer.md, docs/developer/cicd.html, docs/en/developer/cicd.html
Abhängt von: T1

### T3 — Evidenz-Pflicht in lint und final  [~] (verschoben in kern-harness-19: überlappt feature/klein-tests-skripte-2 (ledger_test.sh, review_scripts_test.sh))
Komponente: scripts · Dateien: scripts/dev/ledger.sh, scripts/tests/ledger_test.sh, scripts/dev/review.sh, scripts/tests/review_scripts_test.sh, tasks/README.md
Änderung: R-2424: `ledger.sh lint` meldet `[x]` ohne `Evidenz:` als Fehler statt WARN; `review.sh final` verlangt je `[x]` eine Evidenz in der Form von `task-close.sh` mit `0 failed`, sonst Exit 3 mit der Task-ID. Tests in beiden Testskripten.
Verify: bash scripts/dev/verify.sh scripts --strict -- ledger_test review_scripts_test
Doku: tasks/README.md
Abhängt von: T1

### T4 — warm_server verlangt Exit 0 des Box-Laufs  [~] (verschoben in kern-harness-19: überlappt feature/klein-tests-skripte-2 (vm_wrappers_test.sh))
Komponente: scripts · Dateien: scripts/vm/warm.sh, scripts/tests/vm_wrappers_test.sh
Änderung: R-2384: `warm_server` fängt den Exit-Code von `vm_py run … box_serverbox.sh`; ungleich 0 behandelt es wie fehlende Marker (Box behalten, Slot nicht warm). Test mit Fake, der Marker druckt und rot endet.
Verify: bash scripts/dev/verify.sh scripts --strict -- vm_wrappers_test
Doku: keine (internes Verhalten der VM-Wrapper)

### T5 — vm.py: Test, dass run --sync nach rotem rsync nichts startet  [x]
Komponente: scripts · Dateien: scripts/vm/tests/test_vm.py
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips @ae0abdb64 2026-12-15T07:10:41+01:00
Review: approve (.ah-out/review/kern-harness-18/T5.verdict.json)
Änderung: R-2385: Test mit rsync-Exit 23 bei `run --sync`: `vm.Infra`, und kein ssh-Aufruf in `shell.runs`. Gegenprobe gegen eine Variante, die nach rotem Sync weiterläuft.
Verify: bash scripts/dev/verify.sh scripts --strict
Doku: keine (nur Test)

### T6 — DEVELOPMENT.md: Task schliessen nach T1 und T2  [x]
Komponente: scripts · Dateien: DEVELOPMENT.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- task_close_test) @f13868fe8 2026-12-15T07:30:45+01:00
Review: am Ende (nur Doku, Branch-Review)
Änderung: Fund der Abschlussprüfung: Schritt 6 im Abschnitt „Task schliessen“ nennt die Verify-Form ohne die quick-Pflicht (andere Ebene Exit 2), ohne „(not run: …)“ und ohne die Evidenz-Form mit `test-skips` und Argumenten; Schritt 7 nennt das Feld `tree` nicht.
Verify: bash scripts/dev/verify.sh scripts --strict -- task_close_test
Doku: DEVELOPMENT.md
Task-Review: am Ende

## Entscheidungen
- 2026-12-15: R-2276 und R-2277 in den Zug `kern-harness-19`: sie ändern `scripts/tests/run.sh`, das feature/ci-31 offen ändert.
- 2026-12-15: Stand-Bindung über den Baum aus `review-snap.sh` statt eines eigenen Diff-Hashes: der Prüfer zieht ihn ohnehin, und eine unveränderte Datei in `Dateien:` ändert ihn nicht. mtime-Prüfung bleibt, damit CLAUDE.md §7 stimmt.
