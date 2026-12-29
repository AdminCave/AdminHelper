<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-harness-24 — Lücken in den Prüf- und Laufskripten — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-24 · Review: pro Task
Spec: docs/features/kern-harness-24.md (Roadmap R-1805, R-1806, R-1807, R-1808, R-1809, R-1810, R-1814, R-1856, R-1860, R-1934, R-2420, R-2517, R-2518, R-2530)
Heavy: none — hermetische Tests decken die Skripte; der nächste Sammellauf fährt sie ohnehin
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — REG-Name eindeutig, Dedup nach Basis (R-1805, R-1934)  [x]
Komponente: scripts · Dateien: scripts/tests/heavy.sh, scripts/tests/heavy_test.sh, DEVELOPMENT.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- heavy_test) @3a166d908 2026-12-29T11:43:37+01:00
Review: approve (.ah-out/review/kern-harness-24/T1.verdict.json)
Änderung: Ein gekürzter Name endet auf sechs Zeichen Prüfsumme des Schritts; `write_reg_ledger` überschreibt kein vorhandenes Ledger. `seen_record`/`seen_recently` führen für `reg` die Basis mit.
Verify: bash scripts/dev/verify.sh scripts --strict -- heavy_test
Beweis: scripts/tests/heavy.sh:1060, scripts/tests/heavy.sh:1129 @91e4c38b3 (Code-Lesung) · Dedup-Key: REF:harness:scripts/tests/heavy.sh:reg_finding_collision
Doku: DEVELOPMENT.md

### T2 — Risiko-Löschung hart prüfen, Urteils-Baum aus dem Index (R-1808, R-1809, R-1810, R-2517, R-2518)  [x]
Komponente: scripts · Dateien: scripts/dev/ledger.sh, scripts/dev/task-close.sh, scripts/dev/review-snap.sh, scripts/tests/ledger_test.sh, scripts/tests/task_close_test.sh, scripts/tests/review_snap_test.sh, tasks/README.md, CLAUDE.md, .claude/agents/reviewer.md, .claude/skills/feature-build/SKILL.md, docs/developer/cicd.html, docs/en/developer/cicd.html, DEVELOPMENT.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- ledger_test task_close_test review_snap_test) @71716a9f7 2026-12-29T12:33:18+01:00
Review: approve (.ah-out/review/kern-harness-24/T2.verdict.json)
Änderung: Die Datei muss als ganzer Pfad in Kevins Punkt stehen; nur das letzte Kästchen im Titel zählt; die Risikoliste gilt aus Arbeitsbaum, HEAD und Merge-Base zusammen. `task-close.sh` (gegen das committete Ledger, Exit 3) und `mark-done` verlangen die Entscheidung auch bei `[?]`. Der Urteils-Baum ist der Index mit dem Ledger aus HEAD; `review-snap.sh` nimmt Pfade wörtlich. Der Prüfer vergleicht vor dem Urteil Snap und `tree`.
Verify: bash scripts/dev/verify.sh scripts --strict -- ledger_test task_close_test review_snap_test
Beweis: scripts/dev/ledger.sh:321, scripts/dev/task-close.sh:409 @91e4c38b3 (Code-Lesung) · Dedup-Key: REF:harness:scripts/dev/task-close.sh:risk_deletion_gate
Doku: tasks/README.md, CLAUDE.md, docs/developer/cicd.html DE+EN

