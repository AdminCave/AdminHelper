# kern-harness-17 — Signier- und Repo-Build-Skripte als Risikopfad und in Kevins Merge-Liste — Task-Ledger
Status: geplant · Branch: feature/kern-harness-17 · Review: pro Task
Spec: docs/features/kern-harness-17.md (Roadmap R-1900)
Heavy: none — nur Harness-Liste, Harness-Text und ein hermetischer Skripttest
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — review-risk.txt: Signier- und Repo-Build-Skripte (R-1900)  [ ]
Komponente: scripts · Dateien: scripts/dev/review-risk.txt, scripts/tests/review_scripts_test.sh
Änderung: `scripts/release/sign-*.sh`, `apps/agent/build-repo.sh`, `apps/agent/build-windows-update.sh` im Abschnitt CI, release and install, mit Warum-Kommentar; die Schleife der einst fehlenden Pfade in `review_scripts_test.sh` nimmt sie auf (rot vor dem Fix).
Verify: bash scripts/dev/verify.sh scripts --strict -- review_scripts_test
Doku: keine (Harness-Liste)

### T2 — Merge-Liste: CLAUDE.md §2 und /feature-build §4.7 (R-1900)  [ ]
Komponente: scripts · Dateien: CLAUDE.md, .claude/skills/feature-build/SKILL.md
Änderung: Kevin merged auch PRs, die `scripts/release/sign-*.sh`, `apps/agent/build-repo.sh` oder `apps/agent/build-windows-update.sh` ändern (sie bekommen die Signierschlüssel).
Verify: bash scripts/dev/verify.sh scripts --strict -- harness_consistency_test
Doku: CLAUDE.md, .claude/skills/feature-build/SKILL.md

## Entscheidungen
- Kevin 2026-11-30: R-1900 angenommen, review-risk.txt und Merge-Liste ändern sich auf Kevins Wort.
