<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->

# kern-harness-25 — Freigabe nur mit Kevins Annahme — Task-Ledger
Status: erledigt · Branch: feature/kern-harness-25 · Review: pro Task
Spec: docs/features/kern-harness-25.md (Roadmap R-1807, R-1814)
Heavy: none — ein Skript für die Roadmap, hermetisch getestet
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

## Entscheidungen
- Kevin 2026-12-29: beide Zeilen angenommen, Harness-Pfade eingeschlossen.
- Kevin 2026-12-29: `blockiert` → `abgeschlossen` für Zeilen ohne Ledger erlaubt.
- 2026-12-29: baut auf kern-harness-24 auf (dort T3, verschoben) und wird nach ihm gemergt.

## Tasks

### T1 — Freigabe nur mit Kevins Annahme (R-1807, R-1814)  [x]
Komponente: scripts · Dateien: scripts/dev/roadmap.py, scripts/dev/tests/test_roadmap.py, DEVELOPMENT.md, .claude/skills/feature-build/SKILL.md, .claude/skills/feature-plan/SKILL.md, .claude/skills/roadmap/SKILL.md
Evidenz: run.sh[quick] scripts: 6 passed, 0 failed, 12 skipped, 0 test-skips (-- ledger_test) @eadcce5b2 2026-12-29T17:26:42+01:00
Review: approve (.ah-out/review/kern-harness-25/T1.verdict.json)
Änderung: Die Marke verlangt einen Notiz-Abschnitt `Kevin JJJJ-MM-TT: … angenommen|diktiert` oder den Dauerauftrag (nur BUG und REF in `klein-`-Zügen). `status` nach `freigegeben` oder `aktiv` aus `geplant` oder `blockiert` läuft durch dieselbe Prüfung wie `approve`. Eine `blockiert`-Zeile ohne Ledger schließt nach `abgeschlossen`.
Verify: bash scripts/dev/verify.sh scripts --strict -- ledger_test
Beweis: scripts/dev/roadmap.py:166, scripts/dev/roadmap.py:870 @91e4c38b3 (Code-Lesung) · Dedup-Key: harness:roadmap:blockiert-freigegeben
Doku: DEVELOPMENT.md, Skilltexte