### T3 — Freigabe nur mit Kevins Annahme (R-1807, R-1814)  [~] (verschoben in kern-harness-25: Uebergang blockiert -> abgeschlossen braucht Kevins Wort (Pruefrunde 2))
Komponente: scripts · Dateien: scripts/dev/roadmap.py, scripts/dev/tests/test_roadmap.py, DEVELOPMENT.md, .claude/skills/feature-build/SKILL.md, .claude/skills/feature-plan/SKILL.md
Änderung: Die Marke verlangt einen Notiz-Abschnitt `Kevin JJJJ-MM-TT: … angenommen|diktiert` oder den Dauerauftrag. `status` nach `freigegeben` oder `aktiv` aus `geplant` oder `blockiert` läuft durch dieselbe Prüfung wie `approve`.
Verify: bash scripts/dev/verify.sh scripts --strict -- ledger_test
Beweis: scripts/dev/roadmap.py:166, scripts/dev/roadmap.py:870 @91e4c38b3 (Code-Lesung) · Dedup-Key: harness:roadmap:blockiert-freigegeben
Doku: DEVELOPMENT.md, Skilltexte

### T4 — Merge-Wächter und abgelaufene Boxen (R-1856, R-1860)  [x]
Komponente: scripts · Dateien: scripts/dev/queue-wait.sh, scripts/tests/queue_wait_test.sh, scripts/vm/warm.sh, scripts/tests/heavy.sh, scripts/tests/vm_wrappers_test.sh, scripts/tests/heavy_test.sh, scripts/vm/vm.py, scripts/vm/tests/test_vm.py, .claude/skills/feature-build/SKILL.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- queue_wait_test vm_wrappers_test heavy_test) @b2afcb4ea 2026-12-29T13:59:47+01:00
Review: approve (.ah-out/review/kern-harness-24/T4.verdict.json)
Änderung: `queue-wait.sh` liest das letzte `RemovedFromMergeQueueEvent`; `reason=merged` endet mit Exit 0, bei Status `OPEN` mit Warnung vor dem Löschen des Branches. `slot_state` und die Kapazitätsrechnung in `heavy.sh` nehmen eine Box mit `ttl` `EXPIRED` nicht. `fresh_entry` meldet einen Rechtefehler auf eine VMID, die nicht im Pool steht, als „gone“.
Verify: bash scripts/dev/verify.sh scripts --strict -- queue_wait_test vm_wrappers_test heavy_test
Beweis: PR #707, Merge-Commit ce3c42bee; scripts/vm/warm.sh:47, scripts/vm/vm.py:783 @91e4c38b3 (Code-Lesung) · Dedup-Key: bug:harness:warm.sh:slot_reusable-expired
Doku: .claude/skills/feature-build/SKILL.md

### T5 — run.sh wie die CI, sec --range festgehalten (R-1806, R-2420, R-2530)  [x]
Komponente: scripts · Dateien: scripts/tests/run.sh, scripts/tests/run_flags_test.sh, scripts/dev/review.sh, scripts/tests/review_scripts_test.sh, DEVELOPMENT.md, docs/features/kern-harness-24.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- run_flags_test review_scripts_test) @ea4bb6ae8 2026-12-29T14:24:35+01:00
Review: approve (.ah-out/review/kern-harness-24/T5.verdict.json)
Änderung: `cargo clippy` und `cargo test` mit `--locked`; `gofmt` und `desktop-e2e-lint` im Pflichtsatz; ein scheiterndes `gofmt` ist rot. Ein Test belegt, dass `sec --range A..B` nur die Commits des Branches liest, wenn `main` weiterging.
Verify: bash scripts/dev/verify.sh scripts --strict -- run_flags_test review_scripts_test
Beweis: scripts/tests/run.sh:115, scripts/tests/run.sh:750, scripts/tests/run.sh:953 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:scripts-tests:run.sh:testaudit-2026-12-09-tsh-20
Doku: DEVELOPMENT.md

## Entscheidungen
- Kevin 2026-12-29: alle 14 Zeilen angenommen, Harness-Pfade eingeschlossen; ein Satz in CLAUDE.md §7 (Feld `tree`) erlaubt.
- 2026-12-29 T5: `sec --range` bleibt unverändert — als Historie gelesen ist zweipunktig richtig, der Fund überträgt die Diff-Semantik von `risk`.
- 2026-12-29 T1: kein Frist-Ersatz, sondern die Basis im Schlüssel — ein grüner Lauf trennt zwei Regressionen.
