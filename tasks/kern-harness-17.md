# kern-harness-17 — Signier- und Repo-Build-Skripte als Risikopfad und in Kevins Merge-Liste — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-17 · Review: pro Task
Spec: docs/features/kern-harness-17.md (Roadmap R-1900)
Heavy: none — nur Harness-Liste, Harness-Text und ein hermetischer Skripttest
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — review-risk.txt: Signier- und Repo-Build-Skripte (R-1900)  [x]
Komponente: scripts · Dateien: scripts/dev/review-risk.txt, scripts/tests/review_scripts_test.sh
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @91fae0215 2026-11-30T18:56:48+01:00
Review: approve (.ah-out/review/kern-harness-17/T1.verdict.json)
Änderung: `scripts/release/sign-*.sh`, `signing-tools.Dockerfile`, `build-pkg-tool.sh`, `apps/agent/build-repo.sh`, `build-windows-update.sh`, `build-pkg.sh`, `build-common.sh` im Abschnitt CI, release and install, mit Warum-Kommentar; die Schleife der einst fehlenden Pfade in `review_scripts_test.sh` nimmt sie auf (rot vor dem Fix).
Verify: bash scripts/dev/verify.sh scripts --strict -- review_scripts_test
Doku: keine (Harness-Liste)

### T2 — Merge-Liste: CLAUDE.md §2 und /feature-build §4.7 (R-1900)  [x]
Komponente: scripts · Dateien: CLAUDE.md, .claude/skills/feature-build/SKILL.md, docs/features/kern-harness-17.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @cdc7e401c 2026-11-30T19:09:39+01:00
Review: approve (.ah-out/review/kern-harness-17/T2.verdict.json)
Änderung: Kevin merged auch PRs, die einen der neuen Risikopfade aus T1 ändern (sie bekommen die Signierschlüssel).
Verify: bash scripts/dev/verify.sh scripts --strict -- harness_consistency_test
Doku: CLAUDE.md, .claude/skills/feature-build/SKILL.md


### T3 — Release-Job-Skripte vor den Schlüssel-Schritten (R-1900)  [x]
Komponente: scripts · Dateien: scripts/dev/review-risk.txt, scripts/tests/review_scripts_test.sh, CLAUDE.md, docs/features/kern-harness-17.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped @9563aaff3 2026-11-30T19:29:20+01:00
Review: approve (.ah-out/review/kern-harness-17/T3.verdict.json)
Änderung: `scripts/release/check-versions.sh` und `scripts/release/tree-digest.sh` (laufen im Job `release` vor den Schlüssel-Schritten) in review-risk.txt, Testschleife (rot vor dem Fix) und Merge-Liste CLAUDE.md §2; Spec-Begründung auf „läuft im Job release“.
Verify: bash scripts/dev/verify.sh scripts --strict -- review_scripts_test
Doku: CLAUDE.md, docs/features/kern-harness-17.md

## Entscheidungen
- Kevin 2026-11-30: R-1900 angenommen, review-risk.txt und Merge-Liste ändern sich auf Kevins Wort.
- T1: auf den Fund von security (T1) zusätzlich `build-pkg.sh` + `build-common.sh` (FreeBSD-pkg-Schlüssel), `signing-tools.Dockerfile` und `build-pkg-tool.sh`; gedeckt von Kevins Absicht zu R-1900 (Code, der Signierschlüssel bekommt oder mit ihnen läuft). `build-common.sh` zieht damit auch `build-deb.sh`/`build-rpm.sh`-Änderungen mit, die es berühren.
- Abschlussprüfung (reviewer + security, Branch @5df31ed0d): Maßstab ist „läuft im Job `release`“, nicht nur „bekommt den Schlüssel“; `check-versions.sh` und `tree-digest.sh` laufen dort vor den Schlüssel-Schritten im selben Workspace → T3.
