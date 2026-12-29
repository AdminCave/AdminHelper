<!--
SPDX-FileCopyrightText: Kevin Stenzel
SPDX-License-Identifier: GPL-3.0-or-later
-->
# kern-lint-1 — Größe und Komplexität wachsen nicht weiter — Task-Ledger
Status: erledigt · Branch: feature/kern-lint-1 · Review: am Ende
Spec: docs/features/kern-lint-1.md (Roadmap R-0726)
Heavy: none — nur Lint-Konfiguration, die PR-CI fährt jeden Linter
DoD je Task: CLAUDE.md (Tests grün, Lint sauber, SPDX bei neuen Dateien; Doku in der Task oder ihrer Doku-Task).
Task-Status: [ ] offen · [x] fertig · [~] übersprungen (Grund) · [?] braucht Entscheidung

### T1 — Grenzen auf dem heutigen Maximum in ruff, clippy und ESLint  [x]
Komponente: desktop, desktop-ui, web · Dateien: ruff.toml, apps/desktop/src-tauri/Cargo.toml, apps/desktop/src-tauri/clippy.toml, apps/desktop/ui/eslint.config.js, apps/web/eslint.config.js, DEVELOPMENT.md
Evidenz: run.sh[quick] desktop desktop-ui web: 4 passed, 0 failed, 14 skipped, 0 test-skips @866c3f6b9 2026-12-29T13:02:00+01:00
Review: am Ende (Branch-Review)
Änderung: Die Größen- und Komplexitätsregeln laufen als Fehler, jede Grenze ist der heutige Höchstwert.
Verify: bash scripts/dev/verify.sh desktop desktop-ui web --strict
Beweis: ruff.toml:24 @91e4c38b3 (Code-Lesung) · Dedup-Key: ref:cross:lint:no-size-complexity-gate
Doku: DEVELOPMENT.md

## Entscheidungen
- Kevin 2026-10-21 und 2026-12-29: als Ratchet, nur Lint-Konfiguration, Go bleibt draußen, vor den Aufteilungen bauen.
- 2026-12-29: Grenzen gemessen auf 91e4c38b3; Tests und Mockups der Oberflächen, Wörterbuch und API-Typen ausgenommen.
